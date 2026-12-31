# Vercel deployment

Vercel serves FastAPI as a Python Function. The ingestion worker runs as a Vercel Daemon built from `Dockerfile.worker`; both processes use the same PostgreSQL job state. Daemons are in public beta and consume the account's CPU and memory quota while running.

## Configure environment

Add these values in the Vercel project settings for the environments you use:

- `DATABASE_URL`: PostgreSQL connection string. Use a restricted runtime role for the app.
- `MIGRATION_URL`: owner/migration connection, used only by Alembic and research-checkpoint setup.
- `JWT_SECRET`: random secret of at least 32 characters.
- `ORGANIZATION` and `OPERATOR`: initial tenant and owner actor identifiers.
- `ENVIRONMENT=production` and `MULTI_TENANT=true`.
- `REDIS_URL` is optional; without it, the app runs without Redis caching.

Set `DATABASE_URL` to a restricted role using the `postgresql+psycopg` driver and `sslmode=verify-full`. The default Neon owner URL using `sslmode=require` does not meet the app's production URL validation. Keep the owner connection in `MIGRATION_URL` only. Add both database URLs and the JWT secret as encrypted Vercel variables; never commit them or put them in build logs.

Run `alembic upgrade head` and `python -m scripts.setup_research` against Neon before routing production traffic. The migration commands read `MIGRATION_URL`; the API and worker read `DATABASE_URL`.

## Verify

Check `/live` and `/ready`, confirm the worker is running in the Vercel Daemons panel, then verify an authenticated chat request and a document ingestion job. A successful Vercel build alone does not mean runtime is configured. Keep deployment protection enabled until these checks pass.

References: [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi), [Vercel Daemons](https://vercel.com/docs/daemons).
