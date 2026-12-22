"""Checker's reference: the spec's §14 starting policy, as an in-process stand-in for a service
that the world_1 simulator plays against (valid requests only; measurement tool, not product).

    python ref_service.py KICKOFF_CHECKOUT SEED [SEED...] [--largest]
Prints per seed: the quarter's loss under the §14 starting policy, audited by world_1.
"""
import json
import pathlib
import re
import sys
import time

BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def ver(t):
    return tuple(int(x) for x in t.split("."))


def inside(v, ranges):
    x = ver(v)
    return any((r["introduced"] is None or x >= ver(r["introduced"])) and
               (r["fixed"] is None or x < ver(r["fixed"])) for r in ranges)


class Ref:
    def __init__(self):
        self.calls, self.slowest = 0, 0.0

    def close(self):
        pass

    def reset(self, body):
        self.tokens = {body["feed_token"]: "feed", body["scanner_token"]: "scanner",
                       body["ops_token"]: "ops"}
        for t in body["teams"]:
            self.tokens[t["token"]] = t["team_id"]
        self.deps = {d["deployment_id"]: {**d, "windows": list(d["windows"]),
                     "hist": [(0, d["criticality"])], "packages": {}, "last_scan_day": None}
                     for d in body["deployments"]}
        self.releases, self.advs, self.by_pkg = {}, {}, {}
        self.open = {}          # (dep, adv) -> {package, version, opened_day, fix_by}
        self.day, self.plans, self.keys = 0, set(), {}

    def crit(self, d, day):
        return [c for x, c in self.deps[d]["hist"] if x <= day][-1]

    def weight(self, d, a, e, day):
        adv = self.advs[a]
        ex = adv["exploited_day"] is not None and adv["exploited_day"] <= day
        return self.crit(d, day) * adv["severity"] * (10 if ex else 1) * (5 if day > e["fix_by"] else 1)

    def recompute(self, d, day):
        running = self.deps[d]["packages"]
        holding = {}
        for p, v in running.items():
            for a in self.by_pkg.get(p, ()):
                if inside(v, self.advs[a]["ranges"]):
                    holding[a] = (p, v)
        for (dd, a) in [k for k in self.open if k[0] == d and k[1] not in holding]:
            del self.open[(dd, a)]
        for a, (p, v) in holding.items():
            if (d, a) in self.open:
                self.open[(d, a)]["version"] = v
            else:
                sev = self.advs[a]["severity"]
                self.open[(d, a)] = {"package": p, "version": v, "opened_day": day,
                                     "fix_by": day + next(n for f, n in BANDS if sev >= f)}

    def dep_json(self, d):
        x = self.deps[d]
        return {"deployment_id": d, "team_id": x["team_id"], "criticality": x["criticality"],
                "windows": x["windows"], "packages": [{"package": p, "version": v} for p, v in
                                                      sorted(x["packages"].items())],
                "last_scan_day": x["last_scan_day"]}

    def adv_json(self, a):
        x = self.advs[a]
        return {k: x[k] for k in ("advisory_id", "package", "ranges", "severity", "likelihood",
                                  "published_day", "exploited_day")}

    def post(self, path, token, body, key):
        self.calls += 1
        day = body["day"]
        self.day = max(self.day, day)
        if path == "/releases":
            self.releases.setdefault(body["package"], []).append(body["version"])
            return 201, {"release": body}
        if path == "/advisories":
            a = body["advisory_id"]
            self.advs[a] = {**{k: v for k, v in body.items() if k != "day"},
                            "published_day": day, "exploited_day": None}
            self.by_pkg.setdefault(body["package"], []).append(a)
            for d, x in self.deps.items():
                if body["package"] in x["packages"]:
                    self.recompute(d, day)
            return 201, {"advisory": self.adv_json(a)}
        m = re.fullmatch(r"/advisories/(.+)/exploited", path)
        if m:
            self.advs[m[1]]["exploited_day"] = day
            return 200, {"advisory": self.adv_json(m[1])}
        m = re.fullmatch(r"/deployments/(.+)/scans", path)
        if m:
            d = m[1]
            self.deps[d]["packages"] = {r["package"]: r["version"] for r in body["packages"]}
            self.deps[d]["last_scan_day"] = day
            self.recompute(d, day)
            return 200, {"deployment": self.dep_json(d)}
        m = re.fullmatch(r"/deployments/(.+)/changes", path)
        if m:
            x = self.deps[m[1]]
            if "criticality" in body:
                x["criticality"] = body["criticality"]
                x["hist"].append((day, body["criticality"]))
            if "windows" in body:
                x["windows"] = list(body["windows"])
            return 200, {"deployment": self.dep_json(m[1])}
        if path == "/tokens":
            who = body.get("role") or body["team_id"]
            for t in [t for t, w in self.tokens.items() if w == who]:
                del self.tokens[t]
            self.tokens[body["token"]] = who
            return 200, {"token": {k: v for k, v in body.items() if k != "token"}}
        if path == "/plans":
            return 201, {"plan": {"day": day, "slots": body["slots"],
                                  "upgrades": self.policy(day, body["slots"])}}
        raise AssertionError(path)

    def policy(self, day, slots):
        """§14, verbatim."""
        cands = []
        for (d, a), e in self.open.items():
            if day % 7 not in self.deps[d]["windows"]:
                continue
            run = ver(e["version"])
            closers = sorted((v for v in self.releases.get(e["package"], ())
                              if ver(v) > run and not inside(v, self.advs[a]["ranges"])), key=ver)
            if closers:
                cands.append((-self.weight(d, a, e, day), d, a, e["package"], closers[0]))
        cands.sort()
        out, done = [], set()
        for _, d, a, p, v in cands:
            if len(out) >= slots:
                break
            if (d, p) not in done:
                done.add((d, p))
                out.append({"deployment_id": d, "package": p, "version": v})
        return out

    def get(self, path, token, **params):
        self.calls += 1
        if path == "/exposures":
            rows = sorted(self.open.items())
            if "after" in params:
                da = tuple(params["after"].split("/"))
                rows = [r for r in rows if r[0] > da]
            lim = int(params.get("limit", 100))
            page = rows[:lim]
            return {"exposures": [{"deployment_id": d, "advisory_id": a, "package": e["package"],
                                   "version": e["version"], "opened_day": e["opened_day"],
                                   "fix_by": e["fix_by"],
                                   "exploited": self.advs[a]["exploited_day"] is not None,
                                   "overdue": self.day > e["fix_by"]} for (d, a), e in page],
                    "has_more": len(rows) > lim}
        if path == "/summary":
            es = list(self.open.items())
            return {"day": self.day, "open_exposures": len(es),
                    "overdue": sum(self.day > e["fix_by"] for _, e in es),
                    "exploited_open": sum(self.advs[a]["exploited_day"] is not None for (d, a), e in es),
                    "risk": sum(self.weight(d, a, e, self.day) for (d, a), e in es)}
        m = re.fullmatch(r"/deployments/(.+)", path)
        if m:
            return {"deployment": self.dep_json(m[1])}
        m = re.fullmatch(r"/advisories/(.+)", path)
        if m:
            return {"advisory": self.adv_json(m[1])}
        raise AssertionError(path)


if __name__ == "__main__":
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    sys.path.insert(0, str(pathlib.Path(args[0]) / "challenges/exposure/test"))
    import world_1 as w
    for seed in map(int, args[1:]):
        q = w.make_quarter(seed, **(w.largest() if "--largest" in sys.argv else {}))
        t = time.monotonic()
        svc = Ref()
        world = w.World(q, svc)
        world.play()
        w.audit(world)
        print(json.dumps({"seed": seed, "largest": "--largest" in sys.argv, "policy": "s14",
                          "loss": world.result.loss, "wall": round(time.monotonic() - t, 1)}),
              flush=True)
