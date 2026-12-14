# OAuth client credentials over mTLS

This scenario runs a Spring Authorization Server and a JWT-enabled FFI Hub.
The token endpoint listens at `https://localhost:18443/auth/token` and the Hub
at `http://localhost:18084`. Both bind to loopback. Run the commands from the
runtime repository root in the same terminal. You need Docker Compose,
OpenSSL, curl, jq and uuidgen.

## 1. Configure the FFI server

As the server operator, choose the Hub's provider EntityId, the client's
consumer EntityId, and the OAuth client ID you assign to that client. Use
domain-style EntityIds. The provider setting is shared by the Hub and the
token issuer.

Use the same Compose project and data directory on subsequent runs to reuse
your certificates, client registration and Hub data. Set these variables
again if you open a new terminal.

```sh
export COMPOSE_PROJECT_NAME=ffi-hub-oauth-custom
export FFI_OAUTH_DATA_DIR="$PWD/scenarios/oauth/.local/custom"
export FFI_OAUTH_PROVIDER_ID=provider.test
CONSUMER_ID=consumer.test
CLIENT_ID=my-test-client
OAUTH_DATA="$FFI_OAUTH_DATA_DIR"
HUB_URL=http://localhost:18084
TOKEN_URL=https://localhost:18443/auth/token
```

Run this once for a new data directory to create the server TLS certificate
and JWT signing keys. If you already prepared the directory, skip this command.

```sh
sh scenarios/oauth/prepare-demo.sh --server-only
```

## 2. Register a public client certificate

Set the paths to the certificate and private key the client will use. These
are the default paths for credentials generated below. If you already have
a certificate and key, set their paths and skip the generation command.

```sh
CLIENT_CERT="$OAUTH_DATA/client/$CLIENT_ID.pem"
CLIENT_KEY="$OAUTH_DATA/client/$CLIENT_ID.key"
```

For a disposable client, generate a self-signed test certificate:

```sh
(
  umask 077
  openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj '/CN=ffi-test-client' \
    -config scenarios/oauth/openssl.cnf -extensions client_certificate \
    -keyout "$CLIENT_KEY" -out "$CLIENT_CERT"
)
```

The included OpenSSL configuration defines the certificate extensions so
they are consistent across OpenSSL and LibreSSL installations.

On the server side, copy only the public certificate and add the registration.
Client IDs in this demo may contain letters, digits, hyphens and underscores
and must start with a letter or digit. If the same client ID, consumer and
certificate are already registered, skip this block.

```sh
cp "$CLIENT_CERT" "$OAUTH_DATA/auth/clients/$CLIENT_ID.pem"
chmod 644 "$OAUTH_DATA/auth/clients/$CLIENT_ID.pem"
printf '%s=%s\n' "$CLIENT_ID" "$CONSUMER_ID" >> "$OAUTH_DATA/auth/clients.properties"
```

The client's private key stays outside the server mounts. The auth service
matches the exact registered certificate for the requested client ID. To
change a registration, edit its existing line and certificate file, then
restart the auth service.

## 3. Start the server

Use `--build` the first time and after changes to the auth server image
sources. To restart with the existing image, use the same command without
`--build`.

```sh
docker compose -f compose.oauth.yaml up -d --build
curl -fsS --retry 15 --retry-all-errors --retry-delay 1 --max-time 3 \
  "$HUB_URL/actuator/health"
```

## 4. Register the bilateral contract

