import asyncio
import json
import logging
from functools import partial

from anyio import to_thread
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from cache.answers import cache_delete, cache_key, cache_read, cache_write
from rag.corpus import ChatRequest, Scope, load, page_context, recheck
from rag.grounding import assemble, scope_question, unique_pages
from rag.models import counter
from rag.retrieval import Backend, Local, cross, query_vectors, ranked
from routes.security import authenticate, member_role
from vectorstore.scoped import AzureBackend

router = APIRouter()
logger = logging.getLogger(__name__)


class Citation(BaseModel):
    id: int
    document_id: str
    version_id: str
    page: int
    url: str
    line: int | None
    table: int | None


class Evidence(BaseModel):
    document_id: str
    version_id: str
    company: str
    year: int
    period: str
    kind: str
    page: int
    retrieval_chunk_id: str
    parent_id: str
    heading: str
    quote: str
    line: int | None
    table: int | None
    column_header: str
    basis: str
    method: str
    review_revision: int
    url: str


class Answer(BaseModel):
    request_id: str
    mode: str
    answer: str
    abstained: bool
    reason: str | None
    citations: list[Citation]
    evidence: list[Evidence]


def search(chunks, payload, state, mode, organization):
    cfg = state.cfg
    if mode == "reranked" and not cfg.model_dir:
        raise HTTPException(503, "Reranker unavailable")
    provider: Backend
    if cfg.search_provider == "azure":
        if not cfg.enable_azure:
            raise HTTPException(503, "Azure search unavailable")
        provider = AzureBackend(state.store, chunks, organization)
    else:
        provider = Local(chunks)
    embed = partial(query_vectors, cfg, getattr(state, "client", None))
    order = ranked(
        chunks,
        payload.question,
        mode,
        provider,
        embed,
        partial(cross, cfg),
        cfg.rerank_depth,
    )
    return unique_pages(chunks, order, payload.top_k)


async def answer(payload, request, scope):
    state = request.app.state
    mode = payload.mode or state.cfg.retrieval_mode
    chunks = scope_question(
        await load(state.sessions, state.cfg, scope, payload, mode), payload.question
    )
    from rag.grounding import ambiguity

    scope_reason = ambiguity(chunks, payload.question)
    versions_in_scope = sorted({chunk.version for chunk in chunks})
    key = cache_key(scope, payload, mode, versions_in_scope)
    cached = await cache_read(
        getattr(state, "cache", None), key, request.state.request_id
    )
    if cached and not scope_reason:
        cached_versions = cached.get("versions", {})
        try:
            await recheck(state.sessions, scope, cached_versions)
            answer_value = Answer.model_validate(cached["answer"])
            answer_value.request_id = request.state.request_id
            return answer_value, cached_versions
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            await cache_delete(
                getattr(state, "cache", None), key, request.state.request_id
            )
    picks = (
        await to_thread.run_sync(
            search,
            chunks,
            payload,
            state,
            mode,
            scope.org,
            limiter=state.providers,
            abandon_on_cancel=True,
        )
        if chunks and not scope_reason
        else []
    )
    keys = {(c.version, c.page) for c in picks}
    parents = await page_context(state.sessions, scope, keys)
    if set(parents) != keys:
        raise HTTPException(409, "Evidence changed. Repeat the query.")
    versions = {v: p["revision"] for (v, _), p in parents.items()}
    claims, reason = await to_thread.run_sync(
        lambda: assemble(
            picks,
            parents,
            payload.question,
            state.cfg.context_tokens,
            counter(state.cfg.model_dir),
            chunks,
        ),
        limiter=state.providers,
    )
    lines = []
    citations = []
    evidence = []
    for index, (claim, ev) in enumerate(claims, 1):
        lines.append(f"{claim} [{index}]")
        citations.append(Citation(id=index, **ev))
        evidence.append(Evidence(**ev))
    message = (
        "\n".join(lines) if lines else "Insufficient evidence to answer this question."
    )
    response = Answer(
        request_id=request.state.request_id,
        mode=mode,
        answer=message,
        abstained=not claims,
        reason=scope_reason or reason,
        citations=citations,
        evidence=evidence,
    )
    if response.citations:
        await cache_write(
            getattr(state, "cache", None),
            key,
            {"answer": response.model_dump(mode="json"), "versions": versions},
            state.cfg.response_cache_ttl,
            request.state.request_id,
        )
    return response, versions


async def validate(request, scope, versions):
    state = request.app.state
    principal = authenticate(request.headers.get("authorization", ""), state.cfg)
    if (
        not principal
        or principal.actor != scope.actor
        or principal.organization != scope.org
    ):
        raise HTTPException(401, "Authorization expired")
    if state.cfg.multi_tenant and not await member_role(
        request, scope.org, scope.actor
    ):
        raise HTTPException(401, "Organization membership changed")
    await recheck(state.sessions, scope, versions)


async def run(payload, request, scope):
    try:
        async with asyncio.timeout(request.app.state.cfg.timeout_seconds):
            result, versions = await answer(payload, request, scope)
            await validate(request, scope, versions)
            return result, versions
    except TimeoutError as exc:
        raise HTTPException(504, "Search timed out") from exc


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


async def events(payload, request, scope):
    rid = request.state.request_id
    yield event("start", {"request_id": rid})
    try:
        result, versions = await run(payload, request, scope)
        for line, citation, evidence in zip(
            result.answer.splitlines(), result.citations, result.evidence, strict=False
        ):
            if await request.is_disconnected():
                return
            await validate(request, scope, versions)
            yield event(
                "evidence",
                {"citation": citation.model_dump(), "evidence": evidence.model_dump()},
            )
            await validate(request, scope, versions)
            yield event("claim", {"text": line})
        await validate(request, scope, versions)
        yield event("done", result.model_dump())
    except Exception as exc:
        logger.error(
            "Chat stream failed request_id=%s type=%s", rid, type(exc).__name__
        )
        yield event(
            "error",
            {
                "request_id": rid,
                "code": exc.status_code if isinstance(exc, HTTPException) else 503,
                "message": "Unable to complete the answer.",
            },
        )


@router.post(
    "/chat",
    response_model=Answer,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def chat(payload: ChatRequest, request: Request):
    scope = Scope(request.state.organization, request.state.actor)
    if payload.stream or "text/event-stream" in request.headers.get("accept", ""):
        return StreamingResponse(
            events(payload, request, scope),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )
    result, _ = await run(payload, request, scope)
    return result
