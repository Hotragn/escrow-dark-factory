# FACTORY.md: ESCROW

ESCROW is a four-seat software factory for Band Desktop. One rule shapes it: no seat grades its own work, and the band can show it. Before any code for a stage exists, the checker writes its tests from the specification alone, draws held-out simulator seeds, and posts a SHA-256 of all of it in the room. When the first revision arrives, it commits the sealed folder unchanged to the repository, and anyone can recompute the hash. The checker is the only seat that can accept work.

This file is meant to be enough to stand the factory up on a different problem. Every number below was printed by a command over the run's own records (room.json, git, usage.json, check reports). Where we could not measure something, we say so.

## Seats

| Seat | Harness | Model | Effort | Owns | Never does |
|---|---|---|---|---|---|
| Lead | Claude Code | claude-sonnet-5-5 | high | Reading each stage's spec when it opens, numbered work orders with the full spec pasted in, interfaces between modules, rulings quoted from the spec, freezing a stage on the checker's ACCEPT, the final report | Writes product code, accepts work on its own judgement |
| Builder | Claude Code | claude-opus-5-5 | high | The service core: interface, state, validation, durability, concurrency, packaging | Opens the sealed folder before the reveal |
| Maker | Claude Code | claude-opus-5-5 | high | Disjoint parts the lead assigns: decision logic measured against the spec's reference behaviour (kept as a mode chosen by an environment variable), and any user interface (design record, state list, contact sheet at 390, 820 and 1440 px) | Grades its own work, tunes on sealed seeds |
| Checker | Claude Code | claude-opus-5-5 | high | Sealing spec-only probes and held-out seeds before code exists, revealing them, running every check from a fresh clone under grading conditions, held-out play, burst, hard-kill and largest-volume drills, the only ACCEPT | Edits product code, reports a number it did not measure |

The mandates are in `mandates/`, byte-identical to what each seat loaded (Band passes each one to its seat as the operator briefing; we compared them byte for byte with the briefing files of the running seats). They name no endpoint, field, error code or other track detail: the task and the spec arrive in the dispatch. The harness vocabulary scan is clean on all four.

## How a stage runs

1. One human dispatch for the whole run names the spec files, the result repository, a folder for sealed material outside it, the check commands for this machine and a stop time. The design intends it to be the only human input.
2. The stage opens. The lead reads only this stage's spec, copies the previous frozen folder forward, and sends the full spec to every seat, checker first.
3. The checker numbers every normative sentence, writes black-box probes, draws held-out seeds, stores them in the sealed folder and posts `sealed <folder>: <n> requirements, <n> probes, <n> seeds, sha256:<hash>`. Builders may build in scratch at once, but commit nothing to the stage folder until the seal is in the room.
4. The lead posts numbered work orders (W1, W2, C1) on disjoint paths, each with the spec pasted in. Builder and maker build in parallel and post full revision hashes.
5. The checker reveals the seal (copies the folder unchanged into `checks/`, commits it, recomputes the hash), then runs everything from a fresh clone: supplied checks under grading conditions, its probes, held-out play, a burst, a hard kill. It posts ACCEPT or REJECT with numbered findings (spec quote, input, expected, observed, reproduction).
6. Fixes come back as commits through the room. A builder can dispute a finding with a spec quote; the lead rules; a probe the checker misread is withdrawn in the room and counted. Five repair rounds per stage is the cap, after which open findings become the stage outcome.
7. On ACCEPT and a claimed stage, the lead freezes the folder and opens the next spec.

## The submitted run

One dispatch at 21:46 UTC on 21 Dec 2026, in a fresh room with a fresh result repository and a fresh seat config (see "Clean seats, with one gap"). It was not the only message from outside the band: at 23:19 UTC a restart notice was posted into the room under the Lead's identity by an operator session on this machine that left no transcript, outside the Lead's own session. We count it as human input, and "Operator actions outside the room" below quotes it in full.

What happened on stage 1, from room.json and git:

| UTC | Seat | Event |
|---|---|---|
| 21:46 UTC | human | The dispatch. |
| 21:53 UTC | checker | Sealed stage-1 (62 requirements, 32 probes, 10 seeds) and a separate reference set, `stage-1-ref`. |
| 23:19 | operator | Restart notice posted under the Lead's identity (see "Operator actions outside the room"). |
| 23:23 | maker | Planner committed (`73079a9`), the first stage-1 code, after the seal. |
| 23:27 | builder | Service core committed (`88b7c89`), with 119 of its own spec tests passing. |
| 00:25 | builder, checker | Handoff of `88b7c89`; the checker revealed both seals into `checks/` (`6027288`). Both hashes match. |
| 05:19 | checker | Withdrew its own probe V2 and sealed a corrected copy (`stage-1-b`), noting that a seal after the reveal proves nothing about timing. |
| 05:20 | checker | Finding F1 and an announced REJECT of `88b7c89`. |
| 05:20 | builder | Fix `32177c4`, 28 seconds after the finding. |
| 07:55 | checker | Interim on `32177c4`: F1 fixed, probes 27 of 28 with 1 withdrawn and its replacement passing, hard kill intact, slowest probe 0.056 s. New finding F2: two late answers in held-out play. |
| 07:58 | builder | `ca8f6c9`: one send per response with TCP_NODELAY, and a preallocated log flushed with `fdatasync`. The lead moved the gate to it. |
| 08:00 | checker | F2 on `32177c4` ruled a machine stall (below). Started the gate on `ca8f6c9`. |
| 08:02 to 08:03 | checker | In its own notes (thoughts in room.json, never posted to the room): held-out play on `ca8f6c9` passed the audit on three seeds, each under the starting policy's loss; three hard kills during a write burst lost no acknowledged write; 27 of 28 probes passed, the one failure being the withdrawn V2. It started the full held-out set and said the verdict would come by 10:00 UTC. |
| 08:05 | checker | Last entry in room.json: a tool call waiting on its gate logs. |
| 08:08 | Band | Respawned the checker's and builder's runtimes (Band's task feed, not part of the export). No seat sent anything after this. |

The stage did not finish. The checker's notes at 08:02 to 08:03 read like a passing gate, but a verdict in this factory is a posted message, and it never posted one. It never posted ACCEPT, so the lead froze nothing and no later spec was opened. The band posted no final report: every seat went quiet after 08:05 UTC and was still quiet at the dispatch's stop time, 15:15 UTC. The `stage-1/` folder in this repository is the band's last revision, `ca8f6c9`, unaccepted. Our own no-network run of the official harness on a fresh clone of `ca8f6c9` passes stage 1 on the shipped checks (highest contiguous stage 1; the harness notes that its shipped checks are a subset of the judging tests). That is our measurement, not the checker's verdict, and we do not present it as one.

Did the builders look? The tool-call log in room.json records every shell command and file read the seats made. Of the builder's and maker's 138 tool calls, 0 touched the sealed folder before the reveal. (Two of the lead's room messages mention the folder's path, to tell the checker where to seal; `tools/escrow_verify.py` lists messages and file access separately.)

Seal timing on stage 1: the checker posted its seal 7 minutes after the dispatch, and the first stage-1 commit by a builder seat came 89 minutes after the seal. Sealing never held up the builders.

## A bad result it caught

On the first full stage-1 revision (`88b7c89`), the checker's sealed probe X1 sent a JSON document that is a bare string to the import endpoint. The spec says an import of a document the service did not produce is `422 validation_failed` and changes nothing. The service answered `500 internal`. Eight other junk bodies (`5`, `null`, `[]`, `{}`, `true`, `1.5`, `{"x":1}`) were already handled; only a top-level string slipped through, because the decoder re-parsed any string body as JSON. The checker posted finding F1 with the spec quote and a one-line `curl` reproduction at 05:20:18 UTC. The builder's fix commit `32177c4` (`exposure/service.py` +4/-5, plus 12 new junk-body tests of its own) landed 28 seconds later (its tool calls in room.json: a grep at 05:20:22, the edit at 05:20:29, its tests at 05:20:40, the commit at 05:20:46), its reply naming the revision 6 seconds after the commit, and the checker's next gate confirmed X1 passes. No one prompted the fix except the checker's finding.

The same gate also produced a finding against the checker itself: probe V2 sent a valid advisory where it meant to send an invalid one, so the service was right to accept it. The checker withdrew V2 in the room, counted it, and sealed a corrected probe separately (`stage-1-b`), noting that a seal made after the reveal proves nothing about timing.

F2 is the case where the factory refused to blame the code. Held-out play on `32177c4` broke on two seeds (616425781 and 344838353) with a response over the spec's 1-second limit, while every answered call took 0.08 s or less. The checker did not call it a service failure. It replayed the seeds with two detectors running beside the service, one for host pauses (a process that sleeps 10 ms at a time) and one for slow disk syncs, under a rule the lead fixed in advance: a late answer with neither detector firing counts against the service, a late answer during a host pause does not. On the replay, the next late answer (`GET /advisories/ADV-0029` after 4,519 calls) came at the same moment the host-pause detector logged a 17.25 s gap, so the checker ruled it a machine stall. Meanwhile the builder found a real cost in its own code: headers and body went out in two writes, so every response waited on the client's 40 ms delayed acknowledgement. Its `ca8f6c9` sends each response once with TCP_NODELAY (median 46 ms to 0.3 ms by its own measurement) and moves the log to a preallocated file flushed with `fdatasync`. On `ca8f6c9` the checker's notes record the same two seeds completing with the slowest call at 0.027 s, but its gate never finished, so that revision has no verdict.

## Design choices and what they cost

- **Seal before build.** The checker's work moves in front of the code instead of behind it. Cost in this run: none on the critical path. The stage-1 seal came 7 minutes after the dispatch, long before the first commit.
- **The checker never reads the code to judge it.** Black-box review catches what an author's own tests share blind spots with: the builder's 119 own spec tests passed on `88b7c89`, and F1 still got through them. Cost: every finding needs an exact reproduction, which the mandate requires.
- **Two builders on disjoint paths.** The maker owned the planner (decision logic measured against the spec's starting policy, behind `EXPOSURE_PLANNER=reference`) while the builder owned the service core. The planner was committed first and the core integrated it unchanged.
- **Reference behaviour kept as a mode.** Anyone can rerun the comparison with `-e EXPOSURE_PLANNER=reference` and no code change.
- **Held-out by construction.** Besides the sealed seeds, the checker derives a second seed set from each candidate's commit hash, and the maker declared its tuning seeds in the room before tuning.
- **Gate thoroughness costs wall-clock time.** Held-out quarter play and drills on a shared 8-CPU machine are slow, and this run's gates were the longest part of the stage. In this run the first gate took 4 h 55 min of wall-clock time from handoff (00:25) to the announced REJECT (05:20), and the second 2 h 35 min (05:20 to the 07:55 interim). Most of both was machine pauses and a stalled band, not work: the silent stretches listed below cover 287 and 146 of those minutes.
- **Lead on Sonnet.** The lead plans and routes but writes no code, so the cheaper model handles the low-volume seat.
- **Clean seats, with one gap.** Each seat runs Claude Code with a config directory holding only the login credential, with synced plugins, hooks and claude.ai connectors turned off, no CLAUDE.md and an empty memory folder, and web tools, subagents and cross-session tools denied. Skills still got through: Band attached six video-tool skills to every seat and the Claude account synced twelve document and design skills (algorithmic-art, canvas-design, docs, docx, google-workspace, import-memory, mcp-builder, morning, pdf, pptx, skill-creator, xlsx), alongside Claude Code's built-in skills. No seat invoked any of them: 0 Skill calls in room.json and none in the seats' session logs. The rulebook counts a skill a seat loads as part of its mandate. We did not choose these and did not copy their 143 files into `mandates/` (they are public, generic skills, and `harness check` reads every `.md` there as a seat). We scanned them with the track vocabulary instead: two generic tokens appear, `not_found` in mcp-builder's evaluation script and a regular-expression fragment in the office helpers; nothing names this track. Next time the seat configuration should switch skills off too. The seats used two MCP servers, both Band's (room messages and shared tasks).

## Cost and time

From usage.json (`python -m harness usage`), priced with the harness's own price table:

| Model | Seats | Input | Cache write | Cache read | Output | Cost (USD) |
|---|---|---:|---:|---:|---:|---:|
| claude-opus-5-5 | builder, maker, checker | 498 | 1,791,645 | 30,333,414 | 218,413 | 19.40 |
| claude-sonnet-5-5 | lead | 132 | 486,776 | 3,896,145 | 26,801 | 1.87 |
| **Total** | | | | | 245,214 | **21.27** |

The seats ran on a Claude subscription, so this is the list-price equivalent, not a bill. usage.json leaves out four short sessions (21:45 to 21:46 UTC, under a minute each) in which the seats answered a wiring check in a separate throwaway room just before the dispatch; they are not part of the submitted room.

Delivery time, first to last seat message in room.json: **10 h 19 min** counting every seat entry (the last is a checker tool call at 08:05 UTC); **10 h 13 min** counting only the seats' text messages (the last at 08:00 UTC). Of that, 560 minutes passed with no room event. For most of them the virtual machine was paused (Band's daemon log has gaps over the same stretches). After the last seat entry, outside the delivery time, the band sat idle for good while the machine was running, because no seat resumed. We report the time as measured.

| Seat | Room messages | Tool calls | Commits (git author) | Commit commands in the room |
|---|---:|---:|---:|---:|
| Lead | 13 | 37 | 1 | 1 |
| Builder | 8 | 96 | 5 | 4 |
| Maker | 3 | 42 | 1 | 1 |
| Checker | 11 | 105 | 0 | 1 |

Room messages count what each seat's own session sent: the Lead column leaves out the restart notice posted under its identity from outside, and the Checker column leaves out one Band redelivery of an earlier message (05:15 UTC, word for word its 00:27 message). The two commit columns differ because the checker's reveal commit carries the builder's name (see "What failed").

## How the factory catches and recovers from bad work

- Spec-only probes sealed before code. The shipped sample checks are wiring help, not evidence.
- Every verdict runs from a fresh clone at the exact revision, under grading conditions (no network, 2 vCPU, 3 GiB).
- Drills on every candidate: a burst at the stated concurrency, a hard kill and restart that re-checks every earlier answer, the slowest response against the stated limit, the largest stated data volume.
- Decision-logic changes are accepted only with zero broken rules, late answers or misreports, and no regression against the last accepted revision.
- Recovery is designed to need no human: work orders, verdicts and receipts live in the room and in git, so a seat that resumes can pick up from them. This run showed the limit of that design (next section).

## What failed

From the submitted run:
- **A stalled band does not wake itself.** When the machine paused, seat turns died with it. Band's supervisor respawned the runtimes, but a respawned seat waits for a message, and every seat was waiting for another. Three times this left the band idle. The first time (21:58 UTC) an operator restarted the seat sessions and posted a restart notice under the Lead's identity, which we count as steering. The second time (00:27 UTC, a machine pause until 05:15) an operator restarted the Band daemon at 05:16 UTC, and the checker then resumed its gate from its own session. The third time (08:08 UTC, the checker in the middle of its gate on `ca8f6c9`) nobody intervened, and the band stayed idle for the rest of the run, so no verdict on `ca8f6c9` and no final report exist. The fix belongs in the factory, not the room: a lead mandate rule plus a heartbeat that re-sends open work orders after a silence, so no operator is ever tempted to type.
- **The checker committed under the builder's name.** The builder and maker mandates say "Configure git with your seat name"; the checker mandate does not. The checker's reveal commit `6027288` therefore took the repository-level identity the builder had set, so git shows it as the builder's. The room's tool log shows the checker ran that commit at 00:25:18 UTC. A one-line addition to the checker mandate fixes it; we did not change any mandate during the run.
- **Gates were slow on this machine.** The first gate ran 4 h 55 min from handoff to the announced REJECT and the second 2 h 35 min, mostly inside machine pauses. The checker's session died twice during the first gate, and the machine paused for hours, so the first verdict took far longer than the hour the mandate asks for.
- **Late answers we could not attribute at first (F2).** Held-out play broke on two seeds with a response over the 1-second limit, while every other call took 0.08 s or less. The checker refused to guess. It replayed the seeds with one detector for host pauses and one for slow disk syncs before deciding. On `32177c4` the late answer coincided with a 17.25 s host pause, so it was ruled a machine stall. The gate on the next revision, `ca8f6c9`, never finished.

From local practice runs with the same mandates (practice runs used a small local relay instead of Band, and their code was thrown away):
- **Builders committed before the seal.** In the first practice run both builders committed one to two minutes before the checker's seal, so the seal proved nothing for that stage. The builder and maker mandates now forbid committing to a stage folder until the seal is posted.
- **A reference mode behind a code constant.** To compare against the starting policy we had to edit a line of source. The maker mandate now asks for an environment variable documented in the run notes.
- **No time limit in the dispatch.** A run that hits a long machine pause can run past any deadline. The dispatch now carries a stop time.
- **A gate slower than the build.** The checker's first practice gate took 72 minutes because it played every seed against three versions at the largest volume. The mandate now plays at the default volume, with one largest-volume seed per set for the time limits.

## Operator actions outside the room

Everything outside the band that touched the run, from the room log, the seats' session logs and Band's daemon log (`~/.jam/logs/jamd.log`):
- **A message in the room under the Lead's identity, from outside the Lead's session (23:19 UTC).** No tool call of the Lead's session sent it, the Lead's session log has no entries between 21:55 and 23:24 UTC, and Band later told the Lead it had been "sent through your agent identity, possibly from another session". It was posted by an operator session on this machine that left no transcript, after the seats had stalled during a machine pause. Full text:
  > @[[164c2e0f-1476-47ac-bd00-5ab7d858c55d]] @[[770e53e8-059c-4fec-a590-a550b1605d62]] Stage 1 stalled mid-build. Your scratch work is still there: builder copied maker's planner.py into scratch/builder/stage-1 and wrote the Dockerfile and RUN.md, and nothing has been committed to the result repo yet. Resume from those scratch folders now. Builder, finish the service core, integrate planner.py, run your tests, then copy stage-1 into the result repo and commit it. Maker, finish PLANNER.md and commit only your two files. Tell checker when the stage-1 commit is ready for the gate. Do not wait for another message.


  It told the builder and maker the state of their scratch folders and to resume. That is steering under the rules, and we count it as human input.
- **Seat session restarts (23:16:45 to 23:18:21 UTC):** four restart requests to the Band daemon (builder twice, lead, checker), after the shared Claude login had signed the seats out. Two one-line `claude` calls with the seat configuration ("Reply with OK only", at 23:16 and 23:19 UTC) checked that the login worked; they ran outside the workspace and are not in usage.json.
- **Band daemon restart (05:16:13 to 05:17:19 UTC):** an operator stopped and started the daemon one minute after the machine came back from a pause that began at 00:27 UTC; the four seats resumed their own sessions.
- **The shared Claude login.** Twice an outside refresh of the credential the seats share signed them out (errors in the room at 23:14 UTC for the builder and 07:51 UTC for the checker). It was restored from the machine's own login, and from 07:53 UTC a watcher script did this automatically. It carries no content.
- **Band's own supervisor** respawned seat runtimes after pauses (21:57, 00:27, 08:08, 13:03 and 15:02 UTC). Band labels some events "steering inbound Band message ... into active turn"; every message those events name is a seat's own message to another seat, not human input.
- We read the room with the read-only `band room messages` command and the repository with `git log`. We wrote nothing to either after the dispatch, apart from the message and restarts above.

## Our own tools (not band code)

- `tools/nonet-check`: on our machine Docker's isolated mode cannot route between containers, so this runs the official harness with the service in a container with no network (2 vCPU, 3 GiB) and the test runner joined to its network namespace. Same arguments as `harness run`.
- `tools/escrow_verify.py`: recomputes every seal from room.json and git, checks it was posted before the stage's first revision, and counts tool calls by other seats that name the sealed path. What a seal proves: the checks were fixed before the code existed. It does not prove nobody looked; that rests on the mandates and the tool-call log.

## Set it up yourself

1. Install Band Desktop (or the `band` CLI) and sign in. Install Claude Code and log in.
2. Create four Claude Code agents named Lead, Builder, Maker and Checker with the models above, each with its mandate file as instructions, the workspace as working directory, a permission mode that does not wait for approval, and web tools and subagents denied. Our script: `tools/create-seats.sh`.
3. Give the band's runtime a Claude config directory with only the credential (`tools/seat-config.sh`). A credential alone is not enough: from its third start the account syncs in its plugins (with their skills, hooks and MCP servers) and its claude.ai connectors. The script turns every synced plugin and all hooks off in that directory's settings and checks a clean start; connectors go off with `ENABLE_CLAUDEAI_MCP_SERVERS=false`. It does not yet remove synced skills: delete or disable them in that config directory too (this run's gap). Start the daemon in a scrubbed environment (`tools/start-daemon.sh`).
4. Make a workspace with your task's material, an empty result repository and a sealed folder outside it (`tools/make-workspace.sh`).
5. Paste one dispatch into a room with all four seats: what to build, where, the spec files in order, the check commands and a stop time (`tools/dispatch-template.md`). Then leave the room alone.
