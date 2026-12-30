"""Authenticated research runs, resume, approval, and a small MCP tool surface."""

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.engine import make_url

from database.postgres_sql import session
from ingestion.jobs import fingerprint, operation
from research.agent import run_graph
from research.tools import FinancialTools, ReportArgs
from routes.ingestion import Key
from routes.security import member_role, require_role

router = APIRouter()
logger = logging.getLogger(__name__)


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    objective: str = Field(min_length=1, max_length=4000)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_status: str = Field(pattern="^awaiting_approval$")


class McpRequest(BaseModel):
    model_config = ConfigDict(extra="allow")
    jsonrpc: str = Field("2.0", pattern="^2\\.0$")
    id: str | int | None = None
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


TOOLS = [
    {
        "name": "search_financial_documents",
        "description": "Search authorized reports and return cited page evidence.",
        "inputSchema": {
            "type": "object",
            "required": ["question"],
            "properties": {
                "question": {"type": "string"},
                "company": {"type": "string"},
                "year": {"type": "integer"},
                "mode": {
                    "type": "string",
                    "enum": ["keyword", "vector", "hybrid", "reranked"],
                },
            },
        },
    },
    {
        "name": "get_company_financials",
        "description": "Read reviewed financial metrics for one company and year.",
        "inputSchema": {
            "type": "object",
            "required": ["company", "year"],
            "properties": {"company": {"type": "string"}, "year": {"type": "integer"}},
        },
    },
    {
        "name": "compare_companies",
        "description": "Compare one reviewed metric for several companies in one year.",
        "inputSchema": {
            "type": "object",
            "required": ["companies", "year"],
            "properties": {
                "companies": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                    "maxItems": 6,
                },
                "year": {"type": "integer"},
                "metric": {"type": "string"},
            },
        },
    },
    {
        "name": "calculate_financial_ratios",
        "description": "Calculate margins and liabilities-to-assets from reviewed metrics.",
        "inputSchema": {
            "type": "object",
            "required": ["company", "year"],
            "properties": {"company": {"type": "string"}, "year": {"type": "integer"}},
        },
    },
    {
        "name": "analyze_financial_trends",
        "description": "Calculate year-over-year changes for a reviewed metric.",
        "inputSchema": {
            "type": "object",
            "required": ["company", "metric", "years"],
            "properties": {
                "company": {"type": "string"},
                "metric": {"type": "string"},
                "years": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 2,
                    "maxItems": 6,
                },
            },
        },
    },
    {
        "name": "verify_financial_claim",
        "description": "Check a claim against scoped report evidence.",
        "inputSchema": {
            "type": "object",
            "required": ["claim", "company", "year"],
            "properties": {
                "claim": {"type": "string"},
                "company": {"type": "string"},
                "year": {"type": "integer"},
            },
        },
    },
    {
        "name": "generate_research_report",
        "description": "Format supplied findings into an unpublished cited draft.",
        "inputSchema": {
            "type": "object",
            "required": ["objective", "findings"],
            "properties": {
                "objective": {"type": "string", "maxLength": 4000},
                "findings": {
                    "type": "array",
                    "maxItems": 6,
                    "items": {"type": "object"},
                },
            },
        },
    },
]


@asynccontextmanager
async def checkpointer(request):
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    url = make_url(request.app.state.cfg.database_url.get_secret_value())
    connection_string = url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    async with AsyncPostgresSaver.from_conn_string(
        connection_string, pipeline=False
    ) as saver:
        yield saver


async def owned(db, request, run_id, lock=False):
    query = "SELECT id,objective,status,report,error_code,created,updated,published_at FROM research_runs WHERE org=:org AND id=:id AND actor=:actor"
    if lock:
        query += " FOR UPDATE"
    row = (
        (
            await db.execute(
                text(query),
                {
                    "org": request.state.organization,
                    "actor": request.state.actor,
                    "id": run_id,
                },
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Research run not found")
    return dict(row)


async def idempotent(db, org, actor, key, payload, action):
    params = {"org": org, "actor": actor, "key": key}
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))"),
        {"scope": fingerprint(org, actor, key)},
    )
    previous = (
        await db.execute(
            text(
                "SELECT payload,result FROM operation_keys WHERE org=:org AND actor=:actor AND key=:key"
            ),
            params,
        )
    ).first()
    if previous:
        if previous.payload != payload:
            raise HTTPException(409, "Idempotency key already used")
        return previous.result, True
    return await operation(db, org, actor, key, payload, action), False


