"""Toy FastAPI service for the Module 11 Core Skills Drill."""

import json
import logging
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI
from pydantic import BaseModel
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app
from starlette.middleware.base import BaseHTTPMiddleware

# ---------------------------------------------------------------------------
# Metrics (module scope)
# ---------------------------------------------------------------------------

requests_total = Counter(
    "requests_total",
    "Total HTTP requests",
    ["path", "status"],
)

request_latency_seconds = Histogram(
    "request_latency_seconds",
    "Request latency in seconds",
    ["path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10],
)

inflight_requests = Gauge(
    "inflight_requests",
    "In-flight requests",
)

# ---------------------------------------------------------------------------
# ContextVar for request ID
# ---------------------------------------------------------------------------

request_id_var: ContextVar[str] = ContextVar("request_id_var", default="")

# ---------------------------------------------------------------------------
# Middlewares
# ---------------------------------------------------------------------------

class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        rid = uuid.uuid4().hex
        request_id_var.set(rid)
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response


class StructuredLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        start = time.time()
        response = await call_next(request)
        elapsed_ms = (time.time() - start) * 1000
        logging.getLogger("app").info(json.dumps({
            "ts": time.time(),
            "level": "INFO",
            "request_id": request_id_var.get(),
            "path": request.url.path,
            "status": response.status_code,
            "latency_ms": elapsed_ms,
        }))
        return response


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path
        if path.startswith("/metrics"):
            return await call_next(request)
        inflight_requests.inc()
        start = time.time()
        response = None
        try:
            response = await call_next(request)
        finally:
            elapsed = time.time() - start
            inflight_requests.dec()
            status = str(response.status_code) if response is not None else "500"
            requests_total.labels(path=path, status=status).inc()
            request_latency_seconds.labels(path=path).observe(elapsed)
        return response


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

class EchoRequest(BaseModel):
    message: str


app = FastAPI(title="M11 Drill — Toy FastAPI Service")

# Starlette stores user_middleware in reverse-add order: first added = index[-1] = outermost.
# Add RequestId first (outermost), then StructuredLogging, then Metrics (innermost).
app.add_middleware(RequestIdMiddleware)
app.add_middleware(StructuredLoggingMiddleware)
app.add_middleware(MetricsMiddleware)

# Mount /metrics
app.mount("/metrics", make_asgi_app())

# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.message}


@app.get("/sum")
def sum_endpoint(a: int = 0, b: int = 0):
    return {"sum": a + b}