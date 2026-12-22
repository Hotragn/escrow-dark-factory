# ESCROW: a dark factory whose checker locks its tests before the code exists

Team: Hotragn Pettugani (GitHub: hotragn), a team of one. Track: Exposure.

Four Claude Code seats in one Band room built this service from the stage specs, starting from my one dispatch message. One other message reached the room from outside the band, and FACTORY.md quotes it in full (see Integrity below). The factory's one idea: before any code exists, the checker writes its probes and picks held-out simulator seeds from the spec alone, keeps them in a folder outside the repository, and posts the SHA-256 of that folder in the room. When the first revision arrives, it commits the folder unchanged, so anyone can recompute the hash, and it alone accepts or rejects. Its findings come from tests that were fixed before the code they judge was written.

## The run in numbers

All values come from room.json, git and usage.json (FACTORY.md shows how each was measured).

| | |
|---|---|
| Stage reached | None accepted. The checker's gate on the last revision, `ca8f6c9`, never posted a verdict (its private notes show probes, kill drills and three held-out seeds passing) and the band posted no final report. Our no-network harness run on a fresh clone of `ca8f6c9` passes stage 1 on the shipped checks; that is our measurement, not a band verdict. |
| Messages from outside the band | 2: my dispatch, and a restart notice posted under the Lead's identity at 23:19 UTC (FACTORY.md, "Operator actions outside the room") |
| Delivery time, first to last seat message | 10 h 19 min over every seat entry, 10 h 13 min over the seats' text messages; both include 560 min while the machine was paused |
| Stage-1 seal | 7 min after the dispatch, 89 min before the first stage-1 commit |
| Builder and maker access to the sealed folder before the reveal | 0 of their 138 tool calls (counted from the tool-call log in room.json) |
| Verdicts | 0 ACCEPT. 1 REJECT announced (`88b7c89`, finding F1, fixed 28 s later and confirmed). F2 ruled a machine stall on `32177c4`. 1 of the checker's own probes withdrawn. |
| Model spend (list price, from usage.json) | $21.27: claude-opus-5-5 $19.40, claude-sonnet-5-5 $1.87 |
| Commits | 7 by the seats: the lead's repository start, the checker's reveal (under the builder's git name), and five by the builder and maker |

## How to read this repository

| Path | What it is |
|---|---|
| `stage-1/` | The band's service, one complete, buildable folder per stage. Written only by the seats; we never edited them. |
| `room.json` | The full Band session, downloaded unchanged from the Band console. |
| `usage.json` | Seat token usage, from the kickoff harness's `usage` command. |
| `mandates/` | The four seat mandates, byte-identical to what each seat loaded. Generic: no product detail. |
| `FACTORY.md` | Seats, design choices and their cost, measured time and spend, what failed, how a bad result gets caught, and how to stand the factory up yourself. |
| `checks/` | The checker's sealed probes and seeds, committed by the checker at reveal time. |
| `notes/` | The builder's requirement checklist and its own tests (band-written, outside the stage folders). |
| `tools/` | Our own measuring, verification and setup tools (not band code), described in FACTORY.md. |

## Verify the seals yourself

```sh
python3 tools/escrow_verify.py . room.json
```

It finds every `sealed <folder>: ... sha256:<hash>` post by the checker in the room, recomputes the hash of the revealed folder under `checks/`, and checks that the seal was posted before the stage's first revision commit. What that proves: the tests were fixed before the code existed. It does not prove nobody looked; that rests on the mandates and on the tool-call log in room.json, which the script also scans.

## Run the service

Each stage folder has its own `RUN.md`. For stage 1:

```sh
cd stage-1
docker build -t exposure-s1 . && docker run --rm -e PORT=8080 -p 8080:8080 exposure-s1
```

Add `-e EXPOSURE_PLANNER=reference` to run the spec's starting policy instead of the band's improved planner.

## Integrity

- Stage code, `checks/` and `notes/` are the band's alone; no one outside the band wrote or edited a file in them.
- room.json and usage.json are unedited tool output. usage.json leaves out four sub-minute wiring-check sessions from a separate throwaway room; FACTORY.md lists them.
- At 23:19 UTC, after the seats stalled during a machine pause, a restart notice was posted into the room under the Lead's identity from outside the Lead's session. We count it as human input. Seat sessions and the Band daemon were also restarted from outside, and the seats' shared Claude login was restored twice. FACTORY.md ("Operator actions outside the room") lists every event with its time and evidence.
- Practice runs happened earlier outside Band, on a local relay, to test the mandates. None of their code is in this repository.
