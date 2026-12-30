import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from observability import exposition, record_cache, record_request
from routes.health import ready


def test_prometheus_exposition_uses_bounded_labels():
    record_request("GET", "/api/v1/metrics", 200, 0.04)
    record_cache("hit")
    output = exposition({"queued": 2})
    assert (
        'investor_http_requests_total{method="GET",route="/api/v1/metrics",status="200"}'
        in output
    )
    assert 'investor_answer_cache_events_total{result="hit"}' in output
    assert 'investor_ingestion_jobs{state="queued"} 2' in output
    assert "sensitive-question" not in output


def test_readiness_reports_redis_failure():
    class BrokenCache:
        async def ping(self):
            raise TimeoutError("private endpoint")

    class Db:
        async def execute(self, _statement):
            return None

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                cache=BrokenCache(), cfg=SimpleNamespace(enable_azure=False)
            )
        )
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(ready(request, Db()))
    assert exc.value.status_code == 503
    assert "private endpoint" not in str(exc.value.detail)
