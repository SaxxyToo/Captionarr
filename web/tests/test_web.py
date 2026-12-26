"""C40: the addresses of the web interface, asked over a real connection. Needs requirements-web.txt.

    python3 -B -m unittest discover -s web/tests
"""

import argparse
import contextlib
import dataclasses
import http.client
import inspect
import io
import json
import os
import pathlib
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from captionarr import access, demo, jobs, record, sharing, themes, views, web
from captionarr.store import Store

GOOD = "a made-up password"
PAGES = ("/api/v1/jobs", "/api/v1/library", "/api/v1/review", "/api/v1/record", "/api/v1/openapi.json")


class Served(unittest.TestCase):
    signed_in = True

    def setUp(self):
        cheap = mock.patch.object(access, "COST", (2**4, 8, 1))
        cheap.start()
        self.addCleanup(cheap.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        demo.fill(folder.name)
        self.store = Store(folder.name)
        self.addCleanup(self.store.close)
        self.server = web.server(self.make(folder.name), 0)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 10)
        self.addCleanup(setattr, self.server, "should_exit", True)
        end = time.monotonic() + 10
        while not self.server.started:
            self.assertLess(time.monotonic(), end, "the server did not start")
            time.sleep(0.01)
        self.bound = self.server.servers[0].sockets[0].getsockname()
        self.access = self.server.config.app.state.access
        self.token = self.access.set_up(self.access.invite(), GOOD) if self.signed_in else None

    def make(self, folder):
        return web.make(folder)

    def get(self, path, method="GET", body=None, **headers):
        """With the session, if there is one. A header that is None is left out."""
        connection = http.client.HTTPConnection(*self.bound, timeout=10)
        self.addCleanup(connection.close)
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        if self.token:
            headers = {"Cookie": f"{web.COOKIE}={self.token}", **headers}
        connection.request(method, path, body, {k: v for k, v in headers.items() if v is not None})
        return connection.getresponse()

    def change(self, path, method="POST", given=None, **headers):
        """As a page of ours does it."""
        usual = {"Origin": f"http://127.0.0.1:{self.bound[1]}", "Content_Type": "application/json"}
        if self.token:
            usual["X_Captionarr_Key"] = access.change_key(self.token)
        return self.get(path, method, None if given is None else json.dumps(given), **{**usual, **headers})

    def json(self, path):
        with self.get(path) as answer:
            self.assertEqual(answer.status, 200)
            return json.load(answer)

    @contextlib.contextmanager
    def listening(self, after=0, **headers):
        """Yields a function that reads the next event. Leaving is the lost connection."""
        answer = self.get(f"/api/v1/events?after={after}", **headers)
        self.assertEqual((answer.status, answer.headers.get_content_type()), (200, "text/event-stream"))

        def following():
            found = {}
            while True:
                line = answer.readline().decode().rstrip("\n")
                if not line and "event" in found:
                    return found["event"], int(found.get("id", 0)), json.loads(found["data"])
                name, _, value = line.partition(": ")
                found[name] = value

        try:
            yield following
        finally:
            answer.close()

    def finish_one(self):
        """One waiting piece of speech is done."""
        got = jobs.claim(self.store, worker="w", lease=60)
        jobs.complete(self.store, job_id=got["id"], worker="w", attempt=got["attempt"])
        return got["id"]


