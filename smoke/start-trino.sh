#!/bin/bash
# Start a single-node Trino with the memory and tpch catalogs for the smoke
# checks: no authentication on port 8080, HTTPS with password authentication on
# port 8443. Runs on Linux and inside WSL. The certificate of the authority
# that signed the HTTPS one is left in <work dir>/ca.pem.
#
#   smoke/start-trino.sh <trino-server.tar.gz> <jdk.tar.gz> <work dir>
#
# Only the server core and the plugins below are unpacked from the tarball,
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
  "$top/plugin/memory" "$top/plugin/tpch" "$top/plugin/password-authenticators"
cp -r "$here/trino-etc" "$work/$top/etc"
echo "node.data-dir=$work/data" >> "$work/$top/etc/node.properties"

export JAVA_HOME="$work/jdk"
export PATH="$JAVA_HOME/bin:$PATH"

# A throwaway authority and a certificate for localhost, made afresh for each run.
etc="$work/$top/etc"
key() { keytool "$@" -storetype PKCS12 -storepass changeit; }
key -genkeypair -keystore "$work/ca.p12" -alias ca -keyalg RSA -keysize 2048 -validity 2 \
  -dname "CN=trino-odbc smoke CA" -ext bc:c
key -exportcert -keystore "$work/ca.p12" -alias ca -rfc > "$work/ca.pem"
key -genkeypair -keystore "$etc/server.p12" -alias server -keyalg RSA -keysize 2048 -validity 2 \
  -dname "CN=localhost"
key -certreq -keystore "$etc/server.p12" -alias server |
  key -gencert -keystore "$work/ca.p12" -alias ca -rfc -validity 2 \
    -ext san=dns:localhost -ext eku=serverAuth > "$work/server.pem"
key -importcert -keystore "$etc/server.p12" -alias ca -file "$work/ca.pem" -noprompt
key -importcert -keystore "$etc/server.p12" -alias server -file "$work/server.pem" -noprompt
rm "$work/ca.p12"  # nothing can be signed with it again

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
