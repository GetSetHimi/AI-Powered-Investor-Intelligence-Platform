# Proposed financial intelligence architecture

**Phase 0 proposal, pending approval.** The primary invariant is that every published figure and answer resolves to evidence the caller can currently read. A failed re-index must leave the last complete version usable.

```mermaid
flowchart LR
  UI[Jinja dashboard or API client] --> API[FastAPI]
  API --> DB[(PostgreSQL)]
  API --> Blob[Private object storage]
  DB <-->|claim and checkpoint| W[Worker pool]
  W --> Blob
  W --> Index[Local search or Azure AI Search]
  API --> R[Authorized retrieval and finance services]
  W --> G[Single LangGraph workflow]
  G --> R
  R --> DB
  R --> Index
  R --> Cache[(Redis)]
  R --> Models[Local models or Azure OpenAI]
  W --> Models
```

## Proposed decisions

1. **Modular monolith with separately scaled workers.** Retain FastAPI, Jinja, Python packages and Azure adapters. Routes validate contracts and inject principals and services. Services own transactions and policy. Repositories own SQL. One async SQLAlchemy engine and provider client set per process, request or job scoped sessions, no transaction held during remote calls. Bound total pools across replicas below the database connection budget. Drain in-flight work on shutdown.
2. **PostgreSQL jobs first.** Redis workers offer low dispatch latency but require persistence, delivery recovery and coordination with database commits. Kafka adds replay and independent consumers with partition and operational costs. Neither is required for the current single workflow. Insert jobs with versions in one transaction. Poll indexed ready rows using FOR UPDATE SKIP LOCKED in short transactions. Measure queue age, locks and vacuum pressure. If external dispatch becomes necessary, publish from a transactional outbox and deduplicate by event ID.
3. **Replaceable providers.** Start with private local volumes and Azure Blob, PostgreSQL pgvector and a local BM25 implementation over authorized candidates, then Azure AI Search with explicit vector and lexical calls. Local BM25 corpus statistics must reflect the permitted corpus. Benchmark memory and latency before scaling it. Use real local embedding and inference adapters for offline development, deterministic doubles only in tests. Record model revision and vector dimensions. Rebuild into a separate index on incompatible changes.
4. **No implicit trust.** Validate JWT signature, issuer, audience, expiry and membership. Roles grant capabilities, document grants narrow them. Use tenant-prefixed composite FKs and PostgreSQL row policies with transaction-local identity and a non-owner role. Workers reauthorize delegated actions. Generate mandatory search prefilters from current grants and active versions, fail closed if unsupported, then recheck hits, parents and citations. Never accept scope from model output.

## Logical schema

All tenant-owned records include organization ID. Use immutable IDs with unique constraints below.

| Records | Constraints and lifecycle |
|---|---|
| organizations, memberships, grants | Unique subject per organization and grant per resource/principal. Increment access revision on change. |
| companies, documents, versions | Stable company, filing type, period and filing identity. Unique document/content hash. Private blob key, pipeline revision, active version pointer and monotonic activation generation. Identical bytes under distinct grants never merge permissions. |
| pages, sections, chunks, table_cells | Version and physical page, printed label, bounding box, heading, parent ID, offsets, row/column headers. Deterministic chunk key includes pipeline revision and position. |
| observations, evidence, reviews | Decimal numeric or narrative value, original token, currency, multiplier, fiscal start/end, duration or instant, definition, extraction revision and evidence spans. Append decisions with actor, reason and superseded ID. |
| jobs, attempts, checkpoints, tool_calls | Unique scoped operation key and payload digest. Lease generation, expiry, stage, progress, attempts and next eligible time. Checkpoints carry actor and run ID. |
| reports, approvals, audit_events, usage | Approval binds exact draft digest and evidence versions. Unique publication key. Append-only action metadata and request-linked token, price revision and cost ledger. |

