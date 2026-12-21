"""Durability (spec §2): a snapshot plus an append-only write-ahead log, with group commit.

Files in the data directory:
  snapshot.json   {"gen": g, "doc": <export document string>}   (replaced atomically)
  wal-<g>.log     one JSON object per line, appended after snapshot generation g

A response is sent only after every log line written before it has been fsynced, so a hard
kill never loses anything a client was told. A torn last line is ignored on replay."""
from __future__ import annotations

import json
import os
import threading


class Store:
    def __init__(self, directory: str):
        self.dir = directory
        os.makedirs(directory, exist_ok=True)
        self.gen = 0
        self.fd: int | None = None
        self.seq = 0            # log lines written (to the kernel)
        self.durable = 0        # log lines known fsynced
        self.cond = threading.Condition()
        self.syncing = False
        self.io = threading.Lock()

    # ---- startup ------------------------------------------------------------------------

    def load(self) -> tuple[str | None, list[dict]]:
        """The last snapshot's document (or None) and the log entries written after it."""
        doc, path = None, os.path.join(self.dir, "snapshot.json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                snap = json.load(f)
            self.gen, doc = int(snap["gen"]), snap["doc"]
        entries = []
        wal = self._wal(self.gen)
        if os.path.exists(wal):
            with open(wal, "rb") as f:
                for line in f:
                    if not line.endswith(b"\n"):
                        break                      # torn tail: never acknowledged
                    try:
                        entries.append(json.loads(line))
                    except ValueError:
                        break
        return doc, entries

    def _wal(self, gen: int) -> str:
        return os.path.join(self.dir, f"wal-{gen}.log")

    def _fsync_dir(self) -> None:
        fd = os.open(self.dir, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    # ---- writing ------------------------------------------------------------------------

    def rebase(self, doc: str) -> None:
        """Make `doc` the new snapshot and start an empty log after it (durably, now).
        Called under the service lock."""
        with self.io:
            gen = self.gen + 1
            tmp = os.path.join(self.dir, "snapshot.tmp")
            data = json.dumps({"gen": gen, "doc": doc}).encode()
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            try:
                _write_all(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            newfd = os.open(self._wal(gen), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_APPEND,
                            0o644)
            os.fsync(newfd)
            os.replace(tmp, os.path.join(self.dir, "snapshot.json"))
            self._fsync_dir()
            old, self.fd, self.gen = self.fd, newfd, gen
            if old is not None:
                os.close(old)
            for name in os.listdir(self.dir):
                if name.startswith("wal-") and name != f"wal-{gen}.log":
                    try:
                        os.remove(os.path.join(self.dir, name))
                    except OSError:
                        pass
        with self.cond:
            self.durable = max(self.durable, self.seq)
            self.cond.notify_all()

    def append(self, entry: dict) -> None:
        """Write one log line (not yet durable). Called under the service lock."""
        data = (json.dumps(entry, separators=(",", ":")) + "\n").encode()
        _write_all(self.fd, data)      # rebase (the only fd swap) also runs under that lock
        self.seq += 1

    def wait(self, target: int) -> None:
        """Block until every line up to `target` is fsynced (group commit)."""
        with self.cond:
            while self.durable < target:
                if self.syncing:
                    self.cond.wait()
                    continue
                self.syncing = True
                upto = self.seq
                self.cond.release()
                try:
                    with self.io:
                        os.fsync(self.fd)
                finally:
                    self.cond.acquire()
                    self.syncing = False
                self.durable = max(self.durable, upto)
                self.cond.notify_all()


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]
