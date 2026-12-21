"""Request validation (spec §3, §4). Every failure raises `Invalid` -> 422 validation_failed."""
from __future__ import annotations

import re

VERSION = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")
PACKAGE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
IDENT = re.compile(r"[A-Za-z0-9_.:-]{1,64}")

_versions: dict[str, tuple[int, int, int]] = {}


class Invalid(Exception):
    """A malformed body, missing field, wrong type, out-of-range value or unnamed field."""


def vkey(text: str) -> tuple[int, int, int]:
    """A valid version string as a comparable tuple (cached)."""
    found = _versions.get(text)
    if found is None:
        m = VERSION.fullmatch(text)
        if m is None:
            raise Invalid(f"not a version: {text!r}")
        found = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if len(_versions) < 200_000:
            _versions[text] = found
    return found


def is_version(value) -> bool:
    return isinstance(value, str) and VERSION.fullmatch(value) is not None


def is_ident(value) -> bool:
    return isinstance(value, str) and IDENT.fullmatch(value) is not None


def is_package(value) -> bool:
    return isinstance(value, str) and PACKAGE.fullmatch(value) is not None


def is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def inside(v: tuple, ranges: list[dict]) -> bool:
    """Whether version tuple `v` lies inside any range (spec §3)."""
    for r in ranges:
        lo, hi = r["introduced"], r["fixed"]
        if (lo is None or v >= vkey(lo)) and (hi is None or v < vkey(hi)):
            return True
    return False


# ---- building blocks ----------------------------------------------------------------------

def obj(value, required: tuple, optional: tuple = (), what: str = "body") -> dict:
    """`value` must be a JSON object naming every `required` field, and no field beyond
    `required` + `optional`."""
    if not isinstance(value, dict):
        raise Invalid(f"{what} must be an object")
    for name in required:
        if name not in value:
            raise Invalid(f"{what}: missing field {name!r}")
    allowed = set(required) | set(optional)
    for name in value:
        if name not in allowed:
            raise Invalid(f"{what}: unknown field {name!r}")
    return value


def integer(value, lo: int | None, hi: int | None, what: str) -> int:
    if not is_int(value):
        raise Invalid(f"{what} must be an integer")
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        raise Invalid(f"{what} out of range")
    return value


def day(value) -> int:
    return integer(value, 0, None, "day")


def version(value, what: str = "version") -> str:
    if not is_version(value):
        raise Invalid(f"{what} must be a version MAJOR.MINOR.PATCH")
    return value


def package(value) -> str:
    if not is_package(value):
        raise Invalid("package must match ^[a-z0-9][a-z0-9-]{0,63}$")
    return value


def ident(value, what: str) -> str:
    if not is_ident(value):
        raise Invalid(f"{what} must match ^[A-Za-z0-9_.:-]{{1,64}}$")
    return value


def nonempty_str(value, what: str) -> str:
    if not isinstance(value, str) or value == "":
        raise Invalid(f"{what} must be a non-empty string")
    return value


def criticality(value) -> int:
    return integer(value, 1, 5, "criticality")


def windows(value) -> list[int]:
    if not isinstance(value, list) or not value:
        raise Invalid("windows must be a non-empty list")
    seen = set()
    for w in value:
        integer(w, 0, 6, "windows item")
        if w in seen:
            raise Invalid("windows must be distinct")
        seen.add(w)
    return list(value)


def ranges(value) -> list[dict]:
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        raise Invalid("ranges must hold 1 to 10 ranges")
    out = []
    for r in value:
        obj(r, ("introduced", "fixed"), what="range")
        lo, hi = r["introduced"], r["fixed"]
        if lo is not None:
            version(lo, "introduced")
        if hi is not None:
            version(hi, "fixed")
        if lo is not None and hi is not None and not vkey(lo) < vkey(hi):
            raise Invalid("introduced must be older than fixed")
        out.append({"introduced": lo, "fixed": hi})
    return out


# ---- bodies -------------------------------------------------------------------------------

