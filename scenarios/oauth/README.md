# OAuth client credentials over mTLS

This scenario runs a Spring Authorization Server and a JWT-enabled FFI Hub.
The token endpoint listens at `https://localhost:18443/auth/token` and the Hub
at `http://localhost:18084`. Both bind to loopback. Run the commands from the
runtime repository root in the same terminal. You need Docker Compose,
OpenSSL, curl, jq and uuidgen.

## Quick start with the example client

For a fresh example setup, run the following. If you already prepared the
example credentials, skip `prepare-demo.sh`.

```sh
export FFI_OAUTH_PROVIDER_ID=hub.test
OAUTH_DATA=scenarios/oauth/.local
CONSUMER_ID=demo.test
CLIENT_ID=ffi-demo-b
CLIENT_CERT="$OAUTH_DATA/auth/clients/$CLIENT_ID.pem"
CLIENT_KEY="$OAUTH_DATA/client/$CLIENT_ID.key"

sh scenarios/oauth/prepare-demo.sh
docker compose -f compose.oauth.yaml up -d --build
```

Continue at [Register the bilateral contract](#register-the-bilateral-contract).
The example creates one client with a self-signed certificate. The preparation
script refuses to overwrite an existing set of credentials.

## Use your own entities and client certificate

### 1. Configure the FFI server

As the server operator, choose the Hub's provider EntityId, the client's
consumer EntityId, and the OAuth client ID you assign to that client. Use
domain-style EntityIds. The provider setting is shared by the Hub and the
token issuer.

The commands below use a separate Compose project and data directory so they
can be followed even after preparing the quick-start files. Use the same
project and data directory for later restarts. Stop the quick-start instance
first if it is using the default ports.

```sh
export COMPOSE_PROJECT_NAME=ffi-hub-oauth-custom
export FFI_OAUTH_DATA_DIR="$PWD/scenarios/oauth/.local/custom"
export FFI_OAUTH_PROVIDER_ID=provider.test
CONSUMER_ID=consumer.test
CLIENT_ID=my-test-client
OAUTH_DATA="$FFI_OAUTH_DATA_DIR"

sh scenarios/oauth/prepare-demo.sh --server-only
```

The preparation step creates the local HTTPS and JWT signing keys. Run it
once per data directory. In this mode you register the client and contract
in the following steps.

### 2. Register a public client certificate

If you already have a client certificate and its private key, point
`CLIENT_CERT` and `CLIENT_KEY` at those files. For a disposable client you
can generate a self-signed certificate locally:

```sh
CLIENT_CERT="$OAUTH_DATA/client/$CLIENT_ID.pem"
CLIENT_KEY="$OAUTH_DATA/client/$CLIENT_ID.key"
(
  umask 077
  openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj '/CN=ffi-test-client' \
    -addext 'basicConstraints=critical,CA:FALSE' \
    -addext 'keyUsage=critical,digitalSignature' \
    -addext 'extendedKeyUsage=clientAuth' \
    -keyout "$CLIENT_KEY" -out "$CLIENT_CERT"
)
```

On the server side, copy only the public certificate and add the registration.
Client IDs in this demo may contain letters, digits, hyphens and underscores
and must start with a letter or digit.

```sh
cp "$CLIENT_CERT" "$OAUTH_DATA/auth/clients/$CLIENT_ID.pem"
chmod 644 "$OAUTH_DATA/auth/clients/$CLIENT_ID.pem"
printf '%s=%s\n' "$CLIENT_ID" "$CONSUMER_ID" >> "$OAUTH_DATA/auth/clients.properties"
```

The client's private key stays outside the server mounts. The auth service
matches the exact registered certificate for the requested client ID. To
change a registration, edit its existing line and certificate file, then
restart the auth service.

### 3. Start the server

```sh
docker compose -f compose.oauth.yaml up -d --build
docker compose -f compose.oauth.yaml ps
```

## Register the bilateral contract

Register the contract once per Hub data volume, after the Hub is up. This is
a separate operator step. The server can start before any contracts exist.
If you have your own contract JSON, use it in the POST below and make sure
its provider and consumer match your registration.

To use the ConnectivityCheck sample with your selected EntityIds:

```sh
HUB_URL=http://localhost:18084
TOKEN_URL=https://localhost:18443/auth/token
CONTRACT_ID=$(uuidgen | tr '[:upper:]' '[:lower:]')

curl -fsS --retry 15 --retry-all-errors --retry-delay 1 --max-time 3 \
  "$HUB_URL/actuator/health"
jq --arg provider "$FFI_OAUTH_PROVIDER_ID" --arg consumer "$CONSUMER_ID" \
  --arg id "$CONTRACT_ID" \
  '.providerId = $provider | .consumerId = $consumer | .contractId = $id' \
  samples/single/contract.json > "$OAUTH_DATA/contract.json"
curl -fsS "$HUB_URL/internal/v1/contracts" \
  -H 'Content-Type: application/json' --data-binary @"$OAUTH_DATA/contract.json"
```

## Fetch a token and call the Contract API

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

## Run a ConnectivityCheck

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
