"""Serves a made-up library for the browser tests and does what they say, one word a line.

Only the tests start it. It answers every line with one line once that is done; the first line is the port."""

import pathlib
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).parents[2]))

from captionarr import demo, jobs, web  # noqa: E402
from captionarr.store import Store  # noqa: E402


class Library:
    def __init__(self, root):
        self.folder, self.old = root / "now", root / "old"
        self.folder.mkdir()
        demo.fill(self.folder)
        shutil.copytree(self.folder, self.old)
        self.port = self.added = 0
        self.start()

    def start(self):
        self.server = web.server(web.make(self.folder), self.port)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            if not self.thread.is_alive():
                sys.exit("the server did not start")
            time.sleep(0.01)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]

    def stop(self):
        self.server.should_exit = True
        self.thread.join()

    def add(self):
        """One more piece of work."""
        self.added += 1
        with Store(self.folder) as store:
            jobs.enqueue(store, item=1, recording=1, action="video", desired_revision=f"added {self.added}")

    def finish(self):
        """Takes the next piece of work and completes it."""
        with Store(self.folder) as store:
            got = jobs.claim(store, worker="browser", lease=60)
            jobs.complete(store, job_id=got["id"], worker="browser", attempt=got["attempt"])

    def restore(self):
        """Puts the library of the beginning back, as from a backup."""
        self.stop()
        shutil.rmtree(self.folder)
        shutil.copytree(self.old, self.folder)
        self.start()


with tempfile.TemporaryDirectory(prefix="captionarr-browser-") as root:
    library = Library(pathlib.Path(root))
    print(library.port, flush=True)
    for line in sys.stdin:
        {"start": library.start, "stop": library.stop, "add": library.add, "finish": library.finish,
         "restore": library.restore}[line.strip()]()  # fmt: skip
        print("done", flush=True)
    library.stop()
