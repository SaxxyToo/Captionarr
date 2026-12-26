# 0013 · What the web interface is built with

Accepted by the owner · 26 December 2026 · [Issue #219](https://github.com/saxlabdev/Captionarr/issues/219)

**Decision.** The server is written with FastAPI. The pages are written with Svelte 5 and TypeScript, and Vite builds
them into plain files that the server hands out. Node.js is needed to build or develop the pages and never to run them.
Changes reach an open page as server-sent events.

**Context.** The product needs a dashboard, a library and a review page soon, and later an
[editor](../../PRODUCT.md) with video, waveform and times that can be dragged. It also promises an API with an OpenAPI
description. Until now there was no page and no address at all.

## Options

| | FastAPI and Svelte (chosen) | FastAPI, pages from the server and htmx | Python's own web server |
| --- | --- | --- | --- |
| First three pages | good | good, and less code | much by hand |
| Editor | fits | needs a second way of building pages | the same, and harder |
| OpenAPI | included | included | by hand |
| Python packages | 14 | those and Jinja2 with MarkupSafe | none |
| Node.js | to build | no | no |

React, Preact and Vue would also do. Svelte was already a candidate in the [architecture](../ARCHITECTURE.md). None of
them was measured against another.

**Why events and not web sockets.** A page only has to listen. A browser connects again by itself and says which change
it saw last, and every change of a job already has a rising number in the store. So nothing is lost or shown twice.

## What it costs

- `fastapi` 0.168.5 and `uvicorn` 0.58.0 bring 12 more packages. Together they take about 12 MB. They are optional, in
  [`requirements-web.txt`](../../requirements-web.txt), and neither speech nor publishing uses them.
- **FastAPI contains telemetry.** It is off unless an environment variable turns it on. Captionarr turns every part of
  it off in code, so the variable does nothing either. A test sets the variable and sees no attempt to connect.
- FastAPI's own documentation pages load scripts from another site. They are off. The description itself is at
  `/api/v1/openapi.json`.
- Uvicorn believes a forwarded address from this computer by default. That is off, as
  [0010](0010-web-ui-threat-model.md) asks.

- The pages need 6 packages to build and nothing when they run. [`package-lock.json`](../../web/package-lock.json) names
  every one of them with its checksum.

## Rules until there is a login (C42)

These held until 26 December 2026. [0014](0014-administrator-access.md) says what holds since then.

- The program serves a store that it makes up when it starts, and no option names another.
- It listens on 127.0.0.1 only, and no option changes that. The container does not start it.
- Every request has to name this address in `Host`, and in `Origin` if there is one. There are no exceptions.
- Nothing can be changed through it.

## Risk and going back

A page without a login on a real library is the largest risk, so the rules above are code with tests and not advice. The
packages need updates, more than none would. Speech, rendering, publication and the store do not know that the interface
exists: remove `captionarr/web.py`, `captionarr/views.py`, `captionarr/demo.py`, `captionarr/themes.py`,
`captionarr/palettes`, `web/` and the requirements file, and
everything else works as before. No data has to be moved.

Look at this again if FastAPI's telemetry can no longer be turned off, or if the editor turns out not to need a program
in the browser.
