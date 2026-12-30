from fastapi import APIRouter, Depends, Query, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import text

from database.metrics import get_metrics
from database.postgres_sql import session
from rag.corpus import READABLE

router = APIRouter()
templates = Jinja2Templates(directory="templates")


@router.get("/")
async def dashboard(request: Request, db=Depends(session)):
    rows = await get_metrics(
        db, request.state.organization, request.state.actor, request.state.role
    )
    filings = (
        (
            await db.execute(
                text(f"""SELECT f.document_id,f.company,f.fiscal_year,f.period,f.kind,f.reference
        {READABLE} WHERE f.org=:org ORDER BY f.company,f.fiscal_year DESC,f.period LIMIT 500"""),
                dict(org=request.state.organization, actor=request.state.actor),
            )
        )
        .mappings()
        .all()
    )
    bridge = [
        {
            "company": r["company"],
            "year": r["year"],
            **{
                k: (r[k] or "").splitlines() for k in ("risk_factors", "growth_drivers")
            },
        }
        for r in rows
    ]
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context=dict(
            metrics=rows,
            filings=filings,
            bridge=bridge,
            total_companies=len({r["company"] for r in rows}),
            total_reports=len(rows),
        ),
    )


@router.get("/api/metrics")
async def metrics(request: Request, db=Depends(session)):
    return await get_metrics(
        db, request.state.organization, request.state.actor, request.state.role
    )


@router.get("/api/v1/metrics")
async def page(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    before: int | None = Query(None, ge=1, le=2147483647),
    db=Depends(session),
):
    rows = await get_metrics(
        db,
        request.state.organization,
        request.state.actor,
        request.state.role,
        limit + 1,
        before,
    )
    return {
        "items": rows[:limit],
        "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None,
    }
