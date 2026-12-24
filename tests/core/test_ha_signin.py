"""Browser sign-in, against a fake Home Assistant that checks what the real one checks."""

import asyncio
import base64
import hashlib
import logging
from urllib.parse import parse_qs, urlsplit

import aiohttp
import pytest
from aiohttp import web

from core import ha_signin
from core.ha_signin import SignInError, sign_in


class FakeHomeAssistant:
    def __init__(self):
        self.asked = {}  # the query of the sign-in page
        self.names = []  # of the long-lived tokens made
        self.revoked = []
        self.refuse_token = False

    def app(self):
        app = web.Application()
        app.router.add_get('/auth/providers', self.providers)
        app.router.add_post('/auth/token', self.token)
        app.router.add_post('/auth/revoke', self.revoke)
        app.router.add_get('/api/websocket', self.websocket)
        app.router.add_get('/api/', self.api)
        return app

    async def providers(self, request):
        return web.json_response({'providers': []})

    async def token(self, request):
        form = await request.post()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form['code_verifier'].encode()).digest()).rstrip(b'=')
        good = (
            form['grant_type'] == 'authorization_code'
            and form['code'] == 'the-code'
            and form['client_id'] == self.asked['client_id']
            and challenge.decode() == self.asked['code_challenge']
        )
        if not good:
            return web.json_response({'error': 'invalid_grant'}, status=400)
        return web.json_response({'access_token': 'short', 'refresh_token': 'refresh', 'expires_in': 1800})

    async def websocket(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({'type': 'auth_required'})
        ok = (await ws.receive_json())['access_token'] == 'short'
        await ws.send_json({'type': 'auth_ok' if ok else 'auth_invalid'})
        asked = await ws.receive_json()
        assert asked['type'] == 'auth/long_lived_access_token'
        self.names.append(asked['client_name'])
        if self.refuse_token:
            await ws.send_json({'id': asked['id'], 'type': 'result', 'success': False, 'error': {}})
        else:
            await ws.send_json({'id': asked['id'], 'type': 'result', 'success': True, 'result': 'long-lived'})
        await ws.close()
        return ws

    async def revoke(self, request):
        self.revoked.append((await request.post())['token'])
        return web.Response()

    async def api(self, request):
        return web.Response(status=200 if request.headers['Authorization'] == 'Bearer long-lived' else 401)


@pytest.fixture
def ha():
    return FakeHomeAssistant()


@pytest.fixture
def browser(ha):
    """What the user does in the browser. Returns (open_browser, the answers of Prism's page)."""
    answers = []

    async def visit(callback, **changed):
        query = {'code': 'the-code', 'state': ha.asked['state']} | changed
        async with aiohttp.ClientSession() as session, session.get(callback, params=query) as response:
            answers.append((response.status, await response.text(), response.headers))

    def make(*visits):
        async def go(callback):
            for changed in visits:
                await visit(callback, **changed)

        def open_browser(url):
            parts = urlsplit(url)
            assert parts.path == '/auth/authorize'
            ha.asked.update({k: v[0] for k, v in parse_qs(parts.query).items()})
            answers.append(asyncio.ensure_future(go(ha.asked['redirect_uri'])))

        return open_browser

    return make, answers


async def test_signing_in_gives_a_long_lived_token_and_ends_the_session(ha, browser, start_server, caplog):
    server = await start_server(ha.app())
    make, answers = browser
    caplog.set_level(logging.DEBUG)
    url, token = await sign_in(f'127.0.0.1:{server.port}', make({}))
    assert (url, token) == (f'http://127.0.0.1:{server.port}', 'long-lived')
    assert ha.revoked == ['refresh'] and ha.names[0].startswith('Prism Desktop')
    await answers[0]
    status, page, headers = answers[1]
    assert status == 200 and 'the-code' not in page and headers['Cache-Control'] == 'no-store'
    # Home Assistant only accepts a return address on the client id's own host and port.
    client, back = urlsplit(ha.asked['client_id']), urlsplit(ha.asked['redirect_uri'])
    assert client.netloc == back.netloc and client.hostname == '127.0.0.1'
    for secret in ('the-code', 'long-lived', 'refresh', ha.asked['state']):
        assert secret not in caplog.text


async def test_the_return_page_is_gone_afterwards(ha, browser, start_server):
    server = await start_server(ha.app())
    make, answers = browser
    await sign_in(f'http://127.0.0.1:{server.port}', make({}))
    await answers[0]
    with pytest.raises(aiohttp.ClientConnectorError):
        async with aiohttp.ClientSession() as session, session.get(ha.asked['redirect_uri']):
            pass


async def test_a_visit_that_is_not_ours_is_ignored(ha, browser, start_server):
    server = await start_server(ha.app())
    make, answers = browser
    open_browser = make({'state': 'guess', 'code': 'evil'}, {'state': 'ø'}, {'code': ''}, {})
    assert (await sign_in(f'http://127.0.0.1:{server.port}', open_browser))[1] == 'long-lived'
    await answers[0]
    assert [a[0] for a in answers[1:]] == [400, 400, 400, 200]


async def test_nobody_signs_in(ha, start_server):
    server = await start_server(ha.app())
    with pytest.raises(SignInError) as e:
        await sign_in(f'http://127.0.0.1:{server.port}', lambda url: None, browser_timeout=0.05)
    assert e.value.reason == 'timeout'


async def test_a_wrong_code_fails(ha, browser, start_server):
    server = await start_server(ha.app())
    with pytest.raises(SignInError) as e:
        await sign_in(f'http://127.0.0.1:{server.port}', browser[0]({'code': 'other'}))
    assert e.value.reason == 'failed' and ha.revoked == []


async def test_the_session_is_ended_even_without_a_token(ha, browser, start_server):
    ha.refuse_token = True
    server = await start_server(ha.app())
    with pytest.raises(SignInError) as e:
        await sign_in(f'http://127.0.0.1:{server.port}', browser[0]({}))
    assert e.value.reason == 'failed' and ha.revoked == ['refresh']


async def test_no_home_assistant_there(start_server):
    async def page(request):
        return web.Response(text='<html>a router</html>', content_type='text/html')

    app = web.Application()
    app.router.add_get('/{any:.*}', page)
    server = await start_server(app)
    opened = []
    for address in (f'http://127.0.0.1:{server.port}', 'http://127.0.0.1:1', '', 'file:///etc/passwd', 'a:b:c'):
        with pytest.raises(SignInError) as e:
            await sign_in(address, opened.append)
        assert e.value.reason == 'not_found'
    assert opened == []


@pytest.mark.parametrize(
    "address,expected",
    [
        ('homeassistant.local', ['http://homeassistant.local:8123', 'https://homeassistant.local']),
        (' 10.0.0.5:8123/ ', ['http://10.0.0.5:8123', 'https://10.0.0.5:8123']),
        ('http://ha.local:8123/lovelace/0?edit=1', ['http://ha.local:8123']),
        ('HTTPS://ha.example.com', ['https://ha.example.com']),
        ('http://me:pw@ha.local', ['http://ha.local']),
        ('[fe80::1]:8123', ['http://[fe80::1]:8123', 'https://[fe80::1]:8123']),
        ('javascript://x', []),
        ('ha.local:port', []),
        ('', []),
    ],
)
def test_addresses(address, expected):
    assert ha_signin._candidates(address) == expected
