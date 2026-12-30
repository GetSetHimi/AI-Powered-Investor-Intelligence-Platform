import logging
import os
import time
from contextlib import AsyncExitStack, asynccontextmanager

from anyio import CapacityLimiter
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.exceptions import HTTPException
from starlette.responses import Response

from config.runtime import Settings
from database.postgres_sql import make_engine
from observability import record_request
from routes import chat, dashboard, health, ingestion, research, reviews, tenants
from routes.security import Boundary, error


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        state = application.state
        cfg = state.cfg = settings or Settings()
        state.engine = make_engine(cfg)
        state.sessions = async_sessionmaker(state.engine, expire_on_commit=False)
        state.providers = CapacityLimiter(6)
        state.research = CapacityLimiter(cfg.research_concurrency)
        state.cache = None
        try:
            async with AsyncExitStack() as resources:
                if cfg.redis_url:
                    from redis.asyncio import Redis

                    state.cache = Redis.from_url(
                        cfg.redis_url.get_secret_value(),
                        decode_responses=True,
                        socket_connect_timeout=0.25,
                        socket_timeout=0.25,
                        max_connections=20,
                    )
                    resources.push_async_callback(state.cache.aclose)
                if cfg.enable_azure:
                    load_dotenv()
                    from llm.azure_openai import get_openai_client
                    from vectorstore.azure_ai_search import AzureAISearchVectorStore

                    state.store = AzureAISearchVectorStore(
                        os.environ["AZURE_SEARCH_ENDPOINT"],
                        os.environ["AZURE_SEARCH_API_KEY"],
                        os.environ["AZURE_SEARCH_INDEX_NAME"],
                        cfg.organization,
                        cfg.timeout_seconds,
                    )
                    resources.callback(state.store.client.close)
                    state.client = get_openai_client(cfg.timeout_seconds)
                    resources.callback(state.client.close)
                yield
        finally:
            await state.engine.dispose()

    api = FastAPI(title="Investor Intelligence", lifespan=lifespan)
    api.add_middleware(Boundary)

    @api.middleware("http")
    async def request_metrics(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        record_request(
            request.method, route, response.status_code, time.perf_counter() - started
        )
        return response

    @api.get("/metrics", include_in_schema=False)
    async def metrics(request: Request):
        from observability import exposition

        async with request.app.state.sessions() as db:
            rows = await db.execute(
                text("SELECT state,count(*) FROM jobs GROUP BY state")
            )
            states = {state: count for state, count in rows}
        return Response(
            exposition(states), media_type="text/plain; version=0.0.4; charset=utf-8"
        )

    api.mount("/static", StaticFiles(directory="static"), name="static")
    api.include_router(health.router)
    api.include_router(dashboard.router)
    api.include_router(reviews.router, prefix="/api/v1")
    api.include_router(research.router, prefix="/api/v1")
    api.include_router(tenants.router, prefix="/api/v1")
    for prefix in ("/api", "/api/v1"):
        api.include_router(ingestion.router, prefix=prefix)
        api.include_router(chat.router, prefix=prefix)

    @api.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error(
            request,
            exc.status_code,
            "Request failed" if exc.status_code >= 500 else str(exc.detail),
        )

    @api.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return error(request, 422, "Invalid request")

    @api.exception_handler(SQLAlchemyError)
    async def unavailable(request: Request, exc: SQLAlchemyError):
        logging.getLogger(__name__).error(
            "Database unavailable request_id=%s", request.state.request_id
        )
        return error(request, 503, "Database unavailable")

    return api


app = create_app()
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)
