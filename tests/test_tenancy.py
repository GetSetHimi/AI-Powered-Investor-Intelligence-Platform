import asyncio

from conftest import issue

from cache.answers import cache_key, cache_read, cache_write
from rag.corpus import READABLE, ChatRequest, Scope
from routes.security import Principal, authenticate


def test_jwt_principal_supports_membership_scoping(cfg):
    cfg.multi_tenant = True
    token = issue(cfg, sub="reader", org="other")
    assert authenticate("Bearer " + token, cfg) == Principal("reader", "other")
    cfg.multi_tenant = False
    assert authenticate("Bearer " + token, cfg) is None


def test_document_retrieval_requires_org_and_acl_scope():
    assert "FROM filings f JOIN jobs j" in READABLE
    assert "da.org=f.org" in READABLE
    assert "document_acl" in READABLE
    assert "da.actor=:actor" in READABLE
    assert "NOT f.restricted" in READABLE


def test_response_cache_key_scopes_tenant_actor_and_document_version():
    query = ChatRequest(question="Revenue", company="Acme", year=2025)
    left = cache_key(Scope("one", "analyst"), query, "hybrid", ["a" * 64])
    other_actor = cache_key(Scope("one", "reader"), query, "hybrid", ["a" * 64])
    other_org = cache_key(Scope("two", "analyst"), query, "hybrid", ["a" * 64])
    newer = cache_key(Scope("one", "analyst"), query, "hybrid", ["b" * 64])
    assert len({left, other_actor, other_org, newer}) == 4


def test_response_cache_uses_ttl_and_fails_open():
    class Cache:
        def __init__(self):
            self.values = {}
            self.ttl = None

        async def set(self, key, value, ex):
            self.values[key] = value
            self.ttl = ex

        async def get(self, key):
            return self.values.get(key)

    cache = Cache()

    async def scenario():
        await cache_write(cache, "key", {"answer": "safe"}, 12, "req")
        assert cache.ttl == 12
        assert await cache_read(cache, "key", "req") == {"answer": "safe"}
        assert await cache_read(None, "key", "req") is None

    asyncio.run(scenario())


def test_response_cache_provider_errors_fail_open(caplog):
    class BrokenCache:
        async def get(self, _key):
            raise TimeoutError("private cache endpoint")

        async def set(self, *_args, **_kwargs):
            raise TimeoutError("private cache endpoint")

        async def delete(self, _key):
            raise TimeoutError("private cache endpoint")

    cache = BrokenCache()

    async def scenario():
        assert await cache_read(cache, "key", "request") is None
        await cache_write(cache, "key", {"answer": "safe"}, 10, "request")

    asyncio.run(scenario())
    assert "private cache endpoint" not in caplog.text
