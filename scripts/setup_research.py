"""Provision LangGraph's versioned PostgreSQL checkpoint schema as a migration step."""

import asyncio
import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.engine import make_url


async def main():
    raw = os.environ["MIGRATION_URL"]
    connection_string = (
        make_url(raw).set(drivername="postgresql").render_as_string(hide_password=False)
    )
    async with AsyncPostgresSaver.from_conn_string(
        connection_string, pipeline=False
    ) as saver:
        await saver.setup()
    if os.getenv("ENVIRONMENT") == "local" and os.getenv("LOCAL_APP_GRANTS") == "1":
        import psycopg

        with psycopg.connect(connection_string, autocommit=True) as connection:
            connection.execute(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON checkpoint_migrations, checkpoints, checkpoint_blobs, checkpoint_writes TO investor_app"
            )


if __name__ == "__main__":
    asyncio.run(main())
