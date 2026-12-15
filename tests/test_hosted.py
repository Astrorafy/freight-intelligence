import asyncio
import json
import unittest
from http.cookies import SimpleCookie
from unittest.mock import patch

from freight_intelligence.hosted import COOKIE, SESSION_SECONDS, create_public_app

HOST = "freightintel-test.onrender.com"
ORIGIN = f"https://{HOST}"


async def request(app, path, *, method="GET", cookie=None, origin=None, host=HOST, extra=()):
    headers = [(b"host", host.encode()), (b"content-type", b"application/json"), *extra]
    if cookie:
        headers.append((b"cookie", cookie.encode()))
    if origin:
        headers.append((b"origin", origin.encode()))
    messages = []
    initial = True

    async def receive():
        nonlocal initial
        if initial:
            initial = False
            return {"type": "http.request", "body": b"{}", "more_body": False}
        await asyncio.Event().wait()

    async def send(event):
        messages.append(event)

    await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
               "http_version": "1.1", "scheme": "http", "method": method, "path": path,
               "root_path": "", "query_string": b"", "headers": headers}, receive, send)
    start = messages[0]
    result = b"".join(message.get("body", b"") for message in messages[1:])
    return start["status"], dict(start["headers"]), result


class HostedDemoTests(unittest.IsolatedAsyncioTestCase):
    async def session(self, app, cookie=None):
        status, headers, payload = await request(app, "/api/bootstrap", cookie=cookie)
        self.assertEqual(status, 200, payload)
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertIn(b"frame-ancestors 'none'", headers[b"content-security-policy"])
        data = json.loads(payload)
        self.assertTrue(data["public_demo"])
        self.assertFalse(data["live_available"])
        self.assertEqual(len(data["runs"]), 1)
        jar = SimpleCookie(headers[b"set-cookie"].decode())
        self.assertTrue(jar[COOKIE]["secure"])
        self.assertTrue(jar[COOKIE]["httponly"])
        self.assertEqual(jar[COOKIE]["samesite"], "strict")
        self.assertEqual(jar[COOKIE]["path"], "/")
        return f"{COOKIE}={jar[COOKIE].value}"

    async def test_two_visitors_cannot_read_or_change_each_others_records(self):
        app = create_public_app(HOST)
        with patch.dict("os.environ", {"ORS_API_KEY": "test-marker"}), \
                patch("freight_intelligence.providers.Providers.fetch", side_effect=AssertionError("Unexpected network request")):
            async with app.router.lifespan_context(app):
                status, headers, payload = await request(app, "/healthz")
                self.assertEqual((status, json.loads(payload)), (200, {"status": "ready"}))
                self.assertNotIn(b"set-cookie", headers)
                first, second = await self.session(app), await self.session(app)
                self.assertNotEqual(first, second)
                records = json.loads((await request(app, "/api/shipments", cookie=first))[2])
                route = f"/api/shipments/{records[0]['id']}/duplicate"
                self.assertEqual((await request(app, route, method="POST", cookie=second, origin=ORIGIN))[0], 404)
                self.assertEqual((await request(app, route, method="POST", cookie=first, origin=ORIGIN))[0], 201)
                self.assertEqual(len(json.loads((await request(app, "/api/shipments", cookie=first))[2])), 3)
                self.assertEqual(len(json.loads((await request(app, "/api/shipments", cookie=second))[2])), 2)
                for route in ("/api/runs", "/api/fuel/resources"):
                    self.assertEqual((await request(app, route, method="POST", cookie=first, origin=ORIGIN))[0], 403)

    async def test_restart_and_expiry_require_bootstrap_before_writes(self):
        app = create_public_app(HOST)
        async with app.router.lifespan_context(app):
            old = await self.session(app)
            with patch("freight_intelligence.hosted.monotonic", return_value=10**12 + SESSION_SECONDS):
                status, _, payload = await request(app, "/api/shipments", cookie=old)
                self.assertEqual(status, 409)
                self.assertEqual(json.loads(payload)["code"], "demo_session_expired")
                current = await self.session(app, old)
                self.assertNotEqual(current, old)
        async with app.router.lifespan_context(app):
            status, headers, _ = await request(app, "/api/shipments", method="POST", cookie=current, origin=ORIGIN)
            self.assertEqual(status, 409)
            self.assertNotIn(b"set-cookie", headers)
            self.assertNotEqual(await self.session(app, current), current)

    async def test_rejects_bad_host_cross_site_and_oversized_requests(self):
        app = create_public_app(HOST)
        async with app.router.lifespan_context(app):
            self.assertEqual((await request(app, "/healthz", host="other.onrender.com"))[0], 400)
            self.assertEqual((await request(app, "/api/bootstrap", extra=((b"sec-fetch-site", b"cross-site"),)))[0], 403)
            cookie = await self.session(app)
            for origin in (None, "https://other.onrender.com"):
                self.assertEqual((await request(app, "/api/shipments", method="POST", cookie=cookie, origin=origin))[0], 403)
            extra = ((b"content-length", b"99999999"),)
            self.assertEqual((await request(app, "/api/shipments", method="POST", cookie=cookie, origin=ORIGIN, extra=extra))[0], 413)

    async def test_capacity_and_edit_limits_do_not_share_workspaces(self):
        app = create_public_app(HOST)
        async with app.router.lifespan_context(app):
            with patch("freight_intelligence.hosted.MAX_SESSIONS", 1):
                cookie = await self.session(app)
                self.assertEqual((await request(app, "/api/bootstrap"))[0], 503)
            status, _, payload = await request(app, "/api/shipments", cookie=cookie)
            self.assertEqual(status, 200)
            identifier = json.loads(payload)[0]["id"]
            path = f"/api/shipments/{identifier}/duplicate"
            with patch("freight_intelligence.hosted.MAX_WRITES", 1):
                self.assertEqual((await request(app, path, method="POST", cookie=cookie, origin=ORIGIN))[0], 201)
                self.assertEqual((await request(app, path, method="POST", cookie=cookie, origin=ORIGIN))[0], 429)
