#!/usr/bin/env bash
# Create the four ESCROW seats as Band-owned Claude Code runtimes.
# Usage: create-seats.sh <workspace-root> <seat-config-dir> [--dry-run]
# Runs itself in a scrubbed environment (the probe and runtime env come from the caller),
# so nothing from a calling Claude session reaches the seats.
# Run after `band init` has signed in. Each mandate is stored as a copy (stdin), so later edits
# to factory/mandates/ cannot change a seat mid-run. A dry run takes no instructions (CLI rule).
set -euo pipefail
WS=${1:?workspace root (absolute path)}; CFG=${2:?seat config dir}; DRY=${3:-}
if [ -z "${ESCROW_SCRUBBED:-}" ]; then
  exec env -i HOME="$HOME" USER="$USER" SHELL=/bin/bash LANG=C.UTF-8 \
    PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin" ESCROW_SCRUBBED=1 \
    CLAUDE_CONFIG_DIR="$CFG" ENABLE_CLAUDEAI_MCP_SERVERS=false "$0" "$@"
fi
HERE=$(cd "$(dirname "$0")/.." && pwd)
declare -A MODEL=( [lead]=claude-sonnet-5-5 [builder]=claude-opus-5-5 [maker]=claude-opus-5-5 [checker]=claude-opus-5-5 )
declare -A DESC=(
  [lead]="Plans, splits work into full-task work orders, rules on ambiguity, freezes stages on the checker's ACCEPT. Writes no product code."
  [builder]="Builds the core of the specified service: interface, state, validation, durability, concurrency, packaging."
  [maker]="Second builder on disjoint paths: measurable decision logic and user interfaces, with a design record and contact sheet."
  [checker]="Seals spec-only probes and held-out seeds before code exists, reveals them at the gate, and is the only seat that accepts."
)
for seat in lead builder maker checker; do
  name="$(tr '[:lower:]' '[:upper:]' <<< ${seat:0:1})${seat:1}"
  echo "== $name"
  if [ -n "$DRY" ]; then instr=(--dry-run); else instr=(--instructions-stdin); fi
  band agent create "${instr[@]}" --json \
    --name "$name" --handle "$seat" --description "${DESC[$seat]}" \
    --cwd "$WS" --transport claude-code-cli \
    --runtime-model "${MODEL[$seat]}" --runtime-effort high \
    --claude-permission-mode bypassPermissions \
    --claude-context-mode local_config \
    --runtime-env CLAUDE_CONFIG_DIR --runtime-env ENABLE_CLAUDEAI_MCP_SERVERS \
    --claude-disallowed-tool WebSearch --claude-disallowed-tool WebFetch \
    --claude-disallowed-tool Task --claude-disallowed-tool Agent \
    --claude-disallowed-tool ListAgents --claude-disallowed-tool SendMessage --claude-disallowed-tool RemoteTrigger --claude-disallowed-tool PushNotification --claude-disallowed-tool PublishPlugin --claude-disallowed-tool SavePlugin --claude-disallowed-tool ShareOnboardingGuide --claude-disallowed-tool CronCreate --claude-disallowed-tool CronDelete --claude-disallowed-tool CronList --claude-disallowed-tool ScheduleWakeup \
    --git-author-name "$name (ESCROW seat)" --git-author-email "$seat@escrow.invalid" \
    < "$HERE/mandates/$seat.md"
done
