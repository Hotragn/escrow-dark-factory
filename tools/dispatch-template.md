@lead You are the lead seat for our factory. Build all {N} stages of the {TRACK} track, coordinating @builder, @maker and @checker, and keeping every stage in its own complete, buildable folder. This message is the only human input for the whole run: do not ask me anything; resolve everything inside the band.

Workspace root: {WS}
Working folder (kickoff checkout, read-only for the band): {WS}/starfield-buildathon-2026
Track: {TRACK}
Result repository: {WS}/band-work/result
Folder for sealed material, outside the result repository: {WS}/band-work/sealed
Specs: {WS}/starfield-buildathon-2026/challenges/{TRACK}/spec/stage-1.md to stage-{N}.md
{SIMULATORS}
Folder layout in the result repository: stage-1/ to stage-{N}/, one complete service per stage, each with its own Dockerfile, RUN.md and source. Anything else the band commits goes outside the stage folders.

Build each stage from its own spec, starting from the previous stage's code. Read each spec only when its stage starts. Do not open a later stage's spec or other material until the stage before it is complete, and do not change a stage folder once the next spec is open.

Checks on this machine, from the working folder with its virtualenv (`. .venv/bin/activate`):
- Iterating: `python -m harness run --track {TRACK} --repo {WS}/band-work/result --stage N --out {WS}/band-work/checks/<new-name>`
- Grading conditions: Docker's isolated mode does not work on this machine, so use the substitute, which takes the same arguments and runs the service with no network, 2 vCPU and 3 GiB: `{NONET} --track {TRACK} --repo {WS}/band-work/result --stage N --out {WS}/band-work/checks/<new-name>`
Run one check at a time, since parallel checks overload the machine. Use a new --out name for every run.

Save wall-clock time: run independent work in parallel and avoid repeating work another seat has already verified. When the last stage is done, post the final report.
{STOP}
