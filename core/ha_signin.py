"""Sign in to Home Assistant in the user's browser, and come back with a long-lived token.

The browser returns to a small page served on 127.0.0.1 only, for this one sign-in. The code it
brings is useless without the PKCE verifier, which never leaves this process. Neither the code
nor a token is ever logged.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import logging
import platform
import secrets
from datetime import datetime
from typing import Callable
from urllib.parse import urlencode, urlsplit

import aiohttp
from aiohttp import web

from core.ha_client import HAClient
from core.ha_websocket import websocket_url
from core.localization_manager import is_rtl, t

logger = logging.getLogger(__name__)

DEFAULT_ADDRESS = 'homeassistant.local'
_DEFAULT_PORT = 8123
_BROWSER_TIMEOUT = 300  # seconds to type a password and a two-factor code
_REPLY_TIMEOUT = 10
_TOKEN_DAYS = 3650


class SignInError(Exception):
    """reason: 'not_found' (no Home Assistant there), 'timeout' (nobody signed in) or 'failed'."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


async def sign_in(
    address: str, open_browser: Callable[[str], None], browser_timeout: float = _BROWSER_TIMEOUT
) -> tuple[str, str]:
    """(url, long-lived token) of the Home Assistant at address, once the user has signed in."""
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_REPLY_TIMEOUT)) as session:
        url = await _find_home_assistant(session, address)
        code, client_id, verifier = await _ask_in_browser(url, open_browser, browser_timeout)
        try:
            token = await _exchange(session, url, code, client_id, verifier)
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, TypeError, ValueError) as e:
            logger.error(f"Sign-in failed: {type(e).__name__}")
            raise SignInError('failed') from None

    client = HAClient(url, token)
    try:
        works, _ = await client.test_connection()
    finally:
        await client.close()
    if not works:
        raise SignInError('failed')
    return url, token


def _candidates(address: str) -> list[str]:
    """The base URLs an address can stand for. A pasted page address is fine: only its host counts."""
    scheme, separator, rest = address.strip().rpartition('://')
    try:
        parts = urlsplit(f'//{rest}')
        host, port = parts.netloc.rpartition('@')[2], parts.port
    except ValueError:
        return []
    if not parts.hostname or scheme.lower() not in ('', 'http', 'https'):
        return []
    if separator:
        return [f'{scheme.lower()}://{host}']
    return [f'http://{host}' if port else f'http://{host}:{_DEFAULT_PORT}', f'https://{host}']


async def _find_home_assistant(session: aiohttp.ClientSession, address: str) -> str:
    for url in _candidates(address):
        try:
            async with session.get(f'{url}/auth/providers') as response:
                if response.status == 200 and response.content_type == 'application/json':
                    return str(response.url.origin())  # where a redirect (to https, say) ended
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            continue
    raise SignInError('not_found')


async def _ask_in_browser(url: str, open_browser: Callable[[str], None], timeout: float) -> tuple[str, str, str]:
    """(code, client id, PKCE verifier) after the user signed in on Home Assistant's own page."""
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    answer: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    async def callback(request: web.Request) -> web.Response:
        code = request.query.get('code')
        ours = secrets.compare_digest(request.query.get('state', '').encode(), state.encode())
        if not code or not ours or answer.done():
            raise web.HTTPBadRequest()
        answer.set_result(code)
        return web.Response(text=_done_page(), content_type='text/html', headers=_PAGE_HEADERS)

    app = web.Application()
    app.router.add_get('/callback', callback, allow_head=False)
    runner = web.AppRunner(app, access_log=None)  # the access log would hold the code
    await runner.setup()
    try:
        await web.TCPSite(runner, '127.0.0.1', 0).start()
        client_id = f'http://127.0.0.1:{runner.addresses[0][1]}/'
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        query = {
            'response_type': 'code',
            'client_id': client_id,
            'redirect_uri': f'{client_id}callback',
            'state': state,
            'code_challenge': challenge,
            'code_challenge_method': 'S256',
        }
        open_browser(f'{url}/auth/authorize?{urlencode(query)}')
        return await asyncio.wait_for(answer, timeout), client_id, verifier
    except asyncio.TimeoutError:
        raise SignInError('timeout') from None
    finally:
        await runner.cleanup()


async def _exchange(session: aiohttp.ClientSession, url: str, code: str, client_id: str, verifier: str) -> str:
    """Trade the code for a long-lived token; the short session it takes is ended again."""
    form = {'grant_type': 'authorization_code', 'code': code, 'client_id': client_id, 'code_verifier': verifier}
    async with session.post(f'{url}/auth/token', data=form) as response:
        response.raise_for_status()
        tokens = await response.json()
    try:
        return await _create_long_lived_token(session, url, tokens['access_token'])
    finally:
        try:
            async with session.post(f'{url}/auth/revoke', data={'token': tokens['refresh_token']}):
                pass
        except (aiohttp.ClientError, asyncio.TimeoutError, KeyError) as e:
            logger.warning(f"Could not end the sign-in session: {type(e).__name__}")


async def _create_long_lived_token(session: aiohttp.ClientSession, url: str, access_token: str) -> str:
    # Home Assistant refuses a name it already has, hence the time.
    name = f'Prism Desktop, {platform.node()}, {datetime.now():%Y-%m-%d %H:%M:%S}'
    async with session.ws_connect(websocket_url(url)) as ws:
        await ws.receive_json(timeout=_REPLY_TIMEOUT)  # auth_required
        await ws.send_json({'type': 'auth', 'access_token': access_token})
        if (await ws.receive_json(timeout=_REPLY_TIMEOUT))['type'] != 'auth_ok':
            raise ValueError('not signed in')
        await ws.send_json(
            {'id': 1, 'type': 'auth/long_lived_access_token', 'client_name': name, 'lifespan': _TOKEN_DAYS}
        )
        answer = await ws.receive_json(timeout=_REPLY_TIMEOUT)
        if not answer['success']:
            raise ValueError('no token')
        return answer['result']


_PAGE_HEADERS = {
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'",
}


def _done_page() -> str:
    return (
        f'<!doctype html><html dir="{"rtl" if is_rtl() else "ltr"}"><meta charset="utf-8"><title>Prism Desktop</title>'
        '<style>body{font:18px system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;margin:0 24px;'
        'color-scheme:light dark}</style>'
        f'<p>{html.escape(t("connect.done_page"))}</p></html>'
    )
