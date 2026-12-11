#!/bin/sh
set -eu

case "${1:-}" in
    "") server_only=false ;;
    --server-only) server_only=true ;;
    *) echo "Usage: $0 [--server-only]" >&2; exit 1 ;;
esac
scenario_dir=$(CDPATH= cd "$(dirname "$0")" && pwd)
data=${FFI_OAUTH_DATA_DIR:-"$scenario_dir/.local"}
umask 077
if [ -e "$data/auth" ] || [ -e "$data/hub" ] || [ -e "$data/client" ]; then
    echo "Demo files already exist in $data" >&2
    exit 1
fi

mkdir -p "$data"
mkdir "$data/auth" "$data/hub" "$data/client"
mkdir "$data/auth/clients"

openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj '/CN=localhost' \
    -addext 'subjectAltName=DNS:localhost' -addext 'extendedKeyUsage=serverAuth' \
    -keyout "$data/auth/server.key" -out "$data/auth/server.pem"
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$data/auth/signing.key"
openssl pkey -in "$data/auth/signing.key" -pubout -out "$data/auth/signing-public.pem"
cp "$data/auth/signing-public.pem" "$data/hub/"

: > "$data/auth/clients.properties"
if [ "$server_only" = false ]; then
    id=ffi-demo-b
    openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj '/CN=ffi-demo-client' \
        -addext 'basicConstraints=critical,CA:FALSE' -addext 'keyUsage=critical,digitalSignature' \
        -addext 'extendedKeyUsage=clientAuth' -keyout "$data/client/$id.key" \
        -out "$data/auth/clients/$id.pem"
    printf '%s\n' 'ffi-demo-b=demo.test' > "$data/auth/clients.properties"
    chmod 644 "$data/auth/clients/$id.pem"
fi

# The auth and Hub containers read their own mounts as non-root users.
# The client keys stay owner-only in a directory mounted into neither service.
chmod 755 "$data/auth" "$data/auth/clients" "$data/hub"
chmod 644 "$data"/auth/*.key "$data"/auth/*.pem "$data/auth/clients.properties" \
    "$data"/hub/*.pem
echo "Demo OAuth files prepared in $data"
