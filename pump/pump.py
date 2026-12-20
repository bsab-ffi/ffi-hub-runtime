"""Exercise one Hub's ConnectivityCheck lifecycle from both API sides."""

import json
import os
import signal
import sys
import time
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BASE_URL = os.environ.get("FFI_PUMP_HUB_URL", "http://hub:8080").rstrip("/")
INTERVAL = float(os.environ.get("FFI_PUMP_INTERVAL_SECONDS", "30"))
ERROR_PERCENT = int(os.environ.get("FFI_PUMP_ERROR_PERCENT", "20"))
ACK_ERROR_PERCENT = int(os.environ.get("FFI_PUMP_ACK_ERROR_PERCENT", "5"))
MAX_CYCLES = int(os.environ.get("FFI_PUMP_MAX_CYCLES", "0"))
STOP = False


def stop(_signum, _frame):
    global STOP
    STOP = True


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)


def log(message):
    print(message, flush=True)


def call(method, path, body=None, headers=None, expected=(200,)):
    payload = None if body is None else body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    request = Request(BASE_URL + path, data=payload, headers=headers or {}, method=method)
    try:
        with urlopen(request, timeout=10) as response:
            status, result_headers, data = response.status, response.headers, response.read()
    except HTTPError as error:
        status, result_headers, data = error.code, error.headers, error.read()
    if status not in expected:
        raise RuntimeError(f"{method} {path}: HTTP {status}: {data[:300].decode('utf-8', 'replace')}")
    return result_headers, data


def json_call(method, path, body=None, headers=None, expected=(200,)):
    result_headers, data = call(method, path, body, headers, expected)
    return result_headers, json.loads(data) if data else None


def wait_for(predicate, label, timeout=30):
    deadline = time.monotonic() + timeout
    while not STOP:
        result = predicate()
        if result is not None:
            return result
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting for {label}")
        time.sleep(0.5)
    raise InterruptedError


def wait_for_hub_and_contract():
    waiting_for_contract = False
    while not STOP:
        try:
            _, health = json_call("GET", "/actuator/health")
        except (OSError, RuntimeError) as error:
            raise RuntimeError(f"Hub is unavailable at {BASE_URL}; start the Hub before running the pump ({error})") from error
        if health.get("status") != "UP":
            raise RuntimeError(f"Hub at {BASE_URL} is not ready; wait for its health status to be UP")
        _, contract = json_call("GET", "/contract/v3/contract", expected=(200, 404))
        if any(
            item["messageType"] == "ConnectivityCheck" and "1" in item["messageTypeVersions"]
            for item in (contract or {}).get("messageTypes", [])
        ):
            return
        if not waiting_for_contract:
            log("Waiting for the ConnectivityCheck contract; register samples/single/contract.json as in README.md")
            waiting_for_contract = True
        time.sleep(2)
    raise InterruptedError


def find_incoming_request(ffi_request_id):
    page_size = 200
    offset = 0
    while not STOP:
        _, exchanges = json_call("GET", f"/internal/v1/incoming-requests?limit={page_size}&offset={offset}")
        for exchange in exchanges:
            if exchange["ffiRequestId"] == ffi_request_id:
                return exchange["hubRequestId"]
        if len(exchanges) < page_size:
            break
        offset += page_size
    return None


def find_external_response(ffi_request_id):
    _, responses = json_call("GET", "/core/v5/responses")
    return next((item["responseId"] for item in responses if item.get("requestId") == ffi_request_id), None)


