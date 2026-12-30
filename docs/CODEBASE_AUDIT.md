# Repository audit at 7f20516

**Disposition: keep the prototype private.** The deployed entry point has no identity boundary. Untrusted uploads can affect the filesystem, search results and other dashboard users. These are static findings. No live deployment was inspected.

## Evidence and scope

Tracked files matched HEAD. The checkout already contained untracked drafts of these three documents, requirements.in and requirements-dev.in. The tests directory was empty. Inventory covered 67 tracked files including 24 Python sources and 18 tracked bytecode files despite ignore rules. Reviewed application paths, templates, styles, configuration, dependency manifests, workflow and deployment definitions. Inspected the four root guides, requirements notes, diagram labels and sample data programmatically. Office archives passed ZIP integrity checks. Slide visuals and every financial statement were not manually verified. Bytecode was inventoried only.

| Surface | Actual behavior |
|---|---|
| dockerfile, app.py | Python 3.12 slim, uv installs requirements, Uvicorn app:app on 8000. Startup connects to postgres, attempts database and table creation and updates Azure index. DB errors abort startup. Search exceptions print warnings and allow startup. |
| GET / and /static | Jinja dashboard plus responsive CSS and inline JS. Six KPI panels, risk and driver lists, XHR upload and JSON chat. Extraction progress is timer-driven. Company-only JS keys overwrite other years. Both counters count company-year rows. |
| GET /api/metrics and /health | Latest row per company/year, unbounded. Direct JSONResponse receives a datetime on populated tables, which standard JSON encoding cannot serialize. Health always reports healthy. |
| POST /api/upload | Multipart file copied to data/raw_pdfs, processing starts inside the open writer context. Returns message and file_name after processing. The directory CLI shares ingest_document and processes sequentially. |
| POST /api/chat | Question with optional company and integer year. Azure text search returns up to 20 chunks. One user message contains instructions, evidence and question. Returns answer only. |
| main.py | Separate app on 8080 when run directly. Only health and metrics routers. routes/dashboard.py duplicates database/metrics.py. This is not the container entry point. |

## Data path and correctness

- ingestion/ingest_documents.py infers company and year by splitting filenames. Multiword names can truncate. Missing years can become the string None in storage and disable search filtering. PyMuPDF4LLM writes whole-file Markdown. LangChain experimental SemanticChunker uses percentile splitting. No application-controlled page OCR policy, table validation, hierarchy or page lineage survives into search.
- vectorstore/create_index.py defines an HNSW profile with default dimension 1536, string key id, filterable company/year/source_file and searchable content. azure_ai_search.py embeds each chunk separately after semantic splitting, creates random UUIDs and submits one document batch. Partial success is printed. Retries duplicate data. Immediate extraction can read stale or unrelated chunks even after a successful write.
- rag/kpi_extractor_rag.py duplicates Retriever and uses one broad query. Ingestion supplies the vectorstore implementation. Both discard metadata. llm/azure_openai.py uses structured parsing with a regex JSON fallback that can construct an unvalidated empty model. Optional string/integer amounts and string/list narratives allow inconsistent types. database/save_metrics.py uses truthiness for aliases and joins strings character by character. Its executable sample contains stray UI markup.
- database/create_table.py defines only financial_metrics with serial id PK, nullable company varchar(100), year varchar(10), text revenue, net_income, operating_income, cash_flow, total_assets, total_liabilities, risk_factors, growth_drivers and timestamp created_at default current time. Parameterized INSERT is transactional. Latest-row window ordering lacks a tie breaker and supporting composite index. No evidence FK, uniqueness, units, correction trail or owner.
- Bundled 2024 Apple, Microsoft and Tesla PDFs have 39, 61 and 54 physical pages respectively per pdfinfo. Markdown derivatives are not labeled ground truth. Validate completeness, printed versus physical pages and rights before evaluation. No dedicated scan, restatement or quarterly test set was identified.

## Prioritized risks

