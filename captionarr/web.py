"""The web interface, its login and its addresses: ``python3 -m captionarr.web``. Needs requirements-web.txt.

Until the login has been reviewed (C42), this program serves a store that it makes up itself and nothing else, and it
listens on this computer only. Neither can be changed by an option. See decisions 0010, 0013 and 0014.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import pathlib
import re
import signal
import sys
import tempfile
from collections.abc import AsyncIterable
from dataclasses import dataclass, field
from typing import Annotated

import uvicorn
from fastapi import FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles

from . import demo, themes, views
from .access import LONGEST, Access, Refused, change_key, may_change

HOST = "127.0.0.1"
PORT = 8686
PAGES = pathlib.Path(__file__).parents[1] / "web" / "dist"  # made by "npm run build" in web/
FILES = ("theme.js", "icon.svg")  # what the page names beside its assets
PLACES = ("/", "/library", "/review", "/appearance", "/access")  # the pages. All of them are one file
DOOR = "/api/v1/access"
SETUP, SESSION, SESSIONS = f"{DOOR}/setup", f"{DOOR}/session", f"{DOOR}/sessions"
# What answers without a session, and nothing else does: the empty page with its files, and the way in.
OPEN = {("GET", path) for path in (*PLACES, *(f"/{name}" for name in FILES), "/themes.css", DOOR)} | {
    ("POST", SETUP),
    ("POST", SESSION),
}
OPEN_FILES = "/assets/"
COOKIE = "captionarr"
KEY = b"x-captionarr-key"  # comes along with every change
LARGEST = 16384  # bytes of a request
STATUS = {"code": 403, "password": 403, "short": 422, "long": 422, "wait": 429, "session": 401, "setup": 409,
          "done": 409}  # fmt: skip
EVERY = 1.0  # seconds between two looks at the store while a page listens
SAFE = (
    (b"cache-control", b"no-store"),
    (b"content-security-policy", b"default-src 'none'; script-src 'self'; style-src 'self'; "
     b"img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-content-type-options", b"nosniff"),
)
QUIET = {"tracing": False, "metrics": False, "logs": False, "operation_spans": False, "auto_configure": False}

Limit = Annotated[int, Query(ge=1, le=views.MOST)]
Number = Annotated[int, Query(ge=0, le=2**63 - 1)]


@dataclass(frozen=True)
class Look:
    """A theme to choose, and whom to thank for it. Its colours are in /themes.css."""

    id: str
    name: str
    mode: str
    creator: str
    project: str
    licence: str


@dataclass(frozen=True)
class Door:
    """Where a person stands: ``setup``, ``sign_in`` or ``in``. ``key`` has to come along with every change."""

    state: str
    key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Entry:
    password: str = field(repr=False)


@dataclass(frozen=True)
class Beginning:
    code: str = field(repr=False)
    password: str = field(repr=False)


class Guard:
    """Refuses a request that was not meant for this program or has no session, and adds the headers above.

    A web page elsewhere can make a browser call this computer. Then ``Host`` or ``Origin`` names somebody else. An
    address that is new here needs a session, because only those in ``OPEN`` do not."""

    def __init__(self, app, access: Access):
        self.app, self.access = app, access

    def _refusal(self, scope) -> tuple[int, str] | None:
        """Why not, if not. Leaves the secret of a session that is good in the state of the request."""
        headers = scope["headers"]
        here = {f"{name}:{scope['server'][1]}".encode() for name in (HOST, "localhost")}
        named = [value.lower() for name, value in headers if name == b"host"]
        origins = [value.lower() for name, value in headers if name == b"origin"]
        if len(named) != 1 or named[0] not in here or any(o != b"http://" + named[0] for o in origins):
            return 403, "address"
        method, path = scope["method"], scope["path"]
        if method not in ("GET", "HEAD"):
            if len(origins) != 1:  # a browser always names it with a change
                return 403, "address"
            size = b",".join(value for name, value in headers if name == b"content-length") or b"0"
            if any(name == b"transfer-encoding" for name, _ in headers) or not re.fullmatch(rb"[0-9]{1,9}", size):
                return 411, "size"
            if int(size) > LARGEST:
                return 413, "size"
        token = _cookie(headers)
        # Lists are read again whenever something changes. That is no use of the session, opening a page is.
        if token and self.access.check(token, use=path == DOOR or method not in ("GET", "HEAD")):
            scope.setdefault("state", {})["token"] = token
        elif ("GET" if method == "HEAD" else method, path) in OPEN or (method == "GET" and path.startswith(OPEN_FILES)):
            return None
        else:
            return 401, "session"
        if method not in ("GET", "HEAD") and (method, path) not in OPEN:
            keys = [value.decode("latin-1") for name, value in headers if name == KEY]
            if len(keys) != 1 or not may_change(token, keys[0]):
                return 403, "key"
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":  # there are no web sockets
            return None

        async def answer(message):
            if message["type"] == "http.response.start":
                ours = {name for name, _ in SAFE}
                rest = [h for h in message.get("headers", ()) if h[0].lower() not in ours]
                message = {**message, "headers": [*rest, *SAFE]}
            await send(message)

        if refusal := await asyncio.to_thread(self._refusal, scope):
            return await _no(*refusal)(scope, receive, answer)
        return await self.app(scope, receive, answer)


def _no(status: int, reason: str, wait: int = 0) -> JSONResponse:
    more = {"retry-after": str(wait)} if wait else None
    return JSONResponse({"reason": reason, "wait": wait}, status, headers=more)


def _cookie(headers) -> str | None:
    for name, value in headers:
        if name == b"cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, token = part.strip().partition("=")
                if key == COOKIE:
                    return token
    return None


def make(folder, pages=PAGES) -> FastAPI:
    """The application on one store folder. Only this module and its tests choose the folder."""
    # FastAPI's own pages load scripts from elsewhere, and its telemetry can be turned on from outside. Neither here.
    app = FastAPI(title="Captionarr", version="1", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json",
                  telemetry=QUIET)  # fmt: skip
    access = app.state.access = Access(folder)
    app.add_middleware(Guard, access=access)
    app.state.ending = lambda: False

    @app.exception_handler(Refused)
    def refused(_, no: Refused):
        return _no(STATUS[no.reason], no.reason, no.wait)

    @app.exception_handler(RequestValidationError)
    def not_understood(_, __):
        """FastAPI would send back what was typed, and that may be a password."""
        return _no(422, "request")

    def let_in(request: Request, response: Response, token: str) -> Door:
        if old := getattr(request.state, "token", None):
            access.sign_out(old)
        # Not "secure" yet: there is only http://127.0.0.1, and Safari would not send it there.
        response.set_cookie(COOKIE, token, max_age=LONGEST, path="/", httponly=True, samesite="strict")
        return Door("in", change_key(token))

    @app.get(DOOR)
    def door(request: Request) -> Door:
        if token := getattr(request.state, "token", None):
            return Door("in", change_key(token))
        return Door("sign_in" if access.ready() else "setup")

    @app.post(SETUP)
    def set_up(given: Beginning, request: Request, response: Response) -> Door:
        return let_in(request, response, access.set_up(given.code, given.password))

    @app.post(SESSION)
    def sign_in(given: Entry, request: Request, response: Response) -> Door:
        return let_in(request, response, access.sign_in(given.password))

    @app.delete(SESSION)
    def sign_out(request: Request, response: Response) -> Door:
        access.sign_out(request.state.token)
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return Door("sign_in")

    @app.delete(SESSIONS)
    def sign_out_everywhere(response: Response) -> Door:
        access.sign_out_everywhere()
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return Door("sign_in")

    @app.get("/api/v1/jobs")
    def jobs(before: Number | None = None, limit: Limit = views.MOST) -> views.Jobs:
        return views.ask(folder, views.jobs, before, limit)

    @app.get("/api/v1/library")
    def library(after: Number = 0, limit: Limit = views.MOST) -> views.Library:
        return views.ask(folder, views.library, after, limit)

    @app.get("/api/v1/review")
    def review(limit: Limit = views.MOST) -> views.Review:
        return views.ask(folder, views.review, limit)

    @app.get("/api/v1/events", response_class=EventSourceResponse)
    async def events(
        request: Request, after: Number = 0, last_event_id: Annotated[str | None, Header()] = None
    ) -> AsyncIterable[ServerSentEvent]:
        """Every change once, in order. A browser that lost the connection says by itself which one it saw last.

        ``change`` holds a change. ``reset`` means that the page has to read everything again; its number is where
        the changes go on. ``signed_out`` is the last one: the session has ended."""
        seen = after
        if last_event_id is not None:
            seen = int(last_event_id) if re.fullmatch("[0-9]{1,18}", last_event_id) else -1
        yield ServerSentEvent(comment="listening")  # Firefox takes the connection for open once something arrives
        while not app.state.ending():
            if await asyncio.to_thread(access.check, request.state.token, False) is None:
                yield ServerSentEvent(event="signed_out", data={})
                return
            found = await asyncio.to_thread(views.ask, folder, views.changes, seen)
            if found is None:
                seen = await asyncio.to_thread(views.ask, folder, views.newest)
                yield ServerSentEvent(event="reset", id=str(seen), data={"last_event": seen})
            for change in found or ():
                seen = change.id
                yield ServerSentEvent(event="change", id=str(seen), data=change)
            if not found:
                await asyncio.sleep(EVERY)

    @app.get("/api/v1/themes")
    def looks() -> list[Look]:
        return [Look(t.id, t.name, t.mode, t.creator, t.project, t.licence) for t in themes.built_in()]

    @app.get("/themes.css", include_in_schema=False)
    def style():
        return Response(themes.css(), media_type="text/css")

    if not ((pages / "assets").is_dir() and all((pages / name).is_file() for name in ("index.html", *FILES))):
        @app.get("/", include_in_schema=False)
        def unbuilt():
            return PlainTextResponse("The pages are not built yet. Run: cd web && npm ci && npm run build\n", 503)

        return app
    for place in PLACES:
        app.add_api_route(place, lambda: FileResponse(pages / "index.html"), include_in_schema=False)
    for name in FILES:
        app.add_api_route(f"/{name}", lambda name=name: FileResponse(pages / name), include_in_schema=False)
    app.mount("/assets", StaticFiles(directory=pages / "assets"))
    return app


def server(app, port: int) -> uvicorn.Server:
    # A header can claim another sender, and there is no proxy in front of this. An open page is told that this ends.
    made = uvicorn.Server(uvicorn.Config(
        app, host=HOST, port=port, proxy_headers=False, server_header=False, access_log=False, ws="none",
        log_level="warning", timeout_graceful_shutdown=5,
    ))  # fmt: skip
    app.state.ending = lambda: made.should_exit
    return made


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=PORT, choices=range(1024, 65536), metavar="PORT")
    port = parser.parse_args(argv).port
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # Uvicorn stops and then sends the signal on, to this
    with contextlib.suppress(KeyboardInterrupt), tempfile.TemporaryDirectory(prefix="captionarr-made-up-") as folder:
        demo.fill(folder)
        app = make(folder)
        print(f"Made-up data at http://{HOST}:{port}/ (stop with Ctrl+C)", flush=True)
        print(f"Setup code, for one hour: {app.state.access.invite()}", flush=True)
        server(app, port).run()


if __name__ == "__main__":
    main()
