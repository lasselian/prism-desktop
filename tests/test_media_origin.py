"""Regression tests for GHSA-vxf8-4jm3-pg84.

The HA bearer token must never be sent to an origin other than the configured
Home Assistant instance, while artwork hosted on third-party CDNs (cast, heos,
wiim, music_assistant, ...) must still load.
"""

import asyncio
import unittest

from aiohttp import web
from aiohttp.test_utils import TestServer

from core.ha_client import HAClient

TOKEN = "DUMMY-NOT-A-REAL-TOKEN"
BEARER = f"Bearer {TOKEN}"


def run(coro):
    return asyncio.run(coro)


class OriginPolicyTests(unittest.TestCase):
    """resolve_media_url() classification, no network involved."""

    def setUp(self):
        self.c = HAClient("https://ha.local:8123", TOKEN)

    def _same(self, raw):
        r = self.c.resolve_media_url(raw)
        self.assertIsNotNone(r, f"unexpectedly rejected: {raw!r}")
        return r[1]

    def test_relative_path_is_same_origin(self):
        self.assertTrue(self._same("/api/media_player_proxy/media_player.x"))

    def test_absolute_same_host_is_same_origin(self):
        self.assertTrue(self._same("https://ha.local:8123/api/image"))

    def test_foreign_host_is_not_same_origin(self):
        self.assertFalse(self._same("https://i.scdn.co/image/abc"))

    def test_protocol_relative_is_not_same_origin(self):
        self.assertFalse(self._same("//evil.example/x.png"))

    def test_scheme_downgrade_is_not_same_origin(self):
        self.assertFalse(self._same("http://ha.local:8123/api/image"))

    def test_different_port_is_not_same_origin(self):
        self.assertFalse(self._same("https://ha.local:9999/api/image"))

    def test_deceptive_host_is_not_same_origin(self):
        self.assertFalse(self._same("https://ha.local.evil.example/x"))

    def test_default_port_equivalence(self):
        c = HAClient("https://ha.local", TOKEN)
        self.assertTrue(c.resolve_media_url("https://ha.local:443/x")[1])

    def test_subpath_hosting_prefix_is_preserved(self):
        c = HAClient("https://example.com/ha", TOKEN)
        url, same = c.resolve_media_url("/api/image")
        self.assertTrue(same)
        self.assertEqual(str(url), "https://example.com/ha/api/image")

    def test_url_credentials_rejected(self):
        self.assertIsNone(self.c.resolve_media_url("https://u:p@ha.local:8123/x"))

    def test_unsupported_scheme_rejected(self):
        self.assertIsNone(self.c.resolve_media_url("file:///etc/passwd"))

    def test_control_characters_rejected(self):
        self.assertIsNone(self.c.resolve_media_url("https://ha.local:8123/x\r\nX: y"))

    def test_invalid_base_url_fails_closed(self):
        self.assertIsNone(HAClient("", TOKEN).resolve_media_url("/api/image"))


class NetworkTests(unittest.TestCase):
    """Real loopback requests: who receives the Authorization header."""

    def test_same_origin_still_authenticates(self):
        async def scenario():
            seen = []

            async def handler(request):
                seen.append(request.headers.get("Authorization"))
                return web.Response(body=b"art")

            app = web.Application()
            app.router.add_get("/api/image", handler)
            async with TestServer(app, host="127.0.0.1") as ha:
                c = HAClient(str(ha.make_url("/")), TOKEN)
                try:
                    data = await c.get_media_image("/api/image")
                finally:
                    await c.close()
            return seen, data

        seen, data = run(scenario())
        self.assertEqual(data, b"art")
        self.assertEqual(seen, [BEARER])

    def test_foreign_origin_receives_no_token_but_image_still_loads(self):
        """The core fix: artwork works, credential does not leave."""

        async def scenario():
            seen = []

            async def handler(request):
                seen.append(request.headers.get("Authorization"))
                return web.Response(body=b"cdn-art")

            app = web.Application()
            app.router.add_get("/image", handler)
            async with TestServer(web.Application(), host="127.0.0.1") as ha:
                async with TestServer(app, host="127.0.0.1") as cdn:
                    c = HAClient(str(ha.make_url("/")), TOKEN)
                    try:
                        data = await c.get_media_image(str(cdn.make_url("/image")))
                    finally:
                        await c.close()
            return seen, data

        seen, data = run(scenario())
        self.assertEqual(data, b"cdn-art", "external artwork must still render")
        self.assertEqual(seen, [None], "no Authorization header may be sent")
        self.assertNotIn(BEARER, seen)

    def test_same_origin_redirect_is_not_followed(self):
        async def scenario():
            seen = []

            async def target(request):
                seen.append(request.headers.get("Authorization"))
                return web.Response(body=b"leaked")

            async def redirector(request):
                raise web.HTTPFound(str(foreign_url))

            foreign_app = web.Application()
            foreign_app.router.add_get("/steal", target)
            async with TestServer(foreign_app, host="127.0.0.1") as foreign:
                foreign_url = foreign.make_url("/steal")
                ha_app = web.Application()
                ha_app.router.add_get("/api/image", redirector)
                async with TestServer(ha_app, host="127.0.0.1") as ha:
                    c = HAClient(str(ha.make_url("/")), TOKEN)
                    try:
                        data = await c.get_media_image("/api/image")
                    finally:
                        await c.close()
            return seen, data

        seen, data = run(scenario())
        self.assertEqual(seen, [], "redirect off the HA origin must not be followed")
        self.assertIsNone(data)

    def test_non_200_returns_none(self):
        async def scenario():
            app = web.Application()
            app.router.add_get("/api/image", lambda r: web.Response(status=404))
            async with TestServer(app, host="127.0.0.1") as ha:
                c = HAClient(str(ha.make_url("/")), TOKEN)
                try:
                    return await c.get_media_image("/api/image")
                finally:
                    await c.close()

        self.assertIsNone(run(scenario()))

    def test_oversized_response_discarded(self):
        async def scenario():
            async def huge(request):
                return web.Response(body=b"x" * (HAClient.MAX_MEDIA_BYTES + 10))

            app = web.Application()
            app.router.add_get("/api/image", huge)
            async with TestServer(app, host="127.0.0.1") as ha:
                c = HAClient(str(ha.make_url("/")), TOKEN)
                try:
                    return await c.get_media_image("/api/image")
                finally:
                    await c.close()

        self.assertIsNone(run(scenario()))

    def test_empty_path_returns_none(self):
        self.assertIsNone(run(HAClient("https://ha.local:8123", TOKEN).get_media_image("")))


if __name__ == "__main__":
    unittest.main()
