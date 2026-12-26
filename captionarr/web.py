"""The web interface, its login and its addresses: ``python3 -m captionarr.web``. Needs requirements-web.txt.

Without an option it serves a library that it makes up itself. ``--state FOLDER`` shows a real one, which it only reads.
It can be opened at http://127.0.0.1 and nowhere else, or also at the ``https://`` address of a proxy that ``--address``
names. See decisions 0010, 0013 and 0014.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import pathlib
import re
import signal
import sqlite3
import sys
import tempfile
from collections.abc import AsyncIterable
from dataclasses import dataclass, field
from typing import Annotated, Literal

import uvicorn
from fastapi import FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import demo, record, sharing, themes, views
from .access import LONGEST, Access, AccessError, Refused, change_key, may_change
from .migrations import MIGRATIONS
from .private import why

HOST = "127.0.0.1"
PORT = 8686
PAGES = pathlib.Path(__file__).parents[1] / "web" / "dist"  # made by "npm run build" in web/
FILES = ("theme.js", "icon.svg")  # what the page names beside its assets
PLACES = ("/", "/library", "/review", "/appearance", "/access")  # the pages. All of them are one file
DOOR = "/api/v1/access"
SETUP, SESSION, SESSIONS = f"{DOOR}/setup", f"{DOOR}/session", f"{DOOR}/sessions"
PROOF = f"{DOOR}/proof"
# What answers without a session, and nothing else does: the empty page with its files, and the way in.
OPEN = {("GET", path) for path in (*PLACES, *(f"/{name}" for name in FILES), "/themes.css", DOOR)} | {
    ("POST", SETUP),
    ("POST", SESSION),
}
OPEN_FILES = "/assets/"
COOKIE = "captionarr"
SAFE_COOKIE = "__Host-captionarr"  # with https. A browser then takes it from this name only and never sends it openly
KEY = b"x-captionarr-key"  # comes along with every change
LARGEST = 16384  # bytes of a request
STATUS = {"code": 403, "password": 403, "short": 422, "long": 422, "wait": 429, "session": 401, "setup": 409,
          "done": 409, "proof": 403, "share": 404, "permission": 403}  # fmt: skip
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
What = Literal[*record.WHAT]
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
    made_up: bool  # the library is no real one
    key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Entry:
    password: str = field(repr=False)


@dataclass(frozen=True)
class Wish:
    id: str
    allow: bool


@dataclass(frozen=True)
class Shares:
    shares: tuple[sharing.Choice, ...]


@dataclass(frozen=True)
class Beginning:
    code: str = field(repr=False)
    password: str = field(repr=False)


class Guard:
    """Refuses a request that was not meant for this program or has no session, and adds the headers above.

    A web page elsewhere can make a browser call this computer. Then ``Host`` or ``Origin`` names somebody else. An
    address that is new here needs a session, because only those in ``OPEN`` do not."""

    def __init__(self, app, access: Access, address: str | None = None):
        self.app, self.access = app, access
        self.address = address.encode() if address else None

    def _refusal(self, scope) -> tuple[int, str] | None:
        """Why not, if not. Leaves the secret of a session that is good in the state of the request."""
        headers, state = scope["headers"], scope.setdefault("state", {})
        here = {f"{name}:{scope['server'][1]}".encode(): b"http://" for name in (HOST, "localhost")}
        if self.address:
            here[self.address] = b"https://"
        named = [value.lower() for name, value in headers if name == b"host"]
        origins = [value.lower() for name, value in headers if name == b"origin"]
        if len(named) != 1 or named[0] not in here or any(o != here[named[0]] + named[0] for o in origins):
            return 403, "address"
        method, path = scope["method"], scope["path"]
        state["cookie"] = SAFE_COOKIE if named[0] == self.address else COOKIE
        if method not in ("GET", "HEAD"):
            if len(origins) != 1:  # a browser always names it with a change
                return 403, "address"
            size = b",".join(value for name, value in headers if name == b"content-length") or b"0"
            if any(name == b"transfer-encoding" for name, _ in headers) or not re.fullmatch(rb"[0-9]{1,9}", size):
                return 411, "size"
            if int(size) > LARGEST:
                return 413, "size"
        token = _cookie(headers, state["cookie"])
        known = bool(token) and self.access.check(token, use=False) is not None
        if known:
            state["token"] = token
        file = method == "GET" and path.startswith(OPEN_FILES) and ".." not in path.split("/")
        if file or ("GET" if method == "HEAD" else method, path) in OPEN:
            change = False
        elif not known:
            return 401, "session"
        else:
            change = method not in ("GET", "HEAD")
        if change:
            keys = [value.decode("latin-1") for name, value in headers if name == KEY]
            if len(keys) != 1 or not may_change(token, keys[0]):
                return 403, "key"
        # Lists are read again whenever something changes. That is no use of the session. Opening a page is, and so is a
        # change that is allowed.
        if known and (change or (method, path) == ("GET", DOOR)):
            self.access.check(token)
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

        try:
            refusal = await asyncio.to_thread(self._refusal, scope)
        except (AccessError, sqlite3.Error) as error:
            return await _broken(error)(scope, receive, answer)
        if refusal:
            return await _no(*refusal)(scope, receive, answer)
        return await self.app(scope, receive, answer)


def _no(status: int, reason: str, wait: int = 0) -> JSONResponse:
    more = {"retry-after": str(wait)} if wait else None
    return JSONResponse({"reason": reason, "wait": wait}, status, headers=more)


def _broken(error: Exception) -> JSONResponse:
    """A file of ours cannot be read or written. The log says which one, the page only that."""
    logging.getLogger("uvicorn.error").error("Refused, because a file cannot be used: %s", why(error))
    return _no(503, "files")


def _cookie(headers, wanted: str) -> str | None:
    for name, value in headers:
        if name == b"cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, token = part.strip().partition("=")
                if key == wanted:
                    return token
    return None


def make(folder, pages=PAGES, *, address: str | None = None, made_up: bool = True) -> FastAPI:
    """The application on one store folder. ``address`` is the name of a proxy with https, as in ``Host``."""
    # FastAPI's own pages load scripts from elsewhere, and its telemetry can be turned on from outside. Neither here.
    app = FastAPI(title="Captionarr", version="1", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json",
                  telemetry=QUIET)  # fmt: skip
    access = app.state.access = Access(folder)
    app.add_middleware(Guard, access=access, address=address)
    app.state.ending = lambda: False
    shared = app.state.sharing = sharing.Sharing(access, demo.SHARES if made_up else sharing.KNOWN)

    @app.exception_handler(Refused)
    def refused(_, no: Refused):
        return _no(STATUS[no.reason], no.reason, no.wait)

    @app.exception_handler(RequestValidationError)
    def not_understood(_, __):
        """FastAPI would send back what was typed, and that may be a password."""
        return _no(422, "request")

    @app.exception_handler(HTTPException)
    def not_served(_, no: HTTPException):
        return JSONResponse({"reason": "request", "wait": 0}, no.status_code, headers=no.headers)

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(AccessError)
    def not_kept(_, error: Exception):
        return _broken(error)

    def cookie(request: Request, response: Response, token: str | None):
        name = request.state.cookie
        # Not "secure" at http://127.0.0.1, because Safari would not send it there.
        how = {"path": "/", "httponly": True, "samesite": "strict", "secure": name == SAFE_COOKIE}
        if token:
            response.set_cookie(name, token, max_age=LONGEST, **how)
        else:
            response.delete_cookie(name, **how)

    def let_in(request: Request, response: Response, token: str) -> Door:
        if old := getattr(request.state, "token", None):
            access.sign_out(old)
        cookie(request, response, token)
        return Door("in", made_up, change_key(token))

    @app.get(DOOR)
    def door(request: Request) -> Door:
        if token := getattr(request.state, "token", None):
            return Door("in", made_up, change_key(token))
        return Door("sign_in" if access.ready() else "setup", made_up)

    @app.post(SETUP)
    def set_up(given: Beginning, request: Request, response: Response) -> Door:
        return let_in(request, response, access.set_up(given.code, given.password))

    @app.post(SESSION)
    def sign_in(given: Entry, request: Request, response: Response) -> Door:
        return let_in(request, response, access.sign_in(given.password))

    @app.delete(SESSION)
    def sign_out(request: Request, response: Response) -> Door:
        access.sign_out(request.state.token)
        cookie(request, response, None)
        return Door("sign_in", made_up)

    @app.delete(SESSIONS)
    def sign_out_everywhere(request: Request, response: Response) -> Door:
        access.sign_out_everywhere(request.state.token)
        cookie(request, response, None)
        return Door("sign_in", made_up)

    @app.post(PROOF)
    def prove(given: Entry, request: Request) -> Door:
        """The password once more. It holds for ten minutes."""
        access.prove(request.state.token, given.password)
        return Door("in", made_up, change_key(request.state.token))

    @app.get("/api/v1/sharing")
    def shares() -> Shares:
        return Shares(shared.choices())

    @app.post("/api/v1/sharing")
    def share(given: Wish, request: Request) -> Shares:
        shared.choose(request.state.token, given.id, given.allow)
        return Shares(shared.choices())

    @app.get("/api/v1/record")
    def lines(before: Number | None = None, limit: Limit = record.MOST, what: What | None = None) -> record.Lines:
        return access.record.read(before, limit, what)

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


def server(app, port: int, host: str = HOST) -> uvicorn.Server:
    # A header can claim another sender, so none is believed, also with a proxy. An open page is told that this ends.
    made = uvicorn.Server(uvicorn.Config(
        app, host=host, port=port, proxy_headers=False, server_header=False, access_log=False, ws="none",
        log_level="warning", timeout_graceful_shutdown=5,
    ))  # fmt: skip
    app.state.ending = lambda: made.should_exit
    return made


def _address(text: str) -> str:
    """``captions.example`` from ``https://captions.example``."""
    found = re.fullmatch(r"https://([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?)/?", text.lower())
    if not found or not 0 < int(text.rstrip("/").rpartition(":")[2] if found[1].count(":") else 443) < 65536:
        raise argparse.ArgumentTypeError("has to look like https://captions.example, without a path")
    return found[1].removesuffix(":443")