| Priority | Evidence and consequence | First control |
|---|---|---|
| Critical | routes/ingestion.py opens upload_dir / file.filename in wb mode without containment, byte limits or PDF checks. Absolute paths and traversal can overwrite service-writable files. | Restrict access, stream to exclusive server keys, bound uploads and isolate parsing. |
| Critical | No route authentication or ACL. vectorstore/azure_ai_search.py interpolates company into OData and drops both filters if either is absent. Global metrics and debug CLI bypass isolation. | Deny unscoped access, bind authenticated scope independently of optional filters, encode predicates and retire unrestricted debug access. |
| High | templates/dashboard.html around lines 668 and 690 inserts model-derived driver and risk values via innerHTML. JSON serialization alone does not secure this sink. Chat text does use escapeHtml. | Use text nodes, serialize complete data with tojson and regression-test hostile content. |
| High | routes/chat.py exposes exception strings. LLM helper prints model data and rag/retrieval_debug.py prints snippets. No prompt isolation, evidence checks, request budgets or throttling. | Redact at boundaries, separate evidence, enforce limits and abstention. |
| High | database/postgres_sql.py creates engines per use and interpolates a configuration-derived database identifier into DDL. This is distinct from user-controlled SQL. TLS require is hardwired. | External provisioning, verified production TLS, least-privilege pooled sessions. |
| High | Async handlers perform synchronous disk, parser, search and model work. Repeated clients, no durable jobs, compensation or bounded application retries. Pod-local data disappears on replacement. | Separate worker, durable storage, deadlines and version activation. |
| High | .github/workflows/deploy.yaml deploys main pushes without tests, passes secrets via command arguments and restarts mutable latest. k8s uses a fixed registry, one replica and port 80 LoadBalancer without manifest-level TLS, probes or limits. COPY includes sample PDFs and notes. | Gate releases, restrict build context, use workload identity, immutable digests, private ingress until secured. |

## Documentation versus implementation

README advertises semantic retrieval. project_journey marks vector search pending and describes several now implemented steps as pending. Semantic splitting exists. React scripts in package.json have no matching source tree. Azure SQL settings in config/settings.yaml and journey notes do not drive the psycopg2 runtime. Python reads dotenv/environment. Embedding version selection differs between the standalone chunker and ingestion. requirements.txt pins direct dependencies but has no resolved lock or test toolchain. Deployment guides and notes describe intent, not proof of live services. No migrations, Compose, durable agent, report approvals, Redis, evaluation suite or telemetry pipeline found.

Git history credits Sandesh-hase and Sandesh. Preserve both and existing attribution. No explicit repository license found in the tracked tree. Do not redistribute pending permission and separate dependency and report rights review.

## Baseline checks

Python 3.14.3 ast.parse with Python 3.12 grammar accepted 24/24 sources. python3 -B -m pytest --collect-only -q -p no:cacheprovider collected zero tests in 0.08s (exit 5). This is no passing baseline. Used pdfinfo and pdftotext for corpus inspection. No dependencies installed, services started, exploit attempts, paid calls, migrations, load tests or deployments. Runtime compatibility, dependency advisories, live permissions, cost and accuracy remain unverified.


## Findings that affect migration order

| Boundary | Evidence | Consequence for implementation |
|---|---|---|
| Driver selection | The image installs requirements.txt with psycopg2-binary. The untracked requirements.in instead selects psycopg 3 and Alembic. The dev input adds pytest, httpx, Ruff and mypy. | Installing only the new inputs leaves the current psycopg2 import unresolved in a clean environment. Migrate imports, URL dialect and session lifecycle together. Test the exact image dependency set. |
| Filing selection | templates/dashboard.html lines 413, 444 and 738 use company as the option value and look up year from a company-keyed object. Lines 464–500 convert unknown numbers to zero and compare unscaled magnitudes. | A year shown in the selector may differ from the year sent to chat. Preserve distinct periods in the UI and disable comparisons without verified units. |
| Extraction failure | An all-null model still dumps a nonempty dictionary. ingest_document tests dictionary truthiness and the dashboard chooses the latest row. | A failed re-extraction can hide valid prior metrics. Reconcile by source version and review status before promotion. |
| Artifact ownership | Both HTTP and directory ingestion write derivatives by filename stem. The Docker context includes data/raw_pdfs and notes. Git ignore rules do not exclude future uploads. | Move mutable files outside source and build contexts. Never publish an image built from a working directory containing private reports. |
| Release path | deployment-Document.md shows a v1 image and imperative deployment. The workflow applies latest and restarts on every main push, including documentation changes. | Keep Phase 0 local. Verify registry identity and disable automatic release before merging changes. |

### Corpus inspection

Poppler extracted non-whitespace text from 39/39 Apple, 60/61 Microsoft and 53/54 Tesla physical pages. Empty text alone cannot distinguish a blank page from a scan. The last Tesla page includes the printed number 108 although the file has 54 physical pages. Validate the page mapping visually before labeling. Store physical page, printed label and region separately. Do not assign page numbers by splitting the Markdown derivatives.

### Scope of the evidence

The findings describe source at the named commit. No production records, network perimeter, secret values or cloud policies were inspected. The repository has no application test suite to establish observed API behavior. The serialization and extraction failure paths above follow from code inspection. Confirm them with isolated fixtures before changing behavior.
