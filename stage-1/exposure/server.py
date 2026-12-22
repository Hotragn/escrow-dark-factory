"""HTTP front end: a threaded HTTP/1.1 server with keep-alive (spec §2, §4)."""
from __future__ import annotations

import json
import socketserver
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .service import Service, error

MAX_BODY = 256 * 1024 * 1024


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 256


def make_handler(service: Service):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        # One send per response: headers and body leave together (buffered wfile, flushed
        # by BaseHTTPRequestHandler after each request) and Nagle is off, so no response
        # waits ~40 ms for the client's delayed ACK.
        wbufsize = 64 * 1024
        disable_nagle_algorithm = True
        server_version = "exposure/1"
        sys_version = ""

        def log_message(self, format, *args):  # pylint: disable=redefined-builtin
            pass

        def _body(self) -> bytes | None:
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                parts = []
                while True:
                    line = self.rfile.readline(65537)
                    size = int(line.split(b";")[0].strip() or b"0", 16)
                    if size == 0:
                        while self.rfile.readline(65537) not in (b"\r\n", b"\n", b""):
                            pass
                        return b"".join(parts)
                    parts.append(self.rfile.read(size))
                    self.rfile.readline(65537)
            length = self.headers.get("Content-Length")
            if not length:
                return b""
            n = int(length)
            if n < 0 or n > MAX_BODY:
                return None
            return self.rfile.read(n)

        def _serve(self, method: str) -> None:
            try:
                raw = self._body()
            except (ValueError, OSError):
                raw = None
            if raw is None:
                self.close_connection = True
                self._send(*error(400, "bad_request", "unreadable body"))
                return
            try:
                status, body, seq = service.handle(method, self.path, self.headers, raw)
                if seq and service.store is not None:
                    service.store.wait(seq)
            except Exception as exc:  # pylint: disable=broad-except
                print(f"internal error on {method} {self.path}: {exc!r}", file=sys.stderr)
                status, body = error(500, "internal", "internal error")
            self._send(status, body)

        def _send(self, status: int, body) -> None:
            if body is None:
                data = b""
            elif isinstance(body, str):
                data = body.encode()
            else:
                data = json.dumps(body, separators=(",", ":")).encode()
            self.send_response(status)
            if status != 204:
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if status != 204 and data:
                self.wfile.write(data)

        def do_GET(self):  # pylint: disable=invalid-name
            self._serve("GET")

        def do_POST(self):  # pylint: disable=invalid-name
            self._serve("POST")

        def do_PUT(self):  # pylint: disable=invalid-name
            self._serve("PUT")

        def do_DELETE(self):  # pylint: disable=invalid-name
            self._serve("DELETE")

        def do_PATCH(self):  # pylint: disable=invalid-name
            self._serve("PATCH")

    return Handler


def serve(service: Service, port: int) -> None:
    httpd = Server(("0.0.0.0", port), make_handler(service))
    socketserver.TCPServer.allow_reuse_address = True
    print(f"exposure listening on {port}", file=sys.stderr, flush=True)
    httpd.serve_forever(poll_interval=0.5)
