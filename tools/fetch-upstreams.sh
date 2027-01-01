#!/bin/bash
# Clone the upstream sources pinned in upstreams.lock into .upstream/<name>.
# Idempotent: a clone already at the pinned commit is left alone.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
dest="$root/.upstream"
mkdir -p "$dest"

while read -r name url ref commit sparse; do
  case "$name" in ''|'#'*) continue ;; esac
  dir="$dest/$name"
  have=""
  if [ -d "$dir/.git" ]; then
    have=$(git -C "$dir" rev-parse HEAD 2>/dev/null || true)
  fi
  if [ "$have" != "$commit" ]; then
    rm -rf "$dir"
    if [ "$sparse" = "-" ]; then
      git clone --quiet "$url" "$dir"
      git -C "$dir" checkout --quiet --detach "$commit"
    else
      git -c advice.detachedHead=false clone --quiet --depth 1 --branch "$ref" --filter=blob:none --sparse "$url" "$dir"
    fi
    have=$(git -C "$dir" rev-parse HEAD)
    if [ "$have" != "$commit" ]; then
      echo "upstreams.lock: $name $ref resolves to $have, lock says $commit" >&2
      exit 1
    fi
    echo "fetched $name $ref"
  fi
  if [ "$sparse" != "-" ]; then
    # shellcheck disable=SC2086
    git -C "$dir" sparse-checkout set ${sparse//,/ }
  fi
done < "$root/upstreams.lock"
