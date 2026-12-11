#!/bin/sh
set -eu
umask 077
set -- /config/clients/*.pem
if [ ! -f "$1" ]; then
    echo "Register a public client certificate in /config/clients before starting OAuth." >&2
    exit 1
fi
cat "$@" > /tmp/ffi-client-trust.pem
exec java -jar app.jar
