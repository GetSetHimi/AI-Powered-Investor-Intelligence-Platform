# Investor Intelligence Platform

FastAPI application for ingesting financial PDFs, retrieving cited evidence, reviewing extracted metrics, and running bounded financial research workflows. It keeps the original application lineage and Azure integrations while supporting local PostgreSQL and Redis development.

## Features

- Durable, idempotent PDF ingestion with worker retries, OCR/layout parsing, and page metadata.
- Organization and document access controls applied to retrieval and financial data.
- Keyword, vector, hybrid, and reranked search with citations, evidence, abstention, and SSE chat.
- Decimal-based financial calculations, reviewable extracted values, and a LangGraph research workflow.
- PostgreSQL-backed job and research state, optional Redis answer cache, and Azure Search/OpenAI/Blob adapters.

## Run locally

Requires Python 3.12, Docker Compose v2, and sufficient memory for local embedding/reranking models.

```bash
python3 scripts/local_env.py
# Review .env; never commit it.
docker compose up --build --wait
curl -fsS http://127.0.0.1:8000/ready
docker compose exec -T api python -m scripts.token
```

Open <http://127.0.0.1:8000/> and sign in with the generated token. Local Prometheus and Grafana use ports 9090 and 3000.

For local Python checks:

```bash
uv venv --python 3.12
uv pip sync requirements-dev.txt
source .venv/bin/activate
ruff check .
mypy
pytest -q
```

Database integration tests need a disposable `TEST_DATABASE_URL`; otherwise they skip. The small checked-in retrieval evaluation can be run with `python -m evals.run`.

## API

- `POST /api/v1/documents`, `GET /api/v1/jobs/{id}` — upload and track ingestion.
- `GET /api/v1/metrics` — page through reviewed metrics.
- `POST /api/v1/chat` — cited answer; supports SSE.
- `/api/v1/research` — run and review financial research.
- `/health`, `/live`, `/ready`, `/metrics` — service status and metrics.

See [architecture](docs/ARCHITECTURE.md) and [Vercel deployment](docs/VERCEL_DEPLOYMENT.md).

## Limitations

Live PostgreSQL/Redis integration, worker crash recovery, and production load have not been benchmarked in this environment. No production latency, scale, or cost figures are claimed. OpenTelemetry is not required.

## Attribution and license

Original author attribution to Sandesh Hase is retained. No repository `LICENSE` file is present; confirm applicable code and asset rights before redistribution.
