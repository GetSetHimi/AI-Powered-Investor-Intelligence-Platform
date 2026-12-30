# AI-Powered Investor Intelligence Platform

A modular FastAPI platform for secure financial document ingestion, page-cited retrieval, reviewed financial metrics, and bounded research workflows. The implementation preserves the original application and Azure adapters while adding a local PostgreSQL, Redis, and model-provider workflow.

> **Local implementation status:** Phases 0–6 have code and phase reports. Phase 6 includes Prometheus-compatible API/cache/job metrics and local Grafana provisioning. Live Docker validation and load benchmarks remain open; OpenTelemetry is not required. See [Phase 6](docs/PHASE_6.md), [Phase 5](docs/PHASE_5.md), [Phase 4](docs/PHASE_4.md), [Phase 3 evaluation](docs/PHASE_3.md), and [implementation plan](docs/IMPLEMENTATION_PLAN.md).


## What is implemented

- Persistent, idempotent PDF ingestion with worker leases, retries, versioning, OCR/layout extraction, and reviewable financial observations.
- Organization membership, role-based operations, document-level read grants, tenant-scoped retrieval, and audit events.
- Keyword, dense, RRF hybrid, and reranked retrieval with evidence-grounded answers, abstention, citations, and SSE support.
- A single bounded LangGraph research workflow with PostgreSQL checkpoints, deterministic financial calculations, MCP-compatible read tools, and draft approval state.
- Redis exact-query response caching with tenant/version-aware keys and access revalidation.
- Local Prometheus-compatible request/cache/job metrics and a provisioned Grafana dashboard.
- Azure Blob, Azure OpenAI, and Azure AI Search adapters remain available behind configuration.

## Local development

Requires Python 3.12, Docker Compose v2, and enough disk/memory for local embedding and reranking models.

```bash
python3 scripts/local_env.py
# Review .env. Keep its mode 0600 and do not commit it.
docker compose up --build --wait
curl -fsS http://127.0.0.1:8000/ready
docker compose exec -T api python -m scripts.token
```

Open <http://127.0.0.1:8000/> and authenticate using the token printed by the final command. Local Prometheus and Grafana bind to loopback at ports 9090 and 3000. Grafana credentials are generated into `.env`.

Run the API and static checks outside Compose after installing the locked development requirements:

```bash
uv venv --python 3.12
uv pip sync requirements-dev.txt
source .venv/bin/activate
ruff check .
mypy
pytest -q
```

Database integration tests require a disposable PostgreSQL database in `TEST_DATABASE_URL`. Without it, those tests skip. `python -m evals.run` executes the frozen local retrieval evaluation; see [evaluation method and results](docs/PHASE_3.md#evaluation-method-and-measured-results). Existing results are a small regression set, not a service-level performance claim.

## Main API surfaces

- `POST /api/v1/documents` — enqueue a PDF; returns a job/status reference.
- `GET /api/v1/jobs/{id}` — read job state and progress.
- `GET /api/v1/metrics` — cursor-paged reviewed financial metrics.
- `POST /api/v1/chat` — cited financial answer, optionally streamed as SSE.
- `/api/v1/research` — bounded research run and report workflow.
- `/api/v1/organizations/{org}/members` and document access routes — owner/admin tenant management.
- `/health`, `/live`, `/ready`, `/metrics` — health and operational endpoints. Keep `/metrics` on a private monitoring network outside local development.

State-changing routes require an `Idempotency-Key`. JWTs must include actor (`sub`), organization (`org`), issuer, audience, issue time, and expiry. See [Phase 5 operations](docs/PHASE_5.md#api-and-operations).

## Architecture and operations

The API is a modular monolith with separately run PostgreSQL-leased workers. PostgreSQL owns durable jobs, membership, review, and research state. Redis is disposable cache state. Local Compose is the supported no-Azure development path. Azure deployment compatibility remains, but deployment manifests require an image commit SHA and private secret setup before use. CI tests and publishes a commit-tagged image through the manual workflow; it does not deploy Kubernetes resources.

- [Architecture and failure boundaries](docs/ARCHITECTURE.md)
- [Repository audit](docs/CODEBASE_AUDIT.md)
- [Local ingestion and migrations](docs/PHASE_2.md)
- [Tenant and cache controls](docs/PHASE_5.md)
- [Observability and outstanding validation](docs/PHASE_6.md)
- [Vercel deployment guide](docs/VERCEL_DEPLOYMENT.md)

## Measured results and limits

The frozen three-filing retrieval dataset and mode comparison are documented in [Phase 3](docs/PHASE_3.md). No scale, cost, or production latency benchmark is claimed. PostgreSQL-backed tenant isolation, worker recovery, and migration tests need a live disposable database. Prometheus/Grafana Compose startup needs Docker. Model token/cost telemetry is not yet implemented. OpenTelemetry is intentionally not required. See [known limitations and next steps](docs/IMPLEMENTATION_PLAN.md).

## Attribution and license

Original author attribution to Sandesh Hase is retained. Previous product/channel branding and repository-origin references have been removed from the app UI. No repository `LICENSE` file was found during the initial audit; verify applicable code and asset rights before redistribution.