class Addresses(Served):
    def test_the_answers_are_those_of_the_views(self):
        self.assertEqual([i["state"] for i in self.json("/api/v1/library")["items"]][:4],
                         ["idle", "idle", "attention", "working"])  # fmt: skip
        self.assertEqual(self.json("/api/v1/review")["places"][0]["candidates"], ["Orrin"])
        page = self.json("/api/v1/jobs?limit=2")
        self.assertEqual((len(page["jobs"]), page["more"]), (2, True))
        last = page["jobs"][-1]["id"]
        self.assertLess(self.json(f"/api/v1/jobs?before={last}")["jobs"][0]["id"], last)

    def test_a_title_that_looks_like_a_page_is_only_data(self):
        with self.get("/api/v1/library") as answer:
            self.assertEqual(answer.headers["content-type"], "application/json")
            self.assertEqual(answer.headers["x-content-type-options"], "nosniff")
            self.assertIn(demo.OTHER, [i["work"] for i in json.load(answer)["items"]])

    def test_a_wrong_number_is_refused(self):
        for query in ("limit=0", "limit=201", "before=-1", "before=x", f"before={2**63}"):
            self.assertEqual(self.get(f"/api/v1/jobs?{query}").status, 422, query)

    def test_nothing_can_be_changed(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for page in (*PAGES, "/api/v1/events"):
                self.assertEqual(self.change(page, method).status, 405, (method, page))

    def test_there_is_no_page_that_loads_something_from_elsewhere(self):
        for page in ("/docs", "/redoc", "/docs/oauth2-redirect"):
            self.assertEqual(self.get(page).status, 404)


class Closed(Served):
    """Without a session."""

    signed_in = False

    def every_address(self):
        for route in self.server.config.app.routes:
            for method in getattr(route, "methods", None) or {"GET"}:
                yield method, route.path

    def test_every_address_but_the_way_in_says_nothing(self):
        ways_in = {(m, p) for m, p in self.every_address() if (m, p) in web.OPEN}
        shell = {"/", "/library", "/review", "/appearance", "/access", "/theme.js", "/icon.svg", "/themes.css"}
        self.assertEqual(web.OPEN, {("GET", p) for p in (*shell, "/api/v1/access")} | {
            ("POST", "/api/v1/access/setup"), ("POST", "/api/v1/access/session"),
        })  # fmt: skip
        others = {*self.every_address(), *(("GET", p) for p in ("/nothing", "/api/v1/", "//", "/API/v1/library"))}
        for method, path in others - ways_in - {("HEAD", p) for p in shell}:
            for cookie in (None, f"{web.COOKIE}=", f"{web.COOKIE}=x", "other=1"):
                with self.change(path, method, Cookie=cookie) as answer:
                    self.assertEqual(answer.status, 401, (method, path))
                    if method != "HEAD":
                        self.assertEqual(json.load(answer), {"reason": "session", "wait": 0})

    def test_no_address_leads_to_a_reset(self):
        self.assertNotIn(".reset(", inspect.getsource(web))

    def test_a_new_address_is_closed_from_the_start(self):
        self.server.config.app.add_api_route("/api/v1/new", lambda: "private")
        self.assertEqual(self.get("/api/v1/new").status, 401)

    def test_the_way_in_from_the_first_setup_to_the_end(self):
        door = self.json(web.DOOR)
        self.assertEqual(door, {"state": "setup", "made_up": True, "key": None})
        code = self.access.invite()
        with self.change(web.SETUP, given={"code": "wrong", "password": GOOD}) as answer:
            self.assertEqual((answer.status, json.load(answer)["reason"]), (403, "code"))
        with self.change(web.SETUP, given={"code": code, "password": GOOD}) as answer:
            self.assertEqual(answer.status, 200)
            cookie, found = answer.headers["set-cookie"], json.load(answer)
        first = re.match(rf"{web.COOKIE}=([\w-]{{43}}); ", cookie)[1]
        self.assertEqual({p.lower() for p in cookie.split("; ")[1:]},
                         {"httponly", "max-age=2592000", "path=/", "samesite=strict"})  # fmt: skip
        self.assertEqual(found, {"state": "in", "made_up": True, "key": access.change_key(first)})
        self.assertEqual(self.change(web.SETUP, given={"code": code, "password": GOOD}).status, 409)
        self.assertEqual(self.json(web.DOOR), {"state": "sign_in", "made_up": True, "key": None})
        self.token = first
        self.assertEqual(self.json(web.DOOR), found)
        self.assertEqual(self.get("/api/v1/library").status, 200)
        with self.change(web.SESSION, given={"password": GOOD}) as answer:  # again, which ends the session before
            second = re.match(rf"{web.COOKIE}=([\w-]+)", answer.headers["set-cookie"])[1]
        self.assertEqual(self.get("/api/v1/library").status, 401)
        self.token = second
        with self.change(web.SESSION, "DELETE") as answer:
            self.assertEqual(json.load(answer), {"state": "sign_in", "made_up": True, "key": None})
            self.assertRegex(answer.headers["set-cookie"], f'{web.COOKIE}="";.*Max-Age=0')
        self.assertEqual(self.get("/api/v1/library").status, 401)

    def test_wrong_passwords_have_to_wait(self):
        self.access.set_up(self.access.invite(), GOOD)
        for _ in range(access.FREE):
            self.assertEqual(self.change(web.SESSION, given={"password": "wrong"}).status, 403)
        with self.change(web.SESSION, given={"password": GOOD}) as answer:
            self.assertEqual((answer.status, answer.headers["retry-after"]), (429, "1"))
            self.assertEqual(json.load(answer), {"reason": "wait", "wait": 1})

    def test_what_was_typed_never_comes_back(self):
        code = self.access.invite()
        typed = "typed-by-mistake"
        for path, given in (
            (web.SETUP, {"code": typed, "password": [typed]}),
            (web.SETUP, {"code": code, "password": typed[:5]}),
            (web.SESSION, {"password": {typed: typed}}),
            (web.SESSION, {"passwort": typed}),
            (web.SESSION, typed),
            (web.SESSION, {"password": typed}),
        ):
            with self.change(path, given=given) as answer:
                self.assertIn(answer.status, (403, 409, 422))
                said = answer.read().decode() + str(answer.headers)
                self.assertNotIn(typed[:5], said)
                self.assertEqual(set(json.loads(said[: said.index("}") + 1])), {"reason", "wait"})
        self.assertNotIn("private", repr(web.Entry("private")) + repr(web.Beginning("private", "private")))
        self.assertNotIn("private", repr(web.Door("in", True, "private")))

    def test_no_way_leads_out_of_the_files(self):
        for path in ("/assets/../api/v1/library", "/assets//../api/v1/library", "/assets/%2e%2e/api/v1/library"):
            self.assertEqual(self.get(path).status, 401, path)

    def test_bytes_that_are_no_text_are_answered_like_everything_else(self):
        usual = {"Origin": f"http://127.0.0.1:{self.bound[1]}", "Content_Type": "application/json"}
        with self.get(web.SESSION, "POST", b'{"password": "\xff\xfesecret"}', **usual) as answer:
            self.assertEqual((answer.status, json.load(answer)), (400, {"reason": "request", "wait": 0}))

    def test_a_large_or_endless_request_is_not_read(self):
        self.assertEqual(self.change(web.SESSION, given={"password": "x" * web.LARGEST}).status, 413)
        for head, status in (("Transfer-Encoding: chunked", 411), ("Content-Length: 99999999999", 411)):
            with socket.create_connection(self.bound, timeout=10) as raw:
                here = f"127.0.0.1:{self.bound[1]}"
                lines = (f"POST {web.SESSION} HTTP/1.1", f"Host: {here}", f"Origin: http://{here}", head, "", "")
                raw.sendall("\r\n".join(lines).encode())
                self.assertRegex(raw.recv(100).decode(), f"^HTTP/1.1 {status} ")


class SignedIn(Served):
    def test_sharing_is_off_until_the_password_was_typed(self):
        path, first = "/api/v1/sharing", self.json("/api/v1/sharing")["shares"]
        self.assertEqual([s["allowed"] for s in first], [False, False])
        wish = {"id": first[0]["id"], "allow": True}
        now = time.time()
        self.access.clock = lambda: now + access.PROVED + 1
        for call, reason in (
            (lambda: self.change(path, given=wish), "proof"),
            (lambda: self.change(web.PROOF, given={"password": "wrong"}), "password"),
            (lambda: self.change(path, given=wish), "proof"),
            (lambda: self.change(path, given=wish, X_Captionarr_Key="wrong"), "key"),
            (lambda: self.change(path, given={"id": "x", "allow": True}), "share"),
        ):
            with call() as answer:
                self.assertEqual(json.load(answer)["reason"], reason)
        self.assertEqual(self.json(path)["shares"], first)
        self.assertEqual(self.change(web.PROOF, given={"password": GOOD}).status, 200)
        with self.change(path, given=wish) as answer:
            self.assertEqual([s["allowed"] for s in json.load(answer)["shares"]], [True, False])
        self.access.clock = lambda: now + 2 * access.PROVED + 2
        with self.change(path, given={**wish, "allow": False}) as answer:  # taking it back needs no password
            self.assertEqual(json.load(answer)["shares"], first)

    def test_a_damaged_file_is_said_so_and_named_only_in_the_log(self):
        folder = self.access.path.parent
        for name, call in (
            (record.NAME, lambda: self.change(web.SESSIONS, "DELETE")),
            (record.NAME, lambda: self.change(web.PROOF, given={"password": GOOD})),
            (record.NAME, lambda: self.get("/api/v1/record")),
            (access.NAME, lambda: self.get("/api/v1/jobs")),
        ):
            (folder / name).write_bytes(b"something else" * 300)
            with self.assertLogs("uvicorn.error", "ERROR") as log, call() as answer:
                self.assertEqual((answer.status, json.load(answer)), (503, {"reason": "files", "wait": 0}))
                self.assertEqual(answer.headers["cache-control"], "no-store")
            self.assertEqual(log.records[0].getMessage(),
                             f"Refused, because a file cannot be used: {name}: file is not a database")  # fmt: skip
            self.assertNotIn(GOOD, str(log.output))
            if name == record.NAME:
                self.assertIsNotNone(self.access.check(self.token))

    def test_the_record_can_be_read_and_not_changed(self):
        self.change(web.PROOF, given={"password": "wrong"}).read()
        self.change(web.PROOF, given={"password": GOOD}).read()
        found = self.json("/api/v1/record")
        who = access.label(self.token)
        self.assertEqual([(x["what"], x["who"], x["result"]) for x in found["lines"]],
                         [("prove", who, "done"), ("prove", who, "refused"), ("set_up", None, "done")])  # fmt: skip
        self.assertEqual(self.json("/api/v1/record?limit=1")["more"], True)
        self.assertEqual(len(self.json(f"/api/v1/record?before={found['lines'][0]['id']}")["lines"]), 2)
        self.assertEqual([x["what"] for x in self.json("/api/v1/record?what=set_up")["lines"]], ["set_up"])
        self.assertEqual(self.get("/api/v1/record?what=else").status, 422)
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            self.assertEqual(self.change("/api/v1/record", method).status, 405)

    def test_a_change_needs_the_page_and_the_key(self):
        other = access.change_key(self.access.sign_in(GOOD))
        for wrong in ({"Origin": None}, {"Origin": "http://captions.example"}, {"X_Captionarr_Key": None},
                      {"X_Captionarr_Key": other}, {"X_Captionarr_Key": ""}):  # fmt: skip
            for path in (web.SESSION, web.SESSIONS):
                self.assertEqual(self.change(path, "DELETE", **wrong).status, 403, wrong)
        self.assertEqual(self.get("/api/v1/library").status, 200)

    def test_signing_out_everywhere_ends_every_session_and_open_page(self):
        here, there = self.token, self.access.sign_in(GOOD)
        self.token = there
        with self.listening(self.json("/api/v1/jobs")["last_event"], Cookie=f"{web.COOKIE}={here}") as following:
            time.sleep(web.EVERY)
            self.assertEqual(self.change(web.SESSIONS, "DELETE").status, 200)
            began = time.monotonic()
            self.assertEqual(following()[0], "signed_out")
            self.assertLess(time.monotonic() - began, 5)
        for self.token in (here, there):
            for path in ("/api/v1/library", "/api/v1/events"):
                self.assertEqual(self.get(path).status, 401)

    def test_a_reset_on_the_computer_ends_an_open_page(self):
        with self.listening(self.json("/api/v1/jobs")["last_event"]) as following:
            time.sleep(web.EVERY)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(access.main([str(self.store.folder), "reset"]), 0)
            self.assertEqual(following()[0], "signed_out")
        self.assertEqual(self.get("/api/v1/library").status, 401)
        self.assertEqual(self.json(web.DOOR)["state"], "setup")

    def test_what_is_refused_is_no_use(self):
        week, began = 7 * access.DAY, time.time()
        for call, status in (
            (lambda: self.change(web.SESSION, "DELETE", X_Captionarr_Key="wrong"), 403),
            (lambda: self.change(web.SESSION, given={"password": "wrong"}), 403),
            (lambda: self.change("/api/v1/library"), 405),  # refused later, but it had the key
        ):
            self.token = self.access.sign_in(GOOD)
            self.access.clock = lambda: began + week - 60
            self.assertEqual(call().status, status)
            self.access.clock = lambda: began + week + 60
            self.assertEqual(self.get("/api/v1/library").status, 200 if status == 405 else 401)
            self.access.clock = time.time

    def test_only_opening_a_page_and_changes_are_a_use(self):
        week = 7 * access.DAY
        began = time.time()
        for path, status in (("/api/v1/library", 401), (web.DOOR, 200)):
            self.token = self.access.sign_in(GOOD)
            self.access.clock = lambda: began + week - 60
            self.get(path).read()
            self.access.clock = lambda: began + week + 60
            self.assertEqual(self.get("/api/v1/library").status, status, path)
            self.access.clock = time.time

    def test_the_session_is_found_among_other_cookies(self):
        ours = f"{web.COOKIE}={self.token}"
        for cookie in (f"a=b; {ours}", f"{ours};c=d", f"x;{ours}", f"not{web.COOKIE}=x; {ours}"):
            self.assertEqual(self.get("/api/v1/library", Cookie=cookie).status, 200)


class Safety(Served):
    def test_it_listens_on_this_computer_only(self):
        self.assertEqual(self.bound[0], "127.0.0.1")
        self.assertEqual(len(self.server.servers[0].sockets), 1)

    def test_no_option_opens_it_to_the_network_without_https(self):
        self.assertEqual(re.findall(r'add_argument\("([^"]+)"', inspect.getsource(web.main)),
                         ["--port", "--state", "--address", "--in-container"])  # fmt: skip
        for given in ("http://captions.example", "captions.example", "https://captions.example/x", "https://",
                      "https://me:secret@captions.example", "https://captions.example?x", "https://a b", "https://a:0",
                      "https://a:65536"):  # fmt: skip
            with self.assertRaises(argparse.ArgumentTypeError, msg=given):
                web._address(given)
        for given, found in (("https://Captions.Example/", "captions.example"), ("https://c.example:443", "c.example"),
                             ("https://c.example:8443", "c.example:8443")):  # fmt: skip
            self.assertEqual(web._address(given), found)

    def test_a_request_for_another_address_is_refused(self):
        port = self.bound[1]
        for page in (*PAGES, "/api/v1/events", "/nothing"):
            for host in ("captions.example", f"captions.example:{port}", "127.0.0.1", f"127.0.0.1:{port + 1}", ""):
                self.assertEqual(self.get(page, Host=host).status, 403, (page, host))
        self.assertEqual(self.get(PAGES[0], Host=f"LocalHost:{port}").status, 200)

    def test_a_forwarded_header_changes_nothing(self):
        answer = self.get(PAGES[0], Host="captions.example", X_Forwarded_Host=f"127.0.0.1:{self.bound[1]}",
                          X_Forwarded_For="127.0.0.1", Forwarded="host=127.0.0.1")  # fmt: skip
        self.assertEqual(answer.status, 403)

    def test_no_host_and_two_hosts_are_refused(self):
        here = f"Host: 127.0.0.1:{self.bound[1]}\r\n"
        for start, status in ((f"1.1\r\n{here}Host: captions.example", 400), ("1.0", 403)):
            with socket.create_connection(self.bound, timeout=10) as raw:
                raw.sendall(f"GET {PAGES[0]} HTTP/{start}\r\n\r\n".encode())
                self.assertRegex(raw.recv(100).decode(), f"^HTTP/1.1 {status} ")

    def test_another_page_in_the_browser_is_refused(self):
        port = self.bound[1]
        for origin in ("http://captions.example", "null", f"https://127.0.0.1:{port}", f"http://localhost:{port}", ""):
            for page in (PAGES[0], "/api/v1/events"):
                self.assertEqual(self.get(page, Origin=origin).status, 403, (page, origin))
        self.assertEqual(self.get(PAGES[0], Origin=f"http://127.0.0.1:{port}").status, 200)

    def test_every_answer_says_what_a_browser_may_do_with_it(self):
        answers = [self.get(page) for page in (PAGES[0], "/nothing", "/api/v1/events")]
        for answer in (*answers, self.get(PAGES[0], Host="x")):
            for name, value in web.SAFE:
                self.assertEqual(answer.headers.get_all(name.decode()), [value.decode()], answer.status)
            self.assertNotIn("server", answer.headers)
            self.assertNotIn("access-control-allow-origin", answer.headers)


class Pages(Served):
    HOME = '<!doctype html><link rel="stylesheet" href="/themes.css"><script src="/theme.js"></script>'

    def make(self, folder):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        built = pathlib.Path(place.name) / "dist"
        (built / "assets").mkdir(parents=True)
        (built / "index.html").write_text(self.HOME, encoding="utf-8")
        (built / "theme.js").write_text("1", encoding="utf-8")
        (built / "icon.svg").write_text("<svg/>", encoding="utf-8")
        (built / "assets" / "a.js").write_text("2", encoding="utf-8")
        (built.parent / "private.txt").write_text("private", encoding="utf-8")
        return web.make(folder, built)

    def test_every_page_is_the_same_file_and_may_load_its_own_only(self):
        for place in web.PLACES:
            with self.get(place) as answer:
                self.assertEqual((answer.status, answer.read().decode()), (200, self.HOME))
                self.assertEqual(answer.headers.get_content_type(), "text/html")
                rules = dict(r.split(" ", 1) for r in answer.headers["content-security-policy"].split("; "))
                self.assertEqual({r for r in rules.values()}, {"'none'", "'self'"})
                self.assertEqual((rules["default-src"], rules["script-src"]), ("'none'", "'self'"))

    def test_the_parts_of_a_page_have_a_type_and_nothing_beside_them_is_served(self):
        for path, kind in (("/theme.js", "javascript"), ("/assets/a.js", "javascript"), ("/icon.svg", "image/svg+xml"),
                           ("/themes.css", "text/css")):
            with self.get(path) as answer:
                self.assertEqual(answer.status, 200, path)
                self.assertIn(kind, answer.headers["content-type"])
        for path in ("/assets/", "/index.html", "/x"):
            self.assertEqual(self.get(path).status, 404, path)
        self.assertEqual(self.get("/", Host="captions.example").status, 403)

    def test_every_theme_names_its_creator_and_has_a_style(self):
        found = self.json("/api/v1/themes")
        self.assertEqual([t["id"] for t in found], [t.id for t in themes.built_in()])
        self.assertTrue(all(t["creator"] and t["project"] and t["licence"] for t in found))
        style = self.get("/themes.css").read().decode()
        self.assertTrue(all(f'[data-theme="{t["id"]}"]' in style for t in found))

    def test_the_pages_know_every_field_and_no_other(self):
        source = (pathlib.Path(__file__).parents[1] / "src" / "lib" / "api.ts").read_text(encoding="utf-8")
        written = {
            name: re.findall(r"^\t(\w+):", body, re.M)
            for name, body in re.findall(r"export interface (\w+) \{\n(.*?)\n\}", source, re.S)
        }
        kinds = (views.Job, views.Jobs, views.Item, views.Library, views.Place, views.Review, views.Change,
                 web.Look, web.Door, sharing.Choice, web.Shares, record.Line, record.Lines)  # fmt: skip
        self.assertEqual(written, {k.__name__: [f.name for f in dataclasses.fields(k)] for k in kinds})


class Behind(Served):
    """With a proxy that has https. It passes on the name that was asked for."""

    NAME = "captions.example"

    def make(self, folder):
        return web.make(folder, address=self.NAME, made_up=False)

    def test_the_cookie_is_a_safe_one_there_and_only_there(self):
        there = {"Host": self.NAME, "Origin": f"https://{self.NAME}"}
        self.token = None
        with self.change(web.SESSION, given={"password": GOOD}, **there) as answer:
            self.assertEqual(json.load(answer)["made_up"], False)
            cookie = answer.headers["set-cookie"]
        name, _, rest = cookie.partition("=")
        self.assertEqual(name, "__Host-captionarr")
        parts = {p.lower() for p in rest.split("; ")[1:]}
        self.assertEqual(parts, {"httponly", "max-age=2592000", "path=/", "samesite=strict", "secure"})
        pair = cookie.split(";")[0]
        key = access.change_key(rest.split(";")[0])
        self.assertEqual(self.get("/api/v1/library", Host=self.NAME, Cookie=pair).status, 200)
        self.assertEqual(self.get("/api/v1/library", Cookie=pair).status, 401)  # another name, another cookie
        plain = pair.removeprefix("__Host-")
        self.assertEqual(self.get("/api/v1/library", Host=self.NAME, Cookie=plain).status, 401)
        self.assertEqual(self.get("/api/v1/library", Cookie=plain).status, 200)
        with self.change(web.SESSION, "DELETE", Cookie=pair, X_Captionarr_Key=key, **there) as answer:
            self.assertRegex(answer.headers["set-cookie"], '^__Host-captionarr="";.*Max-Age=0;.*Secure')
        self.assertEqual(self.get("/api/v1/library", Host=self.NAME, Cookie=pair).status, 401)

    def test_only_this_name_with_https_is_served(self):
        for headers in (
            {"Host": self.NAME, "Origin": f"http://{self.NAME}"},
            {"Host": self.NAME, "Origin": f"http://127.0.0.1:{self.bound[1]}"},
            {"Host": f"{self.NAME}:{self.bound[1]}"},
            {"Host": f"x.{self.NAME}"},
            {"Origin": f"https://{self.NAME}"},
            {"Host": "other.example", "X_Forwarded_Host": self.NAME, "X_Forwarded_Proto": "https"},
        ):
            self.assertEqual(self.get(web.DOOR, **headers).status, 403, headers)
        self.assertEqual(self.get(web.DOOR, Host=self.NAME.upper(), Origin=f"https://{self.NAME}").status, 200)


class Unbuilt(Served):
    def make(self, folder):
        return web.make(folder, pathlib.Path(folder) / "nowhere")

    def test_pages_that_are_not_built_say_how(self):
        with self.get("/") as answer:
            self.assertEqual(answer.status, 503)
            self.assertIn("npm run build", answer.read().decode())
        self.assertEqual(self.get("/api/v1/library").status, 200)


class HalfBuilt(Unbuilt):
    def make(self, folder):
        built = pathlib.Path(folder) / "dist"
        built.mkdir()
        (built / "index.html").write_text("x", encoding="utf-8")
        return web.make(folder, built)


class Changes(Served):
    def test_something_arrives_at_once_even_when_nothing_changes(self):
        """Firefox shows a connection as open only then. The next sign of life comes after 15 seconds."""
        last = self.json("/api/v1/jobs")["last_event"]
        began = time.monotonic()
        with self.get(f"/api/v1/events?after={last}") as answer:
            self.assertTrue(answer.readline().startswith(b":"))
        self.assertLess(time.monotonic() - began, 5)

    def test_after_a_lost_connection_every_change_comes_once(self):
        last = self.json("/api/v1/jobs")["last_event"]
        self.store.db.execute("UPDATE job SET state = 'cancelled' WHERE state = 'paused'")
        with self.listening(last) as following:
            first = self.finish_one()
            seen = [following()]  # claimed; the end of it is missed
        ids = [self.enqueue(n) for n in range(3)]
        for _ in ids:
            self.finish_one()
        with self.listening(last, Last_Event_ID=str(seen[-1][1])) as following:
            while len([1 for _, _, c in seen if c["kind"] == "completed"]) < 4:
                seen.append(following())
        numbers = [n for _, n, _ in seen]
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertEqual([c["job"]["id"] for _, _, c in seen if c["kind"] == "completed"], [first, *ids])
        self.assertEqual({kind for kind, _, _ in seen}, {"change"})

    def enqueue(self, n):
        return jobs.enqueue(self.store, item=1, recording=1, action=f"made-up {n}", desired_revision="x")["id"]

    def test_a_change_arrives_while_a_page_listens(self):
        with self.listening(self.json("/api/v1/jobs")["last_event"]) as following:
            time.sleep(web.EVERY * 1.2)
            job = self.enqueue(1)
            kind, _, change = following()
        self.assertEqual((kind, change["kind"], change["job"]["id"]), ("change", "enqueued", job))

    def test_more_changes_than_fit_in_one_answer_all_come(self):
        last = self.json("/api/v1/jobs")["last_event"]
        ids = [self.enqueue(n) for n in range(views.MOST + 5)]
        with self.listening(last) as following:
            self.assertEqual([following()[2]["job"]["id"] for _ in ids], ids)

    def test_a_number_that_makes_no_sense_starts_again_at_the_newest(self):
        last = self.json("/api/v1/jobs")["last_event"]
        for number in ("999999", "x", "-3", "9" * 5000, "\u00b2".encode("latin-1")):
            with self.listening(Last_Event_ID=number) as following:
                self.assertEqual(following(), ("reset", last, {"last_event": last}))
                job = self.enqueue(last)
                kind, last, change = following()
                self.assertEqual((kind, change["job"]["id"]), ("change", job))
            jobs.cancel(self.store, job_id=job)
            last = self.json("/api/v1/jobs")["last_event"]

    def test_an_open_page_does_not_keep_the_program_alive(self):
        with self.listening() as following:
            following()
            self.server.should_exit = True
            with self.assertNoLogs("uvicorn.error", "ERROR"):
                self.thread.join(4)
            self.assertFalse(self.thread.is_alive())


class Real(unittest.TestCase):
    """Which folder may be shown. The libraries here are made up too."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)

    def refused(self, *given):
        said = io.StringIO()
        with contextlib.redirect_stderr(said), mock.patch.object(web, "server") as server:
            self.assertEqual(web.main(["--state", str(self.folder), *given]), 1)
        server.assert_not_called()
        return said.getvalue()

    def test_a_folder_without_a_library_is_left_alone(self):
        self.assertIn("no Captionarr library", self.refused())
        self.assertEqual(os.listdir(self.folder), [])

    def test_a_library_of_another_version_is_left_alone(self):
        Store(self.folder).close()
        for number, word in ((1, "An older"), (999, "A newer")):
            with contextlib.closing(sqlite3.connect(self.folder / "state.db")) as db:
                db.execute(f"PRAGMA user_version = {number}")
            before = (self.folder / "state.db").read_bytes()
            self.assertIn(word, self.refused())
            self.assertEqual((self.folder / "state.db").read_bytes(), before)
        self.assertFalse((self.folder / access.NAME).exists())

    def test_what_is_no_database_is_said_so(self):
        (self.folder / "state.db").write_bytes(b"something else" * 100)
        self.assertIn("cannot be read", self.refused())

    def start(self, *given):
        """What the program would say and serve."""
        said = io.StringIO()
        with contextlib.redirect_stdout(said), mock.patch.object(web, "server") as server, \
                mock.patch.object(web, "make", wraps=web.make) as make:  # fmt: skip
            self.assertEqual(web.main(["--state", str(self.folder), *given]), 0)
        address = "captions.example" if given[:1] == ("--address",) else None
        make.assert_called_once_with(self.folder, address=address, made_up=False)
        return said.getvalue(), server.call_args.args

    def test_the_library_is_shown_and_never_changed(self):
        def files():
            return {p.name for p in self.folder.iterdir()} - {"state.db-shm", "state.db-wal"}

        demo.fill(self.folder)
        before, rows = files(), views.ask(self.folder, lambda db: list(db.iterdump()))
        said, (app, port, host) = self.start()
        self.assertEqual((port, host), (web.PORT, "127.0.0.1"))
        self.assertIn("Your library at http://127.0.0.1:8686/", said)
        self.assertNotIn(str(self.folder), said)
        self.assertTrue(app.state.access.set_up(said.split()[-1], GOOD))
        self.assertNotIn("Setup code", self.start()[0])
        self.assertEqual(self.start("--in-container")[1][2], "0.0.0.0")
        self.assertEqual(self.start("--address", "https://captions.example")[1][2], "127.0.0.1")
        self.assertEqual(files() - before, {access.NAME, record.NAME})
        self.assertEqual(app.state.sharing.known, ())  # nothing made up here
        self.assertEqual(views.ask(self.folder, lambda db: list(db.iterdump())), rows)


class Program(unittest.TestCase):
    def test_it_starts_with_made_up_data_sends_no_telemetry_and_leaves_nothing(self):
        with socket.socket() as free, socket.create_server(("127.0.0.1", 0)) as collector:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
            free.close()
            with tempfile.TemporaryDirectory() as place:
                there = f"http://127.0.0.1:{collector.getsockname()[1]}"
                env = {**os.environ, "TMPDIR": place, "FASTAPI_OTEL_AUTO_CONFIGURE": "true",
                       "OTEL_EXPORTER_OTLP_ENDPOINT": there}  # fmt: skip
                program = subprocess.Popen(
                    [sys.executable, "-B", "-m", "captionarr.web", "--port", str(port)],
                    cwd=pathlib.Path(web.__file__).parents[1], env=env, text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )  # fmt: skip
                try:
                    self.assertIn("Made-up data", program.stdout.readline())
                    code = program.stdout.readline().split()[-1]
                    end = time.monotonic() + 15
                    while True:
                        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        try:
                            here = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
                            connection.request("POST", web.SETUP, json.dumps({"code": code, "password": GOOD}), here)
                            with connection.getresponse() as answer:
                                cookie = answer.headers["set-cookie"].split(";")[0]
                                answer.read()
                            connection.request("GET", "/api/v1/library", headers={"Cookie": cookie})
                            self.assertEqual(len(json.load(connection.getresponse())["items"]), len(demo.EPISODES))
                            break
                        except ConnectionRefusedError:
                            self.assertLess(time.monotonic(), end)
                            time.sleep(0.05)
                        finally:
                            connection.close()
                finally:
                    program.terminate()
                    _, said = program.communicate(timeout=15)
                self.assertEqual(said, "")
                self.assertEqual(os.listdir(place), [])
                collector.setblocking(False)
                with self.assertRaises(BlockingIOError):
                    collector.accept()


if __name__ == "__main__":
    unittest.main()