async def execute(request, run_id, objective):
    try:
        async with request.app.state.research:
            async with asyncio.timeout(request.app.state.cfg.timeout_seconds):
                async with checkpointer(request) as saver:
                    state = await run_graph(request, saver, run_id, objective)
        if request.app.state.cfg.multi_tenant and not await member_role(
            request, request.state.organization, request.state.actor
        ):
            raise HTTPException(401, "Organization membership changed")
        report = {
            "draft": state["report"],
            "trace": state["trace"],
            "findings": state["findings"],
        }
        async with request.app.state.sessions() as db, db.begin():
            await db.execute(
                text("""UPDATE research_runs SET status='awaiting_approval',report=CAST(:report AS jsonb),
                    error_code=NULL,updated=now() WHERE org=:org AND id=:id AND actor=:actor AND status='running'"""),
                {
                    "report": json.dumps(report),
                    "org": request.state.organization,
                    "id": run_id,
                    "actor": request.state.actor,
                },
            )
        return {"run_id": run_id, "status": "awaiting_approval", **report}
    except Exception as exc:
        logger.error(
            "Research run failed run_id=%s type=%s", run_id, type(exc).__name__
        )
        async with request.app.state.sessions() as db, db.begin():
            await db.execute(
                text(
                    "UPDATE research_runs SET status='failed',error_code='execution_failed',updated=now() WHERE org=:org AND id=:id AND actor=:actor AND status='running'"
                ),
                {
                    "org": request.state.organization,
                    "id": run_id,
                    "actor": request.state.actor,
                },
            )
        raise HTTPException(503, "Research run failed. It can be resumed.") from exc


async def claim(request, run_id, allow_running=False):
    async with request.app.state.sessions() as db, db.begin():
        row = await owned(db, request, run_id, lock=True)
        if row["status"] in ("awaiting_approval", "published"):
            return row, False
        if row["status"] == "running":
            age = time.time() - row["updated"].timestamp()
            if not allow_running or age < 120:
                raise HTTPException(409, "Research run is already executing")
        elif row["status"] not in ("queued", "failed"):
            raise HTTPException(409, "Research run cannot resume")
        await db.execute(
            text(
                "UPDATE research_runs SET status='running',error_code=NULL,updated=now() WHERE org=:org AND id=:id"
            ),
            {"org": request.state.organization, "id": run_id},
        )
        return row, True


@router.post("/research", status_code=200)
async def start(
    payload: ResearchRequest, request: Request, key: Key, db=Depends(session)
):
    run_id = uuid.uuid4().hex

    async def create():
        await db.execute(
            text(
                "INSERT INTO research_runs(org,id,actor,objective,status) VALUES (:org,:id,:actor,:objective,'queued')"
            ),
            {
                "org": request.state.organization,
                "id": run_id,
                "actor": request.state.actor,
                "objective": payload.objective,
            },
        )
        return {"run_id": run_id}

    operation_payload = fingerprint("research", payload.model_dump())
    async with db.begin():
        result, replayed = await idempotent(
            db,
            request.state.organization,
            request.state.actor,
            key,
            operation_payload,
            create,
        )
    if replayed:
        async with request.app.state.sessions() as read_db:
            row = await owned(read_db, request, result["run_id"])
        return {"run_id": row["id"], "status": row["status"], **(row["report"] or {})}
    row, start_now = await claim(request, result["run_id"])
    if not start_now:
        return {"run_id": row["id"], "status": row["status"], **(row["report"] or {})}
    return await execute(request, row["id"], row["objective"])


@router.get("/research/{run_id}")
async def status(run_id: str, request: Request, db=Depends(session)):
    row = await owned(db, request, run_id)
    return row


