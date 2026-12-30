# Vercel deployment

Vercel serves FastAPI as a Python Function. The ingestion worker runs as a Vercel Daemon built from `Dockerfile.worker`; both processes use the same PostgreSQL job state. Daemons are in public beta and consume the account's CPU and memory quota while running.

## Configure environment

Add these values in the Vercel project settings for the environments you use:

- `DATABASE_URL`: PostgreSQL connection string. Use a restricted runtime role for the app.
- `JWT_SECRET`: random secret of at least 32 characters.
- `ORGANIZATION` and `OPERATOR`: initial tenant and owner actor identifiers.
- `ENVIRONMENT=production` and `MULTI_TENANT=true`.
- `REDIS_URL` is optional; without it, the app runs without Redis caching.

Run `alembic upgrade head` and `python -m scripts.setup_research` against the Neon database before routing production traffic. Use an owner connection only for migration/setup commands; do not use it as the runtime `DATABASE_URL`.

## Verify

Check `/ready`, confirm the worker is running in the Vercel Daemons panel, then verify an authenticated chat request and a document ingestion job. Keep deployment protection enabled until these checks pass.

References: [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi), [Vercel Daemons](https://vercel.com/docs/daemons).
