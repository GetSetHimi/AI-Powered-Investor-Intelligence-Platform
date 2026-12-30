# Phase 4 · Stateful financial research

## Architecture

Phase 4 adds one LangGraph workflow with a deterministic planner, one bounded read-only tool call per graph step, and a report-draft step. It reuses Phase 3's scoped chat/evidence service and the Phase 2 reviewed financial snapshot. No separate agents or external LLM calls are used. This keeps arithmetic deterministic and makes tool selection inspectable; the current planner recognizes company names, explicit years, and common compare/ratio/trend/financials intent terms.

```mermaid
sequenceDiagram
    participant U as Authenticated analyst
    participant R as /api/v1/research
    participant D as PostgreSQL run ledger
    participant G as LangGraph
    participant C as PostgreSQL checkpointer
    participant T as Scoped financial tools
    U->>R: Objective + Idempotency-Key
    R->>D: Create or replay actor-owned run
    R->>G: Start/resume with tenant/actor/run thread ID
    G->>T: Plan one authorized read-only task
    T-->>G: Values, evidence, citations
    G->>C: Persist checkpoint after graph step
    G->>G: Continue until task budget ends
    G->>T: Format cited report draft
    G->>C: Persist final graph state
    R->>D: Save draft and mark awaiting approval
    R-->>U: Draft, evidence, and tool timeline
    U->>R: Explicit approve + Idempotency-Key
    R->>D: Mark approved report published
```

`AsyncPostgresSaver` persists graph state in its versioned checkpoint tables. `scripts/setup_research.py` provisions those tables with the migration role; local Compose runs it after Alembic and grants the app role only the required table operations. `research_runs` is a separate application ledger for owner-scoped status, objective, output, and approval state. The checkpoint thread ID contains organization, actor, and run ID; every resume first checks the `research_runs` ownership row. Tool output is financial evidence already stored in the protected corpus. Checkpoints should receive the same database encryption, backup, access, and retention controls as the source records.

## Tools and contracts

The workflow exposes these read-only tools through a JSON-RPC MCP-compatible HTTP endpoint at `POST /api/v1/mcp`: `search_financial_documents`, `get_company_financials`, `compare_companies`, `calculate_financial_ratios`, `analyze_financial_trends`, and `verify_financial_claim`. `generate_research_report` produces an unpublished draft. `tools/list` advertises bounded JSON schemas and `tools/call` validates input again on the server. Unknown or invalid calls return generic tool errors and log only the error type.

- `POST /api/v1/research` accepts `{ "objective": "..." }` plus a required `Idempotency-Key`. It returns a draft, `awaiting_approval` status, tool trace, findings, and page citations.
- `GET /api/v1/research/{run_id}` returns state only to the run's organization and actor.
- `POST /api/v1/research/{run_id}/resume` requires an `Idempotency-Key`. It resumes a stale or failed run from its last graph checkpoint; concurrent execution is rejected.
- `POST /api/v1/research/{run_id}/approve` accepts `{ "expected_status": "awaiting_approval" }` plus an idempotency key. It changes the report state after the user approves it. This records approval in the application; no external publishing connector is configured.

Execution is bounded to six tasks, one at a time, with per-tool timeouts, at most two graph-node attempts, a graph recursion limit, an overall request timeout, and a configurable two-run process concurrency limit. A failed request saves an error code and can be resumed; a process crash leaves the checkpoint and can be resumed after the 120-second running lease window. Financial ratios and trend deltas use `Decimal`. Company comparison refuses arithmetic if currency is missing or mixed. Report citations point back to authorized page evidence or reviewed metric pages.

## Verification record

- **Problems addressed** — there was no stateful multi-step research route, no typed tool boundary over existing evidence, and no explicit report approval state.
- **Design decisions and trade-offs** — one graph rather than multiple agents; rule-based planning rather than an unconfigured paid LLM; PostgreSQL checkpoints rather than Redis because the graph state must survive process restarts; reuse of existing actor-scoped readers and idempotency ledger. Execution remains a bounded HTTP request, so longer work needs a durable research worker in a later reliability phase.
- **Files created or changed** — `research/agent.py`, `research/tools.py`, `routes/research.py`, `migrations/versions/003_research.py`, `scripts/setup_research.py`, `config/runtime.py`, `app.py`, `compose.yaml`, dependency input and lock files, `.env.example`, `tests/test_research.py`, and this report.
- **Tests executed and actual results** — `43 passed, 15 skipped` (the skipped cases need PostgreSQL); Ruff passed; mypy passed across 52 source files; Alembic reports the expected `001 -> 002 -> 003` history. Graph checkpoint/resume behavior was exercised with LangGraph's in-memory saver. The PostgreSQL checkpointer migration and authenticated full API flow could not run because this machine has no Docker app or local PostgreSQL listener.
- **Remaining risks** — PostgreSQL checkpointer setup and permission grants need a live database integration run. The planner only recognizes supported keywords, company names, and years; it does not resolve arbitrary research intent. The single-operator deployment has no reviewer role separation yet. `verify_financial_claim` locates evidence for the claim but does not make a general semantic entailment judgment. HTTP-bound execution may time out on larger plans; resume is available, while queue-backed research execution remains future work.
- **Acceptance criteria** — a single LangGraph decomposes supported objectives into bounded tools; calculations are deterministic; actor-scoped reads are reused; checkpointer thread IDs are tenant/actor/run scoped; failures are resumable; tool calls are traceable; duplicate start/resume/approval calls use idempotency; report state remains pending until explicit approval; MCP lists only bounded read tools.
- **Next implementation steps** — Phase 5 should replace the current single-operator boundary with organization membership and RBAC, verify cross-tenant checkpoint and report isolation against PostgreSQL, and add a distinct reviewer permission before any external publication.

