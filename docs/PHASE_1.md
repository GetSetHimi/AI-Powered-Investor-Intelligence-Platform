# Phase 1 operating guide

Use one organization and one trusted operator in an isolated environment. This release has no shared-tenant authorization or durable ingestion. Keep the service private. Azure is optional and off by default.

## Local startup

From the repository root, with Python 3.12 and Docker Compose v2 installed, run

```sh
python3 scripts/local_env.py
docker compose up --build --wait
curl -fsS http://127.0.0.1:8000/ready
docker compose exec -T api python -m scripts.token
```

The generator creates a mode 0600 .env once. Preserve it alongside the local volume. Changing the password variables does not rotate existing database roles. Never put real data in this environment. Keep the one-hour token private. Open http://127.0.0.1:8000/ and enter username `analyst` and the token as the browser password. Use a private window to clear browser credentials after use. An empty dashboard is expected on a fresh database.

```sh
TOKEN="$(docker compose exec -T api python -m scripts.token)"
curl -fsS -H "Authorization: Bearer $TOKEN" 'http://127.0.0.1:8000/api/v1/metrics?limit=10'
unset TOKEN
docker compose down
```

The local database listens on loopback port 55432. Redis has no host port and is reserved for later caching. The migration container receives the provisioning credential. The API receives only the runtime database URL and its signing key. Compose deliberately omits Azure credentials. The app switches to verified database TLS by default outside local mode. Use HTTPS at the ingress. Never use browser Basic authentication over cleartext outside loopback.

## Host development and verification

```sh
uv venv --python 3.12
uv pip sync requirements-dev.txt
source .venv/bin/activate
docker compose up -d --wait db redis
LOCAL_APP_GRANTS=1 alembic upgrade head
ruff check .
mypy
TEST_DATABASE_URL="$(python -c "from dotenv import dotenv_values; print(dotenv_values()['MIGRATION_URL'])")" python -m pytest -q
python -m scripts.token
python app.py
```

The integration tests create and remove random schemas. Only set TEST_DATABASE_URL to a disposable development database. Without it, two tests skip. Refresh pins with `uv pip compile --universal requirements.in -o requirements.txt` followed by `uv pip compile --universal requirements-dev.in -c requirements.txt -o requirements-dev.txt`. The previous psycopg2 driver is no longer needed.

## Contracts and transition

- Both Python entry points serve the same application. Local direct execution uses port 8000 for app.py or 8080 for main.py. The only public endpoints are /health, /live and /ready. Readiness checks database access to the scoped schema. It does not check optional Azure connectivity.
- Use an Authorization bearer token on API requests. Browser Basic requests that change state must also send X-Investor-Request equal to 1. Send Content-Length. Limits apply to declared and actual bytes before multipart parsing. Every response carries X-Request-ID. Error JSON has code, message and request_id. The rate limit is per process for the configured operator. Set edge connection and anonymous traffic limits separately.
- GET /api/metrics retains the legacy list. GET /api/v1/metrics returns items and next_cursor. Pass the cursor as before on the next request. Newest rows sort by ID after choosing the latest timestamp per company and year. Results can change between pages during concurrent writes.
- POST /api/chat and /api/upload have matching /api/v1 aliases. Disabled providers return 503. Unscoped snippet printing and direct batch ingestion commands are retired pending worker authorization. Use the API for individual trusted samples. The current dashboard hides unverified relative bars and distinguishes company periods.
- For an isolated Azure development environment only, supply AZURE_SEARCH_ENDPOINT, AZURE_SEARCH_INDEX_NAME, AZURE_SEARCH_API_KEY, AZURE_OPENAI_API_KEY, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_VERSION and AZURE_OPENAI_CHAT_DEPLOYMENT to the host process and enable ENABLE_AZURE. Provision a separate index with the filterable organization field using vectorstore/create_index.py under a separate administrator identity. Validate embedding dimensions before ingestion. Never switch back to unfiltered search. Legacy uploads also require ENABLE_LEGACY_UPLOAD and AZURE_OPENAI_EMBEDDING_DEPLOYMENT in local mode. Use trusted YYYY_Company.pdf samples only. These calls can incur costs.
- Upload parsing and model work use bounded threads but still occupy an HTTP request. The temporary file is removed after extraction. Incomplete remote writes can leave searchable fragments. No automatic retries, job recovery, financial validation or deduplication guarantees yet.