Keep financial_metrics read-only after cutover. Assign historical rows only with confirmed ownership. Quarantine unmapped rows and mark imported values unverified. Never infer missing evidence. Re-ingest originals into a new index, reconcile counts and citations before switching reads. Retain old storage for rollback subject to retention policy.

## Ingestion and recovery

1. Enforce authentication, quotas and streamed size limits. Hash into quarantine, validate signature and parseability in a restricted process with page, CPU, memory and time caps. Persist pending job before expensive validation. Sweep orphan objects after a grace period.
2. Claim queued or due retry jobs with lease and heartbeat. Recover expired leases, fence stale writes by lease generation, check cancellation between batches. Retry transient failures with jittered exponential backoff and a cap. Reject invalid files permanently. Dead-letter exhausted jobs for audited replay. Apply tenant queue caps and bounded parser/model concurrency.
3. Extract direct page text and layout, OCR low-coverage pages, route ambiguous layouts to opt-in vision only under data policy. Keep original coordinates, headers and units. Build section parents and semantic children. Reuse unchanged authorized content embeddings by hash and model. Batch upserts, verify individual results and visibility.
4. Extract from the staged version only. Validate strict Pydantic observations for revenue, gross profit, net and operating income, operating expenses, assets, liabilities, equity, operating cash flow, free cash flow, debt, risks and growth drivers. Normalize parentheses, currency, scale, fiscal calendars and comparative columns. Preserve nulls. Compute with Decimal, including explicitly defined operating cash flow less positive capex. Check balance equality within disclosed rounding. Block mixed periods, incompatible currencies and zero denominators. Route conflicts and uncertain values to review. Calibrate confidence on held-out labels before automatic acceptance.
5. Atomically activate verified evidence and advance corpus revision only if the expected generation still matches. Keep unresolved metrics out of approved views. A losing concurrent version requires reconciliation. Clean abandoned index rows asynchronously.

## Retrieval and research

- Resolve scope before cache or search. Preserve original entities, periods and numeric qualifiers across bounded rewrites and subqueries. Fuse lexical and dense ranks by sum of 1/(k + rank), rerank with a cross-encoder or managed semantic ranker, expand permitted parents, deduplicate overlapping spans and fit a tokenizer budget.
- Treat documents as quoted data with no tool authority. Validate claim references against retrieved spans and amounts against observations. Abstain on missing or contradictory support. Stream verified claim units over SSE, ending with structured evidence. Stop on disconnect or revocation.
- LangGraph runs plan → scoped search/financial lookup → compare, calculate ratios and trends → verify → cited draft → approval → publish. Persist after each node. Cap steps, time, tokens, spend and retries. Record redacted tool outcomes. Expose read tools through authenticated MCP using the same services. Publication requires separate permission, fresh approval and transactional idempotency. Changed evidence invalidates approval.
- Redis is disposable. Namespace by tenant, principal, grants revision, corpus and correction revisions, filters, model and prompt versions. Recheck evidence on hits. Semantic matches only nominate candidates. Require equivalent validated intent including entities, period, units, comparison direction and numbers. Default to exact reuse or miss on uncertainty. Coalesce identical in-flight requests within scope.

## Proposed API and operations

Keep /, /health and compatible /api projections behind the same policy. Migrate upload UI alongside the 202 change. Under /api/v1 expose POST /documents → 202 with document_id, version_id, job_id and status URL, GET /jobs/{id}, POST /jobs/{id}/cancel, cursor-paged GET /metrics, POST /chat returning request_id, answer, citations and evidence or SSE evidence/claim/done/error events. Citations identify version, page and span. POST /research, GET /research/{id}, POST /reviews and POST /reports/{id}/approve and /publish use scoped IDs. Require Idempotency-Key on mutations, reject mismatched reuse with 409. Return code, safe message and request_id on errors. Use 429 with retry guidance for capacity limits.

