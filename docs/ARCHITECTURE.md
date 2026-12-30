# Architecture

## System shape

```mermaid
flowchart LR
  UI[FastAPI dashboard / API clients] --> API[FastAPI routes]
  API --> Services[Auth, retrieval, finance, research services]
  Services --> DB[(PostgreSQL)]
  Services --> Search[PostgreSQL search or Azure AI Search]
  Services --> Cache[(Optional Redis)]
  API --> Blob[Local or Azure Blob storage]
  DB --> Worker[Ingestion worker]
  Worker --> Blob
  Worker --> Search
  Worker --> Models[Configured OCR / embedding / LLM providers]
  Services --> Models
```

The application is a modular monolith. The API and ingestion worker run as separate processes and share PostgreSQL state. PostgreSQL stores tenants, memberships, document versions, jobs, financial observations, research runs, and audit records. Redis is optional cache state. Azure Search, Azure OpenAI, and Azure Blob adapters remain available; local development uses the configured local providers and Compose services.

## Main flows

### Ingestion

1. An authenticated upload is validated against file and page limits, stored, hashed, and recorded with a durable job.
2. A worker claims jobs with a lease, processes pages, extracts layout and text, applies OCR when configured, and indexes versioned chunks in batches.
3. Financial observations retain source evidence and can be reviewed. Retries are bounded; exhausted work is recorded for operator handling.

### Retrieval and research

1. Authentication resolves the actor and organization. SQL and search filters scope candidate documents before content is returned.
2. Retrieval can use keyword, vector, hybrid rank fusion, or reranking. Context is deduplicated and citations refer to source pages.
3. The API can stream cited answers. The LangGraph workflow persists research runs and uses the same scoped retrieval and deterministic finance services. Report publication requires approval.

## Data and security boundaries

- Tenant and document access checks are enforced in application services and retrieval filters. Cache keys include tenant and corpus/version state, and cache hits are revalidated.
- Treat uploaded document text as untrusted data. It cannot grant tool permissions or override system instructions.
- Secrets belong in environment-specific secret stores. Do not log document contents, tokens, or credentials.
- PostgreSQL migrations are in `migrations/`; durable job state and worker leases support retry and restart recovery.

## Operational limits

Local Compose is the supported no-Azure development path. Vercel serves the API and runs the worker as a daemon; see the deployment guide for required configuration. Kubernetes and Azure manifests are included, but need environment-specific secrets, image references, and operational validation before use.

The repository does not claim production scale or latency benchmarks. Live database-backed security tests, load tests, queue recovery under failure, and cloud deployment validation remain necessary before production use. Metrics are Prometheus compatible; OpenTelemetry is not required.
