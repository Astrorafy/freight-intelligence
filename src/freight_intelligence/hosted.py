"""Run the keyless portfolio demonstration on a single ephemeral instance."""

import asyncio
import os
import re
import secrets
import shutil
import sqlite3
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .demo import create_demo
from .web import MAX_REQUEST_BYTES, STATIC, create_app

COOKIE = "__Host-freightintel-demo"
SESSION_SECONDS = 45 * 60
MAX_SESSIONS = 48
MAX_WRITES = 100
HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.onrender\.com")


@dataclass
class Visitor:
    directory: Path
    app: FastAPI
    expires: float
    writes: int = 0
    active: int = 0


class Sessions:
    def __init__(self, host):
        self.host = host
        self.origin = f"https://{host}"
        self.root = None
        self.visitors: dict[str, Visitor] = {}
        self.starting = 0

    def new_visitor(self, directory):
        try:
            create_demo(directory)
            return Visitor(directory, create_app(directory, public_host=self.host), monotonic() + SESSION_SECONDS)
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise

    async def __call__(self, scope, receive, send):
        request = Request(scope, receive)

        async def reject(status, detail, **extra):
            await JSONResponse({"detail": detail, **extra}, status_code=status)(scope, receive, send)

        if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
            return await reject(403, "Open the demo directly to use its workspace.")
        method = request.method
        path = scope["path"]
        if method not in {"GET", "POST", "PUT"}:
            return await reject(405, "Method not allowed.")
        if method != "GET":
            if request.headers.get("origin") != self.origin:
                return await reject(403, "Changes must come from this demo site.")
            if path in {"/api/runs", "/api/fuel/resources"}:
                return await reject(403, "Live provider requests are disabled in the hosted demo.")
            length = request.headers.get("content-length", "")
            if length and (not length.isascii() or not length.isdecimal() or
                           len(length) > 6 or int(length) > MAX_REQUEST_BYTES):
                return await reject(413, "Inputs exceed the demo request limit.")

        token = request.cookies.get(COOKIE)
        now = monotonic()
        for key, visitor in list(self.visitors.items()):
            if visitor.expires <= now and not visitor.active:
                shutil.rmtree(visitor.directory, ignore_errors=True)
                del self.visitors[key]
        visitor = self.visitors.get(token)
        created = False
        if visitor is None or visitor.expires <= now:
            if path != "/api/bootstrap" or method != "GET":
                return await reject(409, "This demo workspace expired or the server restarted. Reload the page to start fresh.",
                                    code="demo_session_expired")
            if self.root is None or len(self.visitors) + self.starting >= MAX_SESSIONS or self.starting >= 2:
                return await reject(503, "The demo is busy. Reload the page in a moment.")
            token = secrets.token_urlsafe(32)
            self.starting += 1
            try:
                visitor = await asyncio.to_thread(self.new_visitor, self.root / token)
            finally:
                self.starting -= 1
            self.visitors[token] = visitor
            created = True

        if visitor.active >= 8:
            return await reject(429, "Too many requests are in progress. Try again in a moment.")
        if method != "GET":
            if visitor.writes >= MAX_WRITES:
                return await reject(429, "This demo reached its edit limit. Reopen it in a new private window to start fresh.")
            visitor.writes += 1

        async def send_session(message):
            if created and message["type"] == "http.response.start" and message["status"] == 200:
                response = JSONResponse({})
                response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, secure=True, samesite="strict")
                MutableHeaders(scope=message).append("set-cookie", response.headers["set-cookie"])
            await send(message)

        visitor.active += 1
        try:
            # TLS terminates at Render. The outer host check and exact origin check
            # above let the reused API apply its same-origin rule without proxy headers.
            await visitor.app(dict(scope, root_path="", scheme="https"), receive, send_session)
        finally:
            visitor.active -= 1


def create_public_app(host: str) -> FastAPI:
    if not HOSTNAME.fullmatch(host):
        raise ValueError("A Render onrender.com hostname is required.")
    sessions = Sessions(host)

    @asynccontextmanager
    async def lifespan(_):
        with TemporaryDirectory(prefix="freightintel-demo-") as root:
            sessions.root = Path(root)
            try:
                probe = sessions.root / "readiness"
                create_demo(probe)
                with closing(sqlite3.connect(probe / "pilot.sqlite")) as db:
                    if db.execute("SELECT count(*) FROM comparisons").fetchone()[0] == 0:
                        raise RuntimeError("The packaged demo has no archived comparisons.")
                shutil.rmtree(probe)
                yield
            finally:
                sessions.visitors.clear()
                sessions.root = None

    app = FastAPI(title="FreightIntel public demo", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[host], www_redirect=False)
    app.mount("/assets", StaticFiles(directory=STATIC))
    app.mount("/api", sessions)

    @app.middleware("http")
    async def response_headers(request, call_next):
        response = await call_next(request)
        response.headers.update({
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                       "img-src 'self' data: https://tile.openstreetmap.org; frame-ancestors 'none'; "
                                       "object-src 'none'; base-uri 'none'; form-action 'self'",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Strict-Transport-Security": "max-age=31536000",
        })
        if not request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/healthz")
    def health():
        ready = sessions.root is not None and sessions.root.is_dir()
        return JSONResponse({"status": "ready" if ready else "starting"}, status_code=200 if ready else 503)

    return app


def main():
    app = create_public_app(os.environ.get("RENDER_EXTERNAL_HOSTNAME", ""))
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "10000")), workers=1,
                proxy_headers=False, access_log=False, limit_concurrency=48, timeout_keep_alive=5)


if __name__ == "__main__":
    main()
