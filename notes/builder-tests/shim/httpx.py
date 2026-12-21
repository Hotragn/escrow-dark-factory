"""A minimal stand-in for the parts of httpx that world_1.py uses (no network installs)."""
import http.client
import json as _json
import socket
from urllib.parse import urlencode, urlsplit


class TimeoutException(Exception):
    pass


class Response:
    def __init__(self, status, data):
        self.status_code, self.content = status, data
        self.text = data.decode("utf-8", "replace")

    def json(self):
        return _json.loads(self.content)


class Client:
    def __init__(self, base_url="", timeout=5.0):
        self.base_url = base_url
        u = urlsplit(base_url)
        self.host, self.port, self.timeout = u.hostname, u.port, timeout
        self.conn = None

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def request(self, method, path, params=None, headers=None, json=None, timeout=None):
        if params:
            path += "?" + urlencode(params)
        body = None
        headers = dict(headers or {})
        if json is not None:
            body = _json.dumps(json).encode()
            headers["Content-Type"] = "application/json"
        for attempt in (0, 1):
            if self.conn is None:
                self.conn = http.client.HTTPConnection(self.host, self.port,
                                                       timeout=timeout or self.timeout)
            try:
                self.conn.request(method, path, body=body, headers=headers)
                r = self.conn.getresponse()
                return Response(r.status, r.read())
            except socket.timeout:
                self.close()
                raise TimeoutException(path) from None
            except (http.client.HTTPException, ConnectionError, OSError):
                self.close()
                if attempt:
                    raise
        raise RuntimeError("unreachable")

    def post(self, path, json=None, timeout=None, headers=None):
        return self.request("POST", path, json=json, timeout=timeout, headers=headers)

    def get(self, path, params=None, headers=None):
        return self.request("GET", path, params=params, headers=headers)
