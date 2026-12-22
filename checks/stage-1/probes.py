"""Checker's black-box probes for Exposure stage 1, written from the specification only.

Usage (run from a COPY of this folder, never inside the sealed folder):
    python probes.py BASE_URL [--restart-cmd "docker kill X && docker start X"] [-k substr]
Each probe resets the service, so run against a service nobody else is using.
Prints one line per probe: PASS/FAIL <id> <requirements> and, on failure, the exact
request/response that differed. Exit status 1 if any probe failed.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import subprocess
import sys
import time
import traceback
import uuid

import httpx

FEED, SCANNER, OPS = "feed-tok", "scanner-tok", "ops-tok"
T1, T2 = "team-tok-1", "team-tok-2"
LIMIT = 1.0
PROBES = []
SLOWEST = [0.0, ""]


def probe(pid, reqs):
    def wrap(fn):
        PROBES.append((pid, reqs, fn))
        return fn
    return wrap


class Fail(AssertionError):
    pass


def check(cond, what):
    if not cond:
        raise Fail(what)


class Api:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.c = httpx.Client(base_url=self.base, timeout=10)

    def req(self, method, path, token=None, body=None, key="auto", raw=None, params=None,
            limit=LIMIT, headers=None):
        h = dict(headers or {})
        if token is not None:
            h["Authorization"] = f"Bearer {token}"
        if method == "POST" and key is not None and not path.startswith("/_test/"):
            h["Idempotency-Key"] = uuid.uuid4().hex if key == "auto" else key
        kw = {"headers": h, "params": params}
        if raw is not None:
            kw["content"] = raw
            h.setdefault("Content-Type", "application/json")
        elif body is not None:
            kw["json"] = body
        t = time.monotonic()
        r = self.c.request(method, path, **kw)
        dt = time.monotonic() - t
        if dt > SLOWEST[0]:
            SLOWEST[0], SLOWEST[1] = dt, f"{method} {path}"
        check(dt <= limit, f"{method} {path} took {dt:.3f}s > {limit}s (R11)")
        r.desc = f"{method} {path} params={params} body={body if raw is None else raw!r} -> {r.status_code} {r.text[:300]}"
        return r

    def get(self, path, token, **params):
        return self.req("GET", path, token, params=params or None)

    def post(self, path, token, body, key="auto", **kw):
        return self.req("POST", path, token, body, key=key, **kw)

    def reset(self, body):
        return self.req("POST", "/_test/reset", body=body, limit=10)


def ok(r, status):
    check(r.status_code == status, f"expected {status}: {r.desc}")
    try:
        return r.json() if r.content else None
    except ValueError:
        raise Fail(f"not JSON: {r.desc}")


def err(r, status, code):
    check(r.status_code == status, f"expected {status} {code}: {r.desc}")
    try:
        j = r.json()
    except ValueError:
        raise Fail(f"error body not JSON: {r.desc}")
    check(isinstance(j, dict) and set(j) == {"error"} and isinstance(j["error"], dict)
          and j["error"].get("code") == code and isinstance(j["error"].get("message"), str),
          f"error format/code, expected {code}: {r.desc} (R23)")


def fleet(extra_deps=(), windows1=(0,), crit=(3, 5, 1)):
    deps = [
        {"deployment_id": "d1", "team_id": "t1", "criticality": crit[0], "windows": list(windows1)},
        {"deployment_id": "d2", "team_id": "t2", "criticality": crit[1], "windows": [0, 3]},
        {"deployment_id": "d3", "team_id": "t1", "criticality": crit[2], "windows": list(range(7))},
    ] + list(extra_deps)
    return {"teams": [{"team_id": "t1", "token": T1}, {"team_id": "t2", "token": T2}],
            "deployments": deps, "feed_token": FEED, "scanner_token": SCANNER, "ops_token": OPS}


def rel(a, version, day=0, package="libz"):
    return a.post("/releases", FEED, {"package": package, "version": version, "day": day})


def adv(a, aid="A1", day=0, package="libz", ranges=None, severity=50, likelihood=100, **kw):
    body = {"advisory_id": aid, "package": package,
            "ranges": ranges if ranges is not None else [{"introduced": "1.0.0", "fixed": "1.2.0"}],
            "severity": severity, "likelihood": likelihood, "day": day, **kw}
    return a.post("/advisories", FEED, body)


def scan(a, dep, day, **running):
    pk = [{"package": p.replace("_", "-"), "version": v} for p, v in running.items()]
    return a.post(f"/deployments/{dep}/scans", SCANNER, {"day": day, "packages": pk})


def exposures(a, token=OPS, **params):
    rows, after = [], None
    for _ in range(1000):
        p = dict(params, limit=500)
        if after:
            p["after"] = after
        j = ok(a.get("/exposures", token, **p), 200)
        check(isinstance(j.get("exposures"), list) and isinstance(j.get("has_more"), bool),
              f"page shape {j}")
        rows += j["exposures"]
        if not j["has_more"]:
            return rows
        after = f"{rows[-1]['deployment_id']}/{rows[-1]['advisory_id']}"
    raise Fail("pagination never ends")


def summary(a):
    return ok(a.get("/summary", OPS), 200)


def base(a, **kw):
    ok(a.reset(fleet(**kw)), 204)


def libz(a):
    """libz 1.0.0,1.1.0,1.2.0 released day 0; A1 [1.0.0,1.2.0) sev 75; d1 runs 1.0.0 day 0."""
    base(a)
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        ok(rel(a, v), 201)
    ok(adv(a, severity=75), 201)
    ok(scan(a, "d1", 0, libz="1.0.0"), 200)


# ---------------------------------------------------------------- health / reset

@probe("H1", "R22")
def _(a):
    ok(a.req("GET", "/health"), 200)


@probe("RS1", "R28 R29 R30 R24 R25")
def _(a):
    libz(a)
    ok(rel(a, "1.3.0", day=4), 201)
    good = fleet()
    bad = []
    b = json.loads(json.dumps(good)); b["teams"].append({"team_id": "t1", "token": "x"}); bad.append(b)
    b = json.loads(json.dumps(good)); b["deployments"].append(dict(good["deployments"][0])); bad.append(b)
    b = json.loads(json.dumps(good)); b["teams"][1]["token"] = T1; bad.append(b)
    b = json.loads(json.dumps(good)); b["scanner_token"] = FEED; bad.append(b)
    b = json.loads(json.dumps(good)); b["ops_token"] = T2; bad.append(b)
    b = json.loads(json.dumps(good)); b["feed_token"] = ""; bad.append(b)
    b = json.loads(json.dumps(good)); b["teams"][0]["team_id"] = ""; bad.append(b)
    for c in (0, 6, "3", True, None):
        b = json.loads(json.dumps(good)); b["deployments"][0]["criticality"] = c; bad.append(b)
    for w in ([], [7], [-1], [1, 1], "0", [True], None):
        b = json.loads(json.dumps(good)); b["deployments"][0]["windows"] = w; bad.append(b)
    b = json.loads(json.dumps(good)); b["deployments"][0]["team_id"] = "t9"; bad.append(b)
    b = json.loads(json.dumps(good)); b["extra"] = 1; bad.append(b)
    b = json.loads(json.dumps(good)); b["teams"][0]["extra"] = 1; bad.append(b)
    b = json.loads(json.dumps(good)); b["deployments"][0]["extra"] = 1; bad.append(b)
    b = json.loads(json.dumps(good)); del b["ops_token"]; bad.append(b)
    b = json.loads(json.dumps(good)); del b["deployments"][0]["windows"]; bad.append(b)
    b = json.loads(json.dumps(good)); b["deployments"][0]["deployment_id"] = "bad id"; bad.append(b)
    for b in bad:
        err(a.reset(b), 422, "validation_failed")
    err(a.req("POST", "/_test/reset", raw="{not json", limit=10), 422, "validation_failed")
    # nothing changed: old state intact
    err(rel(a, "1.3.0", day=4), 409, "already_released")
    check(summary(a)["day"] == 4, "invalid reset changed the highest day")
    check(len(exposures(a)) == 1, "invalid reset changed exposures")
    # valid reset: day 0, nothing left
    base(a)
    s = summary(a)
    check(s == {**s, "day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0},
          f"summary after reset {s}")
    ok(rel(a, "1.0.0"), 201)
    err(a.get("/advisories/A1", OPS), 404, "not_found")
    ok(rel(a, "1.0.0", day=0, package="other"), 201)
    d = ok(a.get("/deployments/d1", OPS), 200)["deployment"]
    check(d["packages"] == [] and d["last_scan_day"] is None, f"deployment after reset {d}")


# ---------------------------------------------------------------- auth

@probe("AU1", "R31 R27 R23")
def _(a):
    base(a)
    err(a.req("GET", "/summary"), 401, "unauthenticated")
    err(a.get("/summary", "nope"), 401, "unauthenticated")
    err(a.req("GET", "/summary", headers={"Authorization": OPS}), 401, "unauthenticated")
    err(a.req("GET", "/summary", headers={"Authorization": f"Basic {OPS}"}), 401, "unauthenticated")
    # 401 before body/path checks
    err(a.post("/releases", None, {"bad": 1}), 401, "unauthenticated")
    err(a.post("/deployments/nope/scans", "nope", {}), 401, "unauthenticated")
    err(a.post("/plans", None, {"day": 0, "slots": 1}, key=None), 401, "unauthenticated")
    for path in ("/exposures", "/deployments/d1", "/advisories/A1"):
        err(a.req("GET", path), 401, "unauthenticated")
    ok(a.req("GET", "/health"), 200)


@probe("AU2", "R32 R27")
def _(a):
    libz(a)
    bad = {"x": 1}
    cases = [
        ("POST", "/releases", SCANNER), ("POST", "/releases", OPS), ("POST", "/releases", T1),
        ("POST", "/advisories", SCANNER), ("POST", "/advisories", OPS), ("POST", "/advisories", T1),
        ("POST", "/advisories/A1/exploited", OPS), ("POST", "/advisories/A1/exploited", SCANNER),
        ("POST", "/advisories/NOPE/exploited", T1),
        ("POST", "/deployments/d1/scans", FEED), ("POST", "/deployments/d1/scans", OPS),
        ("POST", "/deployments/d1/scans", T1), ("POST", "/deployments/nope/scans", FEED),
        ("POST", "/deployments/d1/changes", FEED), ("POST", "/deployments/d1/changes", T1),
        ("POST", "/deployments/d1/changes", SCANNER), ("POST", "/deployments/nope/changes", T1),
        ("POST", "/tokens", FEED), ("POST", "/tokens", SCANNER), ("POST", "/tokens", T1),
        ("POST", "/plans", FEED), ("POST", "/plans", SCANNER), ("POST", "/plans", T1),
        ("GET", "/summary", FEED), ("GET", "/summary", SCANNER), ("GET", "/summary", T1),
        ("GET", "/advisories/A1", FEED), ("GET", "/advisories/A1", SCANNER),
        ("GET", "/advisories/A1", T1), ("GET", "/advisories/NOPE", T1),
        ("GET", "/exposures", FEED), ("GET", "/exposures", SCANNER),
        ("GET", "/deployments/d1", FEED), ("GET", "/deployments/d1", SCANNER),
        ("GET", "/deployments/nope", FEED),
    ]
    for m, path, tok in cases:
        r = a.post(path, tok, bad) if m == "POST" else a.get(path, tok)
        err(r, 403, "forbidden")
    # nothing changed
    check(len(exposures(a)) == 1 and summary(a)["day"] == 0, "403 changed state")


@probe("AU3", "R33 R48 R49 R26 R6")
def _(a):
    libz(a)
    ok(scan(a, "d2", 0, libz="1.1.0"), 200)
    ok(a.get("/deployments/d1", T1), 200)
    ok(a.get("/deployments/d3", T1), 200)
    err(a.get("/deployments/d2", T1), 404, "not_found")
    err(a.get("/deployments/d1", T2), 404, "not_found")
    err(a.get("/deployments/nope", T1), 404, "not_found")
    err(a.get("/deployments/nope", OPS), 404, "not_found")
    t1 = exposures(a, T1)
    check([e["deployment_id"] for e in t1] == ["d1"], f"team t1 sees {t1}")
    t2 = exposures(a, T2)
    check([e["deployment_id"] for e in t2] == ["d2"], f"team t2 sees {t2}")
    err(a.get("/exposures", T1, deployment_id="d2"), 404, "not_found")
    err(a.get("/exposures", OPS, deployment_id="nope"), 404, "not_found")
    j = ok(a.get("/exposures", T1, deployment_id="d1"), 200)
    check([e["deployment_id"] for e in j["exposures"]] == ["d1"], f"filter {j}")
    check(len(exposures(a)) == 2, "ops sees all")


@probe("AU4", "R27 R26")
def _(a):
    """path ids before body; body before stale; stale before state."""
    libz(a)
    err(a.post("/deployments/nope/scans", SCANNER, {"junk": 1}), 404, "not_found")
    err(a.post("/deployments/nope/changes", OPS, {"junk": 1}), 404, "not_found")
    err(a.post("/advisories/NOPE/exploited", FEED, {"junk": 1}), 404, "not_found")
    err(a.get("/advisories/NOPE", OPS), 404, "not_found")
    ok(rel(a, "1.5.0", day=5), 201)
    err(rel(a, "01.0.0", day=3), 422, "validation_failed")          # body before stale
    err(rel(a, "1.0.0", day=3), 409, "stale_time")                   # stale before state
    err(adv(a, "A1", day=3), 409, "stale_time")
    err(scan(a, "d1", 3, libz="9.9.9"), 409, "stale_time")
    ok(a.post("/plans", OPS, {"day": 5, "slots": 0}), 201)
    err(a.post("/plans", OPS, {"day": 4, "slots": 0}), 409, "stale_time")
    err(a.post("/plans", OPS, {"day": 5, "slots": 0}), 409, "already_planned")
    err(a.post("/advisories/A1/exploited", FEED, {"day": 4}), 409, "stale_time")
    ok(a.post("/advisories/A1/exploited", FEED, {"day": 5}), 200)
    err(a.post("/advisories/A1/exploited", FEED, {"day": 4}), 409, "stale_time")
    err(a.post("/advisories/A1/exploited", FEED, {"day": 5}), 409, "already_exploited")


# ---------------------------------------------------------------- tokens

@probe("TK1", "R34 R35 R36 R58")
def _(a):
    base(a)
    j = ok(a.post("/tokens", OPS, {"team_id": "t1", "token": "t1-new", "day": 2}), 200)
    check(j.get("token", {}).get("team_id") == "t1" and j["token"].get("day") == 2
          and "t1-new" not in json.dumps(j), f"token answer {j}")
    err(a.get("/deployments/d1", T1), 401, "unauthenticated")
    ok(a.get("/deployments/d1", "t1-new"), 200)
    err(a.get("/deployments/d2", "t1-new"), 404, "not_found")
    j = ok(a.post("/tokens", OPS, {"role": "feed", "token": "feed-2", "day": 2}), 200)
    check("feed-2" not in json.dumps(j), f"answer repeats token {j}")
    err(rel(a, "1.0.0", day=2), 401, "unauthenticated")
    ok(a.post("/releases", "feed-2", {"package": "libz", "version": "1.0.0", "day": 2}), 201)
    ok(a.post("/tokens", OPS, {"role": "scanner", "token": "scan-2", "day": 2}), 200)
    err(a.post("/deployments/d1/scans", SCANNER, {"day": 2, "packages": []}), 401, "unauthenticated")
    ok(a.post("/deployments/d1/scans", "scan-2", {"day": 2, "packages": []}), 200)
    # token_taken: current, held-before, own current, ops token
    for tok in (T2, T1, FEED, "feed-2", OPS, "t1-new", SCANNER, "scan-2"):
        err(a.post("/tokens", OPS, {"team_id": "t2", "token": tok, "day": 2}), 409, "token_taken")
    err(a.post("/tokens", OPS, {"role": "feed", "token": "t1-new", "day": 2}), 409, "token_taken")
    err(a.post("/tokens", OPS, {"team_id": "t9", "token": "fresh", "day": 2}), 404, "not_found")
    for body in ({"role": "feed", "team_id": "t1", "token": "z1", "day": 2},
                 {"token": "z2", "day": 2}, {"role": "ops", "token": "z3", "day": 2},
                 {"role": "team", "token": "z4", "day": 2},
                 {"role": "feed", "token": "z5"}, {"role": "feed", "day": 2},
                 {"role": "feed", "token": 5, "day": 2},
                 {"role": "feed", "token": "z6", "day": 2, "extra": 1},
                 {"team_id": 1, "token": "z7", "day": 2},
                 {"role": "feed", "token": "", "day": 2}):
        err(a.post("/tokens", OPS, body), 422, "validation_failed")
    err(a.post("/tokens", OPS, {"team_id": "t2", "token": "fresh", "day": 1}), 409, "stale_time")


# ---------------------------------------------------------------- validation

VERSIONS_BAD = ["01.0.0", "1.00.0", "1.0.01", "1.0", "1.0.0.0", "1.0.0-rc1", " 1.0.0", "1.0.0 ",
                "1.0.0\n", "1234567890.0.0", "a.b.c", "", "1..0", "+1.0.0", "-1.0.0",
                "\u0661.0.0", "1.0.0+b", "v1.0.0", "１.0.0"]
NAMES_BAD = ["LibZ", "-abc", "a" * 65, "", "lib_z", "lib z", "lib.z", "libé"]
IDS_BAD = ["a" * 65, "", "a b", "a/b", "a?b", "é"]


@probe("V1", "R17 R20 R24 R25 R13 R37")
def _(a):
    base(a)
    for v in VERSIONS_BAD + [1, None, ["1.0.0"], 1.0]:
        err(rel(a, v), 422, "validation_failed")
    for n in NAMES_BAD + [5, None]:
        err(rel(a, "1.0.0", package=n), 422, "validation_failed")
    for d in (-1, "1", True, 1.5, None):
        err(a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": d}), 422,
            "validation_failed")
    err(a.post("/releases", FEED, {"package": "libz", "version": "1.0.0"}), 422, "validation_failed")
    err(a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0, "x": 1}), 422,
        "validation_failed")
    err(a.post("/releases", FEED, None, raw="[]"), 422, "validation_failed")
    err(a.post("/releases", FEED, None, raw="{bad"), 422, "validation_failed")
    err(a.post("/releases", FEED, None, raw=""), 422, "validation_failed")
    check(summary(a)["day"] == 0, "rejected requests changed day")
    # valid edges
    j = ok(rel(a, "0.0.0"), 201)
    check(j == {"release": {"package": "libz", "version": "0.0.0", "day": 0}}, f"release echo {j}")
    ok(rel(a, "999999999.999999999.999999999"), 201)
    ok(rel(a, "1.0.0", package="a"), 201)
    ok(rel(a, "1.0.0", package="0" + "-" * 63), 201)
    ok(rel(a, "1.0.0", package="z" * 64), 201)
    err(rel(a, "1.0.0", package="a"), 409, "already_released")
    ok(rel(a, "1.0.0", package="b"), 201)


@probe("V2", "R19 R20 R24 R25 R38 R39 R40 R41")
def _(a):
    base(a)
    r = {"introduced": "1.0.0", "fixed": "1.2.0"}
    bads = [dict(ranges=[]), dict(ranges=[r] * 11), dict(ranges=None), dict(ranges=r),
            dict(ranges=[{"introduced": "1.2.0", "fixed": "1.2.0"}]),
            dict(ranges=[{"introduced": "1.10.0", "fixed": "1.9.0"}]),
            dict(ranges=[{"introduced": "1.0.0"}]), dict(ranges=[{"fixed": "1.0.0"}]),
            dict(ranges=[{"introduced": "1.0.0", "fixed": "1.2.0", "x": 1}]),
            dict(ranges=[{"introduced": "1.0", "fixed": None}]),
            dict(severity=-1), dict(severity=101), dict(severity="5"), dict(severity=True),
            dict(severity=50.5), dict(likelihood=-1), dict(likelihood=1001), dict(likelihood=None),
            dict(extra=1)]
    for kw in bads:
        err(adv(a, "A1", **kw), 422, "validation_failed")
    for aid in IDS_BAD + [5]:
        err(adv(a, aid), 422, "validation_failed")
    err(adv(a, "A1", package="Bad"), 422, "validation_failed")
    err(a.post("/advisories", FEED, {"advisory_id": "A1", "package": "libz", "ranges": [r],
                                     "severity": 1, "day": 0}), 422, "validation_failed")
    # valid edges; package need not be released
    j = ok(adv(a, "A:1.b_c-d", ranges=[{"introduced": None, "fixed": None}], severity=0,
               likelihood=0), 201)
    want = {"advisory_id": "A:1.b_c-d", "package": "libz",
            "ranges": [{"introduced": None, "fixed": None}], "severity": 0, "likelihood": 0,
            "published_day": 0, "exploited_day": None}
    check(j == {"advisory": want}, f"advisory echo {j}")
    check(ok(a.get("/advisories/A:1.b_c-d", OPS), 200) == {"advisory": want}, "GET advisory")
    ok(adv(a, "A2", ranges=[r] * 10, severity=100, likelihood=1000), 201)
    ok(adv(a, "B" * 64), 201)
    err(adv(a, "A2"), 409, "already_exists")
    err(adv(a, "A2", package="other", severity=3), 409, "already_exists")
    f = ok(a.post("/advisories/A2/exploited", FEED, {"day": 3}), 200)
    check(f["advisory"]["exploited_day"] == 3 and f["advisory"]["published_day"] == 0
          and f["advisory"]["advisory_id"] == "A2", f"exploited answer {f}")
    check(ok(a.get("/advisories/A2", OPS), 200)["advisory"]["exploited_day"] == 3, "GET after flag")
    for body in ({}, {"day": -1}, {"day": "3"}, {"day": 3, "x": 1}):
        err(a.post("/advisories/A1/exploited", FEED, body), 422, "validation_failed")
    err(a.post("/advisories/NOPE/exploited", FEED, {"day": 3}), 404, "not_found")


@probe("V3", "R42 R24 R25 R43 R21")
def _(a):
    base(a)
    for p, v in (("libz", "1.0.0"), ("lib-b", "2.0.0"), ("lib10", "1.0.0"), ("lib9", "1.0.0"),
                 ("liba", "1.0.0")):
        ok(rel(a, v, package=p), 201)
    def sc(packages, day=1, dep="d1"):
        return a.post(f"/deployments/{dep}/scans", SCANNER, {"day": day, "packages": packages})
    err(sc([{"package": "libz", "version": "1.0.0"}] * 2), 422, "validation_failed")
    err(sc([{"package": "libz", "version": "1.0.0"}, {"package": "libz", "version": "2.0.0"}]),
        422, "validation_failed")
    for bad in (None, "x", {"libz": "1.0.0"}, [{"package": "libz"}], [{"version": "1.0.0"}],
                [{"package": "libz", "version": "1.0.0", "x": 1}],
                [{"package": "libz", "version": "1.0"}], [{"package": "Libz", "version": "1.0.0"}]):
        err(sc(bad), 422, "validation_failed")
    err(a.post("/deployments/d1/scans", SCANNER, {"packages": []}), 422, "validation_failed")
    err(a.post("/deployments/d1/scans", SCANNER, {"day": 1, "packages": [], "x": 1}), 422,
        "validation_failed")
    err(sc([{"package": "libz", "version": "1.0.1"}]), 409, "unknown_release")
    err(sc([{"package": "nope", "version": "1.0.0"}]), 409, "unknown_release")
    err(sc([{"package": "libz", "version": "1.0.0"}, {"package": "nope", "version": "1.0.0"}]),
        409, "unknown_release")
    d = ok(a.get("/deployments/d1", OPS), 200)["deployment"]
    check(d == {**d, "deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0],
                "packages": [], "last_scan_day": None}, f"deployment before scan {d}")
    pk = [{"package": p, "version": v} for p, v in (("libz", "1.0.0"), ("liba", "1.0.0"),
                                                    ("lib9", "1.0.0"), ("lib-b", "2.0.0"),
                                                    ("lib10", "1.0.0"))]
    j = ok(sc(pk, day=2), 200)
    order = ["lib-b", "lib10", "lib9", "liba", "libz"]
    check([p["package"] for p in j["deployment"]["packages"]] == order, f"scan answer order {j}")
    d = ok(a.get("/deployments/d1", T1), 200)["deployment"]
    check([p["package"] for p in d["packages"]] == order and d["last_scan_day"] == 2,
          f"packages not in package order {d}")
    j = ok(sc([], day=3), 200)
    d = ok(a.get("/deployments/d1", OPS), 200)["deployment"]
    check(d["packages"] == [] and d["last_scan_day"] == 3, f"empty scan {d}")


@probe("V4", "R44 R45 R24 R25 R26")
def _(a):
    base(a)
    ch = lambda body, dep="d1": a.post(f"/deployments/{dep}/changes", OPS, body)
    for body in ({"day": 1}, {"day": 1, "criticality": 0}, {"day": 1, "criticality": 6},
                 {"day": 1, "criticality": True}, {"day": 1, "criticality": "3"},
                 {"day": 1, "windows": []}, {"day": 1, "windows": [7]}, {"day": 1, "windows": [-1]},
                 {"day": 1, "windows": [1, 1]}, {"day": 1, "windows": "1"},
                 {"day": 1, "windows": None}, {"day": 1, "criticality": None},
                 {"day": 1, "criticality": 2, "x": 1}, {"criticality": 2},
                 {"day": 1, "criticality": 2, "team_id": "t2"}):
        err(ch(body), 422, "validation_failed")
    err(ch({"day": 1, "criticality": 2}, dep="nope"), 404, "not_found")
    j = ok(ch({"day": 2, "criticality": 5}), 200)["deployment"]
    check(j["criticality"] == 5 and j["windows"] == [0] and j["deployment_id"] == "d1", f"{j}")
    j = ok(ch({"day": 2, "windows": [1, 4]}), 200)["deployment"]
    check(j["criticality"] == 5 and j["windows"] == [1, 4], f"{j}")
    j = ok(ch({"day": 3, "criticality": 1, "windows": [6]}), 200)["deployment"]
    d = ok(a.get("/deployments/d1", OPS), 200)["deployment"]
    check(d["criticality"] == 1 and d["windows"] == [6] and d["team_id"] == "t1", f"{d}")


# ---------------------------------------------------------------- exposures

@probe("E1", "R46 R47 R2")
def _(a):
    base(a)
    ok(rel(a, "1.0.0"), 201)
    bands = [(100, 7), (90, 7), (89, 30), (70, 30), (69, 90), (40, 90), (39, 180), (0, 180)]
    for i, (sev, _) in enumerate(bands):
        ok(adv(a, f"A{i}", day=0, severity=sev, ranges=[{"introduced": None, "fixed": None}]), 201)
    ok(scan(a, "d1", 4, libz="1.0.0"), 200)
    rows = exposures(a)
    check(len(rows) == len(bands), f"expected {len(bands)} exposures: {rows}")
    for i, (sev, days) in enumerate(bands):
        e = rows[i]
        want = {"deployment_id": "d1", "advisory_id": f"A{i}", "package": "libz",
                "version": "1.0.0", "opened_day": 4, "fix_by": 4 + days, "exploited": False,
                "overdue": False}
        check({k: e.get(k) for k in want} == want, f"exposure {e} want {want}")


@probe("E2", "R46 R5 R47")
def _(a):
    """opened by publication; close and reopen is new; staying in range keeps opened_day."""
    base(a)
    for v in ("1.0.0", "1.1.0", "1.5.0", "2.0.0"):
        ok(rel(a, v), 201)
    ok(scan(a, "d1", 2, libz="1.0.0"), 200)
    ok(adv(a, "A1", day=4, severity=75, ranges=[{"introduced": "1.0.0", "fixed": "2.0.0"}]), 201)
    e = exposures(a)
    check(len(e) == 1 and e[0]["opened_day"] == 4 and e[0]["fix_by"] == 34, f"publication {e}")
    ok(scan(a, "d1", 6, libz="1.1.0"), 200)
    e = exposures(a)
    check(len(e) == 1 and e[0]["opened_day"] == 4 and e[0]["fix_by"] == 34
          and e[0]["version"] == "1.1.0", f"in-range move must keep the exposure {e}")
    ok(scan(a, "d1", 8, libz="2.0.0"), 200)
    check(exposures(a) == [], "closed")
    ok(scan(a, "d1", 10, libz="1.5.0"), 200)
    e = exposures(a)
    check(len(e) == 1 and e[0]["opened_day"] == 10 and e[0]["fix_by"] == 40, f"reopen {e}")
    ok(scan(a, "d1", 11), 200)
    check(exposures(a) == [], "empty scan closes")
    ok(scan(a, "d1", 11, libz="1.0.0"), 200)
    e = exposures(a)
    check(len(e) == 1 and e[0]["opened_day"] == 11, f"same-day reopen {e}")


@probe("E3", "R18 R19 R2")
def _(a):
    base(a)
    for v in ("1.2.0", "1.3.0", "1.9.0", "1.9.5", "1.10.0", "2.0.0", "10.0.0", "9.0.0"):
        ok(rel(a, v), 201)
    ok(adv(a, "A1", ranges=[{"introduced": "1.2.0", "fixed": "1.10.0"}]), 201)
    ok(adv(a, "A2", ranges=[{"introduced": None, "fixed": "1.3.0"},
                            {"introduced": "9.0.0", "fixed": "10.0.0"}]), 201)
    ok(adv(a, "A3", ranges=[{"introduced": "1.10.0", "fixed": None}]), 201)
    cases = {"1.2.0": {"A1", "A2"}, "1.3.0": {"A1"}, "1.9.5": {"A1"}, "1.10.0": {"A3"},
             "9.0.0": {"A2", "A3"}, "10.0.0": {"A3"}, "2.0.0": {"A3"}}
    for day, (v, want) in enumerate(cases.items(), start=1):
        ok(scan(a, "d1", day, libz=v), 200)
        got = {e["advisory_id"] for e in exposures(a)}
        check(got == want, f"running {v}: exposed to {sorted(got)}, expected {sorted(want)}")


@probe("E4", "R47 R53 R52")
def _(a):
    """overdue boundary, exploited flag, summary weights, criticality change."""
    base(a)
    ok(rel(a, "1.0.0"), 201)
    ok(adv(a, "A1", severity=95, ranges=[{"introduced": None, "fixed": None}]), 201)   # fix_by 7
    ok(adv(a, "A2", severity=50, ranges=[{"introduced": None, "fixed": None}]), 201)   # fix_by 90
    ok(scan(a, "d1", 0, libz="1.0.0"), 200)     # crit 3
    ok(scan(a, "d2", 0, libz="1.0.0"), 200)     # crit 5
    s = summary(a)
    check(s == {**s, "day": 0, "open_exposures": 4, "overdue": 0, "exploited_open": 0,
                "risk": 3 * 95 + 3 * 50 + 5 * 95 + 5 * 50}, f"summary day 0 {s}")
    ok(rel(a, "1.0.1", day=7), 201)
    check(all(not e["overdue"] for e in exposures(a)), "overdue on fix_by day itself")
    ok(a.post("/advisories/A2/exploited", FEED, {"day": 8}), 200)
    e = {(x["deployment_id"], x["advisory_id"]): x for x in exposures(a)}
    check(e[("d1", "A1")]["overdue"] and not e[("d1", "A2")]["overdue"], f"overdue day 8 {e}")
    check(e[("d1", "A2")]["exploited"] and not e[("d1", "A1")]["exploited"], f"exploited {e}")
    s = summary(a)
    want = 3 * 95 * 5 + 3 * 50 * 10 + 5 * 95 * 5 + 5 * 50 * 10
    check(s == {**s, "day": 8, "open_exposures": 4, "overdue": 2, "exploited_open": 2,
                "risk": want}, f"summary day 8 {s} want risk {want}")
    ok(a.post("/deployments/d1/changes", OPS, {"day": 9, "criticality": 1}), 200)
    s = summary(a)
    want = 1 * 95 * 5 + 1 * 50 * 10 + 5 * 95 * 5 + 5 * 50 * 10
    check(s["risk"] == want and s["day"] == 9, f"summary after change {s} want {want}")
    e2 = {(x["deployment_id"], x["advisory_id"]): x["fix_by"] for x in exposures(a)}
    check(e2[("d1", "A1")] == 7 and e2[("d1", "A2")] == 90, f"change moved fix_by {e2}")


@probe("E5", "R48 R49 R21")
def _(a):
    deps = [{"deployment_id": d, "team_id": "t2", "criticality": 2, "windows": [0]}
            for d in ("D1", "a1", "d10", "Z_9")]
    base(a, extra_deps=deps)
    ok(rel(a, "1.0.0"), 201)
    advs = ["A10", "A2", "B1", "a1", "A:1", "A.1"]
    for x in advs:
        ok(adv(a, x, ranges=[{"introduced": None, "fixed": None}]), 201)
    for d in ("d2", "a1", "D1", "d10", "Z_9", "d1"):
        ok(scan(a, d, 0, libz="1.0.0"), 200)
    want = sorted((d, x) for d in ("d2", "a1", "D1", "d10", "Z_9", "d1") for x in advs)
    got = [(e["deployment_id"], e["advisory_id"]) for e in exposures(a)]
    check(got == want, f"order {got[:8]}... want {want[:8]}...")
    # limit=1 walk
    walk, after = [], None
    for _ in range(100):
        p = {"limit": 1, **({"after": after} if after else {})}
        j = ok(a.get("/exposures", OPS, **p), 200)
        check(len(j["exposures"]) <= 1, f"limit 1 gave {len(j['exposures'])}")
        walk += [(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]]
        if not j["has_more"]:
            break
        after = "/".join(walk[-1])
    check(walk == want, f"limit=1 walk {walk}")
    j = ok(a.get("/exposures", OPS, after="d10/Zzz"), 200)
    check([(e["deployment_id"], e["advisory_id"]) for e in j["exposures"]]
          == [w for w in want if w > ("d10", "Zzz")], f"after non-existing pair {j}")
    j = ok(a.get("/exposures", OPS, after="d2/a1"), 200)
    check(j["exposures"] == [] and j["has_more"] is False, f"after last {j}")
    j = ok(a.get("/exposures", OPS, deployment_id="d10", limit=2), 200)
    check([e["advisory_id"] for e in j["exposures"]] == sorted(advs)[:2] and j["has_more"], f"{j}")
    ok(a.get("/exposures", OPS, limit=500), 200)
    for p in ({"limit": 0}, {"limit": 501}, {"limit": "x"}, {"limit": -1}, {"limit": "1.5"},
              {"after": "x"}, {"after": "a/b/c"}, {"after": "/x"}, {"after": "x/"},
              {"after": "a b/c"}, {"after": ""}):
        err(a.get("/exposures", OPS, **p), 422, "validation_failed")


@probe("E6", "R49")
def _(a):
    base(a)
    ok(rel(a, "1.0.0"), 201)
    for i in range(120):
        ok(adv(a, f"A{i:03}", ranges=[{"introduced": None, "fixed": None}]), 201)
    ok(scan(a, "d1", 0, libz="1.0.0"), 200)
    j = ok(a.get("/exposures", OPS), 200)
    check(len(j["exposures"]) == 100 and j["has_more"] is True, f"default limit: {len(j['exposures'])} {j['has_more']}")
    j2 = ok(a.get("/exposures", OPS, after="d1/A099"), 200)
    check(len(j2["exposures"]) == 20 and j2["has_more"] is False
          and j2["exposures"][0]["advisory_id"] == "A100", "second page")
    j = ok(a.get("/exposures", OPS, limit=120), 200)
    check(len(j["exposures"]) == 120 and j["has_more"] is False, "limit 120 exact")


# ---------------------------------------------------------------- stale / day

@probe("D1", "R14 R15 R13")
def _(a):
    libz(a)
    ok(rel(a, "1.3.0", day=5), 201)
    check(summary(a)["day"] == 5, "day 5")
    ok(rel(a, "1.4.0", day=5), 201)                  # equal day fine
    err(rel(a, "1.5.0", day=4), 409, "stale_time")
    ok(rel(a, "1.5.0", day=5), 201)                  # stale changed nothing
    # failures with a later day do not raise the highest day
    err(rel(a, "1.5.0", day=10), 409, "already_released")
    err(rel(a, "01.5.0", day=20), 422, "validation_failed")
    err(a.post("/releases", SCANNER, {"package": "libz", "version": "9.0.0", "day": 30}), 403, "forbidden")
    err(a.post("/advisories/NOPE/exploited", FEED, {"day": 40}), 404, "not_found")
    err(scan(a, "d1", 50, libz="7.7.7"), 409, "unknown_release")
    err(a.post("/tokens", OPS, {"team_id": "t1", "token": FEED, "day": 60}), 409, "token_taken")
    err(adv(a, "A1", day=70), 409, "already_exists")
    check(summary(a)["day"] == 5, "a refused request raised the highest day")
    ok(rel(a, "1.6.0", day=6), 201)
    ok(a.post("/tokens", OPS, {"team_id": "t1", "token": "nt", "day": 8}), 200)
    err(rel(a, "1.7.0", day=7), 409, "stale_time")
    ok(a.post("/deployments/d1/changes", OPS, {"day": 9, "criticality": 2}), 200)
    err(a.post("/tokens", OPS, {"team_id": "t1", "token": "nt2", "day": 8}), 409, "stale_time")
    ok(a.post("/plans", OPS, {"day": 12, "slots": 0}), 201)
    err(a.post("/deployments/d1/changes", OPS, {"day": 11, "criticality": 2}), 409, "stale_time")
    check(summary(a)["day"] == 12, "plan raised day")


# ---------------------------------------------------------------- plans

def plan(a, day, slots, key="auto"):
    return a.post("/plans", OPS, {"day": day, "slots": slots}, key=key)


@probe("P1", "R50 R3 R51 R1 R18")
def _(a):
    libz(a)
    j = ok(plan(a, 0, 1), 201)
    p = j.get("plan", {})
    up = p.get("upgrades")
    # spec-only: exactly one upgrade (rule 4: slots 1, a closing upgrade exists), d1 libz to a
    # released version newer than 1.0.0 (rule 3); which one is the planner's decision.
    check(p.get("day") == 0 and p.get("slots") == 1 and isinstance(up, list) and len(up) == 1
          and up[0].get("deployment_id") == "d1" and up[0].get("package") == "libz"
          and up[0].get("version") in ("1.1.0", "1.2.0"), f"plan {j}")
    err(plan(a, 0, 1), 409, "already_planned")
    err(plan(a, 0, 5), 409, "already_planned")
    # plan changes nothing that runs
    d = ok(a.get("/deployments/d1", OPS), 200)["deployment"]
    check(d["packages"] == [{"package": "libz", "version": "1.0.0"}], f"plan changed run {d}")
    check(len(exposures(a)) == 1, "plan closed an exposure without a scan")
    for body in ({"day": 1, "slots": -1}, {"day": 1, "slots": 1001}, {"day": 1, "slots": "1"},
                 {"day": 1}, {"slots": 1}, {"day": 1, "slots": 1, "x": 1},
                 {"day": 1, "slots": True}, {"day": 1, "slots": 1.0}):
        err(a.post("/plans", OPS, body), 422, "validation_failed")
    j = ok(plan(a, 1, 0), 201)
    check(j["plan"]["upgrades"] == [] and j["plan"]["slots"] == 0, f"slots 0 {j}")
    ok(plan(a, 2, 1000), 201)


@probe("P2", "R3 R4 R16 R18 R45")
def _(a):
    """windows, string-order trap, rule 4 with plenty of slots, changes of windows."""
    base(a)
    for v in ("1.9.0", "1.10.0", "1.8.0"):
        ok(rel(a, v), 201)
    for v in ("2.0.0", "2.1.0"):
        ok(rel(a, v, package="libq"), 201)
    ok(adv(a, "A1", ranges=[{"introduced": None, "fixed": "1.10.0"}], severity=60), 201)
    ok(adv(a, "A2", package="libq", ranges=[{"introduced": None, "fixed": "2.1.0"}], severity=80), 201)
    for d in ("d1", "d2", "d3"):
        ok(scan(a, d, 1, libz="1.9.0", libq="2.0.0"), 200)
    # day 1: only d3 (all days) is in windows (d1 [0], d2 [0,3])
    up = ok(plan(a, 1, 10), 201)["plan"]["upgrades"]
    got = sorted((u["deployment_id"], u["package"], u["version"]) for u in up)
    check(got == [("d3", "libq", "2.1.0"), ("d3", "libz", "1.10.0")], f"day 1 plan {got}")
    # day 3: d2 and d3
    up = ok(plan(a, 3, 10), 201)["plan"]["upgrades"]
    got = sorted((u["deployment_id"], u["package"], u["version"]) for u in up)
    check(got == [("d2", "libq", "2.1.0"), ("d2", "libz", "1.10.0"),
                  ("d3", "libq", "2.1.0"), ("d3", "libz", "1.10.0")], f"day 3 plan {got}")
    # change d1 windows to [4] on day 4: d1 now planned on day 4, d2 not
    ok(a.post("/deployments/d1/changes", OPS, {"day": 4, "windows": [4]}), 200)
    up = ok(plan(a, 4, 10), 201)["plan"]["upgrades"]
    got = sorted((u["deployment_id"], u["package"]) for u in up)
    check(got == [("d1", "libq"), ("d1", "libz"), ("d3", "libq"), ("d3", "libz")], f"day 4 {got}")
    # day 7 (mod 7 = 0): d2 in windows, d1 no longer
    up = ok(plan(a, 7, 2), 201)["plan"]["upgrades"]
    check(len(up) == 2 and all(u["deployment_id"] in ("d2", "d3") for u in up), f"day 7 {up}")
    check(len({(u["deployment_id"], u["package"]) for u in up}) == 2, "duplicate pair")


@probe("P3", "R3 R4")
def _(a):
    """no closing release => may leave slots; one upgrade per pair; only packages it runs."""
    base(a)
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        ok(rel(a, v), 201)
    ok(rel(a, "5.0.0", package="libx"), 201)
    ok(adv(a, "A1", ranges=[{"introduced": "1.0.0", "fixed": "1.3.0"}]), 201)   # fix unreleased
    ok(adv(a, "A2", ranges=[{"introduced": "1.0.0", "fixed": "1.1.0"}]), 201)
    ok(adv(a, "A3", ranges=[{"introduced": "1.0.0", "fixed": "1.2.0"}]), 201)
    ok(adv(a, "AX", package="libx", ranges=[{"introduced": None, "fixed": None}]), 201)
    ok(scan(a, "d3", 0, libz="1.0.0"), 200)
    up = ok(plan(a, 0, 50), 201)["plan"]["upgrades"]
    check(len(up) == 1 and up[0]["deployment_id"] == "d3" and up[0]["package"] == "libz"
          and up[0]["version"] in ("1.1.0", "1.2.0"), f"plan {up}")
    for u in up:
        check(set(u) >= {"deployment_id", "package", "version"}, f"upgrade fields {u}")


@probe("P4", "R3 R4")
def _(a):
    """slots binding: exactly `slots` upgrades when more closable pairs exist."""
    deps = [{"deployment_id": f"x{i:02}", "team_id": "t1", "criticality": 1 + i % 5,
             "windows": [0]} for i in range(12)]
    base(a, extra_deps=deps)
    ok(rel(a, "1.0.0"), 201)
    ok(rel(a, "1.1.0"), 201)
    ok(adv(a, "A1", ranges=[{"introduced": "1.0.0", "fixed": "1.1.0"}], severity=70), 201)
    for d in deps:
        ok(scan(a, d["deployment_id"], 0, libz="1.0.0"), 200)
    for day, slots in ((0, 5), (7, 12), (14, 30)):
        up = ok(plan(a, day, slots), 201)["plan"]["upgrades"]
        check(len(up) == min(slots, 12), f"day {day} slots {slots}: {len(up)} upgrades")
        check(all(u["version"] == "1.1.0" for u in up), f"targets {up}")


# ---------------------------------------------------------------- idempotency

@probe("I1", "R55")
def _(a):
    base(a)
    body = {"package": "libz", "version": "1.0.0", "day": 0}
    err(a.post("/releases", FEED, body, key=None), 422, "validation_failed")
    err(a.post("/releases", FEED, body, key=""), 422, "validation_failed")
    err(a.post("/releases", FEED, body, key="k" * 201), 422, "validation_failed")
    for path, tok, b in (("/plans", OPS, {"day": 0, "slots": 0}),
                         ("/deployments/d1/scans", SCANNER, {"day": 0, "packages": []}),
                         ("/deployments/d1/changes", OPS, {"day": 0, "criticality": 2}),
                         ("/tokens", OPS, {"team_id": "t1", "token": "q", "day": 0}),
                         ("/advisories", FEED, {"advisory_id": "A1", "package": "libz",
                          "ranges": [{"introduced": None, "fixed": None}], "severity": 1,
                          "likelihood": 1, "day": 0}),
                         ("/advisories/A1/exploited", FEED, {"day": 0})):
        if path == "/advisories/A1/exploited":
            ok(a.post("/advisories", FEED, {"advisory_id": "A1", "package": "libz",
               "ranges": [{"introduced": None, "fixed": None}], "severity": 1,
               "likelihood": 1, "day": 0}), 201)
        err(a.post(path, tok, b, key=None), 422, "validation_failed")
    ok(a.post("/releases", FEED, body, key="k" * 200), 201)
    ok(a.post("/releases", FEED, {**body, "version": "1.0.1"}, key="x"), 201)


@probe("I2", "R56 R57 R59 R1")
def _(a):
    base(a)
    r1 = a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0}, key="k1")
    ok(r1, 201)
    r1b = a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0}, key="k1")
    check(r1b.status_code == 201 and r1b.json() == r1.json(), f"replay: {r1b.desc}")
    r2 = a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0}, key="k2")
    err(r2, 409, "already_released")
    r2b = a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0}, key="k2")
    check(r2b.status_code == 409 and r2b.json() == r2.json(), f"refusal replay: {r2b.desc}")
    err(a.post("/releases", FEED, {"package": "libz", "version": "1.0.1", "day": 0}, key="k1"),
        409, "idempotency_key_reuse")
    err(a.post("/advisories", FEED, {"advisory_id": "A1", "package": "libz", "ranges": [
        {"introduced": None, "fixed": None}], "severity": 1, "likelihood": 1, "day": 0}, key="k1"),
        409, "idempotency_key_reuse")
    # repeat before stale
    ok(rel(a, "1.1.0", day=5), 201)
    r1c = a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0}, key="k1")
    check(r1c.status_code == 201 and r1c.json() == r1.json(), f"replay after day moved: {r1c.desc}")
    # stale refusal stored and replayed; reuse beats stale
    r3 = a.post("/releases", FEED, {"package": "libz", "version": "3.0.0", "day": 1}, key="k3")
    err(r3, 409, "stale_time")
    r3b = a.post("/releases", FEED, {"package": "libz", "version": "3.0.0", "day": 1}, key="k3")
    check(r3b.status_code == 409 and r3b.json() == r3.json(), f"stale replay {r3b.desc}")
    err(a.post("/releases", FEED, {"package": "libz", "version": "1.0.2", "day": 2}, key="k1"),
        409, "idempotency_key_reuse")
    # a stored stale refusal stays a refusal even when it would now succeed? (day still 5: n/a)
    # scans: replaying an older scan must not change what runs
    ok(rel(a, "2.0.0", day=5), 201)
    s1 = a.post("/deployments/d1/scans", SCANNER,
                {"day": 5, "packages": [{"package": "libz", "version": "1.0.0"}]}, key="s1")
    ok(s1, 200)
    ok(a.post("/deployments/d1/scans", SCANNER,
              {"day": 6, "packages": [{"package": "libz", "version": "2.0.0"}]}, key="s2"), 200)
    s1b = a.post("/deployments/d1/scans", SCANNER,
                 {"day": 5, "packages": [{"package": "libz", "version": "1.0.0"}]}, key="s1")
    check(s1b.status_code == 200 and s1b.json() == s1.json(), f"scan replay {s1b.desc}")
    d = ok(a.get("/deployments/d1", OPS), 200)["deployment"]
    check(d["packages"] == [{"package": "libz", "version": "2.0.0"}] and d["last_scan_day"] == 6,
          f"scan replay changed what runs {d}")
    # plan replay returns the first plan, no second plan
    p1 = plan(a, 7, 3, key="p1")
    ok(p1, 201)
    p1b = plan(a, 7, 3, key="p1")
    check(p1b.status_code == 201 and p1b.json() == p1.json(), f"plan replay {p1b.desc}")
    err(plan(a, 7, 3, key="p2"), 409, "already_planned")
    err(plan(a, 7, 4, key="p1"), 409, "idempotency_key_reuse")
    # advisory replay: no second advisory; changes replay
    a1 = adv(a, "A9", day=7)
    ok(a1, 201)
    c1 = a.post("/deployments/d1/changes", OPS, {"day": 7, "criticality": 4}, key="c1")
    ok(c1, 200)
    ok(a.post("/deployments/d1/changes", OPS, {"day": 7, "criticality": 2}, key="c2"), 200)
    c1b = a.post("/deployments/d1/changes", OPS, {"day": 7, "criticality": 4}, key="c1")
    check(c1b.status_code == 200 and c1b.json() == c1.json(), f"change replay {c1b.desc}")
    check(ok(a.get("/deployments/d1", OPS), 200)["deployment"]["criticality"] == 2,
          "change replay re-applied")
    f1 = a.post("/advisories/A9/exploited", FEED, {"day": 7}, key="f1")
    ok(f1, 200)
    f1b = a.post("/advisories/A9/exploited", FEED, {"day": 7}, key="f1")
    check(f1b.status_code == 200 and f1b.json() == f1.json(), f"flag replay {f1b.desc}")


@probe("I3", "R58 R36")
def _(a):
    base(a)
    ok(rel(a, "1.0.0"), 201)
    # same key used by different callers on different paths: independent
    ok(a.post("/releases", FEED, {"package": "libz", "version": "1.1.0", "day": 0}, key="same"), 201)
    ok(a.post("/deployments/d1/scans", SCANNER, {"day": 0, "packages": []}, key="same"), 200)
    ok(a.post("/plans", OPS, {"day": 0, "slots": 0}, key="same"), 201)
    t = a.post("/tokens", OPS, {"role": "feed", "token": "feed-new", "day": 0}, key="tk")
    ok(t, 200)
    tb = a.post("/tokens", OPS, {"role": "feed", "token": "feed-new", "day": 0}, key="tk")
    check(tb.status_code == 200 and tb.json() == t.json(), f"token replay {tb.desc}")
    r = a.post("/releases", "feed-new", {"package": "libz", "version": "1.1.0", "day": 0}, key="same")
    check(r.status_code == 201 and r.json() == {"release": {"package": "libz", "version": "1.1.0",
                                                            "day": 0}},
          f"keys must follow the caller across a new token: {r.desc}")
    err(a.post("/releases", "feed-new", {"package": "libz", "version": "1.2.0", "day": 0},
               key="same"), 409, "idempotency_key_reuse")
    # team rotation keeps team identity
    ok(a.post("/tokens", OPS, {"team_id": "t2", "token": "t2-new", "day": 0}), 200)
    ok(a.get("/deployments/d2", "t2-new"), 200)


# ---------------------------------------------------------------- export / import

def snapshot(a):
    out = {"summary": summary(a), "exposures": exposures(a)}
    for d in ("d1", "d2", "d3"):
        out[d] = ok(a.get(f"/deployments/{d}", OPS), 200)
    for x in ("A1", "A2"):
        r = a.get(f"/advisories/{x}", OPS)
        out[x] = (r.status_code, r.json())
    return out


def build_state(a):
    libz(a)
    ok(adv(a, "A2", day=2, severity=95, ranges=[{"introduced": None, "fixed": "1.1.0"}]), 201)
    ok(a.post("/advisories/A1/exploited", FEED, {"day": 3}), 200)
    ok(a.post("/deployments/d2/changes", OPS, {"day": 3, "criticality": 4, "windows": [3]}), 200)
    ok(scan(a, "d2", 3, libz="1.0.0"), 200)
    ok(a.post("/tokens", OPS, {"team_id": "t1", "token": "t1-x", "day": 3}), 200)
    ok(a.post("/tokens", OPS, {"role": "scanner", "token": "scan-x", "day": 3}), 200)
    first = plan(a, 3, 2, key="plan-3")
    ok(first, 201)
    refusal = a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 3}, key="ref")
    err(refusal, 409, "already_released")
    ok(rel(a, "1.3.0", day=9), 201)
    return first, refusal


def same_after(a, before, first, refusal, label):
    after = snapshot(a)
    check(after == before, f"{label}: state differs\nbefore {before}\nafter  {after}")
    r = plan(a, 3, 2, key="plan-3")
    check(r.status_code == 201 and r.json() == first.json(), f"{label}: plan replay {r.desc}")
    r = a.post("/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 3}, key="ref")
    check(r.status_code == 409 and r.json() == refusal.json(), f"{label}: refusal replay {r.desc}")
    err(rel(a, "1.4.0", day=8), 409, "stale_time")
    err(plan(a, 3, 1), 409, "stale_time")
    err(a.get("/deployments/d1", T1), 401, "unauthenticated")
    ok(a.get("/deployments/d1", "t1-x"), 200)
    err(a.post("/deployments/d1/scans", SCANNER, {"day": 9, "packages": []}), 401, "unauthenticated")
    err(a.post("/tokens", OPS, {"team_id": "t2", "token": T1, "day": 9}), 409, "token_taken")
    err(rel(a, "1.3.0", day=9), 409, "already_released")
    err(adv(a, "A2", day=9), 409, "already_exists")
    err(a.post("/advisories/A1/exploited", FEED, {"day": 9}), 409, "already_exploited")
    ok(plan(a, 9, 1), 201)
    err(plan(a, 9, 1), 409, "already_planned")


@probe("X1", "R60 R61")
def _(a):
    first, refusal = build_state(a)
    before = snapshot(a)
    exp = a.req("GET", "/_test/export", limit=10)
    doc = ok(exp, 200)
    # unrelated state, then import
    base(a)
    ok(rel(a, "7.0.0", day=50), 201)
    for junk in ({}, [], "x", None, {"teams": []}, {"x": 1}, 5):
        err(a.req("POST", "/_test/import", body=junk if junk is not None else None,
                  raw="null" if junk is None else None, limit=10), 422, "validation_failed")
    err(a.req("POST", "/_test/import", raw="{bad", limit=10), 422, "validation_failed")
    check(summary(a)["day"] == 50, "rejected import changed state")
    err(rel(a, "7.0.0", day=50), 409, "already_released")
    r = a.req("POST", "/_test/import", body=doc, limit=10)
    check(r.status_code == 204, f"import: {r.desc}")
    same_after(a, before, first, refusal, "import")


@probe("K1", "R12 R59 R8")
def _(a):
    if not RESTART:
        raise Fail("SKIPPED: needs --restart-cmd (hard kill)")
    first, refusal = build_state(a)
    before = snapshot(a)
    last = a.post("/releases", FEED, {"package": "libz", "version": "1.9.9", "day": 9}, key="last")
    ok(last, 201)
    subprocess.run(RESTART, shell=True, check=True)
    started = time.monotonic()
    while True:
        try:
            if httpx.get(f"{a.base}/health", timeout=2).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        check(time.monotonic() - started < 60, "no /health within 60 s after restart")
        time.sleep(0.2)
    a.c.close()
    a.c = httpx.Client(base_url=a.base, timeout=10)
    print(f"    restart to healthy: {time.monotonic() - started:.2f} s")
    r = a.post("/releases", FEED, {"package": "libz", "version": "1.9.9", "day": 9}, key="last")
    check(r.status_code == 201 and r.json() == last.json(), f"last response lost: {r.desc}")
    same_after(a, before, first, refusal, "hard kill")


# ---------------------------------------------------------------- concurrency

@probe("C1", "R9 R56 R37 R50 R11")
def _(a):
    deps = [{"deployment_id": f"c{i:02}", "team_id": "t1", "criticality": 3, "windows": [0]}
            for i in range(50)]
    base(a, extra_deps=deps)
    ok(rel(a, "1.0.0"), 201)
    ok(rel(a, "1.1.0"), 201)
    ok(adv(a, "A1", ranges=[{"introduced": None, "fixed": "1.1.0"}]), 201)
    pool = cf.ThreadPoolExecutor(50)
    apis = [Api(a.base) for _ in range(50)]
    try:
        def run(fn):
            return list(pool.map(fn, range(50)))
        # 50 scans of distinct deployments
        rs = run(lambda i: apis[i].post(f"/deployments/c{i:02}/scans", SCANNER,
                 {"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]}))
        check(all(r.status_code == 200 for r in rs), f"scans {[r.status_code for r in rs]}")
        check(len(exposures(a)) == 50, "50 exposures after concurrent scans")
        # 50 identical requests with one key: one effect, identical answers
        rs = run(lambda i: apis[i].post("/releases", FEED,
                 {"package": "libz", "version": "2.0.0", "day": 0}, key="burst"))
        check(all(r.status_code == 201 and r.json() == rs[0].json() for r in rs),
              f"same-key burst {sorted({r.status_code for r in rs})} {rs[0].desc}")
        # 50 different keys, same release: exactly one 201
        rs = run(lambda i: apis[i].post("/releases", FEED,
                 {"package": "libz", "version": "3.0.0", "day": 0}))
        codes = sorted(r.status_code for r in rs)
        check(codes.count(201) == 1 and codes.count(409) == 49, f"release race {codes}")
        # 50 plans for one day: exactly one
        rs = run(lambda i: apis[i].post("/plans", OPS, {"day": 0, "slots": 10}))
        codes = sorted(r.status_code for r in rs)
        check(codes.count(201) == 1 and codes.count(409) == 49, f"plan race {codes}")
        # 50 advisories same id: exactly one
        rs = run(lambda i: apis[i].post("/advisories", FEED, {"advisory_id": "R1", "package": "libz",
                 "ranges": [{"introduced": None, "fixed": None}], "severity": 10 + i,
                 "likelihood": 1, "day": 0}))
        codes = sorted(r.status_code for r in rs)
        check(codes.count(201) == 1 and codes.count(409) == 49, f"advisory race {codes}")
        check(len(exposures(a)) == 100, "exposures after advisory race")
        # 50 reads in flight
        rs = run(lambda i: apis[i].get("/exposures", OPS, limit=500))
        check(all(r.status_code == 200 for r in rs), "concurrent reads")
        rs = run(lambda i: apis[i].get("/summary", OPS))
        check(all(r.status_code == 200 and r.json() == rs[0].json() for r in rs), "summaries")
        # stale race: days 1..50 concurrently, highest accepted must equal max accepted
        rs = run(lambda i: apis[i].post("/releases", FEED,
                 {"package": "race", "version": f"1.0.{i}", "day": 1 + i}))
        accepted = [1 + i for i, r in enumerate(rs) if r.status_code == 201]
        check(all(r.status_code in (201, 409) for r in rs), "day race codes")
        check(summary(a)["day"] == max(accepted), f"day race: summary {summary(a)['day']} "
              f"max accepted {max(accepted)}")
    finally:
        for x in apis:
            x.c.close()
        pool.shutdown()


RESTART = None


def main():
    global RESTART
    ap = argparse.ArgumentParser()
    ap.add_argument("base_url")
    ap.add_argument("--restart-cmd")
    ap.add_argument("-k", default="")
    args = ap.parse_args()
    RESTART = args.restart_cmd
    a = Api(args.base_url)
    passed = failed = 0
    for pid, reqs, fn in PROBES:
        if args.k and args.k not in pid:
            continue
        try:
            fn(a)
            passed += 1
            print(f"PASS {pid} [{reqs}]")
        except Fail as e:
            failed += 1
            print(f"FAIL {pid} [{reqs}]\n    {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"FAIL {pid} [{reqs}] crashed: {type(e).__name__}: {e}")
            traceback.print_exc(limit=2)
    print(f"probes {passed}/{passed + failed} passed; slowest {SLOWEST[0]:.3f} s ({SLOWEST[1]})")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
