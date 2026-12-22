#!/usr/bin/env bash
# Create a fresh band workspace: kickoff checkout + harness venv + empty result repo.
# Usage: make-workspace.sh <dir>   (absolute; must not exist)
set -euo pipefail
WS=${1:?absolute workspace dir}; [ -e "$WS" ] && { echo "$WS exists; move it aside first" >&2; exit 1; }
SRC=${KICKOFF_SRC:-/workspace/darkfactory/challenge-repo}
mkdir -p "$WS/band-work/result" "$WS/band-work/sealed" "$WS/band-work/checks"
git clone -q "$SRC" "$WS/starfield-buildathon-2026"
( cd "$WS/starfield-buildathon-2026" && python3.12 -m venv .venv && .venv/bin/pip -q install -r harness/requirements.txt )
mkdir -p "$WS/tools" && cp "$(dirname "$0")/nonet-check" "$(dirname "$0")/nonet_check.py" "$WS/tools/"
git -C "$WS/band-work/result" init -q -b main
printf '.venv/\n__pycache__/\nnode_modules/\n' > "$WS/band-work/result/.gitignore"
echo "workspace: $WS"; echo "result:    $WS/band-work/result"; echo "sealed:    $WS/band-work/sealed"; echo "nonet:     $WS/tools/nonet-check"
