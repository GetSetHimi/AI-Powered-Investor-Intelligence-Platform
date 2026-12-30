import re
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from sqlalchemy import text

from database.postgres_sql import session
from ingestion.ingest_documents import parse_company_year
from ingestion.jobs import control, enqueue, lookup
from rag.corpus import READABLE
from routes.security import require_role

router = APIRouter()
Key = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$"),
]


@router.post("/documents", status_code=202)
@router.post("/upload", status_code=202)
async def upload_document(
    request: Request,
    file: UploadFile,
    key: Annotated[
        str | None, Header(alias="Idempotency-Key", max_length=128, pattern=r"^[!-~]+$")
    ] = None,
    company: Annotated[str | None, Form(max_length=100)] = None,
    fiscal_year: Annotated[int | None, Form(ge=1000, le=2999)] = None,
    kind: Annotated[Literal["annual", "10-K", "10-Q", "transcript"], Form()] = "annual",
    period: Annotated[Literal["FY", "Q1", "Q2", "Q3", "Q4"], Form()] = "FY",
    reference: Annotated[str, Form(pattern=r"^[\w.-]{0,80}$")] = "",
    db=Depends(session),
):
    require_role(request, {"owner", "admin", "analyst"})
    cfg = request.app.state.cfg
    name = file.filename or ""
    if not re.fullmatch(r"[\w &.'()-]{1,104}\.pdf", name, re.I) or ".." in name:
        raise HTTPException(422, "Invalid PDF filename")
    if company is None and fiscal_year is None:
        try:
            company, year = parse_company_year(Path(name))
            fiscal_year = int(year)
        except ValueError as exc:
            raise HTTPException(
                422, "Provide company and fiscal_year or use YYYY_Company.pdf"
            ) from exc
    if (
        not company
        or not fiscal_year
        or not re.fullmatch(r"[\w &.'()-]{1,100}", company.strip())
    ):
        raise HTTPException(422, "Invalid filing metadata")
    if (kind == "10-Q" and period == "FY") or (
        kind in ("annual", "10-K") and period != "FY"
    ):
        raise HTTPException(422, "Period incompatible with filing type")
    if file.size is None or file.size > cfg.max_upload_bytes:
        raise HTTPException(413, "File too large")
    data = await file.read()
    if (
        file.content_type != "application/pdf"
        or not re.match(rb"%PDF-\d\.\d", data)
        or b"%%EOF" not in data[-1024:]
    ):
        raise HTTPException(415, "PDF required")
    async with db.begin():
        result = await enqueue(
            db,
            cfg,
            request.state.organization,
            request.state.actor,
            key,
            data,
            company.strip(),
            fiscal_year,
            kind,
            period,
            reference,
        )
    return {**result, "message": "Accepted", "file_name": name}


@router.get("/jobs/{job}")
async def status(request: Request, job: str, db=Depends(session)):
    return await lookup(db, request.state.organization, job, request.state.actor)


@router.get("/documents/{document}/versions")
async def versions(request: Request, document: str, db=Depends(session)):
    return (
        (
            await db.execute(
                text("""SELECT j.id,j.created,j.state,j.digest,j.pipeline,coalesce(f.active=j.id,false) AS active
      FROM jobs j JOIN filings f USING(org,document_id) WHERE f.org=:org AND f.document_id=:document
        AND (NOT f.restricted OR EXISTS(SELECT FROM document_acl da WHERE da.org=f.org
          AND da.document_id=f.document_id AND da.actor=:actor AND da.permission='read'))
      ORDER BY j.created DESC"""),
                dict(
                    org=request.state.organization,
                    actor=request.state.actor,
                    document=document,
                ),
            )
        )
        .mappings()
        .all()
    )


@router.get("/jobs/{job}/pages/{page}")
async def page_data(request: Request, job: str, page: int, db=Depends(session)):
    result = await db.scalar(
        text(
            f"SELECT p.layout {READABLE} JOIN pages p ON p.org=j.org AND p.job=j.id WHERE f.org=:org AND j.id=:job AND p.page=:page"
        ),
        dict(
            org=request.state.organization,
            actor=request.state.actor,
            job=job,
            page=page,
        ),
    )
    if result is None:
        raise HTTPException(404, "Page not found")
    return result


@router.post("/jobs/{job}/{action}")
async def transition(
    request: Request,
    job: str,
    action: Literal["cancel", "replay"],
    key: Key,
    db=Depends(session),
):
    require_role(request, {"owner", "admin", "analyst"})
    async with db.begin():
        return await control(
            db,
            request.app.state.cfg,
            request.state.organization,
            request.state.actor,
            job,
            action,
            key,
        )


@router.get("/jobs")
async def list_jobs(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    db=Depends(session),
):
    result = await db.execute(
        text("""SELECT j.id AS job_id,j.document_id,j.created,j.state,j.progress,j.error_code,
      j.review_revision,f.company,f.fiscal_year,f.period,f.kind,COALESCE(f.active=j.id,false) AS active
      FROM jobs j JOIN filings f USING(org,document_id) WHERE f.org=:org
        AND (NOT f.restricted OR EXISTS(SELECT FROM document_acl da WHERE da.org=f.org
          AND da.document_id=f.document_id AND da.actor=:actor AND da.permission='read'))
      ORDER BY j.created DESC,j.id LIMIT :limit OFFSET :offset"""),
        dict(
            org=request.state.organization,
            actor=request.state.actor,
            limit=limit,
            offset=offset,
        ),
    )
    return result.mappings().all()


@router.get("/jobs/{job}/events")
async def history(request: Request, job: str, db=Depends(session)):
    result = await db.execute(
        text("""SELECT ev.seq,ev.actor,ev.event,ev.recorded FROM job_events ev
              JOIN jobs j ON j.org=ev.org AND j.id=ev.job JOIN filings f USING(org,document_id)
              WHERE f.org=:org AND j.id=:job AND (NOT f.restricted OR EXISTS(
                SELECT FROM document_acl da WHERE da.org=f.org AND da.document_id=f.document_id
                  AND da.actor=:actor AND da.permission='read')) ORDER BY ev.seq"""),
        dict(org=request.state.organization, actor=request.state.actor, job=job),
    )
    return result.mappings().all()
