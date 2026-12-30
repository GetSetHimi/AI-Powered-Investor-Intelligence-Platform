from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from config.runtime import WorkerSettings


def database_url(value: str, local: bool):
    url = make_url(value)
    if url.drivername != "postgresql+psycopg" or (
        not local and url.query.get("sslmode") != "verify-full"
    ):
        raise ValueError(
            "Use postgresql+psycopg and verified TLS outside local development"
        )
    return url


def make_engine(cfg: WorkerSettings):
    url = database_url(cfg.database_url.get_secret_value(), cfg.environment == "local")
    return create_async_engine(
        url,
        pool_pre_ping=True,
        pool_size=cfg.pool_size,
        max_overflow=0,
        pool_timeout=4,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 4,
            "options": str(url.query.get("options", ""))
            + " -c statement_timeout=10000",
        },
    )


async def session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as db:
        yield db
