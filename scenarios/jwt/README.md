# JWT scenario: one hub

This scenario uses signed, prepared bearer tokens to demonstrate how the external Core and Contract APIs identify a consumer and authorize it through a bilateral contract. The hub runs on `127.0.0.1:18083` by default, with its own data volume. It can run alongside the main one-hub scenario.

The files `bank-b.jwt` and `bank-c.jwt` are learning credentials valid until 1 January 2035. Only the public verification key is included. This scenario does not issue OAuth tokens, introspect opaque tokens, or run a gateway. The internal administration API has no authentication and is bound to localhost for this demo.

Run the commands from the **repository root** in a Bash-compatible terminal. Keep the same terminal for commands that use shell variables. The [main README](../../README.md) lists the prerequisites, including Docker Compose, curl, and jq.

## Start the hub

```sh
docker compose -f compose.jwt.yaml up -d
export JWT_BASE=http://localhost:18083
until curl -fsS "$JWT_BASE/actuator/health" >/dev/null; do sleep 1; done
```

If you set `JWT_HUB_PORT` before starting Compose, use that port in `JWT_BASE` instead. The Compose file configures the hub identity, issuer, audience, and public verification key. Its data is independent of the other scenarios.

## Register the contract

The contract says `bank-b.test` may send `ConnectivityCheck` version 1 to `bank-a.test`. Create it through the internal API once per volume:

```sh
curl -i "$JWT_BASE/internal/v1/contracts" \
  -H 'Content-Type: application/json' \
  --data-binary @scenarios/jwt/contract-bank-b.json
```

Load the prepared tokens from files:

```sh
export BANK_B_JWT=$(cat scenarios/jwt/bank-b.jwt)
export BANK_C_JWT=$(cat scenarios/jwt/bank-c.jwt)
```

## Check authentication and contracts

No token or a malformed token returns `401`. Bank B has an active contract and gets `200`. Bank C has a valid token but no contract, so Contract GET returns `404` and Core rejects requests with `403`.

```sh
curl -sSi "$JWT_BASE/contract/v3/contract"
curl -sSi "$JWT_BASE/contract/v3/contract" \
  -H 'Authorization: Bearer invalid-token'
curl -sSi "$JWT_BASE/contract/v3/contract" \
  -H "Authorization: Bearer $BANK_B_JWT"
curl -sSi "$JWT_BASE/contract/v3/contract" \
  -H "Authorization: Bearer $BANK_C_JWT"
curl -sSi "$JWT_BASE/core/v5/responses" \
  -H "Authorization: Bearer $BANK_C_JWT"
```

## Send and receive a message

Bank B sends a request with its token. Save the FFI request ID from the response header:

```sh
JWT_FFI_REQUEST_ID=$(curl -fsS -D - -o /dev/null "$JWT_BASE/core/v5/requests" \
  -H "Authorization: Bearer $BANK_B_JWT" \
  -H 'Content-Type: application/json' \
  -H 'X-FFI-MessageType: ConnectivityCheck' \
  -H 'X-FFI-MessageTypeVersion: 1' \
  --data-binary @samples/single/request.json \
  | awk 'tolower($1) == "x-ffi-requestid:" { sub(/\r$/, "", $2); print $2 }')
echo "$JWT_FFI_REQUEST_ID"
```

The local application reads the request through the internal API, creates a successful response, and uploads its payload:

```sh
JWT_HUB_REQUEST_ID=$(curl -fsS "$JWT_BASE/internal/v1/incoming-requests" \
  | jq -er --arg id "$JWT_FFI_REQUEST_ID" '.[] | select(.ffiRequestId == $id) | .hubRequestId')
curl -fsS "$JWT_BASE/internal/v1/incoming-requests/$JWT_HUB_REQUEST_ID/payload" | jq .

JWT_HUB_RESPONSE_ID=$(curl -fsS "$JWT_BASE/internal/v1/incoming-requests/$JWT_HUB_REQUEST_ID/responses" \
  -H 'Content-Type: application/json' \
  -d '{"processingResult":"SUCCESS"}' | jq -er .hubResponseId)
curl -i -X PUT "$JWT_BASE/internal/v1/outgoing-responses/$JWT_HUB_RESPONSE_ID/payload" \
  -H 'Content-Type: application/json' \
  --data-binary @samples/single/response.json
```

Bank B polls, reads, and acknowledges the response using the same token:

```sh
JWT_FFI_RESPONSE_ID=$(curl -fsS "$JWT_BASE/core/v5/responses" \
  -H "Authorization: Bearer $BANK_B_JWT" \
  | jq -er --arg id "$JWT_FFI_REQUEST_ID" '.[] | select(.requestId == $id) | .responseId')

curl -i "$JWT_BASE/core/v5/responses/$JWT_FFI_RESPONSE_ID" \
  -H "Authorization: Bearer $BANK_B_JWT"
curl -i -X POST "$JWT_BASE/core/v5/responses/$JWT_FFI_RESPONSE_ID/acknowledge" \
  -H "Authorization: Bearer $BANK_B_JWT" \
  -H 'X-FFI-ProcessingResult: SUCCESS'
```

## Swagger UI and cleanup

Open [Swagger UI](http://localhost:18083/swagger-ui/index.html) and select **FFI Hub Core API v5** or **FFI Hub Contract API v3**. Click **Authorize** and paste the contents of `scenarios/jwt/bank-b.jwt` **without** the `Bearer ` prefix. Swagger adds the Authorization header to external API calls. The internal API does not require a token.

Stop the hub with `docker compose -f compose.jwt.yaml down`. Its data volume remains. To start over with an empty database, use `docker compose -f compose.jwt.yaml down -v`.
