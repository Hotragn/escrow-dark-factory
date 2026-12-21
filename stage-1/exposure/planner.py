"""Plan choice for POST /plans (spec §10, §11, §14).

`plan_upgrades` returns the day's upgrades. Two modes, chosen by the environment variable
`EXPOSURE_PLANNER`:

* `reference` - the starting policy of spec §14, exactly. Kept as the baseline and fallback.
* `improved`  - the default: picks per (deployment, package) the target that removes the
  most weight, ranks by the cost of waiting for the deployment's next window, and fills
  leftover slots with upgrades that close exposures (rule 4) or move to a version no
  known advisory covers.

Both modes keep rules 3 and 4 of spec §1, are deterministic and use exact integers.
Standard library only; no imports from the rest of the service.
"""
from __future__ import annotations

import os
import sys

EXPLOITED = 10
OVERDUE = 5
BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


# --- rules -------------------------------------------------------------------------------

def _v(text: str) -> tuple[int, int, int]:
    a, b, c = text.split(".")
    return int(a), int(b), int(c)


def _inside(at: tuple, ranges: list) -> bool:
    for r in ranges:
        lo, hi = r["introduced"], r["fixed"]
        if (lo is None or at >= _v(lo)) and (hi is None or at < _v(hi)):
            return True
    return False


def _fix_by(opened: int, severity: int) -> int:
    for floor, days in BANDS:
        if severity >= floor:
            return opened + days
    return opened + 180


def _weight(criticality: int, severity: int, exploited_day, day: int, due) -> int:
    w = criticality * severity
    if exploited_day is not None and exploited_day <= day:
        w *= EXPLOITED
    if due is not None and day > due:
        w *= OVERDUE
    return w


def _released(releases: dict) -> dict:
    """{package: [(tuple, text), ...]} oldest first."""
    return {p: sorted((_v(t), t) for t in set(vs)) for p, vs in releases.items()}


def _sorted(upgrades: list) -> list:
    return sorted(upgrades, key=lambda u: (u["deployment_id"], u["package"]))


# --- reference: spec §14 -----------------------------------------------------------------

def plan_reference(day: int, slots: int, deployments: dict, releases: dict,
                   advisories: dict, exposures: list) -> list[dict]:
    """The starting policy of spec §14, word for word."""
    released = _released(releases)
    weekday = day % 7
    listed = []
    for e in exposures:
        dep = deployments.get(e["deployment_id"])
        if dep is None or weekday not in dep["windows"]:
            continue
        package = e["package"]
        running = dep["packages"].get(package)
        if running is None:
            continue
        adv = advisories[e["advisory_id"]]
        at = _v(running)
        target = None
        for tv, text in released.get(package, ()):
            if tv > at and not _inside(tv, adv["ranges"]):
                target = text          # oldest newer release outside every range
                break
        if target is None:
            continue
        w = _weight(dep["criticality"], adv["severity"], adv["exploited_day"], day, e["fix_by"])
        listed.append((-w, e["deployment_id"], e["advisory_id"], package, target))
    listed.sort()
    chosen, done = [], set()
    for _, deployment_id, _, package, target in listed:
        if len(chosen) >= slots:
            break
        if (deployment_id, package) in done:
            continue
        done.add((deployment_id, package))
        chosen.append({"deployment_id": deployment_id, "package": package, "version": target})
    return _sorted(chosen)


# --- improved ----------------------------------------------------------------------------

def _gap(windows, day: int) -> int:
    """Days from `day` to the deployment's next window day after it (1..7)."""
    ws = set(windows)
    for k in range(1, 8):
        if (day + k) % 7 in ws:
            return k
    return 7