Separate liveness from dependency readiness. Use provider deadlines, circuit breakers, redacted structured logs, Prometheus and Grafana. OpenTelemetry tracing is not required. Avoid document text, secrets and high-cardinality labels. Track tenant costs in SQL. Alert on queue age, dead letters, latency, error rates and evaluation regressions.

**Capacity hypotheses, not benchmarks.** At 1,000 documents measure pages, chunks, OCR share and selective search locally. At 10,000 benchmark indexed vector search, dedicated lexical search, worker autoscaling and pool saturation. At 100,000 test partitioning by tenant, managed search capacity, incremental rebuilds and restore time. Promote only on measured quality, tail latency, isolation and cost.

## Trust boundaries and transition

During Phases 1–4 use one explicitly configured organization per isolated environment. Verify a signed identity at the API boundary and map it to server-side membership. Local tests override the identity dependency only inside the test harness. Reject missing configuration, unassigned legacy rows and search indexes without scope metadata. Keep public ingress and external MCP access disabled. Schema and service contracts carry organization and actor from Phase 1 so Phase 5 can test and enable shared operation without rekeying data.

| Capability | Minimum authority | Revalidation point |
|---|---|---|
| Read, compare, cite or export | Reader with access to all contributing versions | Before retrieval, cache return, stream emission and download |
| Submit or cancel ingestion | Contributor on the document, own job or delegated manager | At submission and worker handoff |
| Correct a value | Reviewer with document access | Compare expected observation revision inside the write transaction |
| Publish | Publisher with independent human approval for the exact draft | Lock draft, check live source grants and revision, append audit and publication together |

A report inherits the intersection of source permissions. If access changes, deny the whole report until regenerated. Never expose a privileged download URL through a cached answer. Serve pages through an authorized endpoint. Treat graph checkpoints, embedding payloads and review comments as confidential. Separate storage, search writer, search reader and migration credentials. Keep parser processes offline and without model or database credentials.

## Processing contracts

```mermaid
sequenceDiagram
    participant C as Client
    participant A as API
    participant B as Private storage
    participant D as PostgreSQL
    participant W as Worker
    participant S as Search
    C->>A: Scoped upload with operation key
    A->>B: Stream bounded quarantine object
    A->>D: Commit version and queued job together
    A-->>C: 202 and status URL
    W->>D: Claim lease and generation
    W->>B: Read immutable bytes
    W->>W: Validate, parse and normalize
    W->>S: Upsert staged batches and verify coverage
    alt All required stages verified
        W->>D: Conditional activation and job completion
    else Failure
        W->>D: Record rejection, retry or dead letter
    end
    C->>A: Read authorized job state
```

Separate logical filing identity from a content revision and a processing attempt. Derive the filing key from organization, company ID, type, fiscal period and source accession or internal filing reference. A deterministic version key adds the byte digest. A new pipeline revision creates another processing generation for the same bytes. Scope operation keys by organization, actor and operation. Concurrent identical requests return the existing authorized job. Cancellation must win a conditional update before activation. Reconcile unreferenced blobs and staged generations against live leases before cleanup.

```mermaid
sequenceDiagram
    participant U as Authorized caller
    participant G as Research graph
    participant R as Retrieval service
    participant F as Financial records
    participant H as Human reviewer
    U->>G: Objective and budget
    G->>G: Persist plan and remaining budget
    loop While evidence is missing and budget remains
        G->>R: Search scoped subquestions
        R->>R: Filter, fuse, rerank and assemble evidence
        R-->>G: Versioned spans
        G->>F: Read approved observations and calculate
        F-->>G: Values, formula and operand references
        G->>G: Verify claims and checkpoint
    end
    alt Missing or conflicting evidence
        G-->>U: Supported findings and explicit gaps
    else Verified draft
        G->>H: Pause for review of draft digest
        H-->>G: Approve or reject
        G->>G: Reauthorize and publish once only if approved
    end
```

