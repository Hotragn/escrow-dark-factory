"""escrow-verify: recompute every ESCROW seal from a Band room download and the result repo.

Usage: python3 escrow_verify.py <result-repo> <room.json> [--sealed-marker band-work/sealed]

For each seat message `sealed <folder>: ... sha256:<hash>` it checks:
  1. the revealed folder `checks/<folder>` exists in the repo at HEAD and hashes to <hash>
     with the checker mandate's command (`find <folder> -type f | LC_ALL=C sort |
     xargs sha256sum | sha256sum`, run from `checks/`);
  2. the seal was posted before the first commit by another seat touching that stage
     (the stage number is read from the folder name);
  3. how many tool calls by seats other than the checker mention the sealed location
     (read access cannot be proven absent; this only reports what the log shows).
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import subprocess
import sys

SEAL = re.compile(r"sealed\s+`?([A-Za-z0-9._-]+)`?\s*:.*?sha256:([0-9a-f]{64})", re.S)


def tree_hash(parent: pathlib.Path, folder: str) -> str:
    out = subprocess.run(f"find {folder} -type f | LC_ALL=C sort | xargs sha256sum | sha256sum",
                         shell=True, cwd=parent, capture_output=True, text=True, check=True)
    return out.stdout.split()[0]


def when(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def first_commit(repo: pathlib.Path, stage: str, exclude: str) -> tuple[str, dt.datetime] | None:
    log = subprocess.run(["git", "log", "--reverse", "--format=%H|%an|%aI", "--", f"stage-{stage}/"],
                         cwd=repo, capture_output=True, text=True, check=True).stdout
    for line in log.splitlines():
        sha, author, at = line.split("|", 2)
        if exclude not in author.lower() and "lead" not in author.lower():
            return sha, when(at).astimezone(dt.timezone.utc)
    return None


def main(argv: list[str]) -> int:
    repo, room_path = pathlib.Path(argv[0]), pathlib.Path(argv[1])
    marker = argv[argv.index("--sealed-marker") + 1] if "--sealed-marker" in argv else "band-work/sealed"
    messages = json.loads(room_path.read_text())["messages"]
    seats = {m["senderId"]: m.get("senderName", "") for m in messages if m.get("senderType") == "Agent"}
    # Only the checker's own posts count, and a repeated (folder, hash) keeps its first post,
    # so another seat quoting a seal, or the checker correcting a count, is not a new seal.
    seals, seen = [], set()
    for m in messages:
        if (m.get("senderType") != "Agent" or m.get("messageType") != "text"
                or "checker" not in seats.get(m["senderId"], "").lower()):
            continue
        for hit in SEAL.finditer(str(m.get("content", ""))):
            if hit.groups() not in seen:
                seen.add(hit.groups())
                seals.append((m, *hit.groups()))
    peeks = [m for m in messages if m.get("senderType") == "Agent"
             and "checker" not in seats.get(m["senderId"], "").lower()
             and m.get("messageType") in ("tool_call", "tool_result") and marker in str(m.get("content", ""))]
    def tool_name(m):
        try:
            return str(json.loads(m.get("content") or "{}").get("name", ""))
        except (ValueError, AttributeError):
            return ""
    # A room message that mentions the path (a work order telling the checker where to seal)
    # is not access. Anything else, a shell command or a file read, is.
    talk = [m for m in peeks if tool_name(m).startswith("mcp__jam")]
    access = [m for m in peeks if not tool_name(m).startswith("mcp__jam")]
    print(f"{len(seals)} seal(s) in {room_path.name}; non-checker tool calls naming '{marker}': "
          f"{len(peeks)} ({len(talk)} room messages that mention the path, {len(access)} file or shell access)")
    first_reveal = min((when(m["insertedAt"]) for m in messages if m.get("messageType") == "text"
                        and re.search(r"revealed\s+`?stage-", str(m.get("content", "")))), default=None)
    for m in access:
        at = when(m["insertedAt"])
        rel = "before" if first_reveal is None or at < first_reveal else "after"
        print(f"  access: {seats.get(m['senderId'], '?')} at {at:%Y-%m-%d %H:%M:%S}, {rel} the first reveal")
    ok = True
    for msg, folder, claimed in seals:
        sealed_at = when(msg["insertedAt"])
        checks = repo / "checks"
        if not (checks / folder).is_dir():
            print(f"  {folder}: sealed {sealed_at:%Y-%m-%d %H:%M:%S} sha256:{claimed[:12]}  NOT REVEALED")
            ok = False
            continue
        actual = tree_hash(checks, folder)
        stage = re.search(r"(\d+)", folder)
        first = first_commit(repo, stage.group(1), "checker") if stage else None
        order = ("n/a" if not first else
                 f"before first revision {first[0][:8]} ({first[1]:%H:%M:%S})" if sealed_at < first[1]
                 else f"AFTER first revision {first[0][:8]}")
        match = "hash matches" if actual == claimed else f"MISMATCH (got {actual[:12]})"
        primary = re.fullmatch(r"stage-\d+", folder) is not None
        if not primary and first and sealed_at >= first[1]:
            order += " (supplementary seal: proves only that this folder was fixed from then on)"
        ok &= actual == claimed and (not primary or not first or sealed_at < first[1])
        print(f"  {folder}: sealed {sealed_at:%Y-%m-%d %H:%M:%S} sha256:{claimed[:12]}  {match}; {order}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