class _Index:  # pylint: disable=too-few-public-methods
    """Per call: each package's released versions (oldest first) and, per version, the bitmask
    of the package's advisories that cover it."""

    def __init__(self, releases: dict, advisories: dict):
        self.versions: dict[str, list] = {}     # package -> [(tuple, text)]
        self.position: dict[str, dict] = {}     # package -> {text: index}
        self.aids: dict[str, list] = {}         # package -> [advisory_id] (bit order)
        self.bit: dict[str, int] = {}           # advisory_id -> its bit in its package
        self.cover: dict[str, list] = {}        # package -> [mask per version index]
        self.ranges: dict[str, list] = {}       # package -> [parsed ranges per advisory]
        for aid in sorted(advisories):
            package = advisories[aid]["package"]
            ids = self.aids.setdefault(package, [])
            self.bit[aid] = 1 << len(ids)
            ids.append(aid)
            self.ranges.setdefault(package, []).append(
                [(None if r["introduced"] is None else _v(r["introduced"]),
                  None if r["fixed"] is None else _v(r["fixed"]))
                 for r in advisories[aid]["ranges"]])
        for package, texts in releases.items():
            versions = sorted((_v(t), t) for t in set(texts))
            self.versions[package] = versions
            self.position[package] = {t: i for i, (_, t) in enumerate(versions)}
            self.cover[package] = [self.mask(package, tv) for tv, _ in versions]

    def mask(self, package: str, at: tuple) -> int:
        """The bitmask of `package`'s advisories that cover version `at`."""
        m = 0
        for i, rs in enumerate(self.ranges.get(package, ())):
            for lo, hi in rs:
                if (lo is None or at >= lo) and (hi is None or at < hi):
                    m |= 1 << i
                    break
        return m

    def running(self, package: str, text: str) -> tuple[int, int]:
        """(index of the first released version newer than `text`, cover mask of `text`)."""
        at = _v(text)
        versions = self.versions.get(package, [])
        pos = self.position.get(package, {}).get(text)
        if pos is not None:
            return pos + 1, self.cover[package][pos]
        first = len(versions)
        for i, (tv, _) in enumerate(versions):
            if tv > at:
                first = i
                break
        return first, self.mask(package, at)


def plan_improved(day: int, slots: int, deployments: dict, releases: dict,  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
                  advisories: dict, exposures: list) -> list[dict]:
    """Rank (deployment, package) moves by the weight they remove before the deployment's
    next window, net of the weight they open; fill free slots as rules 4 asks."""
    if slots <= 0:
        return []
    index = _Index(releases, advisories)
    weekday = day % 7
    # severity x exploited factor per advisory, per package bit order
    sev = {p: [advisories[a]["severity"] *
               (EXPLOITED if advisories[a]["exploited_day"] is not None
                and advisories[a]["exploited_day"] <= day else 1) for a in ids]
           for p, ids in index.aids.items()}
    open_on: dict[tuple, list] = {}
    for e in exposures:
        open_on.setdefault((e["deployment_id"], e["package"]), []).append(e)
    opened_cache: dict[tuple, int] = {}

    def opened(package: str, run_mask: int, j: int) -> int:
        key = (package, run_mask, j)
        got = opened_cache.get(key)
        if got is None:
            fresh = index.cover[package][j] & ~run_mask
            got, i, weights = 0, 0, sev.get(package, ())
            while fresh:
                if fresh & 1:
                    got += weights[i]
                fresh >>= 1
                i += 1
            opened_cache[key] = got
        return got

    scored, mandatory, spare = [], [], []
    for deployment_id in sorted(deployments):
        dep = deployments[deployment_id]
        if weekday not in dep["windows"]:
            continue
        crit = dep["criticality"]
        span = _gap(dep["windows"], day)
        for package in sorted(dep["packages"]):
            first, run_mask = index.running(package, dep["packages"][package])
            versions = index.versions.get(package, [])
            if first >= len(versions):
                continue
            cover = index.cover[package]
            held = []      # (bit, cost over the span)
            for e in open_on.get((deployment_id, package), ()):
                adv = advisories[e["advisory_id"]]
                base = crit * adv["severity"]
                if adv["exploited_day"] is not None and adv["exploited_day"] <= day:
                    base *= EXPLOITED
                late = max(0, min(span, day + span - 1 - e["fix_by"]))
                held.append((index.bit.get(e["advisory_id"], 0),
                             base * (span - late) + base * OVERDUE * late))
            best = pick = None
            for j in range(first, len(versions)):
                closed = sum(c for b, c in held if not cover[j] & b)
                net = closed - crit * span * opened(package, run_mask, j)
                key = (net, j)
                if best is None or key > best:
                    best = key
                if closed and (pick is None or key > pick):
                    pick = key
            net, j = best
            if net > 0:
                scored.append((-net, deployment_id, package, versions[j][1]))
            elif pick is not None:
                mandatory.append((-pick[0], deployment_id, package, versions[pick[1]][1]))
            elif net == 0 and not held:
                spare.append((-crit, -(len(versions) - first), deployment_id, package,
                              versions[j][1]))

    scored.sort()
    chosen = [(d, p, t) for _, d, p, t in scored[:slots]]
    if len(chosen) < slots:
        mandatory.sort()
        chosen += [(d, p, t) for _, d, p, t in mandatory[:slots - len(chosen)]]
    if len(chosen) < slots:
        spare.sort()
        chosen += [(d, p, t) for _, _, d, p, t in spare[:slots - len(chosen)]]
    return _sorted([{"deployment_id": d, "package": p, "version": t} for d, p, t in chosen])


