# Error status scenarios

Prefer a graphical runner? The [Bruno collections](bruno/README.md) execute these cases as local, ordered tests. The commands below remain useful for inspecting each request and response manually.

These commands explore error status codes returned by the external Core and Contract APIs. Internal API calls only prepare the data needed for those tests and are expected to succeed. Run the commands from the root of this repository, in the same terminal so the shell variables remain available. No DELETE request is used. Each Compose project has its own disposable volume; the commands do not use the data from the main scenarios.

The examples use the current runtime behavior. A status listed in an API description does not necessarily have a safe, deterministic way to trigger it in this demo. In particular, polling rate limiting (`429`) is not enabled, and these scenarios do not induce infrastructure faults (`500`).

Each response begins with an `HTTP/1.1` status line. Expected codes are described before each command group; the shell blocks contain only commands so they can be pasted as-is.

| Method | Error statuses demonstrated below |
| --- | --- |
| `POST /core/v5/requests` | `400`, `401`, `403` |
| `GET /core/v5/responses` | `401`, `403` |
| `GET /core/v5/responses/{responseId}` | `400`, `401`, `403`, `404`, `413` |
| `POST /core/v5/responses/{responseId}/acknowledge` | `400`, `401`, `403`, `404` |
| `GET /contract/v3/contract` | `401`, `404` |

## Part 1: Single hub

Start a fresh hub on port 18080. The explicit project name keeps its database and payload volume separate from the single-hub scenario in the main README.

```sh
export FFI_HUB_PORT=18080
export ERROR_BASE=http://localhost:18080
docker compose -p ffi-hub-errors up -d
```

Wait for startup:

```sh
until curl -fsS "$ERROR_BASE/actuator/health" >/dev/null; do sleep 1; done
```

### Before a contract exists

An anonymous caller is `demo.test`. With no contract for that entity, Contract GET returns `404`, while Core operations that require an active contract return `403`:

```sh
curl -sSi "$ERROR_BASE/contract/v3/contract"
curl -sSi "$ERROR_BASE/core/v5/responses"
curl -sSi "$ERROR_BASE/core/v5/requests" \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json
```

### Prepare a contract

Create the contract through the internal API so the subsequent external requests are authorized. Run this once on a fresh scenario volume.

```sh
curl -fsS "$ERROR_BASE/internal/v1/contracts" \
  -H 'Content-Type: application/json' \
  --data-binary @samples/single/contract.json >/dev/null
```

### Submitting requests

The Core POST needs both FFI message headers. A missing header or an empty body returns `400`. A message type absent from the contract returns `403`. The hub does not validate message-type payload content; an internal system may report a content failure later through a technical response.

```sh
curl -sSi "$ERROR_BASE/core/v5/requests" \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json

curl -sSi "$ERROR_BASE/core/v5/requests" \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary ''

curl -sSi "$ERROR_BASE/core/v5/requests" \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: OtherMessage' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json
```

Create one valid request to set up response tests. Capture the external FFI ID and the internal hub ID separately:

```sh
ERROR_FFI_REQUEST_ID=$(curl -fsS -D - -o /dev/null "$ERROR_BASE/core/v5/requests" \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json \
  | awk 'tolower($1) == "x-ffi-requestid:" { sub(/\r$/, "", $2); print $2 }')

ERROR_HUB_REQUEST_ID=$(curl -fsS "$ERROR_BASE/internal/v1/incoming-requests" \
  | jq -er --arg id "$ERROR_FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
printf 'FFI request: %s\nHub request: %s\n' "$ERROR_FFI_REQUEST_ID" "$ERROR_HUB_REQUEST_ID"
```

### Creating a response

Create a successful response intent through the internal API.

```sh
ERROR_HUB_RESPONSE_ID=$(curl -fsS "$ERROR_BASE/internal/v1/incoming-requests/$ERROR_HUB_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' \
  -d '{"processingResult":"SUCCESS"}' | jq -er .hubResponseId)
```

Create a JSON response larger than 2 KiB by adding harmless whitespace. The hub stores the original bytes. Its external GET then returns `413` unless the caller accepts gzip.

```sh
ERROR_LARGE_RESPONSE=$(mktemp)
awk 'BEGIN { printf "{\"connectivityCheckReference\":\"SINGLE-RUNTIME-1\""; for (i=0;i<2200;i++) printf " "; print "}" }' > "$ERROR_LARGE_RESPONSE"

curl -fsS -X PUT "$ERROR_BASE/internal/v1/outgoing-responses/$ERROR_HUB_RESPONSE_ID/payload" \
  -H 'Content-Type: application/json' \
  --data-binary @"$ERROR_LARGE_RESPONSE" >/dev/null

rm "$ERROR_LARGE_RESPONSE"
```