@router.post("/research/{run_id}/resume")
async def resume(run_id: str, request: Request, key: Key, db=Depends(session)):
    async def mark():
        row = await owned(db, request, run_id, lock=True)
        if row["status"] in ("awaiting_approval", "published"):
            return {"run_id": row["id"], "status": row["status"], "start": False}
        if row["status"] == "running":
            age = time.time() - row["updated"].timestamp()
            if age < 120:
                raise HTTPException(409, "Research run is already executing")
        elif row["status"] not in ("queued", "failed"):
            raise HTTPException(409, "Research run cannot resume")
        await db.execute(
            text(
                "UPDATE research_runs SET status='running',error_code=NULL,updated=now() WHERE org=:org AND id=:id"
            ),
            {"org": request.state.organization, "id": run_id},
        )
        return {"run_id": row["id"], "objective": row["objective"], "start": True}

    async with db.begin():
        result, replayed = await idempotent(
            db,
            request.state.organization,
            request.state.actor,
            key,
            fingerprint("resume_research", run_id),
            mark,
        )
    if replayed or not result["start"]:
        async with request.app.state.sessions() as read_db:
            row = await owned(read_db, request, run_id)
        return {"run_id": row["id"], "status": row["status"], **(row["report"] or {})}
    row = result
    return await execute(request, row["run_id"], row["objective"])


@router.post("/research/{run_id}/approve")
async def approve(
    run_id: str, payload: Approval, request: Request, key: Key, db=Depends(session)
):
    require_role(request, {"owner", "admin", "reviewer"})
    async with db.begin():

        async def publish():
            row = await owned(db, request, run_id, lock=True)
            if row["status"] != payload.expected_status:
                raise HTTPException(
                    409, "Research report is no longer awaiting approval"
                )
            await db.execute(
                text(
                    "UPDATE research_runs SET status='published',published_at=now(),updated=now() WHERE org=:org AND id=:id AND actor=:actor AND status='awaiting_approval'"
                ),
                {
                    "org": request.state.organization,
                    "id": run_id,
                    "actor": request.state.actor,
                },
            )
            await db.execute(
                text(
                    "INSERT INTO tenant_events(org,actor,action,target,details) VALUES (:org,:actor,'research_report_approved',:target,CAST(:details AS jsonb))"
                ),
                {
                    "org": request.state.organization,
                    "actor": request.state.actor,
                    "target": run_id,
                    "details": json.dumps({"approval_status": "published"}),
                },
            )
            return {"run_id": run_id, "status": "published"}

        result, _ = await idempotent(
            db,
            request.state.organization,
            request.state.actor,
            key,
            fingerprint("publish_research", run_id, payload.model_dump()),
            publish,
        )
        return result


@router.post("/mcp")
async def mcp(payload: McpRequest, request: Request):
    result: dict[str, Any]
    if payload.method == "initialize":
        result = {
            "protocolVersion": "2025-03-26",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "investor-financial-tools", "version": "1.0"},
        }
    elif payload.method == "tools/list":
        result = {"tools": TOOLS}
    elif payload.method == "tools/call":
        name = payload.params.get("name")
        arguments = payload.params.get("arguments", {})
        try:
            if name == "generate_research_report":
                clean = ReportArgs.model_validate(arguments).model_dump()
                value = FinancialTools(request).generate_research_report(
                    clean["objective"], clean["findings"]
                )
            else:
                value = await FinancialTools(request).call(name, arguments)
            result = {
                "content": [
                    {"type": "text", "text": json.dumps(value, ensure_ascii=False)}
                ],
                "structuredContent": value,
                "isError": False,
            }
        except Exception as exc:
            logger.error("MCP tool failed type=%s", type(exc).__name__)
            result = {
                "content": [
                    {"type": "text", "text": "Tool failed or input was invalid."}
                ],
                "isError": True,
            }
    elif payload.method == "notifications/initialized":
        return {"jsonrpc": "2.0", "result": {}}
    else:
        return {
            "jsonrpc": "2.0",
            "id": payload.id,
            "error": {"code": -32601, "message": "Method not found"},
        }
    return {"jsonrpc": "2.0", "id": payload.id, "result": result}