Interactive chat calls retrieval directly. Return an explicit abstention reason when evidence is inadequate. A provider outage instead produces a retryable error. For SSE send an initial request identifier, then evidence and verified claims, then the final structured answer. After headers are sent, terminate failures with an error event. Never cache incomplete streams.

Use a common typed tool registry for LangGraph and read-only MCP discovery and invocation. Bind identity outside arguments. Restrict tools to search, financial lookup, comparison, ratios, trends, claim verification and draft generation. Persist call ID, input digest, source IDs, attempt, elapsed time, usage and outcome. Debit the run budget before dispatch and reconcile actual usage afterward. Resume from the last committed node with the remaining budget. Keep external publication out of the tool registry.

## Evaluation and release decisions

Use physical-page relevance judgments grouped by filing and version. Collapse duplicate page hits before scoring page ranks. Evaluate unanswerable cases separately. Record model, prompts, index revision, authorized corpus, query set and random seed. Compare paired results per question and report regressions by filing type, OCR dependence and table content. Track unsupported claims separately from incorrect arithmetic. Calibrate extraction confidence on a separate split and report observed error by confidence band. With too few labels, require review and report confidence as uncalibrated.

Count embedding, reranking, OCR and model retries in document and query costs. Version the price schedule and disclose shared infrastructure separately. Compare cold and warm runs under identical permissions and corpus revisions. A faster configuration with unauthorized evidence, stale amounts or duplicate publication fails regardless of average quality.
# Phase 4 implementation note

The implemented research workflow lives in `research/` and is called through the authenticated API. It uses one LangGraph, the scoped Phase 3 retrieval path, and Phase 2 approved financial snapshots. Graph checkpoints live in PostgreSQL using LangGraph's PostgreSQL saver; application run ownership, status, drafts, and publication approval live in `research_runs`. Local Compose provisions both Alembic tables and the checkpointer's versioned schema. Run `docs/PHASE_4.md` for the flow, endpoint contract, tool list, restart behavior, and the live-PostgreSQL verification gap.



## Phase 5 implementation status

The local implementation now verifies signed HS256 JWT claims at the API boundary, resolves active organization membership from PostgreSQL, and carries organization, actor, and role through scoped data operations. Non-restricted documents are readable by active organization members; restricted documents require an explicit actor-level read grant. Owner/admin membership controls organization administration; upload and job control require owner/admin/analyst; extraction review requires owner/admin/reviewer. Legacy metrics without a source job are visible only to owner/admin. Membership changes, document grants, and report approvals are audited.

Redis stores only complete, cited exact-query answers. The cache digest includes organization, actor, query filters, retrieval mode, and current active document/review versions. A hit is revalidated against the live authorized corpus and review revision before use. Cache failures fall back to uncached retrieval. There is no semantic cache.

Tenant isolation currently depends on explicit organization and ACL predicates in application SQL. Phase 5 does not enable PostgreSQL row-level security; pooled-connection identity policies therefore remain a Phase 6 security hardening item. JWT issuer/audience are fixed to the platform values and the signing secret is shared HS256 configuration; integrating a managed OIDC/JWKS identity provider is also outstanding. Live PostgreSQL migration/tenant tests and Redis integration tests could not run in this environment.


## Phase 6 observability status

The API exposes `/metrics` in Prometheus text format with request counts, bounded request-duration histograms, exact-cache event counts, and persistent ingestion job counts by state. Labels contain method, route template, response code, cache result, or job state; they do not contain tenant IDs, query text, document text, or credentials. The endpoint is unauthenticated for local Prometheus scraping and should remain on a private monitoring network. Compose binds Prometheus and Grafana to loopback and provisions a dashboard. Readiness checks PostgreSQL and configured Redis, while liveness remains dependency independent.

Metrics are process-local and reset at API restart except ingestion job gauges read from PostgreSQL. There is no worker `/metrics` listener yet. Prometheus and Grafana Compose images were not launched in this environment. OpenTelemetry and Langfuse are intentionally out of scope. Structured JSON logging and token/cost counters are not implemented.
