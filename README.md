# FFI Hub Runtime

This repository exists solely to help you understand FFI through runnable examples. It is not intended for production or production-like environments.

Use the Docker Compose scenarios, configuration, and sample messages below to explore how requests, responses, contracts, and webhooks work.

For method-by-method failures, see the [error status scenarios](scenarios/error-statuses/README.md). They cover the external Core and Contract APIs without DELETE requests.

The main examples use local development identity; they are intended for testing on one machine. To try signed bearer tokens, follow the separate [JWT scenario](scenarios/jwt/README.md).

## Prerequisites

- Docker with Compose v2
- curl
- jq for inspecting responses and following the two-hub walkthrough
- Access to the container images used by the Compose scenarios; the optional Forms image may require GHCR login

### Windows

Run the examples in a WSL 2 Ubuntu terminal with Docker Desktop's Linux container engine and WSL integration enabled for Ubuntu. The command blocks use Bash syntax and tools such as `awk` and `seq`; they cannot be pasted directly into PowerShell. Install the command-line tools in Ubuntu with `sudo apt update && sudo apt install -y curl jq`, then clone this repository into your WSL home directory and run the commands from its root. Check that `docker compose version` works in the same terminal before starting a scenario.

If an image is private, sign in to GHCR with a GitHub personal access token (classic) that has `read:packages` and access to the package. Keep the token outside this repository:

```sh
export GITHUB_USER=your-github-user
export GHCR_TOKEN=your-token
printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u "$GITHUB_USER" --password-stdin
```

The Compose files specify default images. Set `FFI_HUB_IMAGE` or `FFI_HUB_FORMS_IMAGE` to try another image or tag.

Run the commands from this repository's root. All host ports bind to `127.0.0.1`, because the internal administration API does not have authentication in this version.

## Scenario 1: One Hub

This runs one container on port 8080. It stores metadata in an H2 database and payload files in a named Docker volume. Its default entity ID is `hub.test`; anonymous development calls resolve to `demo.test`.

```sh
docker compose up -d
docker compose logs -f hub
```

