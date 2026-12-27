import logging
import time
from collections.abc import Callable
from functools import wraps
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from src.ai_newsletter.utils import telemetry

logger = logging.getLogger(__name__)

_SKIP_PATHS = {"/admin/health", "/favicon.ico", "/index.css", "/output.css"}  # ignore


def timed_stage(name, node):
    @wraps(node)
    async def run(state):
        start = time.perf_counter()
        outcome = "error"
        try:
            with telemetry.span("pipeline." + name):
                result = await node(state)
            outcome = "completed"
            return result
        finally:
            telemetry.duration("stage_" + name, time.perf_counter() - start)
            logger.info(
                "pipeline_stage",
                extra={
                    "stage": name,
                    "outcome": outcome,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                },
            )

    return run


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if request.url.path in _SKIP_PATHS:
            return await call_next(request)

        start = time.perf_counter()
        request.state.request_id = str(uuid4())
        status = 500
        try:
            with telemetry.span("desktop.request"):
                response = await call_next(request)
            status = response.status_code
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            telemetry.count("requests")
            telemetry.duration("latency", duration_ms / 1000)
            if status >= 400:
                telemetry.count("errors")
            logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": getattr(request.scope.get("route"), "path", "unmatched"),
                    "request_id": request.state.request_id,
                    "status_code": status,
                    "duration_ms": duration_ms,
                },
            )

        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Process-Time"] = f"{duration_ms}ms"
        return response
