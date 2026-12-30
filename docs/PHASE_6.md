# Phase 6 — operational visibility and reliability checks

## Problems addressed

The service had health endpoints but no quantitative request, latency, cache, or worker-queue signals. Readiness did not include the configured Redis dependency. Failure behavior was covered unevenly and no local dashboard configuration existed.

## Design decisions and trade-offs

- Added a small dependency-free Prometheus text exposition to avoid adding telemetry packages that could not be downloaded or verified in this environment (DNS access to the package index failed).
- Request metrics use route templates and bounded label values. Exact cache counters report hit, miss, write, and error. The ingestion gauge reads persistent job counts from PostgreSQL so it reflects jobs across API restarts.
- The metrics endpoint contains operational aggregate data only and is exempt from application JWT authentication for local scraping. Compose binds monitoring UIs to `127.0.0.1`; production deployments must restrict `/metrics` to the monitoring network.
- Readiness now checks PostgreSQL and Redis when Redis is configured. Liveness remains independent of dependency state.
- Prometheus scrapes the API every 15 seconds. Grafana provisions a dashboard for request rate, p95 latency, cache events, and ingestion states.
- Metrics are process-local, and Prometheus retains seven days in Compose. OpenTelemetry and Langfuse are intentionally out of scope. A worker metrics listener and token/cost ledger are still absent. No latency or throughput claims are made.

## Files created or modified

- `observability.py`, `app.py`, `cache/answers.py`, `routes/health.py`, `routes/security.py`: metrics collection, exposition, request instrumentation, cache events, and readiness dependency checks.
- `monitoring/prometheus.yml`, `monitoring/grafana/provisioning/`, `monitoring/grafana/dashboards/platform.json`, `compose.yaml`, `.env.example`, `scripts/local_env.py`: local scrape and dashboard configuration with generated Grafana credentials.
- `tests/test_observability.py`, `tests/test_tenancy.py`: exposition, readiness outage, and cache failure behavior.

## Verification record

- `.venv/bin/ruff check .` — passed.
- `.venv/bin/mypy` — passed after including the observability module.
- `.venv/bin/pytest -q --tb=short` — 50 passed, 16 skipped, 5 PyMuPDF SWIG deprecation warnings.
- `git diff --check` — run in the final verification pass.

PostgreSQL-backed tests were skipped because no `TEST_DATABASE_URL` was configured. Docker was unavailable, so Prometheus/Grafana Compose startup and scrape behavior could not be verified. OpenTelemetry is not required for this deployment plan; package availability does not affect this decision.

## Acceptance and remaining risks

Local request/cache metrics, job-state gauges, readiness behavior, and failure unit checks are implemented. Remaining Phase 6 work is worker/model instrumentation, structured logs, queue/error dashboards, failure injection against live PostgreSQL/Redis, load tests, and reproducible P50/P95/P99, first-token, throughput, and cost results. OpenTelemetry is intentionally not required. No benchmark figures were fabricated.

Next: verify monitoring services and database-backed retry/recovery tests in Docker CI, then run a documented workload benchmark before moving to Phase 7.
