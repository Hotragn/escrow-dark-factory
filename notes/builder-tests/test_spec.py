"""Builder's own spec tests for stage 1. Usage: python3 test_spec.py URL
Each check names the spec section it covers. Resets the service several times."""
import http.client
import json
import os
import sys
import threading
from urllib.parse import urlsplit

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18081"
U = urlsplit(URL)
FAILS = []
N = [0]
KEY = [0]


def call(method, path, body=None, token=None, key="auto", raw=None, headers=None):
    conn = http.client.HTTPConnection(U.hostname, U.port, timeout=5)
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    if method == "POST" and key == "auto" and not path.startswith("/_test"):
        KEY[0] += 1
        key = f"k{KEY[0]}"
    if method == "POST" and key not in (None, "auto"):
        h["Idempotency-Key"] = key
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    text = r.read()
    conn.close()
    return r.status, (json.loads(text) if text else None)


def check(name, got, want):
    N[0] += 1
    if got != want:
        FAILS.append(f"{name}: got {got!r} want {want!r}")


def code(resp):
    s, b = resp
    return s, (b or {}).get("error", {}).get("code") if isinstance(b, dict) else None


RESET = {"teams": [{"team_id": "t1", "token": "T1"}, {"team_id": "t2", "token": "T2"}],
         "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
                         {"deployment_id": "d2", "team_id": "t2", "criticality": 2, "windows": [1]},
                         {"deployment_id": "d3", "team_id": "t1", "criticality": 5,
                          "windows": [0, 1, 2, 3, 4, 5, 6]}],
         "feed_token": "F", "scanner_token": "S", "ops_token": "O"}


def reset():
    s, _ = call("POST", "/_test/reset", RESET)
    assert s == 204, s


