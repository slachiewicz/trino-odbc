#!/bin/bash
# SessionStart hook for Claude Code cloud sessions: fetch the pinned upstream
# sources so spec claims can be checked against file and line (see AGENTS.md).
# It runs only once registered under hooks.SessionStart in .claude/settings.json.
set -euo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

cd "${CLAUDE_PROJECT_DIR:-.}"

# Fetch only if the lock or the fetch scripts changed since the last success.
hashes=.upstream/.session-start.sha256
if ! sha256sum --check --status "$hashes" 2>/dev/null; then
  rm -f "$hashes"
  tools/fetch-upstreams.sh
  sha256sum .claude/hooks/session-start.sh tools/fetch-upstreams.sh upstreams.lock > "$hashes" || rm -f "$hashes"
fi
