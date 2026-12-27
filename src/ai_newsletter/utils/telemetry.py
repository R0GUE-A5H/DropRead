"""Opt-in loopback-only fixture metrics and traces."""

import os
import sys
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
from threading import Lock

marker = Path(sys.prefix).parent / "monitor.enabled"
lock = Lock()


@lru_cache
def instruments(service):
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
        OTLPMetricExporter,
    )
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource({"service.name": "dropread-" + service})
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(
            endpoint="http://127.0.0.1:19090/api/v1/otlp/v1/metrics", timeout=2
        ),
        export_interval_millis=5000,
    )
    meter = MeterProvider(resource=resource, metric_readers=[reader]).get_meter(
        "fixture"
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(endpoint="http://127.0.0.1:14318/v1/traces", timeout=2)
        )
    )
    return meter, provider.get_tracer("fixture")


def service():
    return "desktop" if os.getenv("APP_ENV") == "desktop" else sys.argv[-1]


def enabled():
    return service() in ("api", "worker", "desktop") and marker.exists()


def tools():
    with lock:
        return instruments(service())


@lru_cache
def metric(name, kind):
    return getattr(tools()[0], "create_" + kind)("dr_" + name)


def count(name):
    if enabled():
        metric(name, "counter").add(1)


def gauge(name, value):
    if enabled():
        metric(name, "gauge").set(float(value))


def duration(name, elapsed):
    if enabled():
        metric(name, "histogram").record(elapsed * 1000)


def span(name, parent=None):
    if not enabled():
        return nullcontext()
    from opentelemetry.trace.propagation.tracecontext import (
        TraceContextTextMapPropagator,
    )

    context = (
        TraceContextTextMapPropagator().extract({"traceparent": parent})
        if parent
        else None
    )
    return tools()[1].start_as_current_span(
        name, context=context, record_exception=False
    )


def carrier():
    if not enabled():
        return None
    from opentelemetry.trace.propagation.tracecontext import (
        TraceContextTextMapPropagator,
    )

    headers = {}
    TraceContextTextMapPropagator().inject(headers)
    return headers.get("traceparent")