### Reading and acknowledging a response

Find the external response ID for the request:

```sh
ERROR_FFI_RESPONSE_ID=$(curl -fsS "$ERROR_BASE/core/v5/responses" \
  | jq -er --arg id "$ERROR_FFI_REQUEST_ID" '.[] | select(.requestId == $id) | .responseId')
echo "$ERROR_FFI_RESPONSE_ID"
```

Malformed UUIDs return `400`; unknown IDs return `404`. The large response returns `413` without gzip and `200` with gzip. `curl --compressed` advertises gzip support and decompresses the returned body for display.

```sh
curl -sSi "$ERROR_BASE/core/v5/responses/not-a-uuid"
curl -sSi "$ERROR_BASE/core/v5/responses/00000000-0000-0000-0000-000000000001"
curl -sSi "$ERROR_BASE/core/v5/responses/$ERROR_FFI_RESPONSE_ID"
curl -sSi --compressed "$ERROR_BASE/core/v5/responses/$ERROR_FFI_RESPONSE_ID"
```

An acknowledgment without `X-FFI-ProcessingResult` or with `ERROR` but no body returns `400`. A valid `SUCCESS` acknowledgment returns `200`. The response is no longer available afterward (`404`).

```sh
curl -sSi -X POST "$ERROR_BASE/core/v5/responses/$ERROR_FFI_RESPONSE_ID/acknowledge"
curl -sSi -X POST "$ERROR_BASE/core/v5/responses/$ERROR_FFI_RESPONSE_ID/acknowledge" \
  -H 'X-FFI-ProcessingResult: ERROR'
curl -sSi -X POST "$ERROR_BASE/core/v5/responses/00000000-0000-0000-0000-000000000001/acknowledge" \
  -H 'X-FFI-ProcessingResult: SUCCESS'
curl -sSi -X POST "$ERROR_BASE/core/v5/responses/$ERROR_FFI_RESPONSE_ID/acknowledge" \
  -H 'X-FFI-ProcessingResult: SUCCESS'
curl -sSi "$ERROR_BASE/core/v5/responses/$ERROR_FFI_RESPONSE_ID"
```

## Part 2: Authentication and authorization

The default single hub accepts anonymous development calls, so it cannot demonstrate `401`. Start only Bank A from the two-hub Compose file in a second isolated project. Its development token mapping identifies `bank-b.com`.

```sh
export BANK_A_PORT=18081
export AUTH_BASE=http://localhost:18081
docker compose -p ffi-hub-error-auth -f compose.two-hubs.yaml up -d bank-a
until curl -fsS "$AUTH_BASE/actuator/health" >/dev/null; do sleep 1; done
```

Missing or unknown development tokens return `401` on external methods. A recognized caller without a contract gets `404` from Contract GET and `403` from Core methods. The first five commands below return `401`; the next returns `404`, and the final four return `403`.

```sh
curl -sSi "$AUTH_BASE/contract/v3/contract"
curl -sSi "$AUTH_BASE/core/v5/responses"
curl -sSi "$AUTH_BASE/core/v5/responses/00000000-0000-0000-0000-000000000001"
curl -sSi -X POST "$AUTH_BASE/core/v5/responses/00000000-0000-0000-0000-000000000001/acknowledge" \
  -H 'X-FFI-ProcessingResult: SUCCESS'
curl -sSi "$AUTH_BASE/core/v5/requests" \
  -H 'Authorization: Bearer wrong-token' \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json

curl -sSi "$AUTH_BASE/contract/v3/contract" \
  -H 'Authorization: Bearer token-issued-to-bank-b'
curl -sSi "$AUTH_BASE/core/v5/responses" \
  -H 'Authorization: Bearer token-issued-to-bank-b'
curl -sSi "$AUTH_BASE/core/v5/responses/00000000-0000-0000-0000-000000000001" \
  -H 'Authorization: Bearer token-issued-to-bank-b'
curl -sSi -X POST "$AUTH_BASE/core/v5/responses/00000000-0000-0000-0000-000000000001/acknowledge" \
  -H 'Authorization: Bearer token-issued-to-bank-b' \
  -H 'X-FFI-ProcessingResult: SUCCESS'
curl -sSi "$AUTH_BASE/core/v5/requests" \
  -H 'Authorization: Bearer token-issued-to-bank-b' \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json
```

## Cleanup

These names refer only to the two disposable scenario projects. Remove their containers and volumes after the walkthrough:

```sh
docker compose -p ffi-hub-errors down -v
docker compose -p ffi-hub-error-auth -f compose.two-hubs.yaml down -v
```

Other status codes in the published API descriptions, such as `429` for excessive response polling and `500` for server faults, are not reproducible by the commands above. They should not be interpreted as expected responses to the requests shown here.
