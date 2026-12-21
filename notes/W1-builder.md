# W1 (stage 1) — service core: normative sentences

Owner: builder. Ticked [x] only when code and a test in `scratch/builder/tests/test_spec.py` cover it.

## §1 Scope
1. [x] "What a deployment runs is what its latest scan reported. Nothing else changes it."
2. [x] "A deployment is exposed to an advisory exactly while it runs the advisory's package at a version inside one of the advisory's ranges."
3. [x] "A plan upgrades only deployments whose windows include the plan's day, only packages the deployment runs, and only to a released version newer than the one it runs. It makes at most `slots` upgrades and at most one per deployment and package."  (planner = maker; builder validates nothing extra)
4. [x] "A plan makes fewer than `slots` upgrades only when no further upgrade allowed by 3 would close an open exposure." (planner)
5. [x] "An exposure's fix-by day is set when the exposure opens and never changes."
6. [x] "Days are integers and all arithmetic is exact."

## §2 Delivery
7. [x] "Deliver an HTTP service, a `Dockerfile` and a `RUN.md` with a command that builds and starts the service without manual setup."
8. [x] "the resulting image is started with `-e PORT=<port>`"
9. [x] "Runtime networking has no outbound access." (stdlib only, nothing fetched)
10. [x] Limits: 50 in flight; 1 s per request (10 s reset/import); 60 s to healthy; data volume of §2.
11. [x] "State survives a restart of the container, including one that gives the process no chance to shut down: every response the service has sent stays true after it."

## §3 Days and versions
12. [x] "Every request that changes state carries `day`, an integer 0 or more."
13. [x] "A request whose `day` is lower than the highest `day` the service has accepted is refused with `409 stale_time`, changing nothing."
14. [x] "The highest accepted `day` rises only with a `200` or `201` response."
15. [x] "A day `d` is in a deployment's windows when `d mod 7` is one of its `windows`."
16. [x] Version grammar: three non-negative integers of at most 9 digits, dots, no leading zero; else 422.
17. [x] "Versions compare component by component, as numbers."
18. [x] Range inside-ness; "When both are versions, `introduced` is older than `fixed`." (else 422)
19. [x] Package name `^[a-z0-9][a-z0-9-]{0,63}$`; ids `^[A-Za-z0-9_.:-]{1,64}$`; order = string compare.

## §4 Runtime contract
20. [x] "`GET /health` returns `200` once the service is ready."
21. [x] Error shape `{"error": {"code", "message"}}`.
22. [x] "A malformed body, a missing field, a wrong type or a value out of range is `422 validation_failed`."
23. [x] "A request body, or an object inside it, with a field that is not named for it is `422 validation_failed`."
24. [x] "An unknown id in a path is `404 not_found`."
25. [x] Check order: token, permission, path ids, body, repeated key, stale_time, state.
26. [x] `POST /_test/reset` replaces all state, `204`; invalid body 422 changes nothing; reset field rules (unique non-empty ids/tokens, criticality 1..5, windows non-empty distinct 0..6, team listed); after reset day 0 and empty.

## §5 Callers
27. [x] Bearer token required except /health and /_test/; missing/unknown 401 unauthenticated; known but not allowed 403 forbidden.
28. [x] Caller permission table.
29. [x] "Another team's deployment is `404 not_found` to a team, not `403`."
30. [x] POST /tokens: exactly one of `role` (feed|scanner) / `team_id` (+ token, day) else 422; unknown team 404; token held or ever held 409 token_taken; old token unknown after; answer omits token.

## §6 Releases
31. [x] POST /releases 201 echo; "A package exists once it has a release."; duplicate 409 already_released.

## §7 Advisories
32. [x] POST /advisories: ranges 1..10, severity 0..100, likelihood 0..1000; package need not be released; known id 409 already_exists; 201 shape with published_day, exploited_day null.
33. [x] POST /advisories/{id}/exploited 200; already flagged 409 already_exploited.
34. [x] GET /advisories/{id} (ops).

## §8 Deployments and scans
35. [x] Scan list replaces; empty = runs nothing; dup package 422; unreleased 409 unknown_release; 200 {"deployment"}.
36. [x] GET /deployments/{id}: team own, ops; packages in package order; last_scan_day null before first scan.
37. [x] Changes: day + at least one of criticality/windows; new values from change day; does not move fix_by of open exposures.

## §9 Exposures
38. [x] Opens on the day rule 2 starts to hold (scan or advisory publication); closes when it stops; reopening = new exposure.
39. [x] Fields; fix_by bands 7/30/90/180; exploited; overdue (highest accepted day > fix_by).
40. [x] GET /exposures order, team scoping, deployment_id filter (404), limit 1..500 default 100, after `<dep>/<adv>`, 422 on bad limit/after, has_more.

## §10 Plans
41. [x] POST /plans: slots 0..1000; 201 echo; one plan per day 409 already_planned; plan changes nothing a deployment runs.

## §11 Summary
42. [x] weight formula; GET /summary as of highest accepted day: day, open_exposures, overdue, exploited_open, risk.

## §12 Retries
43. [x] Idempotency-Key 1..200 chars required on the 7 POSTs, else 422.
44. [x] Keys scoped to caller, survive token change.
45. [x] Same key + same body → first response (status, body), no second effect, incl. refusals.
46. [x] Same key, different body or different path → 409 idempotency_key_reuse.
47. [x] Repeat recognised before stale_time.
48. [x] Repeat recognised after restart.

## §13 State transfer
49. [x] GET /_test/export document; POST /_test/import 204 restores everything incl. day and §12 responses.
50. [x] Import of a foreign document is 422 and changes nothing.

## Readings taken (reported to lead)
- R1 /tokens body per world_1.py: {role: feed|scanner, token, day} or {team_id, token, day}.
- R2 A request is recorded under its key only once it passes token, permission, path ids and body; its response (incl. stale_time/state refusals) is replayed.
- R3 An exposure that keeps holding across a version change is the same exposure; `version` shows the current one.
- R4 Unknown query parameters on GET /exposures are ignored; a repeated query parameter is 422.

## Evidence (scratch run before commit)
- `python3 test_spec.py URL` (notes/builder-tests/): 119/119 checks, local process and container.
- `python3 quarter.py URL 1` (world_1 seed 1, default volume, audit every 15 days + key replay): pass, slowest call 0.080 s.
- `killtest.py`: 40 releases, scan, advisory, plan, then `docker kill -s KILL` + `docker start`: every response replays identically, summary unchanged, stale_time still enforced.
- Rules 3/4 (items 3, 4) are the planner's (maker); the world_1 run checks them on every plan.