def plan_upgrades(day: int, slots: int, deployments: dict, releases: dict,
                  advisories: dict, exposures: list) -> list[dict]:
    """The day's upgrades, sorted by deployment_id then package (rules 3 and 4 of §1)."""
    args = (day, slots, deployments, releases, advisories, exposures)
    if os.environ.get("EXPOSURE_PLANNER", "improved") == "reference":
        return plan_reference(*args)
    try:
        upgrades = plan_improved(*args)
        problem = _check(upgrades, *args)
    except Exception as exc:  # pylint: disable=broad-except
        problem = f"{type(exc).__name__}: {exc}"
    if problem is None:
        return upgrades
    print(f"planner: improved plan for day {day} refused ({problem}); using reference",
          file=sys.stderr, flush=True)
    return plan_reference(*args)


def _check(upgrades: list, day: int, slots: int, deployments: dict, releases: dict,
           advisories: dict, exposures: list) -> str | None:
    """Rules 3 and 4 of spec §1 for a finished plan: None when it keeps them."""
    if len(upgrades) > slots:
        return "more upgrades than slots"
    if upgrades != _sorted(upgrades):
        return "not in order"
    weekday, done = day % 7, set()
    known = {p: set(vs) for p, vs in releases.items()}
    for u in upgrades:
        dep = deployments.get(u["deployment_id"])
        if dep is None or weekday not in dep["windows"]:
            return f"{u} outside windows"
        running = dep["packages"].get(u["package"])
        if running is None or u["version"] not in known.get(u["package"], ()) \
                or _v(u["version"]) <= _v(running):
            return f"{u} is not a newer released version"
        pair = (u["deployment_id"], u["package"])
        if pair in done:
            return f"{u} repeats a pair"
        done.add(pair)
    if len(upgrades) < slots:
        index = _Index(releases, advisories)
        for e in exposures:
            pair = (e["deployment_id"], e["package"])
            dep = deployments.get(e["deployment_id"])
            if pair in done or dep is None or weekday not in dep["windows"]:
                continue
            running = dep["packages"].get(e["package"])
            if running is None:
                continue
            first, _ = index.running(e["package"], running)
            bit = index.bit.get(e["advisory_id"], 0)
            cover = index.cover.get(e["package"], [])
            if any(not cover[j] & bit for j in range(first, len(cover))):
                return f"rule 4: {pair} could close {e['advisory_id']}"
    return None