Open the [Swagger UI](http://localhost:8080/swagger-ui/index.html) and select **FFI Hub API v1**, **FFI Hub Core API v5**, or **FFI Hub Contract API v3**. Press Ctrl+C to leave the log stream; the container keeps running.

Create the bilateral contract that allows `demo.test` to send `ConnectivityCheck` version 1 to `hub.test`. Do this once per data volume; all three flows below use the same contract:

```sh
curl -i http://localhost:8080/internal/v1/contracts \
  -H 'Content-Type: application/json' \
  --data-binary @samples/single/contract.json
```

### Optional Forms interface

Add Forms to this one-hub scenario with a Compose overlay. It configures the hub's webhook to deliver events to Forms, connects Forms to the hub's internal API on the Compose network, and mounts this repository's `catalog/` read-only. Hub and Forms each keep their own data volume. The Hub's internal API remains bound to localhost on the host; this demo has no internal API authentication.

```sh
docker compose -f compose.yaml -f compose.forms.yaml pull
docker compose -f compose.yaml -f compose.forms.yaml up -d
curl -fsS http://localhost:3001/api/health | jq .
```

Open **http://localhost:3001**. After creating the contract above, use Flow A's first request-sending command to place a request in the Inbox. You can read its payload, validate it against the catalog schema, and create its response in Forms instead of running Flow A's internal response commands. The response is still available through the external Core API as shown below. Webhook events appear in the Activity view. Forms reads schemas and convention Markdown from `catalog/` at runtime; changes to these files do not require a new image or container restart.

Set `FFI_HUB_FORMS_IMAGE` to use another Forms image and `FFI_HUB_FORMS_PORT` to change the localhost port. If you have already started the base scenario, the `up -d` command above recreates the hub to add the webhook configuration while retaining its named volume. Use this overlay separately from `compose.webhook.yaml`, since the hub has one webhook destination.

#### AI assistance in Forms

Forms and its AI connection run inside the Compose scenario. Copy `.env.example` to `.env` in this repository and configure one provider there; `.env` is ignored by Git. The configured model receives the message content, its schema and convention when a case worker asks a question. Response review sends the request, proposed response and convention. Review findings are advisory: the case worker can edit the response or explicitly send it anyway. Without a configured model, Forms still validates JSON Schema and requires manual review and confirmation before sending a response.

For OpenAI, set `FORMS_AI_PROVIDER=openai`, `FORMS_AI_MODEL` and `FORMS_AI_API_KEY` in `.env`, then run the Forms overlay commands above. No AI service container is needed. The key stays on the Forms server; it is not sent to the browser. Ensure the Forms image includes AI support; set `FFI_HUB_FORMS_IMAGE` if you are testing a newer local or published image.

For a local model, set `FORMS_AI_PROVIDER=ollama`, `FORMS_AI_MODEL` to the model you will pull, and `FORMS_AI_BASE_URL=http://ollama:11434` in `.env`. Then start Ollama alongside Hub and Forms:

```sh
docker compose -f compose.yaml -f compose.forms.yaml --profile ai-local up -d
docker compose -f compose.yaml -f compose.forms.yaml exec ollama ollama pull your-model
```

Replace `your-model` in the pull command with the same model name used in `.env`. Ollama stores downloaded models in its own named volume. The service is reachable only on the Compose network; it does not publish a host port. Stop this scenario with `docker compose -f compose.yaml -f compose.forms.yaml --profile ai-local down`. Choose a model that your machine can run; the first download and inference may take time. [Ollama's Docker instructions](https://github.com/ollama/ollama/blob/main/docs/docker.mdx) describe the container image and model commands.

The `pull` step updates cached `main` images. An older Hub image lists only unanswered incoming requests, so answered requests disappear from the Forms Inbox even though their responses are still stored. Skip `pull` when using locally built images through the image variables.

To stop both services, run `docker compose -f compose.yaml -f compose.forms.yaml down`. Their named volumes remain. To return to the hub alone, run `docker compose up -d` afterward.

### Optional metrics and logs

Add Prometheus, Loki, Alloy, and Grafana to the one-hub scenario with a Compose overlay and profile. The overlay enables `/actuator/prometheus`; the base scenario leaves the metrics endpoint unexposed. The Hub writes structured JSON console logs in every scenario:

```sh
docker compose -f compose.yaml -f compose.monitoring.yaml --profile monitoring up -d
curl -fsS http://localhost:8080/actuator/prometheus | head
```

Open Grafana at **http://localhost:3000** and select **FFI Hub / FFI Hub operations** for metrics or **FFI Hub / FFI Hub request logs** for troubleshooting. Prometheus is available at **http://localhost:9090**; its **Status → Target health** page should show `ffi-hub` as UP. The operations dashboard shows HTTP request rates, HTTP errors and response times per route, plus outcomes of outgoing requests, acknowledgements and webhooks. Delivery panels remain empty until those actions occur. An FFI response with `processingResult=ERROR` is not counted as an HTTP error.

After running a request flow below, paste its `A_HUB_REQUEST_ID` (or another hub request ID) into the **Request or trace ID** field on the logs dashboard. This finds the local request's lifecycle events, including asynchronous worker and webhook events. You can also search by FFI request/response ID or `X-FFI-TraceId`. The FFI trace ID identifies one HTTP interaction, while the hub request ID links events across the local request lifecycle. Loki is available on localhost port 3100 if you want to test its API directly. Hub logs include IDs and state changes, but not payloads or bearer tokens.

To test the locally built Hub image before it is published, build it in the sibling `ffi-hub` repository and start the overlay with that image:

```sh
docker build -t ffi-hub:monitoring ../ffi-hub
FFI_HUB_IMAGE=ffi-hub:monitoring docker compose -f compose.yaml -f compose.monitoring.yaml --profile monitoring up -d
```

This overlay can also be combined with `compose.forms.yaml`. Stop the monitored scenario with `docker compose -f compose.yaml -f compose.monitoring.yaml --profile monitoring down`. The named volumes retain Prometheus, Loki, Alloy and Grafana data until you explicitly remove them with `down -v`. Host ports bind to `127.0.0.1`; the metrics endpoint is also reachable on the Compose network. Alloy reads the local Docker socket to collect Hub logs, so use this profile only on a trusted development machine.

When running the Hub natively, its structured JSON logs appear in the terminal. The Docker collector in this Compose profile only reads the Hub container's logs.

Run each flow in one terminal so its shell variables remain available.

### Flow A: Successful response

Send a request through the external Core API. Save the FFI request ID returned in the response header:

```sh
A_FFI_REQUEST_ID=$(curl -fsS -D - -o /dev/null http://localhost:8080/core/v5/requests \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json \
  | awk 'tolower($1) == "x-ffi-requestid:" { sub(/\r$/, "", $2); print $2 }')
echo "$A_FFI_REQUEST_ID"
```

The hub returns HTTP 202. Use the FFI request ID to find the local hub request, then read its payload through the internal API:

```sh
A_HUB_REQUEST_ID=$(curl -fsS http://localhost:8080/internal/v1/incoming-requests \
  | jq -er --arg id "$A_FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
curl -fsS "http://localhost:8080/internal/v1/incoming-requests/$A_HUB_REQUEST_ID/payload" | jq .
```

Create a successful response intent through the internal API, then upload the matching response payload:

```sh
A_HUB_RESPONSE_ID=$(curl -fsS "http://localhost:8080/internal/v1/incoming-requests/$A_HUB_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' \
  -d '{"processingResult":"SUCCESS"}' | jq -er .hubResponseId)

curl -i -X PUT "http://localhost:8080/internal/v1/outgoing-responses/$A_HUB_RESPONSE_ID/payload" \
  -H 'Content-Type: application/json' \
  --data-binary @samples/single/response.json
```

Poll the external Core API until the response for this request appears. The poll returns the FFI response ID:

```sh
A_FFI_RESPONSE_ID=
for attempt in $(seq 1 30); do
  A_FFI_RESPONSE_ID=$(curl -fsS http://localhost:8080/core/v5/responses \
    | jq -r --arg id "$A_FFI_REQUEST_ID" '[.[] | select(.requestId == $id) | .responseId][0] // empty')
  [ -n "$A_FFI_RESPONSE_ID" ] && break
  sleep 1
done
echo "$A_FFI_RESPONSE_ID"
```

Once an ID appears, retrieve the response from the external API and acknowledge that it was processed successfully. The response has `X-FFI-ProcessingResult: SUCCESS`; the acknowledgment sends no body:

```sh
if [ -n "$A_FFI_RESPONSE_ID" ]; then
  curl -i "http://localhost:8080/core/v5/responses/$A_FFI_RESPONSE_ID"
  curl -i -X POST "http://localhost:8080/core/v5/responses/$A_FFI_RESPONSE_ID/acknowledge" \
    -H 'X-FFI-ProcessingResult: SUCCESS'
else
  echo 'No response found; check the response upload and hub logs.' >&2
fi
```

### Flow B: Technical error response

Send another valid request. This flow simulates a message-type validation failure discovered after the request was accepted; the sample payload itself is valid.

```sh
B_FFI_REQUEST_ID=$(curl -fsS -D - -o /dev/null http://localhost:8080/core/v5/requests \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request-error.json \
  | awk 'tolower($1) == "x-ffi-requestid:" { sub(/\r$/, "", $2); print $2 }')
echo "$B_FFI_REQUEST_ID"

B_HUB_REQUEST_ID=$(curl -fsS http://localhost:8080/internal/v1/incoming-requests \
  | jq -er --arg id "$B_FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
curl -fsS "http://localhost:8080/internal/v1/incoming-requests/$B_HUB_REQUEST_ID/payload" | jq .
```

Choose a technical error through the internal API. The hub creates the external error body and publishes the response in this call; no payload upload follows:

```sh
curl -i "http://localhost:8080/internal/v1/incoming-requests/$B_HUB_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' \
  -d '{"processingResult":"ERROR","errorCode":"MESSAGE_TYPE_VALIDATION_FAILED"}'
```

Poll for this request's response, then fetch it through the external API. The response has `X-FFI-ProcessingResult: ERROR` and a JSON error body:

```sh
B_FFI_RESPONSE_ID=
for attempt in $(seq 1 30); do
  B_FFI_RESPONSE_ID=$(curl -fsS http://localhost:8080/core/v5/responses \
    | jq -r --arg id "$B_FFI_REQUEST_ID" '[.[] | select(.requestId == $id) | .responseId][0] // empty')
  [ -n "$B_FFI_RESPONSE_ID" ] && break
  sleep 1
done

if [ -n "$B_FFI_RESPONSE_ID" ]; then
  curl -i "http://localhost:8080/core/v5/responses/$B_FFI_RESPONSE_ID"
else
  echo 'No error response found; check the internal response and hub logs.' >&2
fi
```

**Acknowledge error responses too.** The acknowledgment's `X-FFI-ProcessingResult` describes whether the client could process the *response*, not whether the original request succeeded. After successfully reading and handling this error response, acknowledge it with `SUCCESS` and no body. Use `ERROR` and an error body only if processing the received response itself failed.

```sh
if [ -n "$B_FFI_RESPONSE_ID" ]; then
  curl -i -X POST "http://localhost:8080/core/v5/responses/$B_FFI_RESPONSE_ID/acknowledge" \
    -H 'X-FFI-ProcessingResult: SUCCESS'
fi
```

### Flow C: Client reports response validation failure

Send a valid request and read it through the internal API. The internal system
then publishes a `SUCCESS` response whose JSON is missing the required
`connectivityCheckReference` field. The hub stores the payload without
message-type validation; the external client detects the error when it reads
the response.

```sh
C_FFI_REQUEST_ID=$(curl -fsS -D - -o /dev/null http://localhost:8080/core/v5/requests \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json \
  | awk 'tolower($1) == "x-ffi-requestid:" { sub(/\r$/, "", $2); print $2 }')
echo "$C_FFI_REQUEST_ID"

C_HUB_REQUEST_ID=$(curl -fsS http://localhost:8080/internal/v1/incoming-requests \
  | jq -er --arg id "$C_FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
curl -fsS "http://localhost:8080/internal/v1/incoming-requests/$C_HUB_REQUEST_ID/payload" | jq .

C_HUB_RESPONSE_ID=$(curl -fsS "http://localhost:8080/internal/v1/incoming-requests/$C_HUB_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' \
  -d '{"processingResult":"SUCCESS"}' | jq -er .hubResponseId)

curl -i -X PUT "http://localhost:8080/internal/v1/outgoing-responses/$C_HUB_RESPONSE_ID/payload" \
  -H 'Content-Type: application/json' \
  --data-binary @samples/single/response-invalid.json
```

Poll for the response, then read it as the external client. The response itself
has `X-FFI-ProcessingResult: SUCCESS`; the following `ERROR` acknowledgment
reports that the **client could not validate the response payload**. An FFI
`ErrorPayload` in `application/json` accompanies the acknowledgment.

```sh
C_FFI_RESPONSE_ID=
for attempt in $(seq 1 30); do
  C_FFI_RESPONSE_ID=$(curl -fsS http://localhost:8080/core/v5/responses \
    | jq -r --arg id "$C_FFI_REQUEST_ID" '[.[] | select(.requestId == $id) | .responseId][0] // empty')
  [ -n "$C_FFI_RESPONSE_ID" ] && break
  sleep 1
done

if [ -n "$C_FFI_RESPONSE_ID" ]; then
  curl -i "http://localhost:8080/core/v5/responses/$C_FFI_RESPONSE_ID"
  curl -i -X POST "http://localhost:8080/core/v5/responses/$C_FFI_RESPONSE_ID/acknowledge" \
    -H 'X-FFI-ProcessingResult: ERROR' \
    -H 'Content-Type: application/json' \
    --data-binary '{"type":"ffi.message-validation.message-type-validation-failed","detail":"ConnectivityCheck response is missing connectivityCheckReference"}'
else
  echo 'No response found; check the response upload and hub logs.' >&2
fi
```

The hub currently marks this response as acknowledged but does not retain or
expose the client's `ErrorPayload` body to the internal system. This flow
demonstrates the external FFI acknowledgment request.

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

The send runs asynchronously. Wait for Bank B to receive the FFI request ID,
then find the matching request on Bank A. Bank A's local `hubRequestId` differs
from Bank B's:

```sh
FFI_REQUEST_ID=
for attempt in $(seq 1 30); do
  FFI_REQUEST_ID=$(curl -fsS "http://localhost:8082/internal/v1/outgoing-requests/$B_REQUEST_ID" \
    | jq -r '.ffiRequestId // empty')
  [ -n "$FFI_REQUEST_ID" ] && break
  sleep 1
done

A_REQUEST_ID=
if [ -n "$FFI_REQUEST_ID" ]; then
  A_REQUEST_ID=$(curl -fsS http://localhost:8081/internal/v1/incoming-requests \
    | jq -r --arg id "$FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
fi
echo "$A_REQUEST_ID"
```

If either ID is empty, check Bank B's request state and retry after delivery.
Create a successful response on Bank A, then upload its payload using the
returned local `hubResponseId`:

```sh
A_RESPONSE_ID=$(curl -fsS "http://localhost:8081/internal/v1/incoming-requests/$A_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' \
  -d '{"processingResult":"SUCCESS"}' | jq -er .hubResponseId)
echo "$A_RESPONSE_ID"

curl -i -X PUT "http://localhost:8081/internal/v1/outgoing-responses/$A_RESPONSE_ID/payload" \
  -H 'Content-Type: application/json' \
  --data-binary @samples/connectivity-check/response.json
```

Bank B polls for the response. Wait until it appears, then acknowledge it internally. The acknowledgment returns HTTP 202 because Bank B queues delivery to Bank A. If the response does not arrive within 30 seconds, check Bank A's response and the two hub logs before retrying. An empty list (`[]`) means Bank B has no response yet.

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

## Scenario 3: Webhook Receiver

Add a small Python receiver to the single-hub scenario. The receiver prints webhook JSON to its container logs and returns HTTP 204. The hub sends metadata events when activity occurs.

```sh
docker compose -f compose.yaml -f compose.webhook.yaml up -d
docker compose -f compose.yaml -f compose.webhook.yaml logs -f webhook
```

In another terminal, create the single-hub contract and send its sample request as in scenario 1. The receiver should log an `ffi.request.received` event containing `messageType: ConnectivityCheck` and `messageTypeVersion: 1`. Each event also includes `eventId`, `type`, `hubRequestId`, and `hubResponseId` (empty for request events). Webhook receivers should deduplicate deliveries by `eventId`.

```sh
docker compose -f compose.yaml -f compose.webhook.yaml down
```

## Add a message type

Use a message type and version whose specification is available to the systems
that create and process it. The hub needs no schema files or code changes: it
stores and forwards nonempty JSON or XML payloads as bytes. The participating
systems are responsible for validating the message-type content.

To try a type in the one-hub scenario:

1. Copy `samples/single/contract.json` to your own contract file. Keep
   `providerId: hub.test` and `consumerId: demo.test`. Give the document a new
   UUID in `contractId` and a `modifiedDate` later than the existing contract's,
   but not in the future. Keep the existing `ConnectivityCheck` entry if it
   should remain permitted.
2. Add an entry to `messageTypes` for the new type. For example, a local demo
   type could use:

   ```json
   {
     "messageType": "TransactionInquiry",
     "businessContact": "business@hub.test",
     "responseTime": "PT1H",
     "createDate": "2025-01-01T00:00:00Z",
     "modifiedDate": "2025-01-01T00:00:00Z",
     "messageTypeVersions": ["1"]
   }
   ```

3. Store the new contract through the internal API. Existing contract
   documents are immutable; the latest applicable revision for the same
   provider and consumer becomes active.

   ```sh
   curl -i http://localhost:8080/internal/v1/contracts \
     -H 'Content-Type: application/json' \
     --data-binary @my-contract.json
   ```

4. Send a request using the type and version from that contract. Replace the
   example body with a message that your internal system knows how to process.

   ```sh
   curl -i http://localhost:8080/core/v5/requests \
     -H 'Content-Type: application/json' \
     -H 'X-FFI-MessageType: TransactionInquiry' \
     -H 'X-FFI-MessageTypeVersion: 1' \
     --data-binary '{"example":"hello"}'
   ```

To use the new type in Forms, also create `catalog/<MessageType>/` with draft-07 `request.schema.json` and `response.schema.json`, plus optional `convention.md`. Add an entry with the exact, case-sensitive message type and version to `catalog/manifest.json`, pointing to those files. The directory name must match the contract's `messageType`. Save the schema files before changing the manifest; replace the manifest atomically when scripting updates. Forms picks up catalog changes during its periodic refresh without a rebuild or restart. The convention is shown to the case worker for manual review; Forms validates against the JSON Schemas.

A `202` means the hub accepted and stored the request, not that its content
passed message-type validation. Read it through the internal API and validate
it in the receiving system. If it fails there, that system can select
`MESSAGE_TYPE_VALIDATION_FAILED` when creating a technical response. Outbound
requests and successful responses should likewise be validated by the system
that creates them before they are uploaded to the hub.

## Configuration and Data

The two-hub YAML files show how to set the local `entity-id`, caller token mapping (`dev-callers`), outbound credential (`dev-token`), and remote `entities` URLs. The tokens in those files are deliberately simple development values. External Core and Contract requests to these two hubs require the relevant bearer token. Internal administration methods are unauthenticated and must remain on a trusted network.

Set `FFI_HUB_PORT`, `BANK_A_PORT`, or `BANK_B_PORT` before running Compose to change host ports. The running hub's Swagger UI describes its Core, Contract, and internal APIs.

H2 metadata and payload files are stored under `/data` in Docker named volumes. `docker compose down` preserves them. To delete **all data for a scenario**, stop it and add `-v`:

```sh
docker compose down -v
docker compose -f compose.two-hubs.yaml down -v
```

These commands remove the volumes of the specified scenario. Use them only when you want a fresh demo, including fresh contracts and request IDs.

The main examples use `ConnectivityCheck` version 1, local H2 and file storage, development tokens, and no OAuth or TLS. The JWT scenario verifies a prepared token directly at the API; it does not simulate OAuth token issuance or a gateway.
