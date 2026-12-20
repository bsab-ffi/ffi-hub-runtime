# FFI Hub Runtime

This repository exists solely to help you understand FFI through runnable examples. It is not intended for production or production-like environments.

## Start here

Run commands from this repository's root. You need Docker Compose, `curl`, and `jq`.

### Windows

Use a WSL 2 Ubuntu terminal with Docker Desktop's Linux container engine and WSL integration enabled. Clone this repository into your WSL home directory and install the command-line tools with `sudo apt update && sudo apt install -y curl jq`. Check that `docker compose version` works in the same terminal. The examples below use Bash syntax and cannot be pasted directly into PowerShell.

### Choose a setup

Both setups use the same `compose.yaml`:

| Setup | Start | Includes |
| --- | --- | --- |
| Hub only | `docker compose up -d` | One Hub, H2 metadata and file payloads in a named volume |
| Full | See command below | Hub, Forms, Admin, Prometheus, Grafana, Loki, and Alloy |

For the full setup, configure the Hub webhook to Forms when starting it:

```sh
FFI_HUB_WEBHOOK_URL=http://forms:3001/api/webhooks/ffi-events docker compose --profile full up -d
```

Open [Hub Swagger UI](http://localhost:8080/swagger-ui/index.html). The full setup also provides [Forms](http://localhost:8081), [Admin](http://localhost:8082), and [Grafana](http://localhost:3000). All published ports bind to localhost. [Full setup details](#full-setup-details) explain image updates, AI, monitoring, and stopping services.

Register the contract once per Hub data volume. It allows `demo.test` to send `ConnectivityCheck` version 1 to `hub.test`:

```sh
curl -i http://localhost:8080/internal/v1/contracts \
  -H 'Content-Type: application/json' \
  --data-binary @samples/single/contract.json
```

Then follow one of the flows below in a single terminal so its shell variables remain available. The [error status scenarios](scenarios/error-statuses/README.md) cover external API failures. To test a client that obtains its own access token over mTLS, use the separate [OAuth scenario](scenarios/oauth/README.md).

## Scenario 1: One Hub

The commands below work in either setup. Hub returns HTTP 202 when it accepts a request; message-type content validation belongs to the receiving system.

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

The hub marks the response as acknowledged and reports the client's `ERROR`
in `acknowledgeResult` in the internal API. In Forms, open the request and
select **Response** to see **Acknowledgment**. In the Admin response details,
**Acknowledgment** shows the result. If the client supplied a valid `ErrorPayload`,
Admin also shows any error type and detail it contained.

### Optional ConnectivityCheck traffic pump

The `pump` profile exercises both sides of the ConnectivityCheck flow against
an existing Hub in the same Compose project. Start either the Hub-only or
the full setup as shown in [Start here](#start-here). Wait for the Hub's
`/actuator/health` endpoint to report `UP` and register the sample contract.

The commands below start only the pump. The pump exits with a nonzero code
if the Hub is unreachable or unhealthy. If the Hub is ready but the
ConnectivityCheck v1 contract is missing, the pump waits for registration.

Run a short check with one successful response and one technical error response.
The pump acknowledges both with `SUCCESS` and exits after two cycles.

```sh
FFI_PUMP_INTERVAL_SECONDS=1 FFI_PUMP_ERROR_PERCENT=50 FFI_PUMP_ACK_ERROR_PERCENT=0 FFI_PUMP_MAX_CYCLES=2 \
  docker compose --profile pump run --rm pump
```

Run one cycle that sends a `SUCCESS` response with a missing required field,
then acknowledges it with `ERROR` and an `ErrorPayload`, as in [Flow C](#flow-c-client-reports-response-validation-failure).

```sh
FFI_PUMP_ERROR_PERCENT=0 FFI_PUMP_ACK_ERROR_PERCENT=100 FFI_PUMP_MAX_CYCLES=1 \
  docker compose --profile pump run --rm pump
```

For continuous demo traffic, start the pump in the background. This works
with the full setup already running, including Grafana.

```sh
docker compose --profile pump up -d pump
docker compose --profile pump logs -f pump
```

By default, the pump waits 30 seconds between cycles and generates a
technical error response on every fifth cycle. It also sends an invalid payload
and reports an acknowledgment error on every twentieth `SUCCESS` response.
Set `FFI_PUMP_ACK_ERROR_PERCENT=0` to disable acknowledgment errors. With `-d`, check the logs and
`docker compose --profile pump ps -a pump` if startup fails. Stop only the
pump with `docker compose --profile pump stop pump`.

## Full setup details

The `full` profile starts Forms and Admin against the same Hub internal API. Forms receives Hub webhook events, reads schemas and convention Markdown from `catalog/`, and keeps its own webhook-event volume. Admin shows request and response metadata, current states, and contracts; it does not fetch payloads. Both interfaces are local demo tools without sign-in.

The full setup also starts Prometheus, Grafana, Loki, and Alloy. Open [Grafana](http://localhost:3000) and choose **FFI Hub Operations Monitoring** for request rates, HTTP errors, HTTP response times, and delivery outcomes; **FFI Hub Message Exchange** for incoming requests by message type and sender, the time to publish a response by message type, and technical errors by message type and sender; or **FFI Hub Operations Logging** for troubleshooting by Hub request ID or `X-FFI-TraceId`. The message exchange dashboard counts new activity after the Hub starts recording these metrics; it does not reconstruct past exchanges. [Prometheus](http://localhost:9090) scrapes `/actuator/prometheus`; the endpoint is enabled on Hub in both setups. Loki listens on localhost port 3100. Alloy reads the local Docker socket to collect Hub logs, so run the full profile only on a trusted development machine. Logs contain IDs and state changes, but no payloads or bearer tokens.

### Images and AI

The Compose file uses GHCR `main` images by default. Pull updated images before starting when you want the latest build:

```sh
docker compose --profile full pull
```

`FFI_HUB_IMAGE`, `FFI_HUB_FORMS_IMAGE`, and `FFI_HUB_ADMIN_IMAGE` select other images or tags, including locally built images. Host ports can be changed with `FFI_HUB_PORT`, `FFI_HUB_FORMS_PORT`, `FFI_HUB_ADMIN_PORT`, `FFI_HUB_GRAFANA_PORT`, `FFI_HUB_PROMETHEUS_PORT`, and `FFI_HUB_LOKI_PORT`. They all remain bound to `127.0.0.1`.

To try a locally built Hub image before it is published, build it from the sibling `ffi-hub` repository and start this repository's full setup with that image:

```sh
docker build -t ffi-hub:local ../ffi-hub
FFI_HUB_IMAGE=ffi-hub:local FFI_HUB_WEBHOOK_URL=http://forms:3001/api/webhooks/ffi-events docker compose --profile full up -d
```

Forms works without an AI provider: schema validation and manual review remain available. For OpenAI, copy `.env.example` to `.env` and set `FORMS_AI_PROVIDER=openai`, `FORMS_AI_MODEL`, and `FORMS_AI_API_KEY`. The Forms server reads the key; it does not send the key to the browser. The selected model receives message content, schemas, and conventions when used. AI findings are advisory, and the case worker can edit a response or explicitly send it anyway.

For local Ollama instead, set `FORMS_AI_PROVIDER=ollama`, `FORMS_AI_MODEL=your-model`, and `FORMS_AI_BASE_URL=http://ollama:11434` in `.env`, then start the full setup with the extra `ai-local` profile:

```sh
FFI_HUB_WEBHOOK_URL=http://forms:3001/api/webhooks/ffi-events docker compose --profile full --profile ai-local up -d
docker compose exec ollama ollama pull your-model
```

The Ollama service has no published host port and stores downloaded models in a separate volume. Use a model your machine can run.

### Stop or switch setups

Stop Hub only with `docker compose down`. Stop the full setup with `docker compose --profile full down`; include `--profile ai-local` if you started Ollama. Named volumes remain. To switch from full to Hub only, stop the full setup first and then run `docker compose up -d`. To delete the scenario's volumes and start with empty data, add `-v` to the corresponding `down` command. This removes stored contracts, messages, Forms events, and monitoring data.

## Scenario 2: Bank B sends to Bank A

This runs two hubs on one Docker network. Bank A listens on localhost:8081; Bank B listens on localhost:8082. Their entity IDs, outbound addresses, and development tokens are in `config/bank-a.yml` and `config/bank-b.yml`. Each hub has its own persistent volume. The two hubs use a five-second response poll interval for this demo.

Stop the full setup before starting this scenario; its Forms and Admin services use the same host ports.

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

The two response IDs are local to their respective hubs. Each metadata POST on Bank B creates a new request. To retry the payload upload for an existing request, reuse its `hubRequestId` with PUT.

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

The main examples use `ConnectivityCheck` version 1 and store data locally in H2 and files. The two-hub example uses development bearer tokens. The [OAuth scenario](scenarios/oauth/README.md) uses OAuth 2.0 Client Credentials with mTLS at the token endpoint and signed JWTs at the Hub API.
