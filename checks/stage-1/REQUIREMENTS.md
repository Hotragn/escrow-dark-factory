# Exposure stage 1 — numbered requirements (checker seal)

Written from the stage-1 specification text only (lead's messages 1/2, 2/2), before any
revision of stage 1 existed. Each probe in probes.py names the requirement(s) it covers.

## §1 Scope / invariants
- R1  What a deployment runs is what its latest scan reported; nothing else (plans included) changes it.
- R2  Exposed exactly while it runs the advisory's package at a version inside one of the advisory's ranges.
- R3  Plan upgrades only deployments whose windows include the day, only packages it runs, only to a released version newer than the running one; at most `slots` upgrades; at most one per (deployment, package).
- R4  Fewer than `slots` upgrades only when no further rule-3 upgrade would close an open exposure.
- R5  An exposure's fix-by day is set when it opens and never changes (not by changes, not by later scans keeping it open).
- R6  Teams and deployments exist before they can be referenced (unknown ids are 404).
## §2 Delivery
- R7  Dockerfile + RUN.md; image starts with `-e PORT=<port>`; no outbound network at run time.
- R8  Start to first healthy response <= 60 s.
- R9  Up to 50 concurrent requests in flight handled correctly.
- R10 Data volume up to 20 teams/300 deployments/100 packages/3000 releases/600 advisories/30 pkgs per deployment/180 days.
- R11 Per-request time limit 1 s (10 s for reset/import).
- R12 State survives a restart including a hard kill: every response sent stays true.
## §3 Days, versions, ranges, names
- R13 Every state-changing request carries `day`, integer >= 0 (else 422).
- R14 `day` lower than the highest accepted day is `409 stale_time`, changing nothing; equal day is fine.
- R15 Highest accepted day rises only with a 200/201 response.
- R16 Day d is in windows when d mod 7 is in `windows`.
- R17 Version grammar MAJOR.MINOR.PATCH, <=9 digits each, no leading zero, nothing else; otherwise 422.
- R18 Versions compare numerically per component (1.10.0 > 1.9.0).
- R19 Range semantics: introduced null or v >= introduced; fixed null or v < fixed. Both versions => introduced older than fixed (else 422).
- R20 Package name `^[a-z0-9][a-z0-9-]{0,63}$`; ids `^[A-Za-z0-9_.:-]{1,64}$` (else 422).
- R21 Orders by names/ids compare as strings character by character.
## §4 Runtime contract
- R22 GET /health 200 once ready.
- R23 Error body `{"error":{"code","message"}}` with the given status.
- R24 Malformed body / missing field / wrong type / out of range => 422 validation_failed.
- R25 Unknown field in body or any object inside => 422.
- R26 Unknown id in a path => 404 not_found.
- R27 Check order: token, permission, path ids, body, repeated key, stale_time, state.
- R28 POST /_test/reset replaces all state, 204; invalid body 422 and changes nothing.
- R29 Reset body rules: unique non-empty ids and tokens; criticality int 1..5; windows non-empty distinct ints 0..6; team_id must be listed.
- R30 After reset highest day 0; no releases/advisories/scans/plans.
## §5 Callers
- R31 Bearer auth required except /health and /_test/*; missing/unknown => 401 unauthenticated.
- R32 Known token not allowed => 403 forbidden (permission table).
- R33 Another team's deployment is 404 to a team.
- R34 POST /tokens (ops): exactly one of role (feed|scanner) / team_id (wire shape per world_1.py), token, day; 200 {"token":{"team_id",...,"day"}} without the token.
- R35 Unknown team 404; token held or once held by any caller => 409 token_taken.
- R36 After rotation the old token is unknown (401), new one acts as that caller.
## §6 Releases
- R37 POST /releases (feed) 201 echo {package,version,day}; duplicate => 409 already_released.
## §7 Advisories
- R38 POST /advisories (feed): ranges 1..10, severity 0..100, likelihood 0..1000; 201 with published_day and exploited_day null; package need not be released.
- R39 Known advisory_id => 409 already_exists.
- R40 POST /advisories/{id}/exploited (feed) 200 with exploited_day=day; again => 409 already_exploited; unknown => 404.
- R41 GET /advisories/{id} (ops) => {"advisory":{...}}.
## §8 Deployments, scans, changes
- R42 POST scans (scanner): list replaces everything; empty list runs nothing; duplicate package 422; unreleased package/version 409 unknown_release; 200 {"deployment"}.
- R43 GET /deployments/{id} (team own, ops): fields; packages in package order; last_scan_day null before first scan.
- R44 POST changes (ops): day plus at least one of criticality/windows (validated as §4); 200 with new values.
- R45 From the change's day on the new values apply to record, weights and later plans; change does not move open fix_by.
## §9 Exposures
- R46 Opens on the day rule 2 starts to hold (scan or publication); closes when it stops; holding again => new exposure (new opened_day).
- R47 Exposure fields: version = running version; fix_by bands 90+:7, 70-89:30, 40-69:90, <40:180; exploited once flagged; overdue when highest accepted day > fix_by.
- R48 GET /exposures: open exposures ordered by deployment_id then advisory_id; team sees own only; ops all.
- R49 Query: deployment_id filter (unknown / other team's => 404); limit 1..500 default 100; after=`<dep>/<adv>` continues strictly after; bad limit/after => 422; has_more.
## §10 Plans
- R50 POST /plans (ops) {day, slots 0..1000} => 201 {"plan":{day,slots,upgrades}}; one per day, second => 409 already_planned.
- R51 Upgrade closes an exposure when its version is outside the advisory's ranges; plan changes nothing that runs.
## §11 Risk
- R52 weight = criticality(on d) x severity x (10 if exploited_day <= d) x (5 if d > fix_by).
- R53 GET /summary (ops): day = highest accepted, open_exposures, overdue, exploited_open, risk = sum of weights on that day.
- R54 Loss (objective): measured with the world_1 simulator; candidate vs §14 starting policy vs last accepted.
## §12 Retries
- R55 Listed POSTs require Idempotency-Key 1..200 chars; missing/invalid => 422.
- R56 Same key + same body => first response again (status and body), no second effect; includes refusals.
- R57 Same key with different body or different path => 409 idempotency_key_reuse.
- R58 Keys scoped to caller, not token (kept across rotation); different callers may use the same key independently.
- R59 Repeat recognised before stale_time; recognised after a restart.
## §13 State transfer
- R60 GET /_test/export => document; POST /_test/import restores; 204; service then behaves as the exporter (incl. stored responses, highest day, tokens).
- R61 Import of a document the service did not produce => 422 and changes nothing.
## §14
- R62 Reference behaviour for loss comparison: the §14 starting policy (implemented by checker from the spec text, in checker scratch, for measurement only).
