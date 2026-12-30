"""Exact-query cache keys and a small Redis adapter."""

import hashlib
import json
import logging

from observability import record_cache

logger = logging.getLogger(__name__)


def cache_key(scope, payload, mode, versions):
    identity = {
        "organization": scope.org,
        "actor": scope.actor,
        "question": payload.question,
        "company": payload.company,
        "year": payload.year,
        "document_id": payload.document_id,
        "kind": payload.kind,
        "period": payload.period,
        "mode": mode,
        "versions": sorted(versions),
        "schema": 1,
    }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    return f"financial-answer:v1:{hashlib.sha256(encoded).hexdigest()}"


async def cache_read(cache, key, request_id):
    if cache is None:
        return None
    try:
        value = await cache.get(key)
        if value:
            record_cache("hit")
            return json.loads(value)
        record_cache("miss")
    except Exception as exc:
        record_cache("error")
        logger.warning(
            "Answer cache read failed request_id=%s type=%s",
            request_id,
            type(exc).__name__,
        )
    return None


async def cache_write(cache, key, value, ttl, request_id):
    if cache is None or ttl <= 0:
        return
    try:
        await cache.set(key, json.dumps(value, separators=(",", ":")), ex=ttl)
        record_cache("write")
    except Exception as exc:
        record_cache("error")
        logger.warning(
            "Answer cache write failed request_id=%s type=%s",
            request_id,
            type(exc).__name__,
        )


async def cache_delete(cache, key, request_id):
    if cache is None:
        return
    try:
        await cache.delete(key)
    except Exception as exc:
        record_cache("error")
        logger.warning(
            "Answer cache delete failed request_id=%s type=%s",
            request_id,
            type(exc).__name__,
        )