## Migration and recovery

Back up PostgreSQL and rehearse restore on a disposable database before any migration. Stop old writers. Set MIGRATION_URL for Alembic only and DATABASE_URL for the app, both using postgresql+psycopg. Run `alembic upgrade head` with a migration identity. Grant the service SELECT and INSERT on financial_metrics and USAGE on its ID sequence. LOCAL_APP_GRANTS is for the Compose role only. Existing rows retain null organization and stay hidden. Reconcile ownership against authoritative records and review affected IDs before any explicit assignment. The old sample rows have no verified source evidence.

On failure, stop writes and retain the current database for investigation. Revision 001 permits `alembic downgrade base` only without assigned rows and retains the original table. With scoped rows, restore a pre-migration backup separately and reconcile later writes before switching readers. Never expose an older unscoped instance. Existing AKS manifests and historical guides do not cover this migration. Automatic AKS deployment is suspended. The manual workflow tests before publishing a commit-tagged image to ACR and does not apply Kubernetes changes.

## Verification record

Phase 1 addressed unsafe uploads, unrestricted search and metrics, inconsistent entry points, startup DDL, duplicate SQL, unbounded client creation and automatic deployment. The new boundary intentionally limits access to one signed operator. Shared tenancy, durable storage and retrieval quality remain later gates.

| Increment | Files and decisions | Observed outcome |
|---|---|---|
| 1A | tests/test_contract.py, requirements inputs and resolved pins, pyproject.toml, .github/workflows, dockerfile and ignore rules | Two route contract tests passed before refactoring. Manual image publication replaces the automatic rollout. Hosted workflows have not run. |
| 1B | app.py, main.py, config/runtime.py, routes, templates/dashboard.html, ingestion, rag, llm, vectorstore, tests/conftest.py and tests/test_boundary.py | First 19 tests passed including authentication, invalid files, filtering, rate limits and redaction. Browser rendering was checked through returned HTML, without browser automation. |
| 1C | database, migrations, alembic.ini, tests/test_postgres.py | 21 tests passed with a private socket PostgreSQL instance. Exercised legacy adoption, downgrade and re-upgrade, blocked unsafe downgrade, 12 concurrent requests with two pooled connections, serialization and shutdown. A separate pg_dump and pg_restore rehearsal retained a synthetic row. The application role could read it and lacked DELETE permission. |
| 1D | compose.yaml, .env.example, scripts, README and this guide | Docker Desktop blocked the original bind mount. Packaging the role initializer in the database image resolved it. Final Compose startup passed with API, PostgreSQL and Redis healthy and migrations complete. |

Final local run with TEST_DATABASE_URL set passed **24 tests in 2.24 seconds** with five PyMuPDF/SWIG deprecation warnings. Ruff passed and mypy reported no issues in 31 files under the configured checks. Redis returned PONG. The API image ran as UID 10001 without /app/data, /app/notes or /app/.env. Live loopback checks verified readiness, anonymous denial, browser credentials, empty paginated metrics and disabled chat. Optional Azure clients were constructed and closed offline. No external model, search, cloud deployment or production database was exercised. Test timings are not performance benchmarks.

**Acceptance** — local Phase 1 checks passed. The compatibility dashboard and list still read all scoped rows. Rate limiting is process-local. No production or shared-tenant rollout is authorized. Next proposed work is Phase 2, beginning with durable storage, atomic enqueue, job status and duplicate and crash recovery tests.
