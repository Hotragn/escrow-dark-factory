#!/usr/bin/env bash
# Start the Band daemon for the seats with a scrubbed environment: only what a login shell
# needs, the clean seat config, and the connector switch. Nothing from the calling Claude
# session (CLAUDE_CODE_* variables, sockets) reaches the seats.
# Usage: start-daemon.sh <seat-config-dir> <log-file>
set -euo pipefail
CFG=${1:?seat config dir}; LOG=${2:?log file}
exec env -i HOME="$HOME" USER="$USER" LOGNAME="$USER" SHELL=/bin/bash LANG=C.UTF-8 \
  PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin" TERM=xterm-256color \
  CLAUDE_CONFIG_DIR="$CFG" ENABLE_CLAUDEAI_MCP_SERVERS=false \
  band daemon run >> "$LOG" 2>&1
