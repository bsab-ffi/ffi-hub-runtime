# Bruno error status collections

These collections run the external API cases described in the [error status walkthrough](../README.md). They contain preparation requests to create the contract and response required by some tests. No DELETE request is sent. The collections use only development data; no real credentials are stored here.

In the Bruno desktop app, choose **Open Collection** and select the `single-hub` or `authentication` directory itself. Each directory contains its own `bruno.json`; do not select the parent `bruno` directory or use **Import Collection**. Select the collection's `local` environment, then run all requests in sequence. Start each against fresh Compose volumes as described below. Running individual requests out of order can leave required IDs unset.

Run the matching collection in Bruno's runner. Opening both collections does not start both Hubs:

| Bruno collection | Hub address | Compose command below |
| --- | --- | --- |
| `single-hub` | `http://localhost:18080` | Single hub |
| `authentication` | `http://localhost:18081` | Authentication and authorization |

If the runner reports `ECONNREFUSED`, check the address in the selected collection's `local` environment and start its matching Compose service.

## Single hub

From the runtime repository root:

```sh
FFI_HUB_PORT=18080 docker compose -p ffi-hub-errors up -d hub
```

Wait for `http://localhost:18080/actuator/health` to return `UP`, then run the `single-hub` collection. It covers the contract, request, response and acknowledgment cases, including the oversized response that produces `413`. The collection generates the large payload itself, so no sample file needs to be selected in Bruno.

## Authentication and authorization

```sh
BANK_A_PORT=18081 docker compose -p ffi-hub-error-auth -f compose.two-hubs.yaml up -d bank-a
```

Wait for `http://localhost:18081/actuator/health` to return `UP`, then run the `authentication` collection. It uses Bank A's configured development token mapping. This is separate from the single hub collection because that hub accepts anonymous development calls.

## Command line (optional)

With the Bruno CLI installed, run each collection from its own directory after starting the matching Hub:

```sh
cd scenarios/error-statuses/bruno/single-hub
bru run --env local

cd ../authentication
bru run --env local
```

The test scripts assert status codes and capture IDs needed by later requests. They do not assert that every error has an `ErrorPayload`: the walkthrough explains where the demo currently returns a generic error body. `429` and `500` are not included because the demo does not provide deterministic ways to trigger them.

To remove only these disposable scenario instances and their volumes, run from the runtime repository root:

```sh
docker compose -p ffi-hub-errors down -v
docker compose -p ffi-hub-error-auth -f compose.two-hubs.yaml down -v
```