def reset_body(body) -> dict:
    obj(body, ("teams", "deployments", "feed_token", "scanner_token", "ops_token"))
    tokens: set[str] = set()

    def token(value, what):
        nonempty_str(value, what)
        if value in tokens:
            raise Invalid("tokens must be unique")
        tokens.add(value)
        return value

    if not isinstance(body["teams"], list):
        raise Invalid("teams must be a list")
    teams = {}
    for t in body["teams"]:
        obj(t, ("team_id", "token"), what="team")
        ident(t["team_id"], "team_id")
        if t["team_id"] in teams:
            raise Invalid("team ids must be unique")
        teams[t["team_id"]] = token(t["token"], "token")
    for role in ("feed", "scanner", "ops"):
        token(body[f"{role}_token"], f"{role}_token")
    if not isinstance(body["deployments"], list):
        raise Invalid("deployments must be a list")
    deps = {}
    for d in body["deployments"]:
        obj(d, ("deployment_id", "team_id", "criticality", "windows"), what="deployment")
        ident(d["deployment_id"], "deployment_id")
        if d["deployment_id"] in deps:
            raise Invalid("deployment ids must be unique")
        if not isinstance(d["team_id"], str) or d["team_id"] not in teams:
            raise Invalid("deployment team_id must be a listed team")
        deps[d["deployment_id"]] = {"team_id": d["team_id"],
                                    "criticality": criticality(d["criticality"]),
                                    "windows": windows(d["windows"])}
    return {"teams": teams, "deployments": deps, "feed_token": body["feed_token"],
            "scanner_token": body["scanner_token"], "ops_token": body["ops_token"]}


def token_body(body) -> dict:
    if not isinstance(body, dict):
        raise Invalid("body must be an object")
    has_role, has_team = "role" in body, "team_id" in body
    if has_role == has_team:
        raise Invalid("name exactly one of role and team_id")
    if has_role:
        obj(body, ("role", "token", "day"))
        if body["role"] not in ("feed", "scanner"):
            raise Invalid("role must be feed or scanner")
    else:
        obj(body, ("team_id", "token", "day"))
        ident(body["team_id"], "team_id")
    nonempty_str(body["token"], "token")
    day(body["day"])
    return body


def release_body(body) -> dict:
    obj(body, ("package", "version", "day"))
    package(body["package"])
    version(body["version"])
    day(body["day"])
    return body


def advisory_body(body) -> dict:
    obj(body, ("advisory_id", "package", "ranges", "severity", "likelihood", "day"))
    ident(body["advisory_id"], "advisory_id")
    package(body["package"])
    rs = ranges(body["ranges"])
    integer(body["severity"], 0, 100, "severity")
    integer(body["likelihood"], 0, 1000, "likelihood")
    day(body["day"])
    return {**body, "ranges": rs}


def day_only_body(body) -> dict:
    obj(body, ("day",))
    day(body["day"])
    return body


def scan_body(body) -> dict:
    obj(body, ("day", "packages"))
    day(body["day"])
    if not isinstance(body["packages"], list):
        raise Invalid("packages must be a list")
    seen = {}
    for p in body["packages"]:
        obj(p, ("package", "version"), what="package entry")
        package(p["package"])
        version(p["version"])
        if p["package"] in seen:
            raise Invalid(f"package {p['package']} listed twice")
        seen[p["package"]] = p["version"]
    return {"day": body["day"], "packages": seen}


def change_body(body) -> dict:
    obj(body, ("day",), ("criticality", "windows"))
    day(body["day"])
    if "criticality" not in body and "windows" not in body:
        raise Invalid("a change needs criticality or windows")
    if "criticality" in body:
        criticality(body["criticality"])
    if "windows" in body:
        windows(body["windows"])
    return body


def plan_body(body) -> dict:
    obj(body, ("day", "slots"))
    day(body["day"])
    integer(body["slots"], 0, 1000, "slots")
    return body


def idempotency_key(value) -> str:
    if value is None or not 1 <= len(value) <= 200:
        raise Invalid("Idempotency-Key header of 1 to 200 characters is required")
    return value
