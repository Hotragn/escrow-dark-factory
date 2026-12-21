# Planner — design record (stage 1)

Owner: maker. Files: `exposure/planner.py` (this record sits beside it).

## What it decides

`POST /plans` asks for the day's upgrades. Spec §1 rules 3 and 4 are hard constraints:
upgrades only for deployments in today's window, only for packages they run, only to a
released version newer than the running one, at most `slots`, at most one per
(deployment, package). The plan may be short only if no further upgrade would close an
open exposure. Which upgrades fill the plan is our choice. The objective is the quarter's
**loss** (§11): the sum over days of the weights of the exposures that still hold after that
day's plan has been carried out.

Interface (fixed by lead):
`plan_upgrades(day, slots, deployments, releases, advisories, exposures) -> [{deployment_id, package, version}]`,
sorted by `deployment_id` then `package`. Python standard library only. Deterministic.
Exact integer arithmetic.

## Modes (environment variable `EXPOSURE_PLANNER`)

| value | behaviour |
|---|---|
| unset or `improved` | the improved planner below (default; the Dockerfile sets nothing) |
| `reference` | the §14 starting policy, word for word: the baseline and the fallback |

The improved plan is re-checked against rules 3 and 4 (`_check`) before it is returned. If
`plan_improved` raises, or its plan fails the check, the planner writes one line to stderr
(`planner: improved plan for day D refused (...); using reference`) and returns the
reference plan for that request only. It never falls back silently.

## Improved policy

For every in-window deployment and every package it runs that has a newer release:

1. **Span.** `span` is the number of days until the deployment's next window day (1 to 7).
   That is how long an exposure left open today will at least keep counting before the
   next chance to fix it. A deployment patched once a week costs 7 days of weight per
   missed chance. One patched every day costs 1.
2. **Cost of each open exposure** on that pair over the span:
   `criticality × severity × (10 if exploited) × (5 on days after fix_by)`, summed per day.
   An exposure that becomes overdue within the span is charged ×5 for those days.
3. **Target choice.** Each newer released version `t` is tried. Its value is the summed cost
   of the open exposures `t` closes, minus the cost of the exposures `t` would open: known
   advisories of the package that cover `t` but not the running version, charged at
   criticality × severity × exploit factor over the span. One upgrade that closes several
   exposures counts them all once. On equal value the **newest** version wins, because the
   feed's advisories mostly cover older versions.
4. **Ranking.** Pairs with a positive value are taken highest first, up to `slots`. Ties go
   to the lower `deployment_id`, then `package`.
5. **Rule 4 fill.** If slots remain, every pair with any release that closes an open exposure
   is added (best value first, even when the value is negative), until slots run out or none
   are left.
6. **Spare fill.** If slots still remain, pairs with no open exposure move to the newest
   release that opens nothing, higher criticality first. These upgrades are allowed by
   rule 3, cost nothing today and shrink future exposure.

Speed: one index per call holds each package's sorted versions and, per version, a bitmask
of the advisories covering it. "Opened" sums are cached per (package, running mask, target).

## Measurement

Tool: `scratch/maker/tools/sim.py`, an offline copy of `world_1.World.step` with the HTTP
service replaced by direct calls. It covers publish, changes, deploys, scans, plan, carry
out and loss. It also asserts rules 3 and 4 on every plan, the same checks world_1 makes.
The seeds were declared in the room before tuning: 101–110 at the default size, 201–202 at
`largest()`.

| seed | size | reference loss | improved loss | ratio |
|---|---|---:|---:|---:|
| 101 | default | 60,511,049 | 39,912,352 | 0.660 |
| 102 | default | 78,840,320 | 47,074,975 | 0.597 |
| 103 | default | 66,558,863 | 37,728,895 | 0.567 |
| 104 | default | 58,242,202 | 38,575,855 | 0.662 |
| 105 | default | 50,777,632 | 28,760,032 | 0.566 |
| 106 | default | 64,641,994 | 41,287,031 | 0.639 |
| 107 | default | 62,466,235 | 34,522,835 | 0.553 |
| 108 | default | 89,762,033 | 41,305,846 | 0.460 |
| 109 | default | 86,220,043 | 49,815,695 | 0.578 |
| 110 | default | 61,433,599 | 34,176,348 | 0.556 |
| **101–110** | | **679,453,970** | **393,159,864** | **0.579** |
| 201 | largest | 238,200,784 | 117,559,277 | 0.494 |
| 202 | largest | 276,280,059 | 126,334,409 | 0.457 |

Slowest single call measured: 17 ms at the largest size with the generator's slots
(36/12). At the largest size with `slots = 1000` on every day it was 10 ms, and rules 3
and 4 still held. The budget is 100 ms, a tenth of the 1 s request limit. No fallback to
reference happened on any declared seed (stderr empty).

Variants tried and dropped: filling spare slots before rule-4 pairs. It changed nothing,
because slots were always filled by positive-value pairs on these seeds.

## Limits and next ideas

- The interface carries no `likelihood`, so an advisory that is not yet exploited is
  valued at factor 1. Adding likelihood would let the planner price the expected ×10.
- The span ignores slot pressure on later days. When slots bind for many days in a row,
  deferral lasts longer than one window.
