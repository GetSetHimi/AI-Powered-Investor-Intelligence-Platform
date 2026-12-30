# Approval and implementation plan

Phases 0–5 have been implemented locally. See [Phase 5 results and limits](PHASE_5.md), [Phase 4 results and limits](PHASE_4.md#verification-record), [Phase 3 retrieval results](PHASE_3.md#verification-record), [Phase 2 ingestion guide](PHASE_2.md#verification-record), and [Phase 1 results](PHASE_1.md#verification-record). [Audit](CODEBASE_AUDIT.md) records evidence and [architecture](ARCHITECTURE.md) describes the target. Completed phase records state actual commands and outcomes; Phases 6–7 remain plans.

## 0 · Baseline and design

The two app entry points, insecure data flow and difference between indexed vectors and actual retrieval made the baseline unclear. Trace the deployed path first and retain working components. Changes limited to these three documents. Syntax checks accepted 24 files, pytest collected zero tests. No runtime or cloud assurance. Exit when the baseline, design, risks and test gates are documented. Owner approval received for Phase 1.

## 1 · Secure the existing application and establish local tests

1. Capture route contracts for both entry points with pytest and mocked providers. Preserve main.py as a compatible entry point. Centralize settings, dependency injection, correlation IDs, redacted exceptions and readiness in app.py, config/ and routes/. Restrict legacy access too. Disable deployment on untested pushes.
2. Fix upload path handling and limits, OData encoding, dropped filters, unsafe DOM insertion, debug logging and populated metrics serialization. Require an authenticated, explicitly scoped internal principal or deny access. Disable unsafe ingestion outside isolated development until worker isolation exists. No public or shared tenant rollout.
3. Add Compose PostgreSQL and Redis, .env.example with ignore exception, locked dependencies and setup commands. Replace database/ startup DDL with Alembic, async sessions, lifespan pools and explicit migration roles. Consolidate latest-row SQL, add stable ordering, cursor pagination and compatibility projection. Use async clients or bounded offloading for remaining blocking calls.
4. Gate on fresh and populated database migration rehearsals, backup restore, clean shutdown, bounded connections, malformed upload rejection, scoped search, hostile DOM fixtures, sanitized failures and local startup without Azure. Test dependency outages and concurrent requests. Preserve the previous image and schema compatibility during transition.

Residual risk is synchronous legacy ingestion and unknown historical ownership. Proceed to durable processing only after the local contract suite passes.

## 2 · Durable ingestion and trustworthy financial data

Change ingestion/, database/, rag/kpi_extractor_rag.py, llm/, vectorstore/, routes/ingestion.py and upload UI. Add storage adapters, worker command, migration revisions and job/status contracts. Deliver leases and deduplication first, page extraction second, staged indexing third, typed observations and review history fourth. Polling trades a small dispatch delay for atomic enqueue.

Gate on duplicate uploads/events, crash after remote writes, stale lease, cancellation, queue saturation, partial batch failure, poison job replay and conflicting activation. Verify scans, tables, missing units, zero, negative amounts, restatements, accounting errors and correction history with labeled fixtures. Require one visible version and no unsupported approved values. OCR quality and provider quotas remain risks. Freeze page labels for Phase 3.

## 3 · Retrieval and evaluation — completed locally

Implemented scoped Postgres and Azure adapters, keyword, dense, RRF hybrid and cross-encoder reranked modes, deterministic evidence assembly, page citations, JSON/SSE response contracts, and a hash-checked labeled dataset. See `evals/results/local.json` and `docs/PHASE_3.md` for actual results. Reranking is configurable because the measured gain comes with higher latency.

The local labeled regression gate passed with the documented 21-question, three-filing limitations. The existing tests cover evidence grounding, scope and injection cases; the authenticated local smoke covered SSE-capable endpoint integration, OCR evidence and all four modes. Full hostile tenant ACL coverage, large-scale ANN behavior and production load testing remain outstanding. Keep the small corpus numbers as a frozen baseline, not a performance or quality SLO.

## 4 · Bounded research — implemented locally

Added one LangGraph with scoped read-only tools, Decimal calculations, step checkpoints in PostgreSQL, an actor-owned run ledger, resumable runs, idempotency, tool timeouts, execution budgets, and MCP-compatible JSON-RPC tool discovery/calls. Reports remain drafts until an explicit approval changes their state. The planner is deterministic and keyword/entity based; there is no external LLM call.

Unit checks cover multi-company planning, arithmetic/currency refusal, tool validation, and checkpoint resume. The full PostgreSQL setup and authenticated API recovery flow remain unverified because no local PostgreSQL or Docker Desktop is available. Phase 5 must validate run and checkpoint isolation against a live database and add role-level approval. See [Phase 4 report](PHASE_4.md) for observed test counts and limitations.

## 5 · Tenant enforcement and cost controls

Expand security/, database/, routes/, worker and research policies to JWT, membership, RBAC, row policies, audit, quotas and revocation. Add Redis adapters, request coalescing, model routing and usage ledger. Default semantic caching off pending adversarial evaluation. Fewer hits are acceptable to preserve correctness.

Gate on two tenants and same-tenant restricted users across documents, source links, metrics, caches, jobs, checkpoints, tools and reports. Test pooled connection reuse, revoked permissions, corrected values, changed fiscal years, currency, negation and Redis outage. Require no cross-scope results or duplicate publications. Benchmark cold and warm paths separately. Remaining risk is provider policy drift. Proceed to operational validation.

## 6 · Operational visibility and reliability checks — partially implemented locally

Added a dependency-free Prometheus exposition endpoint, request latency/counts with bounded labels, cache events, persistent queue-state gauges, readiness checks for configured Redis, and local Prometheus/Grafana provisioning. Added failure tests for cache outages and readiness dependency failure. Existing worker tests cover retry/dead-letter and partial indexing when PostgreSQL is available. OpenTelemetry is intentionally not required. Structured JSON logs, model/token cost telemetry, worker process metrics, circuit breakers, load tests, and reproducible latency/throughput benchmarks remain outstanding. See [Phase 6 report](PHASE_6.md). Do not interpret local test duration as a performance benchmark.

## 7 · Product, release and portfolio documentation — partially implemented locally

Rewrote README around the implemented architecture and evidence, retained original dashboard attribution, added private local Prometheus/Grafana wiring, and hardened Kubernetes API manifests with non-root/read-only containers, health probes, resource limits, rolling updates, and an HPA. The Kubernetes image must be replaced with a tested commit SHA. Existing Jinja UI and API contracts remain available; a new comparison/review/agent-timeline/evaluation frontend workflow, browser accessibility checks, and end-to-end UI coverage were not completed in this phase.

The existing manual workflow builds a commit-tagged Azure image after CI; it does not deploy. No cloud deployment or paid resources were created. Clean Compose bootstrap and Kubernetes manifest admission could not be run without Docker/Kubernetes. Licensing remains unresolved because no LICENSE file was present in the audited repository. See [Phase 7 report](PHASE_7.md).

## Evidence required at each handoff

Record problems addressed, decisions and trade-offs, actual changed files, commands and observed results, residual risks, acceptance status and next action. Keep migrations additive until reconciliation and restore tests pass. Roll back by disabling new writes, draining workers and reverting compatible readers or index pointers. Never restore an insecure public route. Archive sanitized evaluation artifacts by commit, dataset and configuration.

## Phase 1 approval boundary and proposed change sets

Approval covers local engineering and isolated verification only. Keep the existing untracked dependency inputs intact until reconciled with the runtime. No production migration, deployment, credential change or redistribution is implied.

| Order | Independently reviewable change | Required evidence before continuing |
|---|---|---|
| 1A | Separate CI from release in .github/workflows, inventory existing route shapes in tests/contracts and stop accidental inclusion of private data in dockerfile and .dockerignore | CI runs without cloud secrets. A documentation-only push cannot deploy. Verify the image file inventory. |
| 1B | Introduce shared application factory and authenticated principal dependency for both entry points. Restrict debug and legacy paths. Add bounded request handling and safe UI rendering. | Compare route inventories. Anonymous calls cannot read business data or invoke providers. Check oversized requests before multipart buffering, unknown ownership, one-filter queries, escaped text, two years for one company and unavailable upstreams. |
| 1C | Reconcile dependency inputs, provision isolated Compose services, introduce Alembic and async psycopg 3 repositories with pooled lifecycle | Run the same contract tests against empty and seeded PostgreSQL. Compare latest rows for timestamp ties and zero values. Confirm stable cursor traversal, datetime serialization, rollback on errors and pool disposal after shutdown. |
| 1D | Document local setup, run migrations on a disposable restored copy, test shutdown and rehearse rollback | Clean checkout boots without Azure credentials. Disabled integrations return explicit unavailable responses. Readiness reflects required dependencies. Existing unmapped data remains inaccessible. |

Keep intermediate branches private and nondeployable. Introduce the minimal reproducible Python test environment in 1A before switching the database driver in 1C. Add lint and type checks there and expand coverage through Phase 7.

## Phase 0 handoff

- **Problems addressed** — distinguished active routes from alternate entry points, connected data quality risks to their write and read paths, and identified missing isolation and test coverage.
- **Decisions** — preserve FastAPI, Jinja and Azure adapters. Use PostgreSQL for atomic job creation and Redis for disposable caches. Revisit dispatch technology if queue contention or replay needs justify it.
- **Files changed** — revised the existing untracked docs/CODEBASE_AUDIT.md, docs/ARCHITECTURE.md and docs/IMPLEMENTATION_PLAN.md. No executable changes.
- **Verification** — 24/24 tracked Python sources parsed with the Python 3.12 grammar. Pytest discovery exited 5 with zero tests. Both Office archives passed integrity checks. PDF inspection covered 154 physical pages, 152 with extractable text.
- **Remaining risks** — no runtime or cloud validation, unverified legacy ownership, incomplete evaluation labels and no identified repository license.
- **Acceptance** — static inventory, code paths, prioritized risks, proposed design, phase gates and rollback approach documented. Runtime safety and performance remain unproven.
- **Next step** — Phase 1 was subsequently approved and completed.
