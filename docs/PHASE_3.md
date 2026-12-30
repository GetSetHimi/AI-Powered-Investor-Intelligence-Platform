# Phase 3 · Scoped hybrid retrieval and evaluation

## What changed

The chat path now reads only the active document versions visible to the request's organization and operator. It supports four selectable retrieval modes: keyword, dense vector, reciprocal-rank-fused hybrid, and hybrid followed by a local cross-encoder. Query aliases are used for targeted decomposition. Optional company, fiscal-year, and document-kind filters are applied before ranking. Candidate overflow fails explicitly rather than silently ranking a partial corpus.

The local dense and reranker models run on CPU through ONNX Runtime. Model revisions and file hashes are pinned; startup verifies downloaded bytes. Azure AI Search remains available behind a provider adapter. PostgreSQL remains the source of authorized chunk text and page evidence. The provider returns IDs and ranks; database scope filtering controls what evidence enters the answer.

Answers are generated with deterministic evidence extraction and templates. Each numeric claim is tied to a page, exact source quote, units/basis, active document version, and review revision. Conflicting or insufficient support produces an abstention. The assembler budgets context by tokenizer, deduplicates page evidence, distinguishes table rows, and drops suspicious document instructions. Company/year ambiguity is surfaced before retrieval. Authorization and document revision are checked again before and during SSE delivery.

`POST /chat` accepts the existing question fields plus optional mode, top-K, and stream selection. JSON responses contain `request_id`, `mode`, `answer`, `abstained`, `reason`, `citations`, and `evidence`. With `stream=true` or an `Accept: text/event-stream` header, named SSE events report `start`, paired `evidence` and `claim` events, then `done`; failures return a generic `error` event. The dashboard consumes these events and links citations to page evidence.

## Retrieval and answer flow

```mermaid
sequenceDiagram
    participant U as User
    participant A as FastAPI /chat
    participant P as Scoped PostgreSQL corpus
    participant S as Search provider
    participant G as Evidence assembler
    U->>A: Question + optional filters
    A->>P: Active versions visible to actor/org
    P-->>A: Authorized chunks and vectors
    A->>A: Narrow explicit scope / detect ambiguity
    A->>S: Keyword, dense, RRF, or reranked query
    S-->>A: Candidate chunk IDs and ranks
    A->>P: Re-fetch scoped page and parent evidence
    P-->>A: Page quotes, table metadata, revisions
    A->>G: Token-bounded evidence context
    G-->>A: Claims or abstention + citations
    A->>P: Recheck access and document revisions
    A-->>U: JSON or SSE evidence and claims
```

Dense retrieval uses pinned `all-MiniLM-L6-v2` vectors (384 dimensions); cross-encoder reranking uses pinned `ms-marco-MiniLM-L-6-v2`. Models can be provisioned locally through Compose and no hosted model credential is needed for the deterministic response path. This makes the current generation evaluation reproducible, while leaving open a separately evaluated provider interface for future generative answers.

## Evaluation method and measured results

The frozen local dataset in `evals/labels.json` has 21 questions over the bundled 2024 Apple, Microsoft, and Tesla reports: 18 with labeled answer pages and printed financial values, and 3 unanswerable questions. The runner verifies report hashes and active unreviewed versions, uses the same scope and K=5 for each mode, warms local models before timing, and saves case-level ranks and assessments in `evals/results/local.json`. Retrieval metrics use the single labeled primary page; Precision@5 is therefore 0.2 when that page appears in the top five. Answer correctness checks the expected normalized printed amount or correct abstention. Faithfulness and citation correctness are deterministic checks against labeled source quote/page data, not an LLM judge.

| Mode | Recall@5 | Precision@5 | MRR | NDCG@5 | Correct answer/abstention | Citation | Faithful | Hallucination | Warm p50 / p95 / p99 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Keyword | 0.833 | 0.167 | 0.576 | 0.639 | 0.857 | 0.714 | 0.714 | 0.000 | 2.19 / 4.01 / 4.18 |
| Dense vector | 0.889 | 0.178 | 0.578 | 0.655 | 0.905 | 0.762 | 0.762 | 0.000 | 5.24 / 15.45 / 20.00 |
| Hybrid RRF | 0.778 | 0.156 | 0.611 | 0.653 | 0.810 | 0.667 | 0.667 | 0.000 | 6.51 / 8.98 / 11.27 |
| Hybrid + reranker | 0.889 | 0.178 | 0.704 | 0.751 | 0.905 | 0.762 | 0.762 | 0.000 | 143.89 / 280.92 / 300.86 |

The reranker improves MRR and NDCG on this small set while adding about 138 ms to median warm in-process latency over the hybrid path. Hybrid did not beat the dense baseline here. The report also stores primary-page oracle results to separate answer assembly from retrieval misses. This is a regression baseline, not a representative quality claim: there are only three filings, one fiscal year, hand-labeled primary pages, no held-out company split, and no production concurrency or network in the latency samples. The answer pipeline is extractive/template-based, so these values do not measure open-ended LLM answer quality. No cost claim is made.

## Verification record

- **Problems addressed** — text-only retrieval did not consistently find relevant financial pages, active version and actor scoping were not carried through the retrieval path, and there was no reproducible retrieval comparison or page-evidence response contract.
- **Design decisions and trade-offs** — use PostgreSQL as the local authorized corpus and pinned CPU ONNX models for dense retrieval and reranking; keep Azure behind an adapter. RRF is simple and provider-independent, though it did not lead on this corpus. Deterministic evidence extraction favors traceability over broad narrative coverage. SSE streams verified claims and citations with repeated authorization/revision checks.
- **Files changed** — `rag/retrieval.py`, `rag/corpus.py`, `rag/grounding.py`, `rag/models.py`, `routes/chat.py`, `vectorstore/scoped.py`, `vectorstore/create_index.py`, `templates/dashboard.html`, `static/style.css`, `evals/`, tests, Compose/model setup, README, and this report.
- **Tests executed and actual results** — `52 passed` (5 PyMuPDF/SWIG deprecation warnings); `ruff check .` passed; `mypy` reported no issues in 49 source files. Authenticated local smoke test verified image-only PDF OCR, evidence, approved dashboard amount, and all four retrieval modes. The four-mode benchmark completed and wrote `evals/results/local.json`.
- **Remaining risks** — Azure indexing and hosted search were not exercised. PostgreSQL local candidate loading is bounded and is not a substitute for a large-scale ANN index; over-limit requests fail rather than degrade. Model and reranking latency needs load testing. Citations link to evidence JSON/page metadata rather than rendering a PDF at the requested page. Query decomposition is rule-based and answer generation remains extractive. The labeled set is too small for confidence calibration or generalization. Tenant tests in this phase exercise the current single-operator scope; full organization membership/RBAC remains Phase 5.
- **Acceptance criteria** — all four retrieval modes return structured evidence; hybrid and reranked use keyword plus dense candidates; the selected evidence is source/version scoped; page citation data is returned; insufficient evidence abstains; labeled comparisons and raw results are saved; local ingestion-to-chat smoke and all current tests pass.
- **Next implementation steps** — Phase 4 can build one bounded, stateful research workflow on top of the read-only search and financial-data APIs. Preserve the current evaluation set as a frozen regression slice and add held-out filings before making quality claims.

