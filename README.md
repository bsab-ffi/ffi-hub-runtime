# FFI Hub runtime

Run the published [FFI Hub](https://github.com/bsab-ffi/ffi-hub) container without building the Java source. This repository contains Docker Compose scenarios, configuration, and sample messages. It does not contain the application or its Docker build.

The repository and container image are currently private. You need access to both before using the commands below. The examples use local development identity; they are intended for testing on one machine.

## Prerequisites

- Docker with Compose v2
- curl
- jq for inspecting responses and following the two-hub walkthrough
- Access to the private `ghcr.io/bsab-ffi/ffi-hub` package

Sign in to GHCR with a GitHub personal access token (classic) that has `read:packages` and access to the package. Keep the token outside this repository:

```sh
export GITHUB_USER=your-github-user
export GHCR_TOKEN=your-token
printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u "$GITHUB_USER" --password-stdin
```

Compose uses `ghcr.io/bsab-ffi/ffi-hub:main` by default. Set `FFI_HUB_IMAGE` to use a specific image tag or a local image. The `main` tag changes as new builds are published; pin a version or digest for repeatable deployments.

Run the commands from this repository's root. All host ports bind to `127.0.0.1`, because the internal administration API does not have authentication in this version.

## Scenario 1: one hub

This runs one container on port 8080. It stores metadata in an H2 database and payload files in a named Docker volume. Its default entity ID is `hub.test`; anonymous development calls resolve to `demo.test`.

```sh
docker compose up -d
docker compose logs -f hub
```

Open the [Swagger UI](http://localhost:8080/swagger-ui/index.html) and select **FFI Hub API v1**, **FFI Hub Core API v5**, or **FFI Hub Contract API v3**. Press Ctrl+C to leave the log stream; the container keeps running.

Create the bilateral contract that allows `demo.test` to send `ConnectivityCheck` version 1 to `hub.test`:

```sh
curl -i http://localhost:8080/internal/v1/contracts \
  -H 'Content-Type: application/json' \
  --data-binary @samples/single/contract.json
```

Send a request to the external Core API:

```sh
curl -i http://localhost:8080/core/v5/requests \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json
```

The hub returns HTTP 202 with an `X-FFI-RequestId` header. View the received request and its payload through the internal API:

```sh
curl -s http://localhost:8080/internal/v1/incoming-requests | jq .
```

Stop this scenario with `docker compose down`. The named volume and its data remain available for the next start.

## Scenario 2: Bank B sends to Bank A

This runs two hubs on one Docker network. Bank A listens on localhost:8081; Bank B listens on localhost:8082. Their entity IDs, outbound addresses, and development tokens are in `config/bank-a.yml` and `config/bank-b.yml`. Each hub has its own persistent volume. The two hubs use a five-second response poll interval for this demo.

```sh
docker compose -f compose.two-hubs.yaml up -d
```

Open [Bank A's Swagger UI](http://localhost:8081/swagger-ui/index.html) or [Bank B's Swagger UI](http://localhost:8082/swagger-ui/index.html). Create the contract on Bank A, the provider. It authorizes Bank B as consumer:

```sh
curl -i http://localhost:8081/internal/v1/contracts \
  -H 'Content-Type: application/json' \
  --data-binary @samples/two-hubs/bank-a-contract.json
```

Create an outgoing request intent on Bank B, then upload the raw payload. The first call returns a local `hubRequestId`, which is the handle used by Bank B's internal clients:

```sh
B_REQUEST_ID=$(curl -fsS http://localhost:8082/internal/v1/outgoing-requests \
  -H 'Content-Type: application/json' \
  --data-binary @samples/two-hubs/outgoing-request.json | jq -er .hubRequestId)
echo "$B_REQUEST_ID"

curl -i -X PUT "http://localhost:8082/internal/v1/outgoing-requests/$B_REQUEST_ID/payload" \
  -H 'Content-Type: application/json' \
  --data-binary @samples/connectivity-check/request.json
```

The send runs asynchronously. Find the matching request on Bank A by its FFI request ID. Bank A's local `hubRequestId` differs from Bank B's:

```sh
FFI_REQUEST_ID=$(curl -fsS "http://localhost:8082/internal/v1/outgoing-requests/$B_REQUEST_ID" | jq -er .ffiRequestId)
A_REQUEST_ID=$(curl -fsS http://localhost:8081/internal/v1/incoming-requests \
  | jq -r --arg id "$FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
echo "$A_REQUEST_ID"
```

If `A_REQUEST_ID` is empty, check Bank B's request state and retry after delivery. Create a successful response on Bank A, then upload its payload using the returned local `hubResponseId`:

```sh
A_RESPONSE_ID=$(curl -fsS "http://localhost:8081/internal/v1/incoming-requests/$A_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' \
  -d '{"processingResult":"SUCCESS"}' | jq -er .hubResponseId)
echo "$A_RESPONSE_ID"

curl -i -X PUT "http://localhost:8081/internal/v1/outgoing-responses/$A_RESPONSE_ID/payload" \
  -H 'Content-Type: application/json' \
  --data-binary @samples/connectivity-check/response.json
```

Bank B polls for the response. Wait until it appears, then acknowledge it internally. If the response does not arrive within 30 seconds, check Bank A's response and the two hub logs before retrying. An empty list (`[]`) means Bank B has no response yet.

```sh
B_RESPONSE_ID=
for attempt in $(seq 1 30); do
  B_RESPONSE_ID=$(curl -fsS "http://localhost:8082/internal/v1/outgoing-requests/$B_REQUEST_ID/responses" \
    | jq -r '.[0].hubResponseId // empty')
  [ -n "$B_RESPONSE_ID" ] && break
  sleep 1
done

if [ -n "$B_RESPONSE_ID" ]; then
  curl -i "http://localhost:8082/internal/v1/incoming-responses/$B_RESPONSE_ID/acknowledge" \
    -H 'Content-Type: application/json' \
    -d '{"processingResult":"SUCCESS"}'
else
  echo 'No response on Bank B yet; check Bank A and the hub logs.' >&2
fi
```

The two response IDs are local to their respective hubs. The fixed `clientReference` in the sample intent makes retries safe on the same Bank B volume. For a new request, change `clientReference` to a new value.

Stop both hubs with `docker compose -f compose.two-hubs.yaml down`.

## Scenario 3: webhook receiver

Add a small Python receiver to the single-hub scenario. The receiver prints webhook JSON to its container logs and returns HTTP 204. The hub sends metadata events when activity occurs.

```sh
docker compose -f compose.yaml -f compose.webhook.yaml up -d
docker compose -f compose.yaml -f compose.webhook.yaml logs -f webhook
```

In another terminal, create the single-hub contract and send its sample request as in scenario 1. The receiver should log an `ffi.request.received` event. Webhook receivers should deduplicate deliveries by `eventId`.

```sh
docker compose -f compose.yaml -f compose.webhook.yaml down
```

## Configuration and data

The two-hub YAML files show how to set the local `entity-id`, caller token mapping (`dev-callers`), outbound credential (`dev-token`), and remote `entities` URLs. The tokens in those files are deliberately simple development values. External Core and Contract requests to these two hubs require the relevant bearer token. Internal administration methods are unauthenticated and must remain on a trusted network.

Set `FFI_HUB_PORT`, `BANK_A_PORT`, or `BANK_B_PORT` before running Compose to change host ports. The running hub's Swagger UI describes its Core, Contract, and internal APIs. Additional configuration and implementation details are in the private application repository, for users who have access to it.

H2 metadata and payload files are stored under `/data` in Docker named volumes. `docker compose down` preserves them. To delete **all data for a scenario**, stop it and add `-v`:

```sh
docker compose down -v
docker compose -f compose.two-hubs.yaml down -v
```

These commands remove the volumes of the specified scenario. Use them only when you want a fresh demo, including fresh contracts and request IDs.

The image currently bundles schemas for `ConnectivityCheck` version 1. Other message types need their own schema files. These examples use H2 and file storage; external PostgreSQL, MinIO, OAuth, and TLS deployment scenarios are not included in this runtime version.
