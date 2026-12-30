# Phase 2 · Durable ingestion and financial review

## Local operation

Run from the repository root with Docker Compose v2. On a clean checkout generate local secrets once with `python3 scripts/local_env.py`. Preserve the Phase 1 .env and database volume when upgrading. Take a backup before applying migration 002. Use the [Phase 1 guide](PHASE_1.md) for authentication. Its disabled upload and synchronous ingestion notes describe the earlier release.

```sh
docker compose up --build --wait
docker compose ps -a
docker compose exec -T api python -m scripts.token
```

Open http://127.0.0.1:8000/ with the configured operator and one-hour token. Upload a trusted PDF named YYYY_Company.pdf. The sidebar polls the latest submission in this browser tab. The evidence link opens authenticated JSON. Use the review API below for decisions. The polished review interface is planned for Phase 7.

For local Python tools use Python 3.12 and the development lock file.

```sh
uv venv --python 3.12
uv pip sync requirements-dev.txt
source .venv/bin/activate
export TOKEN="$(docker compose exec -T api python -m scripts.token)"
python -m ingestion.ingest_documents data/raw_pdfs
curl -fsS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/jobs
unset TOKEN
```

The CLI submits files sequentially and prints status URLs. It stops on rejection. After a 429 wait for capacity and repeat the directory command. Committed files deduplicate. For host execution install Tesseract with English data and run `python -m ingestion.worker` separately after migrating. Compose includes OCR. One worker processes one report at a time. Scale only after checking memory and aggregate database connections, for example with `docker compose up -d --scale worker=2`.

## API contract

All paths below have the /api/v1 prefix. Use the signed operator bearer token and Content-Length. Browser Basic mutations also require X-Investor-Request equal to 1. An Idempotency-Key is required for reviews and job actions. Uploads support it and otherwise use the deterministic job ID. A reused key with different input returns 409.

| Request | Semantics |
|---|---|
| POST /documents | Multipart file plus optional company and fiscal_year pair, kind (annual, 10-K, 10-Q or transcript), period (FY or Q1–Q4), reference (stable filing identity). PDF only. Returns 202 with document_id, version_id, job_id and status_url. /api/upload remains an alias with the new asynchronous response. |
| GET /jobs | Newest submissions in this organization, limit 1–100 and offset. |
| GET /jobs/{id} | State, stage percentage, attempts, failure code, generation, review revision and active flag. |
| GET /jobs/{id}/events | Chronological worker and operator events. |
| POST /jobs/{id}/cancel | Stops future activation of queued, retrying or running work. In-flight blocking work may finish before resources are released. |
| POST /jobs/{id}/replay | Requeue cancelled, dead or conflicting work after inspection. Replaying a conflict authorizes it to replace the current version on success. Never replay a superseded filing blindly. |
| GET /documents/{document_id}/versions | Processing and content revisions, including prior and incomplete versions. |
| GET /jobs/{id}/pages/{page} | Physical page starting at 1, PDF page label if present, text, extraction method and table rows with bounding boxes. A PDF label can differ from a printed page number. |
| GET /jobs/{id}/extraction | Original candidates, checks, active status and immutable review history. |
| POST /reviews/{id} | Full replacement approval snapshot for the active version. The path ID is the job ID. Only explicitly selected observations are approved. |

For example, after reading the page and checking that observation zero belongs to the requested period and uses USD, submit the following JSON with a fresh operation key.

```json
{
  "expected_revision": 0,
  "reason": "Verified consolidated amount, currency and year against the original statement",
  "selected": [{"index": 0, "currency": "USD"}]
}
```

Indices start at zero. An optional corrected_value is a signed decimal **string in base units**. Omitted indices are excluded, so include previously verified fields when correcting a snapshot. An empty selection withdraws all approvals. Stale revisions return 409. Evidence retains the original raw token and quote even after correction. Multiple numeric candidates for the same field must be resolved by selecting one. Missing amounts stay absent. Currency must be confirmed if unknown. Mixed currencies and inconsistent selected balances or cash flows block approval. Derived free cash flow uses approved operating cash flow less absolute capital expenditure when no explicit free cash flow was approved. It retains operand references. Only the legacy annual dashboard subset is projected to financial_metrics. Use review history for additional fields and interim periods.

## Architecture and recovery