def main():
    check("health", call("GET", "/health")[0], 200)
    # §4 reset validation
    for bad in [{}, {**RESET, "x": 1}, {**RESET, "ops_token": "F"},
                {**RESET, "deployments": [{**RESET["deployments"][0], "criticality": 6}]},
                {**RESET, "deployments": [{**RESET["deployments"][0], "windows": []}]},
                {**RESET, "deployments": [{**RESET["deployments"][0], "windows": [1, 1]}]},
                {**RESET, "deployments": [{**RESET["deployments"][0], "team_id": "zz"}]},
                {**RESET, "teams": [{"team_id": "t1", "token": ""}]}]:
        check(f"reset invalid {list(bad)[:1]}", code(call("POST", "/_test/reset", bad)),
              (422, "validation_failed"))
    reset()
    # §5 auth order
    check("401 missing", code(call("GET", "/summary")), (401, "unauthenticated"))
    check("401 unknown", code(call("GET", "/summary", token="nope")), (401, "unauthenticated"))
    check("403", code(call("GET", "/summary", token="F")), (403, "forbidden"))
    check("403 before 404", code(call("GET", "/deployments/zz", token="F")), (403, "forbidden"))
    check("team other 404", code(call("GET", "/deployments/d2", token="T1")), (404, "not_found"))
    check("team own", call("GET", "/deployments/d1", token="T1")[0], 200)
    check("404 before 422", code(call("POST", "/deployments/zz/scans", {"x": 1}, token="S")),
          (404, "not_found"))
    check("403 before 422", code(call("POST", "/releases", {"x": 1}, token="S")),
          (403, "forbidden"))
    # §12 key required
    check("no key", code(call("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0},
                              token="F", key=None)), (422, "validation_failed"))
    check("long key", code(call("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0},
                                token="F", key="x" * 201)), (422, "validation_failed"))
    # §3 versions / names
    for vv in ["1.0", "01.0.0", "1.0.0.0", "1.0.-1", "1234567890.0.0", " 1.0.0", "1.0.0a", 1]:
        check(f"version {vv!r}", code(call("POST", "/releases", {"package": "libz", "version": vv, "day": 0},
                                           token="F")), (422, "validation_failed"))
    for pk in ["Libz", "-lib", "", "a" * 65, "lib_z"]:
        check(f"package {pk!r}", code(call("POST", "/releases", {"package": pk, "version": "1.0.0", "day": 0},
                                           token="F")), (422, "validation_failed"))
    for dd in [-1, "1", 1.0, True, None]:
        check(f"day {dd!r}", code(call("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": dd},
                                       token="F")), (422, "validation_failed"))
    check("extra field", code(call("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0, "x": 1},
                                   token="F")), (422, "validation_failed"))
    check("malformed", code(call("POST", "/releases", raw=b"{nope", token="F")), (422, "validation_failed"))
    check("array body", code(call("POST", "/releases", [1], token="F")), (422, "validation_failed"))
    # §6 releases
    for v in ["1.0.0", "1.2.0", "1.9.0", "1.10.0", "2.0.0"]:
        check(f"release {v}", call("POST", "/releases", {"package": "libz", "version": v, "day": 0}, token="F"),
              (201, {"release": {"package": "libz", "version": v, "day": 0}}))
    check("dup release", code(call("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0},
                                   token="F")), (409, "already_released"))
    # §7 advisories validation
    base = {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
            "severity": 75, "likelihood": 120, "day": 1}
    for name, bad in [("ranges empty", {**base, "ranges": []}),
                      ("ranges 11", {**base, "ranges": [{"introduced": None, "fixed": None}] * 11}),
                      ("intro>=fixed", {**base, "ranges": [{"introduced": "1.2.0", "fixed": "1.2.0"}]}),
                      ("range extra", {**base, "ranges": [{"introduced": None, "fixed": None, "x": 1}]}),
                      ("range missing", {**base, "ranges": [{"introduced": None}]}),
                      ("sev 101", {**base, "severity": 101}), ("lik 1001", {**base, "likelihood": 1001}),
                      ("bad id", {**base, "advisory_id": "a/b"})]:
        check(name, code(call("POST", "/advisories", bad, token="F")), (422, "validation_failed"))
    # §8 scans before advisory -> exposure opens at publication day
    check("unknown release", code(call("POST", "/deployments/d1/scans",
                                       {"day": 1, "packages": [{"package": "libz", "version": "1.1.0"}]},
                                       token="S")), (409, "unknown_release"))
    check("dup pkg", code(call("POST", "/deployments/d1/scans",
                               {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"},
                                                       {"package": "libz", "version": "1.2.0"}]},
                               token="S")), (422, "validation_failed"))
    s, b = call("POST", "/deployments/d1/scans", {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"}]},
                token="S")
    check("scan", (s, b["deployment"]["packages"], b["deployment"]["last_scan_day"]),
          (200, [{"package": "libz", "version": "1.0.0"}], 1))
    s, b = call("POST", "/advisories", {**base, "day": 2}, token="F")
    check("advisory", (s, b), (201, {"advisory": {"advisory_id": "A1", "package": "libz",
                                                  "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                                                  "severity": 75, "likelihood": 120, "published_day": 2,
                                                  "exploited_day": None}}))
    check("advisory dup", code(call("POST", "/advisories", {**base, "day": 2}, token="F")), (409, "already_exists"))
    s, b = call("GET", "/exposures", token="O")
    check("exposure opens at publication", b, {"exposures": [
        {"deployment_id": "d1", "advisory_id": "A1", "package": "libz", "version": "1.0.0", "opened_day": 2,
         "fix_by": 32, "exploited": False, "overdue": False}], "has_more": False})
    check("team2 sees none", call("GET", "/exposures", token="T2")[1], {"exposures": [], "has_more": False})
    check("team2 filter other 404", code(call("GET", "/exposures?deployment_id=d1", token="T2")), (404, "not_found"))
    check("filter unknown 404", code(call("GET", "/exposures?deployment_id=zz", token="O")), (404, "not_found"))
    for q in ["limit=0", "limit=501", "limit=x", "after=d1", "after=d1/A1/x", "after=/A1"]:
        check(f"exposures {q}", code(call("GET", f"/exposures?{q}", token="O")), (422, "validation_failed"))
    # §3 stale_time and its order after body
    check("stale", code(call("POST", "/releases", {"package": "libz", "version": "3.0.0", "day": 1}, token="F")),
          (409, "stale_time"))
    check("422 before stale", code(call("POST", "/releases", {"package": "libz", "version": "x", "day": 1}, token="F")),
          (422, "validation_failed"))
    # §9 version moves inside range: same exposure; out of range closes; back in = new
    call("POST", "/releases", {"package": "libz", "version": "1.1.0", "day": 3}, token="F")
    call("POST", "/deployments/d1/scans", {"day": 3, "packages": [{"package": "libz", "version": "1.1.0"}]}, token="S")
    e = call("GET", "/exposures", token="O")[1]["exposures"]
    check("version moves", [(x["version"], x["opened_day"]) for x in e], [("1.1.0", 2)])
    call("POST", "/deployments/d1/scans", {"day": 4, "packages": [{"package": "libz", "version": "1.2.0"}]}, token="S")
    check("closes", call("GET", "/exposures", token="O")[1]["exposures"], [])
    call("POST", "/deployments/d1/scans", {"day": 5, "packages": [{"package": "libz", "version": "1.0.0"}]}, token="S")
    e = call("GET", "/exposures", token="O")[1]["exposures"]
    check("reopens new", [(x["opened_day"], x["fix_by"]) for x in e], [(5, 35)])
    # §7 exploited
    check("exploited", call("POST", "/advisories/A1/exploited", {"day": 6}, token="F")[1]["advisory"]["exploited_day"], 6)
    check("exploited again", code(call("POST", "/advisories/A1/exploited", {"day": 6}, token="F")),
          (409, "already_exploited"))
    check("exploited unknown", code(call("POST", "/advisories/ZZ/exploited", {"day": 6}, token="F")), (404, "not_found"))
    check("get advisory", call("GET", "/advisories/A1", token="O")[1]["advisory"]["exploited_day"], 6)
    # §11 summary: crit 3 * sev 75 * 10
    check("summary", call("GET", "/summary", token="O")[1],
          {"day": 6, "open_exposures": 1, "overdue": 0, "exploited_open": 1, "risk": 2250})
    # §8 change, criticality used by summary
    s, b = call("POST", "/deployments/d1/changes", {"day": 7, "criticality": 5}, token="O")
    check("change", (s, b["deployment"]["criticality"], b["deployment"]["windows"]), (200, 5, [0, 3]))
    check("change empty", code(call("POST", "/deployments/d1/changes", {"day": 7}, token="O")), (422, "validation_failed"))
    check("summary after change", call("GET", "/summary", token="O")[1]["risk"], 3750)
    # overdue: day 36 > fix_by 35 -> x5
    call("POST", "/releases", {"package": "other", "version": "1.0.0", "day": 36}, token="F")
    sm = call("GET", "/summary", token="O")[1]
    check("overdue", (sm["overdue"], sm["risk"]), (1, 18750))
    check("fix_by unchanged", call("GET", "/exposures", token="O")[1]["exposures"][0]["fix_by"], 35)
    # §10 plans: d1 windows [0,3]; day 38 %7 = 3
    s, b = call("POST", "/plans", {"day": 38, "slots": 5}, token="O")
    check("plan", (s, b["plan"]["day"], b["plan"]["slots"], b["plan"]["upgrades"][:1]),
          (201, 38, 5, [{"deployment_id": "d1", "package": "libz", "version": b["plan"]["upgrades"][0]["version"]}]))
    check("plan target closes", b["plan"]["upgrades"][0]["version"] in ("1.2.0", "1.9.0", "1.10.0", "2.0.0"), True)
    check("plan changes nothing", call("GET", "/deployments/d1", token="O")[1]["deployment"]["packages"],
          [{"package": "libz", "version": "1.0.0"}])
    check("already planned", code(call("POST", "/plans", {"day": 38, "slots": 5}, token="O")), (409, "already_planned"))
    check("slots 1001", code(call("POST", "/plans", {"day": 38, "slots": 1001}, token="O")), (422, "validation_failed"))
    # §12 idempotency
    s1 = call("POST", "/releases", {"package": "libz", "version": "5.0.0", "day": 38}, token="F", key="R1")
    s2 = call("POST", "/releases", {"package": "libz", "version": "5.0.0", "day": 38}, token="F", key="R1")
    check("replay same", s2, s1)
    check("reuse body", code(call("POST", "/releases", {"package": "libz", "version": "5.0.1", "day": 38},
                                  token="F", key="R1")), (409, "idempotency_key_reuse"))
    check("reuse path", code(call("POST", "/advisories/A1/exploited", {"day": 38}, token="F", key="R1")),
          (409, "idempotency_key_reuse"))
    check("other caller same key ok", call("POST", "/plans", {"day": 39, "slots": 0}, token="O", key="R1")[0], 201)
    ref = call("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 39}, token="F", key="R2")
    check("refusal replay", call("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 39},
                                 token="F", key="R2"), ref)
    # old scan replay does not revert
    sc = {"day": 39, "packages": [{"package": "libz", "version": "1.2.0"}]}
    first = call("POST", "/deployments/d1/scans", sc, token="S", key="SC1")
    call("POST", "/deployments/d1/scans", {"day": 40, "packages": []}, token="S", key="SC2")
    check("old scan replay", call("POST", "/deployments/d1/scans", sc, token="S", key="SC1"), first)
    check("still empty", call("GET", "/deployments/d1", token="O")[1]["deployment"]["packages"], [])
    check("replay before stale", call("POST", "/releases", {"package": "libz", "version": "5.0.0", "day": 38},
                                      token="F", key="R1"), s1)
    # §5 tokens
    for bad in [{"role": "ops", "token": "x", "day": 40}, {"role": "feed", "team_id": "t1", "token": "x", "day": 40},
                {"token": "x", "day": 40}, {"role": "feed", "token": "", "day": 40}]:
        check(f"token bad {bad}", code(call("POST", "/tokens", bad, token="O")), (422, "validation_failed"))
    check("token unknown team", code(call("POST", "/tokens", {"team_id": "t9", "token": "x", "day": 40}, token="O")),
          (404, "not_found"))
    check("token taken", code(call("POST", "/tokens", {"role": "feed", "token": "T2", "day": 40}, token="O")),
          (409, "token_taken"))
    check("rotate feed", call("POST", "/tokens", {"role": "feed", "token": "F2", "day": 40}, token="O"),
          (200, {"token": {"role": "feed", "day": 40}}))
    check("old feed unknown", code(call("GET", "/summary", token="F")), (401, "unauthenticated"))
    check("keys kept", call("POST", "/releases", {"package": "libz", "version": "5.0.0", "day": 38},
                            token="F2", key="R1"), s1)
    check("old token taken", code(call("POST", "/tokens", {"role": "scanner", "token": "F", "day": 40}, token="O")),
          (409, "token_taken"))
    call("POST", "/tokens", {"team_id": "t1", "token": "T1b", "day": 40}, token="O")
    check("team new token", call("GET", "/deployments/d1", token="T1b")[0], 200)
    # §9 pagination
    reset()
    call("POST", "/releases", {"package": "p", "version": "1.0.0", "day": 0}, token="F")
    for d in ("d1", "d2", "d3"):
        call("POST", f"/deployments/{d}/scans", {"day": 0, "packages": [{"package": "p", "version": "1.0.0"}]}, token="S")
    for a in ("A2", "A10", "A1"):
        call("POST", "/advisories", {"advisory_id": a, "package": "p", "ranges": [{"introduced": None, "fixed": None}],
                                     "severity": 10, "likelihood": 0, "day": 0}, token="F")
    rows, after = [], None
    while True:
        q = "/exposures?limit=2" + (f"&after={after}" if after else "")
        b = call("GET", q, token="O")[1]
        rows += [(r["deployment_id"], r["advisory_id"]) for r in b["exposures"]]
        if not b["has_more"]:
            break
        after = "/".join(rows[-1])
    check("paging order", rows, sorted((d, a) for d in ("d1", "d2", "d3") for a in ("A1", "A10", "A2")))
    check("team paging", [r["deployment_id"] for r in call("GET", "/exposures", token="T1")[1]["exposures"]],
          ["d1"] * 3 + ["d3"] * 3)
    # §13 export / import
    s, doc = call("GET", "/_test/export")
    check("export", s, 200)
    check("import foreign", code(call("POST", "/_test/import", {"teams": []})), (422, "validation_failed"))
    for junk in [b'"x"', b'"abc"', b'5', b'null', b'[]', b'{}', b'true', b'1.5', b'{"x":1}', b'',
                 json.dumps(json.dumps(doc)).encode(), b'{"format":"exposure-export/1","state":"{}","signature":1}']:
        check(f"import junk {junk[:20]!r}", code(call("POST", "/_test/import", raw=junk)), (422, "validation_failed"))
    check("import junk changed nothing", call("GET", "/summary", token="O")[1]["day"], 0)
    tampered = dict(doc)
    tampered["state"] = doc["state"].replace('"day":0', '"day":5', 1)
    check("import tampered", code(call("POST", "/_test/import", tampered)), (422, "validation_failed"))
    call("POST", "/releases", {"package": "p", "version": "2.0.0", "day": 1}, token="F", key="X1")
    check("import ok", call("POST", "/_test/import", doc)[0], 204)
    check("import restored", call("GET", "/summary", token="O")[1]["day"], 0)
    check("import key gone", call("POST", "/releases", {"package": "p", "version": "2.0.0", "day": 1},
                                  token="F", key="X1")[0], 201)
    if os.environ.get("SKIP_CONCURRENCY"):
        print(f"{N[0] - len(FAILS)}/{N[0]} checks passed (concurrency skipped)")
        for f in FAILS:
            print("FAIL", f)
        sys.exit(1 if FAILS else 0)
    # concurrency: 50 same-key releases -> one 201 body repeated, one release
    reset()
    results = []

    def go(i):
        results.append(call("POST", "/releases", {"package": "c", "version": "1.0.0", "day": 0}, token="F", key="same"))
    ts = [threading.Thread(target=go, args=(i,)) for i in range(50)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check("50 same key", {json.dumps(r) for r in results}, {json.dumps(results[0])})
    check("50 same key status", results[0][0], 201)
    results.clear()

    def race(i):
        results.append(call("POST", "/releases", {"package": "r", "version": f"1.0.{i}", "day": i % 3}, token="F")[0])
    ts = [threading.Thread(target=race, args=(i,)) for i in range(50)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    check("50 race all answered", len(results), 50)

    print(f"{N[0] - len(FAILS)}/{N[0]} checks passed")
    for f in FAILS:
        print("FAIL", f)
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
