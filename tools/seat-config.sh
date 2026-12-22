#!/usr/bin/env bash
# Fresh Claude Code config for the band's seats: only the login credential, plus a
# settings.json that turns off everything the account would otherwise sync in.
# Why: a config dir holding only the credential still receives the account's synced
# plugins (with their skills, hooks and MCP servers) and claude.ai connectors on first
# start. This script lets that sync happen once, disables every synced plugin and all
# hooks, and verifies the result. Connectors are turned off by the environment variable
# ENABLE_CLAUDEAI_MCP_SERVERS=false, which the daemon and each seat must receive.
# Usage: seat-config.sh <dir>   then start the Band daemon with
#        CLAUDE_CONFIG_DIR=<dir> ENABLE_CLAUDEAI_MCP_SERVERS=false
set -euo pipefail
DIR=${1:?config dir}; rm -rf "$DIR"; mkdir -p "$DIR"; chmod 700 "$DIR"
install -m 600 "${HOME}/.claude/.credentials.json" "$DIR/.credentials.json"
export CLAUDE_CONFIG_DIR="$DIR" ENABLE_CLAUDEAI_MCP_SERVERS=false
PROBE=$(mktemp -d)

probe() {  # one tiny turn; prints the init record as JSON
  ( cd "$PROBE" && timeout 180 claude -p "Reply OK" --model claude-haiku-5-5 \
      --output-format stream-json --verbose 2>/dev/null ) | python3 -c '
import json, sys
hooks = 0
for line in sys.stdin:
    d = json.loads(line)
    if d.get("subtype") == "hook_started":
        hooks += 1
    if d.get("subtype") == "init":
        d["_hooks"] = hooks
        print(json.dumps(d))
        break'
}

# The account sync lands during a start and shows from the next one, so: probe, disable
# every non-builtin plugin seen, and repeat until a start from the third on shows no hooks, MCP or extra plugins.
printf '{"enabledPlugins": {}, "disableAllHooks": true}\n' > "$DIR/settings.json"
for round in 1 2 3 4 5; do
  if probe | python3 -c '
import json, sys
d = json.loads(sys.stdin.read())
settings = json.load(open(sys.argv[1]))
extra = [p["source"] for p in d.get("plugins", []) if not p["source"].endswith("@builtin")]
mcp = [m["name"] for m in d.get("mcp_servers", [])]
for name in extra:
    settings["enabledPlugins"][name] = False
json.dump(settings, open(sys.argv[1], "w"), indent=1)
print(f"round {sys.argv[2]}: hooks {d['"'"'_hooks'"'"']}, mcp servers {len(mcp)}, non-builtin plugins {len(extra)}, "
      f"tools {len(d['"'"'tools'"'"'])}, skills {len(d.get('"'"'skills'"'"', []))}")
sys.exit(0 if int(sys.argv[2]) >= 3 and d["_hooks"] == 0 and not mcp and not extra else 1)' "$DIR/settings.json" "$round"; then
    clean=1; break
  fi
done
[ "${clean:-}" = 1 ] || { echo "seat config NOT clean after 5 starts" >&2; exit 1; }
echo "disabled synced plugins: $(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["enabledPlugins"]))' "$DIR/settings.json"); remaining skills are Claude Code built-ins and Anthropic skills"
rm -rf "$PROBE" "$DIR/projects"   # drop the probe transcripts so usage counts only seat turns
echo "CLAUDE_CONFIG_DIR=$DIR (credential only, synced plugins and hooks off; memory starts empty)"
