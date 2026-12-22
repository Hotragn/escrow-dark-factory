# Stage 1 gate procedure (sealed with the probes)

G0  Reveal: copy this folder unchanged to <result>/checks/stage-1, commit, re-hash from checks/.
G1  R7 R8 R22: fresh clone at the exact revision; `docker build stage-1`; run with -e PORT and
    a port mapping; /health within 60 s. Supplied checks: `python -m harness run --track exposure
    --repo <clone> --stage 1 --out <band-work>/checks/<new>` then the same through
    `/workspace/escrow-run/submit/tools/nonet-check` (grading conditions, no network at run time).
G2  probes.py against the container, with --restart-cmd "docker kill <c> && docker start <c>"
    (hard kill, R12 R59). Covers R1-R6, R8, R9, R11-R53, R55-R61.
G3  R10 R11 R54: play.py on seeds.json default seeds (default volume) and one largest-volume
    seed; then the second set derived from the candidate commit (first 8 hex digits as int, +0..7;
    +100 for largest). Every quarter must audit clean with slowest <= 1 s.
G4  R54 R62: loss of the candidate vs the §14 starting policy (reference, implemented by the
    checker from the spec text, measured once per stage) vs the last accepted revision, both seed
    sets reported separately, plus the maker's claimed numbers (overfit gap).
