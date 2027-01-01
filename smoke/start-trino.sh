#!/bin/bash
# Start a single-node Trino with the memory and tpch catalogs and no
# authentication, for the smoke checks. Runs on Linux and inside WSL.
#
#   smoke/start-trino.sh <trino-server.tar.gz> <jdk.tar.gz> <work dir>
#
# Only the server core and the two connectors are unpacked from the tarball,
# which keeps start-up to a few seconds.
set -euo pipefail

trino_tgz=$1
jdk_tgz=$2
work=$3
here=$(cd "$(dirname "$0")" && pwd)

mkdir -p "$work/jdk"
tar xzf "$jdk_tgz" -C "$work/jdk" --strip-components=1
top=$(tar tzf "$trino_tgz" 2>/dev/null | head -1 | cut -d/ -f1 || true)
tar xzf "$trino_tgz" -C "$work" "$top/bin" "$top/lib" "$top/secrets-plugin" \
  "$top/plugin/memory" "$top/plugin/tpch"
cp -r "$here/trino-etc" "$work/$top/etc"
echo "node.data-dir=$work/data" >> "$work/$top/etc/node.properties"

export JAVA_HOME="$work/jdk"
export PATH="$JAVA_HOME/bin:$PATH"
# The launcher daemonises; the server log is $work/data/var/log/server.log.
"$work/$top/bin/launcher" start

# Ask with bash itself: a minimal root filesystem may have neither curl nor wget.
info() {
  exec 3<>/dev/tcp/127.0.0.1/8080 || return 1
  printf 'GET /v1/info HTTP/1.0\r\nHost: localhost\r\n\r\n' >&3
  tail -1 <&3
  exec 3<&-
}

for _ in $(seq 1 120); do
  if answer=$(info 2>/dev/null) && [[ $answer == *'"starting":false'* ]]; then
    echo "Trino is up: $answer"
    exit 0
  fi
  sleep 2
done
echo "Trino did not start; last log lines:" >&2
tail -50 "$work/data/var/log/server.log" >&2 || true
exit 1
