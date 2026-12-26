"""The web interface and its read-only addresses: ``python3 -m captionarr.web``. Needs requirements-web.txt.

There is no login yet (C42), so this program serves a store that it makes up itself and nothing else, and it listens on
this computer only. Neither can be changed by an option. See decisions 0010 and 0013.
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
from dataclasses import dataclass
from typing import Annotated

import uvicorn
from fastapi import FastAPI, Header, Query
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles

from . import demo, themes, views

HOST = "127.0.0.1"
PORT = 8686
PAGES = pathlib.Path(__file__).parents[1] / "web" / "dist"  # made by "npm run build" in web/
FILES = ("theme.js", "icon.svg")  # what the page names beside its assets
PLACES = ("/", "/library", "/review", "/appearance")  # the pages. All of them are one file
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


class Guard:
    """Refuses a request that was not meant for this program, and adds the headers above to every answer.

    A web page elsewhere can make a browser call this computer. Then ``Host`` or ``Origin`` names somebody else."""

    def __init__(self, app):
        self.app = app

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

        here = {f"{name}:{scope['server'][1]}".encode() for name in (HOST, "localhost")}
        named = [value.lower() for name, value in scope["headers"] if name == b"host"]
        origins = [value.lower() for name, value in scope["headers"] if name == b"origin"]
        if len(named) != 1 or named[0] not in here or any(o != b"http://" + named[0] for o in origins):
            await answer({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]})
            return await answer({"type": "http.response.body", "body": b"This address is not served here.\n"})
        return await self.app(scope, receive, answer)


def make(folder, pages=PAGES) -> FastAPI:
    """The application on one store folder. Only this module and its tests choose the folder."""
    # FastAPI's own pages load scripts from elsewhere, and its telemetry can be turned on from outside. Neither here.
    app = FastAPI(title="Captionarr", version="1", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json",
                  telemetry=QUIET)  # fmt: skip
    app.add_middleware(Guard)
    app.state.ending = lambda: False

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
        after: Number = 0, last_event_id: Annotated[str | None, Header()] = None
    ) -> AsyncIterable[ServerSentEvent]:
        """Every change once, in order. A browser that lost the connection says by itself which one it saw last.

        ``change`` holds a change. ``reset`` means that the page has to read everything again; its number is where
        the changes go on."""
        seen = after
        if last_event_id is not None:
            seen = int(last_event_id) if re.fullmatch("[0-9]{1,18}", last_event_id) else -1
        yield ServerSentEvent(comment="listening")  # Firefox takes the connection for open once something arrives
        while not app.state.ending():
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
        print(f"Made-up data at http://{HOST}:{port}/ (stop with Ctrl+C)", flush=True)
        server(make(folder), port).run()


if __name__ == "__main__":
    main()
