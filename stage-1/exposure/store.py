"""Durability (spec §2): a snapshot plus a write-ahead log, with group commit.

Files in the data directory:
  snapshot.json   {"gen": g, "doc": <export document string>}   (replaced atomically)
  wal-<g>.log     one JSON object per line after snapshot generation g, then zeros

A response is sent only after every log line written before it is on disk, so a hard kill
never loses anything a client was told. A torn or zero tail is ignored on replay.

Tail latency: the log file is zero-filled and made durable *ahead* of use (a background
extender keeps a reserve), and lines overwrite that reserve in place. Flushing a line is then
an `fdatasync` of data blocks only: no file-size or extent change, so no filesystem journal
commit sits on a request's path. A request waits for a flush only when the state it saw
includes a line that is not yet durable."""
from __future__ import annotations

import json
import os
import threading

CHUNK = 8 * 1024 * 1024     # bytes zero-filled per extension
FIRST = 2 * 1024 * 1024     # bytes zero-filled when a log is created (reset, import, start)
LOW = 4 * 1024 * 1024       # extend when less than this much reserve is left
_ZEROS = bytes(1024 * 1024)


class Store:  # pylint: disable=too-many-instance-attributes
    def __init__(self, directory: str):
        self.dir = directory
        os.makedirs(directory, exist_ok=True)
        self.gen = 0
        self.fd: int | None = None
        self.seq = 0            # log lines written (to the kernel)
        self.durable = 0        # log lines known on disk
        self.cond = threading.Condition()
        self.syncing = False
        self.io = threading.Lock()          # guards the fd against a swap during a flush
        self.offset = 0                     # where the next line goes
        self.ready = 0                      # bytes of the log zero-filled and durable
        self.ext = threading.Condition()    # guards `extending`
        self.extending = False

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
                    if not line.endswith(b"\n") or line[:1] in (b"\x00", b""):
                        break                      # torn or zero tail: never acknowledged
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

    # ---- the reserve ----------------------------------------------------------------------

    @staticmethod
    def _zero(fd: int, start: int, size: int) -> None:
        pos, end = start, start + size
        while pos < end:
            n = os.pwrite(fd, _ZEROS[:min(len(_ZEROS), end - pos)], pos)
            pos += n

    def _extend(self, fd: int, start: int) -> None:
        """Background: zero-fill [start, start + CHUNK) and make it durable."""
        try:
            self._zero(fd, start, CHUNK)
            os.fsync(fd)          # size and extents change here, off every request's path
            with self.ext:
                if fd == self.fd:
                    self.ready = start + CHUNK
        except OSError:
            pass                  # appends past `ready` stay correct, just slower to flush
        finally:
            with self.ext:
                self.extending = False
                self.ext.notify_all()

    def _quiesce(self) -> None:
        with self.ext:
            while self.extending:
                self.ext.wait()

    # ---- writing ------------------------------------------------------------------------

    def rebase(self, doc: str) -> None:
        """Make `doc` the new snapshot and start an empty log after it (durably, now).
        Called under the service lock."""
        self._quiesce()           # no extender may write to an fd we are about to close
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
            newfd = os.open(self._wal(gen), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            self._zero(newfd, 0, FIRST)
            os.fsync(newfd)
            os.replace(tmp, os.path.join(self.dir, "snapshot.json"))
            self._fsync_dir()
            old, self.fd, self.gen = self.fd, newfd, gen
            self.offset, self.ready = 0, FIRST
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
        """Write one log line (not yet durable). Called under the service lock, which is
        also the only place the fd is swapped (rebase)."""
        data = (json.dumps(entry, separators=(",", ":")) + "\n").encode()
        with self.ext:
            # never write into a region the extender is zero-filling (needs > 4 MiB of log
            # during one extension; in practice never)
            while self.extending and self.offset + len(data) > self.ready:
                self.ext.wait()
            start = None
            if not self.extending and self.offset + len(data) + LOW > self.ready:
                self.extending = True
                start = max(self.ready, self.offset + len(data))
        _pwrite_all(self.fd, data, self.offset)
        self.offset += len(data)
        self.seq += 1
        if start is not None:
            threading.Thread(target=self._extend, args=(self.fd, start), daemon=True).start()

    def wait(self, target: int) -> None:
        """Block until every line up to `target` is on disk (group commit). Returns at once
        when nothing the caller saw is still pending."""
        if self.durable >= target:
            return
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
                        os.fdatasync(self.fd)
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


def _pwrite_all(fd: int, data: bytes, offset: int) -> None:
    view = memoryview(data)
    while view:
        n = os.pwrite(fd, view, offset)
        view, offset = view[n:], offset + n