def run_cycle(number, technical_error, acknowledgment_error):
    with open("/samples/request.json", encoding="utf-8") as source:
        request_payload = json.load(source)
    reference = f"PUMP-{uuid.uuid4().hex[:12]}"
    request_payload["connectivityCheckReference"] = reference
    request_payload["connectivityCheckTimestamp"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    trace_id = str(uuid.uuid4())
    external_headers = {"X-FFI-TraceId": trace_id}
    create_headers = {
        **external_headers,
        "Content-Type": "application/json",
        "X-FFI-MessageType": "ConnectivityCheck",
        "X-FFI-MessageTypeVersion": "1",
    }
    headers, _ = call("POST", "/core/v5/requests", request_payload, create_headers, expected=(202,))
    ffi_request_id = headers.get("X-FFI-RequestId")
    if not ffi_request_id:
        raise RuntimeError("Core API did not return X-FFI-RequestId")
    hub_request_id = wait_for(lambda: find_incoming_request(ffi_request_id), "incoming request")
    _, raw_request = call("GET", f"/internal/v1/incoming-requests/{hub_request_id}/payload")
    if json.loads(raw_request) != request_payload:
        raise RuntimeError("Internal request payload differs from the submitted payload")

    response_intent = {"processingResult": "ERROR", "errorCode": "MESSAGE_TYPE_VALIDATION_FAILED"} if technical_error else {"processingResult": "SUCCESS"}
    _, response = json_call(
        "POST", f"/internal/v1/incoming-requests/{hub_request_id}/responses",
        response_intent, {"Content-Type": "application/json"}, expected=(201,)
    )
    if not technical_error:
        sample = "response-invalid.json" if acknowledgment_error else "response.json"
        with open(f"/samples/{sample}", encoding="utf-8") as source:
            response_payload = json.load(source)
        if not acknowledgment_error:
            response_payload["connectivityCheckReference"] = reference
        call(
            "PUT", f"/internal/v1/outgoing-responses/{response['hubResponseId']}/payload",
            response_payload, {"Content-Type": "application/json"}, expected=(200, 204)
        )

    ffi_response_id = wait_for(lambda: find_external_response(ffi_request_id), "external response")
    headers, raw_response = call(
        "GET", f"/core/v5/responses/{ffi_response_id}", headers=external_headers
    )
    expected_result = "ERROR" if technical_error else "SUCCESS"
    if headers.get("X-FFI-ProcessingResult") != expected_result:
        raise RuntimeError(f"Expected response processing result {expected_result}")
    ack_result = "SUCCESS"
    ack_headers = {**external_headers, "X-FFI-ProcessingResult": ack_result}
    ack_body = None
    if technical_error:
        if not raw_response:
            raise RuntimeError("Technical error response has no body")
    elif acknowledgment_error:
        if "connectivityCheckReference" in json.loads(raw_response):
            raise RuntimeError("Expected the test response to omit connectivityCheckReference")
        ack_result = "ERROR"
        ack_headers.update({"X-FFI-ProcessingResult": ack_result, "Content-Type": "application/json"})
        ack_body = {
            "type": "ffi.message-validation.message-type-validation-failed",
            "detail": "ConnectivityCheck response is missing connectivityCheckReference",
        }
    elif json.loads(raw_response).get("connectivityCheckReference") != reference:
        raise RuntimeError("External response has the wrong ConnectivityCheck reference")
    call(
        "POST", f"/core/v5/responses/{ffi_response_id}/acknowledge",
        body=ack_body, headers=ack_headers, expected=(200, 204)
    )
    log(f"Cycle {number}: {expected_result}, request={ffi_request_id}, response={ffi_response_id}, "
        f"trace={trace_id}, acknowledged ({ack_result})")


def selected_cycle(number, percent):
    return number * percent // 100 > (number - 1) * percent // 100


def main():
    if INTERVAL <= 0 or not 0 <= ERROR_PERCENT <= 100 or not 0 <= ACK_ERROR_PERCENT <= 100 or MAX_CYCLES < 0:
        raise ValueError("Interval must be positive, both error percentages 0-100, max cycles at least 0")
    log(f"ConnectivityCheck pump: interval={INTERVAL}s, technical errors={ERROR_PERCENT}%, "
        f"error acknowledgments={ACK_ERROR_PERCENT}% of SUCCESS responses, max cycles={MAX_CYCLES or 'unlimited'}")
    wait_for_hub_and_contract()
    completed = 0
    successful_responses = 0
    while not STOP and (MAX_CYCLES == 0 or completed < MAX_CYCLES):
        number = completed + 1
        technical_error = selected_cycle(number, ERROR_PERCENT)
        acknowledgment_error = not technical_error and selected_cycle(successful_responses + 1, ACK_ERROR_PERCENT)
        run_cycle(number, technical_error, acknowledgment_error)
        if not technical_error:
            successful_responses += 1
        completed += 1
        if MAX_CYCLES == 0 or completed < MAX_CYCLES:
            end = time.monotonic() + INTERVAL
            while not STOP:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(0.5, remaining))
    log(f"Pump stopped after {completed} completed cycles")


if __name__ == "__main__":
    try:
        main()
    except InterruptedError:
        log("Pump stopped")
    except (ValueError, RuntimeError, URLError, OSError, json.JSONDecodeError) as error:
        log(f"Pump failed: {error}")
        sys.exit(1)
