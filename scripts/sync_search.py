"""Explicit administrative import into a separately provisioned Azure Search index."""

import asyncio
import os

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import async_sessionmaker

from config.runtime import Settings
from database.postgres_sql import make_engine
from rag.corpus import ChatRequest, Scope, load
from vectorstore.azure_ai_search import AzureAISearchVectorStore
from vectorstore.scoped import sync_versions


async def main():
    load_dotenv()
    cfg = Settings()
    organization = os.getenv("SYNC_ORGANIZATION", cfg.organization)
    actor = os.getenv("SYNC_ACTOR", cfg.operator)
    if not cfg.enable_azure:
        raise RuntimeError("Azure disabled")
    store = AzureAISearchVectorStore(
        os.environ["AZURE_SEARCH_ENDPOINT"],
        os.environ["AZURE_SEARCH_API_KEY"],
        os.environ["AZURE_SEARCH_INDEX_NAME"],
        organization,
        cfg.timeout_seconds,
    )
    engine = make_engine(cfg)
    try:
        cfg.search_provider = "postgres"
        scoped = await load(
            async_sessionmaker(engine),
            cfg,
            Scope(organization, actor),
            ChatRequest(question="sync", company=os.getenv("SYNC_COMPANY")),
            "hybrid",
        )
        await asyncio.to_thread(sync_versions, store.client, organization, scoped)
        print(f"Uploaded {len(scoped)} scoped chunks")
    finally:
        store.client.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
