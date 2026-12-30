# Phase 5 — tenant enforcement and exact response caching

## Problems addressed

The API previously treated one configured operator and organization as the only identity. That did not provide organization membership, role-based actions, restricted-document sharing, tenant-aware report access, or tenant-safe cache behavior. Phase 5 adds those boundaries to the existing modular application.

## Design decisions and trade-offs

- Requests accept signed HS256 JWTs with the `investor` issuer and `investor-api` audience. The API resolves the active `(organization, actor)` membership from PostgreSQL for each request and propagates actor, organization, and role in request state. Local single-operator mode remains available when `MULTI_TENANT=false`.
- Roles are `owner`, `admin`, `analyst`, `reviewer`, and `reader`. Owner/admin manage membership and document ACLs. Owner/admin/analyst submit and control ingestion. Owner/admin/reviewer perform extraction review. Read routes enforce organization membership and document access in SQL.
- Active organization members can read ordinary documents. Restricted documents require an explicit actor-level read grant. Unassigned legacy metric rows are not exposed to ordinary tenant members.
- Every tenant administration change and report approval writes an audit event. Idempotency is used for state-changing API operations.
- Redis is optional and treated as disposable. Only complete cited responses are cached. Keys are SHA-256 digests over tenant, actor, question/filter/mode inputs, and active document/review versions. Before returning a hit, the API checks current access and source revisions. An unavailable cache falls back to retrieval.
- Semantic caching and a per-tenant model cost ledger were not added: exact caching is easier to validate for financially sensitive information, and no reliable provider-cost instrumentation exists yet.
- Tenant predicates are enforced by application SQL. PostgreSQL row-level security is not enabled, so a missed predicate remains a database-layer defense gap.

## Main files created or changed

- `migrations/versions/004_tenant_security.py`, `migrations/env.py`: organization membership, restricted documents, actor grants, audit events, and database grants.
- `routes/security.py`, `routes/tenants.py`, `app.py`: JWT boundary, membership lookup, role policy, administration APIs, and shared Redis lifecycle.
- `rag/corpus.py`, `routes/chat.py`, `routes/dashboard.py`, `routes/ingestion.py`, `routes/reviews.py`, `routes/research.py`, `research/tools.py`, `database/metrics.py`: tenant and document-level filtering across reads and actions.
- `cache/answers.py`: tenant-scoped exact-response cache adapter with fail-open behavior.
- `scripts/provision_org.py`, `.env.example`, `compose.yaml`, `tests/test_tenancy.py`, and `tests/test_postgres.py`: local provisioning, configuration, and regression coverage.

## API and operations

Provision an organization and first owner using a migration-capable connection:

```bash
MIGRATION_URL=postgresql://... python -m scripts.provision_org acme owner-actor
```

A JWT must carry `sub` (actor), `org` (organization), `iss=investor`, `aud=investor-api`, `iat`, and `exp`. The server checks membership on each request. Use `POST /api/v1/organizations/{org}/members` to add a member and `PUT /api/v1/documents/{document_id}/access` to set restricted status and reader actor IDs. Both require an `Idempotency-Key`. `GET /api/v1/organizations/{org}/events` returns the latest tenant audit events.

## Verification record

Commands executed:

- `.venv/bin/ruff check .` — passed.
- `.venv/bin/mypy` — passed, 60 source files.
- `.venv/bin/pytest -q --tb=short` — 47 passed, 16 skipped, 5 dependency deprecation warnings.
- `.venv/bin/alembic history` — revisions 001 through 004 resolve in order.
- `git diff --check` — passed.

The unit tests cover JWT scoping, retrieval ACL SQL shape, tenant/actor/version cache-key isolation, cache TTL, and cache fail-open behavior. The PostgreSQL test suite includes membership and restricted-document isolation scenarios. Those database tests were skipped because `TEST_DATABASE_URL` was not configured and no local PostgreSQL or Docker daemon was available. Redis-backed behavior was not exercised against a running Redis service.

## Remaining risks and acceptance

- No live database validation for the new migration, two-tenant ACL behavior, pooled sessions, role revocation, or checkpoint/report isolation. Those tests must run against a disposable PostgreSQL instance before shared deployment.
- No PostgreSQL row-level security, managed OIDC/JWKS integration, semantic cache, cost ledger, or Redis integration test.
- The exact cache rechecks source versions and access but is not a substitute for tenant isolation in the database or application query review.
- The test result is local evidence only; it is not a production security certification or performance benchmark.

Phase 5 implementation and static/unit acceptance criteria are met locally. Database-backed and Redis-runtime acceptance remains open for Phase 6 verification.
