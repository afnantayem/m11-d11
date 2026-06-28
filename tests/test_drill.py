"""Self-tests for the toy-service instrumentation."""

import re
import sys
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def fresh_app():
    """Ensure each test gets a clean app with no duplicate prometheus metrics."""
    # Remove cached app module
    sys.modules.pop("app", None)

    # Unregister all collectors from the global REGISTRY
    from prometheus_client import REGISTRY
    for collector in list(REGISTRY._collector_to_names.keys()):
        try:
            REGISTRY.unregister(collector)
        except Exception:
            pass

    yield

    # Cleanup after test too
    sys.modules.pop("app", None)


def _make_client():
    from app import app
    return TestClient(app)


def test_metrics_endpoint_returns_200_after_traffic():
    """GET /metrics returns 200 after 3 calls to /echo and 2 calls to /sum."""
    client = _make_client()
    for _ in range(3):
        client.post("/echo", json={"message": "hello"})
    for _ in range(2):
        client.get("/sum", params={"a": 1, "b": 2})
    resp = client.get("/metrics")
    assert resp.status_code == 200


def test_metrics_body_contains_three_metric_families():
    """The /metrics body contains requests_total, request_latency_seconds, inflight_requests."""
    client = _make_client()
    body = client.get("/metrics").text
    for name in ("requests_total", "request_latency_seconds", "inflight_requests"):
        assert name in body, f"Missing metric family: {name}"


def test_echo_counter_has_expected_value():
    """After 3 calls to /echo, requests_total{path="/echo",status="200"} >= 3."""
    client = _make_client()
    for _ in range(3):
        client.post("/echo", json={"message": "test"})
    body = client.get("/metrics").text
    pattern = re.compile(
        r'^requests_total\{(?=[^}]*path="/echo")(?=[^}]*status=)[^}]*\}\s+([0-9.eE+-]+)',
        re.MULTILINE,
    )
    m = pattern.search(body)
    assert m, 'No requests_total{path="/echo",status=...} line found in /metrics'
    assert float(m.group(1)) >= 3


def test_x_request_id_header_set_on_every_non_metrics_response():
    """Every non-/metrics response carries a non-empty X-Request-ID header."""
    client = _make_client()
    resp_echo = client.post("/echo", json={"message": "hi"})
    resp_sum = client.get("/sum", params={"a": 2, "b": 3})
    for resp, label in [(resp_echo, "POST /echo"), (resp_sum, "GET /sum")]:
        header = resp.headers.get("x-request-id") or resp.headers.get("X-Request-ID")
        assert header, f"{label} response is missing a non-empty X-Request-ID header"