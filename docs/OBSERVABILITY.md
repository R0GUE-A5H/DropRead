# Optional monitoring

See the [release handover](FINAL-HANDOVER.md) for current desktop integration, measurements and limitations.

Run `dev monitoring`, then `dev monitoring-status`. Open `dev dashboard` or `dev traces`. These demo links work only on the computer running the monitoring stack. Open the [local Grafana dashboard](http://127.0.0.1:13000/d/dropread/local), [local Prometheus metrics](http://127.0.0.1:19090) or [local Jaeger traces](http://127.0.0.1:16686). Run `dev browser` for traffic. Allow five seconds for export and two minutes for rate windows. Stop with `dev monitoring-stop`. Already initialized exporters may retry until the fixture processes restart.

The fixture API injects W3C traceparent into new PostgreSQL jobs. Workers extract it and start render spans, including retries. Scheduled jobs can start independent traces. The OpenTelemetry SDK exports OTLP HTTP to Prometheus and Jaeger. Grafana reads both in the Compose network. No topics, source bodies or account identifiers are labels.

The 15 panels include pool acquisition latency, an instantaneous busy gauge that can miss short renders, queue backlog, captured mail backlog and retry counts derived from retained rows. Token and dollar gauges are literal zero for fixture rendering. The separate provider app logs synthesis usage when returned. There is no verified live pricing feed. Grafana anonymous viewing is local development only.


## Desktop
Desktop requests propagate the current traceparent to manual generation and pipeline stages. A recovered job starts a fresh trace after process loss. Coalesced requests and delivery outcomes use bounded counter names. Start monitoring before launching the app. Generate traffic, then check the dropread-desktop service in Jaeger and the dr_requests_total metric in Prometheus. The fixture dashboard focuses on the separate demo queue.