def _unfit(folder: pathlib.Path) -> str | None:
    """Why this folder cannot be shown. It is neither made nor changed here: that is the work of Captionarr itself."""
    if not (folder / "state.db").is_file():
        return "There is no Captionarr library in this folder yet."
    try:
        found = views.ask(folder, lambda db: db.execute("PRAGMA user_version").fetchone()[0])
    except sqlite3.Error:
        return "The library in this folder cannot be read."
    if found != len(MIGRATIONS):
        which = "an older" if found < len(MIGRATIONS) else "a newer"
        return f"{which.capitalize()} Captionarr wrote the library in this folder. Use the same version for both."
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=PORT, choices=range(1024, 65536), metavar="PORT")
    parser.add_argument("--state", type=pathlib.Path, metavar="FOLDER", help="show the library in this folder")
    parser.add_argument("--address", type=_address, metavar="URL", help="the https address of a proxy before this")
    parser.add_argument("--in-container", action="store_true", help="listen on every address of the container")
    given = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # Uvicorn stops and then sends the signal on, to this
    with contextlib.suppress(KeyboardInterrupt), contextlib.ExitStack() as leaving:
        folder = given.state
        if folder is None:
            folder = leaving.enter_context(tempfile.TemporaryDirectory(prefix="captionarr-made-up-"))
            demo.fill(folder)
        elif why := _unfit(folder):
            print(why, file=sys.stderr)
            return 1
        try:
            app = make(folder, address=given.address, made_up=given.state is None)
            code = app.state.access.invite()
        except (AccessError, OSError, sqlite3.Error) as error:
            print(f"The login cannot be used: {why(error)}", file=sys.stderr)
            return 1
        what = "Your library" if given.state else "Made-up data"
        print(f"{what} at http://{HOST}:{given.port}/ (stop with Ctrl+C)", flush=True)
        if code:
            print(f"Setup code, for one hour: {code}", flush=True)
        server(app, given.port, "0.0.0.0" if given.in_container else HOST).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
