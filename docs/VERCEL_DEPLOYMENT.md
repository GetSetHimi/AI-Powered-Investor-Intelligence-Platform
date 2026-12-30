# Vercel deployment

Vercel serves the FastAPI application as a Python Function. A Vercel Daemon runs the persistent ingestion worker; it builds a separate container from `worker.Dockerfile`. The worker and API share PostgreSQL job state. Daemons are in Vercel public beta and count against Hobby CPU/memory quotas while running.

## Required environment

Configure these as encrypted/sensitive values in the Vercel project:

- `DATABASE_URL`: restricted runtime database role URL.
- `MIGRATION_URL`: Neon owner/migration URL; do not use it as the app's runtime role.
- `JWT_SECRET`: at least 32 random bytes.
- `ORGANIZATION` and `OPERATOR`: initial tenant and owner actor.
- `ENVIRONMENT=production` and `MULTI_TENANT=true`.
- Optional `REDIS_URL`: enables the exact-answer cache.

Run `alembic upgrade head` and `python -m scripts.setup_research` once against the Neon database before enabling traffic. The supplied Neon URL is an owner connection string; create a least-privilege runtime role before assigning `DATABASE_URL`.

## Release checks

The API does not start without the required environment variables and schema. Verify `/ready`, a worker instance in the Vercel Daemons panel, a document ingestion job, and an authenticated chat request. Keep deployment protection enabled until those checks pass. Do not promote an unverified deployment to public production.

Vercel's FastAPI runtime and Daemons documentation: <https://vercel.com/docs/frameworks/backend/fastapi> and <https://vercel.com/docs/daemons>.