If the active contract for this provider and consumer already exists in the
Hub volume and allows ConnectivityCheck version 1, continue to
[Fetch a token and call the Contract API](#5-fetch-a-token-and-call-the-contract-api).
If you have your own contract JSON, use it in the POST below and make sure
its provider and consumer match your registration.

To use the ConnectivityCheck sample with your selected EntityIds:

```sh
CONTRACT_ID=$(uuidgen | tr '[:upper:]' '[:lower:]')

jq --arg provider "$FFI_OAUTH_PROVIDER_ID" --arg consumer "$CONSUMER_ID" \
  --arg id "$CONTRACT_ID" \
  '.providerId = $provider | .consumerId = $consumer | .contractId = $id' \
  samples/single/contract.json > "$OAUTH_DATA/contract.json"
curl -fsS "$HUB_URL/internal/v1/contracts" \
  -H 'Content-Type: application/json' --data-binary @"$OAUTH_DATA/contract.json"
```

## 5. Fetch a token and call the Contract API

```sh
curl -fsS --retry 15 --retry-all-errors --retry-delay 1 --max-time 3 \
  --cacert "$OAUTH_DATA/auth/server.pem" \
  "${TOKEN_URL%/auth/token}/.well-known/oauth-authorization-server" >/dev/null

TOKEN=$(curl -fsS "$TOKEN_URL" \
  --cacert "$OAUTH_DATA/auth/server.pem" --cert "$CLIENT_CERT" --key "$CLIENT_KEY" \
  --data-urlencode grant_type=client_credentials \
  --data-urlencode "client_id=$CLIENT_ID" | jq -er .access_token)

curl -fsS "$HUB_URL/contract/v3/contract" \
  -H "Authorization: Bearer $TOKEN" -H "X-FFI-ClientId: $CLIENT_ID" | jq .
```

The JWT expires after five minutes. Run the token command again if it expires.
An authenticated client with no registered contract receives `404` from the
Contract API. A certificate registered for a different client ID is refused at
the token endpoint.

## 6. Run a ConnectivityCheck

### 1. Submit a request as the client

```sh
FFI_REQUEST_ID=$(curl -fsS -D - -o /dev/null "$HUB_URL/core/v5/requests" \
  -H "Authorization: Bearer $TOKEN" -H "X-FFI-ClientId: $CLIENT_ID" \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json \
  | awk 'tolower($1) == "x-ffi-requestid:" { sub(/\r$/, "", $2); print $2 }')
echo "$FFI_REQUEST_ID"
```

### 2. Publish a response as the receiving system

```sh
HUB_REQUEST_ID=$(curl -fsS "$HUB_URL/internal/v1/incoming-requests" \
  | jq -er --arg id "$FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
HUB_RESPONSE_ID=$(curl -fsS "$HUB_URL/internal/v1/incoming-requests/$HUB_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' -d '{"processingResult":"SUCCESS"}' \
  | jq -er .hubResponseId)
curl -fsS -X PUT "$HUB_URL/internal/v1/outgoing-responses/$HUB_RESPONSE_ID/payload" \
  -H 'Content-Type: application/json' --data-binary @samples/single/response.json
```

### 3. Fetch and acknowledge the response as the client

```sh
FFI_RESPONSE_ID=
for attempt in $(seq 1 15); do
  FFI_RESPONSE_ID=$(curl -fsS "$HUB_URL/core/v5/responses" \
    -H "Authorization: Bearer $TOKEN" -H "X-FFI-ClientId: $CLIENT_ID" \
    | jq -r --arg id "$FFI_REQUEST_ID" '[.[] | select(.requestId == $id) | .responseId][0] // empty')
  [ -n "$FFI_RESPONSE_ID" ] && break
  sleep 1
done

if [ -n "$FFI_RESPONSE_ID" ]; then
  curl -fsS "$HUB_URL/core/v5/responses/$FFI_RESPONSE_ID" \
    -H "Authorization: Bearer $TOKEN" -H "X-FFI-ClientId: $CLIENT_ID"
  curl -fsS -X POST "$HUB_URL/core/v5/responses/$FFI_RESPONSE_ID/acknowledge" \
    -H "Authorization: Bearer $TOKEN" -H "X-FFI-ClientId: $CLIENT_ID" \
    -H 'X-FFI-ProcessingResult: SUCCESS'
else
  echo 'No response found; check the response upload and Hub logs.' >&2
  false
fi
```

Stop the services with `docker compose -f compose.oauth.yaml down`. The Hub
volume and local credentials remain available for the next run. The local
certificates generated by the preparation script expire after seven days.
The token endpoint uses HTTPS with mTLS. The Hub demo API uses HTTP on loopback.