1. The API checks authentication, body bounds, filename, metadata, PDF signature and trailer. The transaction stores original bytes by organization and SHA-256, creates a filing, inserts a job and records its operation result. PostgreSQL storage avoids a broker and a separate upload commit. It increases backup volume. The local queue defaults to 100 outstanding jobs per organization.
2. A worker claims one due row with SKIP LOCKED. It renews a 90-second lease and uses a monotonically increasing fence to reject stale commits. After a crash a replica can reclaim expired work. Transient errors use bounded exponential delays with jitter and four attempts by default. Invalid files become rejected. Exhausted work becomes dead. Reprocessing restarts parsing and reuses persisted embeddings.
3. The parser runs in a child process with a private temporary directory, stripped environment, wall timeout, file-size bound and Linux address-space limit. PyMuPDF reads text and tables. Sparse image pages use English Tesseract. The optional vision route transcribes difficult layouts and preserves original text. Reader isolation is incomplete because the child still shares the worker network and OS identity. Use trusted inputs and private deployments until hardened sandboxing is available.
4. Heading groups, physical pages, paragraphs, lexical topic changes and table headers define chunks. Embeddings are batched by 32 and reused by organization, model revision and content hash. Local 512-dimensional hashed word vectors are a reproducible lexical baseline. They do not demonstrate semantic retrieval quality. The PostgreSQL chunk store is separate from the legacy Azure Search chat index. New filings are available through the evidence APIs. Phase 3 must connect active, authorized versions to retrieval before relying on chat for these filings.
5. The worker writes pages, chunks, candidates and the active version pointer in one guarded transaction. Failed batches leave only reusable embedding entries. Conflicting writers cannot silently overwrite a newer generation. A successfully activated revision suppresses the prior version's reviewed dashboard rows until the new evidence is approved.
6. Migration 002 depends on 001. Run `alembic upgrade head` with the migration identity. Compose applies local grants automatically. Back up both the database and any external source objects. Downgrade refuses to discard existing jobs. Drain workers and restore a tested backup into a separate database for rollback. No automatic retention purge is implemented.

### Optional integrations

Keep optional services off for local verification. For a privately provisioned Blob container set BLOB_CONNECTION and BLOB_CONTAINER on workers. Workers use content-addressed keys, never overwrite objects and verify the downloaded digest before clearing staged bytes. Preserve access to the same container on every replica. For Azure embeddings supply ENABLE_AZURE, AZURE_OPENAI_EMBEDDING_DEPLOYMENT and EMBEDDING_REVISION consistently on the API and workers. Supply the endpoint, API version and key to the worker. Existing Azure chat configuration is still required by the API when enabled. VISION_DEPLOYMENT must also match across processes and sends selected report images externally. Enable only with explicit data and spending authorization. The default Compose stack does not forward cloud secrets.

Drain matching workers before changing the pipeline revision. Job claims match the configured pipeline fingerprint. Old pending revisions need a compatible worker. Re-submit with a new key after an intentional pipeline change. Reuse the same stable reference when replacing a filing. Changing it creates a distinct document.

## Verification record

The earlier request path blocked on PDF conversion, model calls and remote indexing. It could write duplicate chunks and save unsupported metrics. Phase 2 moves work to leased jobs and gates dashboard writes on review. It trades an extra polling step and additional PostgreSQL storage for recoverable processing and version consistency.

| Area | Files changed |
|---|---|
| Transactions and access | migrations/versions/002_ingestion.py, migrations/env.py, database/{metrics,save_metrics,postgres_sql}.py, config/runtime.py, app.py and routes/{security,health,ingestion,reviews}.py |
| Processing | ingestion/{ingest_documents,jobs,worker,storage,parser,layout,index,finance}.py |
| Setup and user flow | compose.yaml, dockerfile, .env.example, requirements inputs and locks, templates/dashboard.html, README and docs |
| Verification | tests/{test_boundary,test_postgres,test_providers,test_finance}.py, scripts/verify_ingestion.py, pyproject.toml and .github/workflows/ci.yaml |

The final local Python 3.12 run of `python -m pytest -q` against disposable PostgreSQL passed 44 tests in 9.09 seconds with five PyMuPDF/SWIG deprecation warnings. Ruff passed and mypy with check_untyped_defs passed on 41 files. Tests exercised concurrent duplicates, queue capacity, expired and cancelled leases, incomplete batches, retry delay, dead-letter replay, reusing vectors, version conflicts, inactive views, corrections and cross-organization denial. Lease expiry was injected in SQL. No live crash or production load test was run.

Compose started successfully. The generated image-only report passed through Tesseract, normalization, review and the authenticated metrics endpoint. The directory CLI resubmitted the bundled reports and the active versions each retained a single queued → running → succeeded history. All disposable test containers and volumes were removed.

| Bundled PDF | Physical pages | Detected tables | Chunks | Candidate observations | Revenue regression page |
|---|---:|---:|---:|---:|---:|
| 2024 Apple | 39 | 50 | 893 | 25 | 16 |
| 2024 Microsoft | 61 | 28 | 2,361 | 21 | 24 |
| 2024 Tesla | 54 | 61 | 1,652 | 18 | 10 |

The first Microsoft pass found no ruled tables and only two candidates. Text alignment and date-prefixed header support increased coverage. Counts include possible false positives, repeated fields and segment values. The three regression labels in tests/test_finance.py pin the original bytes, physical page, source amount and normalized total revenue. They provide no estimate of general accuracy. No candidate from the bundled reports was automatically approved.

**Acceptance and limits.** Local durability and evidence checks passed. The parser targets English statements and explicit narrative labels. Missing values, unconventional calendars, multi-period columns, footnotes, scans and restatements need review. Confidence remains explicitly uncalibrated until a held-out dataset is established. Human decisions are auditable but use the Phase 1 single operator. Cloud adapters were mocked, hosted CI was not run, browser interactions were not automated and performance at scale is unmeasured. The next phase is authorized hybrid retrieval and independent evaluation. Keep review mandatory until calibration is validated.
