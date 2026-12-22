"""The request pipeline (spec §4 order): token, permission, path ids, body, repeated key (§12),
stale_time (§3), then the state the request needs."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
from urllib.parse import parse_qs, unquote

from . import planner
from . import validate as v
from .state import Refusal, State
from .store import Store

EXPORT_FORMAT = "exposure-export/1"
_SIGN_KEY = b"exposure-stage-1-export-v1"

_NAN = {"NaN", "Infinity", "-Infinity"}


def _no_constants(name):
    raise ValueError(f"not JSON: {name}")


def error(status: int, code: str, message: str):
    return status, {"error": {"code": code, "message": message}}


class _Fail(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.response = error(status, code, message)


# Routes: (method, regex) -> (name, roles). Roles: set of caller kinds allowed.
_ID = r"([^/]+)"
ROUTES = [
    ("POST", re.compile(r"/tokens"), "token", {"ops"}),
    ("POST", re.compile(r"/releases"), "release", {"feed"}),
    ("POST", re.compile(r"/advisories"), "advisory", {"feed"}),
    ("POST", re.compile(rf"/advisories/{_ID}/exploited"), "exploited", {"feed"}),
    ("GET", re.compile(rf"/advisories/{_ID}"), "get_advisory", {"ops"}),
    ("POST", re.compile(rf"/deployments/{_ID}/scans"), "scan", {"scanner"}),
    ("POST", re.compile(rf"/deployments/{_ID}/changes"), "change", {"ops"}),
    ("GET", re.compile(rf"/deployments/{_ID}"), "get_deployment", {"ops", "team"}),
    ("GET", re.compile(r"/exposures"), "exposures", {"ops", "team"}),
    ("POST", re.compile(r"/plans"), "plan", {"ops"}),
    ("GET", re.compile(r"/summary"), "summary", {"ops"}),
]
WRITES = {"token": v.token_body, "release": v.release_body, "advisory": v.advisory_body,
          "exploited": v.day_only_body, "scan": v.scan_body, "change": v.change_body,
          "plan": v.plan_body}


def parse_json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise v.Invalid(f"malformed JSON body: {exc}") from None


def fingerprint(body) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


class Service:
    def __init__(self, store: Store | None):
        self.lock = threading.Lock()
        self.state = State()
        self.store = store
        if store is not None:
            doc, entries = store.load()
            if doc is not None:
                self.state = self._decode(json.loads(doc))
            for entry in entries:
                self._replay(entry)
            store.rebase(self._encode(self.state))     # compact on every start

    # ---- export / import ----------------------------------------------------------------

    @staticmethod
    def _encode(state: State) -> str:
        body = json.dumps(state.to_json(), separators=(",", ":"))
        sig = hmac.new(_SIGN_KEY, body.encode(), "sha256").hexdigest()
        return json.dumps({"format": EXPORT_FORMAT, "state": body, "signature": sig},
                          separators=(",", ":"))

    @staticmethod
    def _decode(doc) -> State:
        """A parsed export document as state; anything else is `Invalid` (spec §13)."""
        if not isinstance(doc, dict) or doc.get("format") != EXPORT_FORMAT or \
                not isinstance(doc.get("state"), str) or not isinstance(doc.get("signature"), str):
            raise v.Invalid("not a document this service exported")
        sig = hmac.new(_SIGN_KEY, doc["state"].encode(), "sha256").hexdigest()
        if not hmac.compare_digest(sig, doc["signature"]):
            raise v.Invalid("not a document this service exported")
        try:
            return State.from_json(json.loads(doc["state"]))
        except Exception as exc:  # pylint: disable=broad-except
            raise v.Invalid(f"unreadable document: {exc!r}") from None

    # ---- entry point ------------------------------------------------------------------

    def handle(self, method: str, target: str, headers, raw: bytes):
        """Answer one HTTP request: (status, body dict or None, durable-after seq)."""
        path, _, query = target.partition("?")
        if path == "/health":
            if method != "GET":
                return (*error(405, "method_not_allowed", "use GET"), 0)
            return 200, {"status": "ok"}, 0
        if path.startswith("/_test/"):
            return self._test(method, path, raw)
        for route_method, pattern, name, roles in ROUTES:
            m = pattern.fullmatch(path)
            if m is None:
                continue
            if route_method != method:
                continue
            with self.lock:
                try:
                    status, body = self._dispatch(name, roles, m.groups(), query, headers, raw)
                except _Fail as fail:
                    status, body = fail.response
                seq = self.store.seq if self.store is not None else 0
            return status, body, seq
        if any(p.fullmatch(path) for _, p, _, _ in ROUTES):
            return (*error(405, "method_not_allowed", f"{method} not allowed on {path}"), 0)
        return (*error(404, "not_found", f"no route {path}"), 0)

    def _test(self, method: str, path: str, raw: bytes):
        if path == "/_test/reset" and method == "POST":
            try:
                fresh = State.from_reset(v.reset_body(parse_json(raw)))
            except v.Invalid as exc:
                return (*error(422, "validation_failed", str(exc)), 0)
            with self.lock:
                self.state = fresh
                if self.store is not None:
                    self.store.rebase(self._encode(fresh))
            return 204, None, 0
        if path == "/_test/export" and method == "GET":
            with self.lock:
                doc = self._encode(self.state)
                seq = self.store.seq if self.store is not None else 0
            return 200, doc, seq          # a pre-serialized JSON string
        if path == "/_test/import" and method == "POST":
            try:
                body = parse_json(raw)
                fresh = self._decode(body)
            except v.Invalid as exc:
                return (*error(422, "validation_failed", str(exc)), 0)
            with self.lock:
                self.state = fresh
                if self.store is not None:
                    self.store.rebase(self._encode(fresh))
            return 204, None, 0
        if path in ("/_test/reset", "/_test/export", "/_test/import"):
            return (*error(405, "method_not_allowed", f"{method} not allowed on {path}"), 0)
        return (*error(404, "not_found", f"no route {path}"), 0)

    # ---- the pipeline -----------------------------------------------------------------

    def _dispatch(self, name, roles, ids, query, headers, raw):
        s = self.state
        # 1. the token
        auth = headers.get("Authorization")
        token = None
        if isinstance(auth, str):
            scheme, _, rest = auth.strip().partition(" ")
            if scheme.lower() == "bearer":
                token = rest.strip()
        caller = s.tokens.get(token) if token else None
        if caller is None:
            raise _Fail(401, "unauthenticated", "missing or unknown token")
        # 2. what the caller may do
        kind = "team" if caller.startswith("team:") else caller
        if kind not in roles:
            raise _Fail(403, "forbidden", "this caller may not make this call")
        # 3. the ids in the path
        ids = [_unquote(i) for i in ids]
        if name in ("exploited", "get_advisory"):
            if ids[0] not in s.advisories:
                raise _Fail(404, "not_found", "unknown advisory")
        elif name in ("scan", "change", "get_deployment"):
            dep = s.deployments.get(ids[0])
            if dep is None or (kind == "team" and "team:" + dep["team_id"] != caller):
                raise _Fail(404, "not_found", "unknown deployment")
        # reads
        if name == "get_advisory":
            return 200, {"advisory": s.advisory(ids[0])}
        if name == "get_deployment":
            return 200, {"deployment": s.record(ids[0])}
        if name == "summary":
            return 200, s.summary()
        if name == "exposures":
            return self._exposures(caller, kind, query)
        # 4. the body (and the Idempotency-Key header)
        try:
            body = parse_json(raw)
            checked = WRITES[name](body)
            key = v.idempotency_key(headers.get("Idempotency-Key"))
        except v.Invalid as exc:
            raise _Fail(422, "validation_failed", str(exc)) from None
        path = _canonical_path(name, ids)
        fp = fingerprint(body)
        # 5. a repeated key
        held = s.idem.get(caller, {}).get(key)
        if held is not None:
            if held[0] == path and held[1] == fp:
                return held[2], json.loads(held[3])
            raise _Fail(409, "idempotency_key_reuse", "key used with another request")
        entry = {"c": caller, "k": key, "p": path, "f": fp, "n": name, "i": ids, "b": checked}
        if name == "plan" and checked["day"] >= s.day and checked["day"] not in s.plans:
            day, deps, rels, advs, exps = s.plan_inputs(checked["day"])
            chosen = planner.plan_upgrades(day, checked["slots"], deps, rels, advs, exps)
            entry["u"] = s.sane_upgrades(day, checked["slots"], chosen)
        status, out = self._apply(entry)
        if self.store is not None:
            self.store.append(entry)
        return status, out

    def _apply(self, entry: dict):
        """Steps 6 and 7 for a new keyed request, and its record under the key. Used live and
        on replay."""
        s = self.state
        name, b, ids = entry["n"], entry["b"], entry["i"]
        try:
            if b["day"] < s.day:
                raise Refusal(409, "stale_time", f"day {b['day']} is before day {s.day}")
            if name == "token":
                status, out = s.op_token(b)
            elif name == "release":
                status, out = s.op_release(b)
            elif name == "advisory":
                status, out = s.op_advisory(b)
            elif name == "exploited":
                status, out = s.op_exploited(ids[0], b)
            elif name == "scan":
                status, out = s.op_scan(ids[0], b)
            elif name == "change":
                status, out = s.op_change(ids[0], b)
            elif name == "plan":
                if b["day"] in s.plans:
                    raise Refusal(409, "already_planned", "this day already has a plan")
                status, out = s.op_plan(b, entry["u"])
            else:
                raise RuntimeError(name)
            s.day = max(s.day, b["day"])
        except Refusal as r:
            status, out = error(r.status, r.code, r.message)
        s.idem.setdefault(entry["c"], {})[entry["k"]] = [
            entry["p"], entry["f"], status, json.dumps(out, separators=(",", ":"))]
        return status, out

    def _replay(self, entry: dict) -> None:
        b = entry["b"]
        if entry["n"] == "scan":
            b["packages"] = dict(b["packages"])
        self._apply(entry)

    def _exposures(self, caller: str, kind: str, query: str):
        s = self.state
        try:
            params = parse_qs(query, keep_blank_values=True, strict_parsing=False,
                              max_num_fields=50)
        except ValueError:
            raise _Fail(422, "validation_failed", "malformed query") from None
        for name in ("deployment_id", "limit", "after"):
            if len(params.get(name, ())) > 1:
                raise _Fail(422, "validation_failed", f"{name} given twice")
        allowed = None
        if kind == "team":
            team = caller[5:]
            allowed = {i for i, d in s.deployments.items() if d["team_id"] == team}
        if "deployment_id" in params:
            dep_id = params["deployment_id"][0]
            dep = s.deployments.get(dep_id)
            if dep is None or (allowed is not None and dep_id not in allowed):
                raise _Fail(404, "not_found", "unknown deployment")
            allowed = {dep_id}
        limit = 100
        if "limit" in params:
            text = params["limit"][0]
            if not re.fullmatch(r"[0-9]{1,4}", text) or not 1 <= int(text) <= 500:
                raise _Fail(422, "validation_failed", "limit must be an integer 1 to 500")
            limit = int(text)
        after = None
        if "after" in params:
            parts = params["after"][0].split("/")
            if len(parts) != 2 or not all(v.is_ident(p) for p in parts):
                raise _Fail(422, "validation_failed", "after must be <deployment_id>/<advisory_id>")
            after = (parts[0], parts[1])
        rows, more = s.page(allowed, limit, after)
        return 200, {"exposures": rows, "has_more": more}


def _canonical_path(name: str, ids: list[str]) -> str:
    if name == "exploited":
        return f"/advisories/{ids[0]}/exploited"
    if name == "scan":
        return f"/deployments/{ids[0]}/scans"
    if name == "change":
        return f"/deployments/{ids[0]}/changes"
    return {"token": "/tokens", "release": "/releases", "advisory": "/advisories",
            "plan": "/plans"}[name]


def _unquote(text: str) -> str:
    return unquote(text)
