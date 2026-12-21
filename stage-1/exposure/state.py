"""The service's state and the operations that change it (spec §1, §3, §5-§11).

Everything here runs under the service's single lock. Operations are deterministic, so the
write-ahead log can replay them; a plan's upgrades are logged, never recomputed."""
from __future__ import annotations

import bisect

from .validate import inside, vkey

BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def fix_by(opened_day: int, severity: int) -> int:
    for floor, days in BANDS:
        if severity >= floor:
            return opened_day + days
    return opened_day + 180


class Refusal(Exception):
    """A response other than success, raised by an operation: (status, code, message)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class State:  # pylint: disable=too-many-instance-attributes
    def __init__(self):
        self.teams: dict[str, str] = {}            # team_id -> current token
        self.tokens: dict[str, str] = {}           # current token -> caller
        self.used: set[str] = set()                # every token ever held
        self.deployments: dict[str, dict] = {}
        self.releases: dict[str, list[str]] = {}   # package -> versions, publication order
        self.released: set[tuple[str, str]] = set()
        self.advisories: dict[str, dict] = {}
        self.by_package: dict[str, list[str]] = {}
        self.exposures: dict[tuple[str, str], dict] = {}
        self._order: list[tuple[str, str]] | None = None
        self.plans: dict[int, dict] = {}
        self.day = 0
        self.idem: dict[str, dict[str, list]] = {}  # caller -> key -> [path, fp, status, body]

    # ---- reset / transfer -------------------------------------------------------------

    @classmethod
    def from_reset(cls, r: dict) -> "State":
        s = cls()
        for team_id, token in r["teams"].items():
            s.teams[team_id] = token
            s.tokens[token] = "team:" + team_id
        for role in ("feed", "scanner", "ops"):
            s.tokens[r[f"{role}_token"]] = role
        s.used = set(s.tokens)
        for dep_id, d in r["deployments"].items():
            s.deployments[dep_id] = {
                "team_id": d["team_id"], "criticality": d["criticality"],
                "windows": list(d["windows"]), "packages": {}, "last_scan_day": None,
                "history": [[0, d["criticality"], list(d["windows"])]], "scans": 0}
        return s

    def to_json(self) -> dict:
        return {
            "teams": self.teams, "tokens": self.tokens, "used": sorted(self.used),
            "deployments": self.deployments, "releases": self.releases,
            "advisories": self.advisories, "by_package": self.by_package,
            "exposures": [[d, a, e] for (d, a), e in self.exposures.items()],
            "plans": [[day, p] for day, p in self.plans.items()],
            "day": self.day, "idem": self.idem}

    @classmethod
    def from_json(cls, j: dict) -> "State":
        s = cls()
        s.teams = dict(j["teams"])
        s.tokens = dict(j["tokens"])
        s.used = set(j["used"])
        s.deployments = j["deployments"]
        s.releases = j["releases"]
        s.released = {(p, v) for p, vs in s.releases.items() for v in vs}
        s.advisories = j["advisories"]
        s.by_package = j["by_package"]
        s.exposures = {(d, a): e for d, a, e in j["exposures"]}
        s.plans = {int(day): p for day, p in j["plans"]}
        s.day = int(j["day"])
        s.idem = j["idem"]
        return s

    # ---- reads ------------------------------------------------------------------------

    def record(self, dep_id: str) -> dict:
        d = self.deployments[dep_id]
        return {"deployment_id": dep_id, "team_id": d["team_id"],
                "criticality": d["criticality"], "windows": list(d["windows"]),
                "packages": [{"package": p, "version": d["packages"][p]}
                             for p in sorted(d["packages"])],
                "last_scan_day": d["last_scan_day"]}

    def advisory(self, adv_id: str) -> dict:
        return dict(self.advisories[adv_id])

    def exposure_view(self, key: tuple[str, str]) -> dict:
        e = self.exposures[key]
        adv = self.advisories[key[1]]
        return {"deployment_id": key[0], "advisory_id": key[1], "package": e["package"],
                "version": e["version"], "opened_day": e["opened_day"], "fix_by": e["fix_by"],
                "exploited": adv["exploited_day"] is not None,
                "overdue": self.day > e["fix_by"]}

    def order(self) -> list[tuple[str, str]]:
        if self._order is None:
            self._order = sorted(self.exposures)
        return self._order

    def page(self, deployments: set[str] | None, limit: int, after: tuple | None):
        """Open exposures in (deployment_id, advisory_id) order; `deployments` limits them."""
        keys = self.order()
        start = bisect.bisect_right(keys, after) if after is not None else 0
        rows, more = [], False
        for i in range(start, len(keys)):
            key = keys[i]
            if deployments is not None and key[0] not in deployments:
                continue
            if len(rows) == limit:
                more = True
                break
            rows.append(self.exposure_view(key))
        return rows, more

    def weight(self, key: tuple[str, str], day: int) -> int:
        e = self.exposures[key]
        adv = self.advisories[key[1]]
        w = self.deployments[key[0]]["criticality"] * adv["severity"]
        if adv["exploited_day"] is not None and adv["exploited_day"] <= day:
            w *= 10
        if day > e["fix_by"]:
            w *= 5
        return w

    def summary(self) -> dict:
        overdue = exploited = risk = 0
        for key, e in self.exposures.items():
            if self.day > e["fix_by"]:
                overdue += 1
            if self.advisories[key[1]]["exploited_day"] is not None:
                exploited += 1
            risk += self.weight(key, self.day)
        return {"day": self.day, "open_exposures": len(self.exposures), "overdue": overdue,
                "exploited_open": exploited, "risk": risk}

    # ---- exposures --------------------------------------------------------------------

    def _holding(self, dep_id: str) -> dict[str, tuple[str, str]]:
        found = {}
        for package, running in self.deployments[dep_id]["packages"].items():
            ids = self.by_package.get(package)
            if not ids:
                continue
            at = vkey(running)
            for adv_id in ids:
                if inside(at, self.advisories[adv_id]["ranges"]):
                    found[adv_id] = (package, running)
        return found

    def _refresh(self, dep_id: str, day: int) -> None:
        """Open and close a deployment's exposures after what it runs changed on `day`."""
        holding = self._holding(dep_id)
        for key in [k for k in self.exposures if k[0] == dep_id and k[1] not in holding]:
            del self.exposures[key]
            self._order = None
        for adv_id, (package, running) in holding.items():
            key = (dep_id, adv_id)
            e = self.exposures.get(key)
            if e is None:
                self.exposures[key] = {"package": package, "version": running,
                                       "opened_day": day,
                                       "fix_by": fix_by(day, self.advisories[adv_id]["severity"])}
                self._order = None
            else:
                e["version"] = running

    # ---- operations (each returns (status, body) or raises Refusal) --------------------

    def op_token(self, b: dict):
        if "team_id" in b:
            if b["team_id"] not in self.teams:
                raise Refusal(404, "not_found", "unknown team")
            caller = "team:" + b["team_id"]
        else:
            caller = b["role"]
        if b["token"] in self.used:
            raise Refusal(409, "token_taken", "token is or was held by a caller")
        old = [t for t, c in self.tokens.items() if c == caller]
        for t in old:
            del self.tokens[t]
        self.tokens[b["token"]] = caller
        self.used.add(b["token"])
        if "team_id" in b:
            self.teams[b["team_id"]] = b["token"]
        out = {k: v for k, v in b.items() if k != "token"}
        return 200, {"token": out}

    def op_release(self, b: dict):
        key = (b["package"], b["version"])
        if key in self.released:
            raise Refusal(409, "already_released", "release exists")
        self.released.add(key)
        self.releases.setdefault(b["package"], []).append(b["version"])
        return 201, {"release": {"package": b["package"], "version": b["version"],
                                 "day": b["day"]}}

    def op_advisory(self, b: dict):
        adv_id = b["advisory_id"]
        if adv_id in self.advisories:
            raise Refusal(409, "already_exists", "advisory exists")
        adv = {"advisory_id": adv_id, "package": b["package"], "ranges": b["ranges"],
               "severity": b["severity"], "likelihood": b["likelihood"],
               "published_day": b["day"], "exploited_day": None}
        self.advisories[adv_id] = adv
        self.by_package.setdefault(b["package"], []).append(adv_id)
        for dep_id, d in self.deployments.items():
            running = d["packages"].get(b["package"])
            if running is not None and inside(vkey(running), adv["ranges"]):
                self.exposures[(dep_id, adv_id)] = {
                    "package": b["package"], "version": running, "opened_day": b["day"],
                    "fix_by": fix_by(b["day"], b["severity"])}
                self._order = None
        return 201, {"advisory": dict(adv)}

    def op_exploited(self, adv_id: str, b: dict):
        adv = self.advisories[adv_id]
        if adv["exploited_day"] is not None:
            raise Refusal(409, "already_exploited", "advisory already flagged")
        adv["exploited_day"] = b["day"]
        return 200, {"advisory": dict(adv)}

    def op_scan(self, dep_id: str, b: dict):
        for package, version in b["packages"].items():
            if (package, version) not in self.released:
                raise Refusal(409, "unknown_release", f"{package} {version} is not released")
        d = self.deployments[dep_id]
        d["packages"] = dict(b["packages"])
        d["last_scan_day"] = b["day"]
        d["scans"] = d.get("scans", 0) + 1
        self._refresh(dep_id, b["day"])
        return 200, {"deployment": self.record(dep_id)}

    def op_change(self, dep_id: str, b: dict):
        d = self.deployments[dep_id]
        if "criticality" in b:
            d["criticality"] = b["criticality"]
        if "windows" in b:
            d["windows"] = list(b["windows"])
        d["history"].append([b["day"], d["criticality"], list(d["windows"])])
        return 200, {"deployment": self.record(dep_id)}

    def plan_inputs(self, day: int):
        deployments = {i: {"criticality": d["criticality"], "windows": list(d["windows"]),
                           "packages": dict(d["packages"])}
                       for i, d in self.deployments.items()}
        releases = {p: list(vs) for p, vs in self.releases.items()}
        advisories = {i: {"package": a["package"],
                          "ranges": [dict(r) for r in a["ranges"]],
                          "severity": a["severity"], "exploited_day": a["exploited_day"]}
                      for i, a in self.advisories.items()}
        exposures = [self.exposure_view(k) for k in self.order()]
        return day, deployments, releases, advisories, exposures

    def sane_upgrades(self, day: int, slots: int, upgrades) -> list[dict]:
        """Rule 3 of §1 as a guard on the planner's answer: keep only allowed upgrades."""
        out, seen = [], set()
        for u in upgrades if isinstance(upgrades, list) else []:
            if len(out) >= slots or not isinstance(u, dict):
                continue
            dep_id, package, version = u.get("deployment_id"), u.get("package"), u.get("version")
            d = self.deployments.get(dep_id) if isinstance(dep_id, str) else None
            if d is None or day % 7 not in d["windows"] or (dep_id, package) in seen:
                continue
            running = d["packages"].get(package)
            if running is None or (package, version) not in self.released:
                continue
            if not vkey(running) < vkey(version):
                continue
            seen.add((dep_id, package))
            out.append({"deployment_id": dep_id, "package": package, "version": version})
        out.sort(key=lambda u: (u["deployment_id"], u["package"]))
        return out

    def op_plan(self, b: dict, upgrades: list[dict]):
        plan = {"day": b["day"], "slots": b["slots"], "upgrades": upgrades}
        self.plans[b["day"]] = plan
        return 201, {"plan": plan}
