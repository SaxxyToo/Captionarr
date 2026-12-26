"""C42: nothing leaves the computer without a permission. The only service here is a socket of the test itself."""

import ast
import contextlib
import dataclasses
import pathlib
import socket
import sqlite3
import threading
from unittest import mock

from captionarr import access, record, sharing
from captionarr.sharing import Share, Sharing
from tests.test_access import GOOD, Case

SPEECH = Share("Made-up Speech", "speech", "speech.example", "The sound of the dub.")
NAMES = Share("Made-up Speech", "names", "speech.example", "A name that is in doubt.")


class Permission(Case):
    def setUp(self):
        super().setUp()
        self.token = self.ready()
        self.sharing = Sharing(self.access, (SPEECH, NAMES))
        listening = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listening.close)
        self.address, self.calls = listening.getsockname(), 0
        threading.Thread(target=self.count, args=(listening,), daemon=True).start()

    def count(self, listening):
        with contextlib.suppress(OSError):
            while True:
                answer, _ = listening.accept()
                self.calls += 1
                with answer:
                    answer.sendall(b"done")

    def send(self, share=SPEECH):
        with self.sharing.sending(share), socket.create_connection(self.address, 5) as service:
            self.assertEqual(service.recv(4), b"done")

    def allow(self, share=SPEECH, yes=True):
        self.sharing.choose(self.token, share.id, yes)

    def allowed(self):
        return [c.allowed for c in self.sharing.choices()]

    def test_without_a_permission_there_is_no_connection_however_often(self):
        for _ in range(10):
            self.refused("permission", self.send)
        self.assertEqual((self.calls, self.allowed()), (0, [False, False]))
        self.allow()
        self.send()
        self.assertEqual((self.calls, self.allowed()), (1, [True, False]))

    def test_one_permission_does_not_give_another(self):
        self.allow()
        self.refused("permission", self.send, NAMES)
        self.assertEqual(self.calls, 0)

    def test_taking_it_back_ends_it_before_the_next_try(self):
        self.allow()
        self.send()
        self.allow(yes=False)
        self.refused("permission", self.send)
        self.assertEqual(self.calls, 1)

    def test_if_what_is_sent_or_the_address_changes_it_is_asked_again(self):
        self.allow()
        for changed in ({"sends": "The whole video."}, {"address": "elsewhere.example"}):
            other = dataclasses.replace(SPEECH, **changed)
            self.sharing = Sharing(self.access, (other,))
            self.refused("permission", self.send, other)
            self.refused("permission", self.send, SPEECH)  # no longer known
        self.assertEqual(self.calls, 0)

    def test_allowing_needs_the_password_of_a_short_while_ago(self):
        self.now += access.PROVED
        before = len(self.access.record.read().lines)
        self.refused("proof", self.allow)
        self.assertEqual((self.allowed(), len(self.access.record.read().lines)), ([False, False], before))
        self.access.prove(self.token, GOOD)
        self.allow()
        self.now += access.PROVED
        self.allow(yes=False)
        self.assertEqual(self.allowed(), [False, False])

    def test_only_somebody_signed_in_can_choose(self):
        self.allow(NAMES)
        self.access.sign_out(self.token)
        self.refused("session", self.allow)
        self.refused("session", self.allow, NAMES, False)
        self.refused("share", self.sharing.choose, self.token, "unknown", True)
        self.assertEqual(self.allowed(), [False, True])

    def test_a_session_that_ends_in_between_changes_nothing(self):
        real = self.access.record.doing

        @contextlib.contextmanager
        def slow(*given):
            with real(*given):
                with self.access._open(write=True) as db:
                    db.execute("DELETE FROM session")
                yield

        with mock.patch.object(self.access.record, "doing", slow):
            self.refused("session", self.allow)
        self.assertEqual(self.allowed(), [False, False])

    def test_a_reset_turns_everything_off(self):
        self.allow()
        self.access.reset()
        self.refused("permission", self.send)
        self.assertEqual(self.calls, 0)

    def test_each_connection_is_recorded_first_or_not_made(self):
        self.allow()
        self.send()
        lines = self.access.record.read().lines
        who = access.label(self.token)
        self.assertEqual([(x.what, x.who, x.about, x.result) for x in lines[:2]], [
            ("send", None, "Made-up Speech: speech", "done"), ("allow", who, "Made-up Speech: speech", "done"),
        ])  # fmt: skip
        with self.assertRaises(OSError), self.sharing.sending(SPEECH):
            raise OSError("the service is gone")
        self.assertEqual(self.access.record.read().lines[0].result, "failed")
        (self.folder / record.NAME).write_bytes(b"something else" * 100)
        with self.assertRaises(sqlite3.Error):
            self.send()
        self.assertEqual(self.calls, 1)


class Package(Case):
    def test_there_is_nothing_to_share_with_yet(self):
        self.assertEqual(sharing.KNOWN, ())

    def test_no_module_can_connect_to_somewhere(self):
        """Whoever adds a service meets this test, and then docs/PROVIDERS.md."""
        ways = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "requests", "httpx", "aiohttp", "urllib3"}
        for path in pathlib.Path(sharing.__file__).parent.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
                if isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module]
                self.assertFalse({n.split(".")[0] for n in names} & ways, path.name)
