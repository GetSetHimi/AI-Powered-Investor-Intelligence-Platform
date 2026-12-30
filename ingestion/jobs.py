"""Transaction boundaries belong to callers. Every lookup includes organization."""

import hashlib
import json
import os

from fastapi import HTTPException
from sqlalchemy import text


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(*values) -> str:
    return digest(json.dumps(values, sort_keys=True, separators=(",", ":")).encode())


def model(cfg):
    if cfg.enable_azure:
        return (
            "azure:"
            + os.environ["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"]
            + ":"
            + cfg.embedding_revision
        )
    if cfg.model_dir:
        from rag.models import DENSE_ID

        return DENSE_ID
    return "lexical-hash-512-v1"


def pipeline(cfg):
    return fingerprint("layout-3", model(cfg), cfg.vision_deployment)


async def event(db, org, job, actor, action):
    await db.execute(
        text("INSERT INTO job_events(org,job,actor,event) VALUES (:o,:j,:a,:e)"),
        dict(o=org, j=job, a=actor, e=action),
    )


async def operation(db, org, actor, key, payload, action):
    params = dict(o=org, a=actor, k=key)
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))"),
        {"scope": fingerprint(org, actor, key)},
    )
    existing = (
        await db.execute(
            text(
                "SELECT payload,result FROM operation_keys WHERE org=:o AND actor=:a AND key=:k"
            ),
            params,
        )
    ).first()
    if existing:
        if existing.payload != payload:
            raise HTTPException(409, "Idempotency key already used")
        return existing.result
    result = await action()
    await db.execute(
        text("INSERT INTO operation_keys VALUES (:o,:a,:k,:p,CAST(:r AS jsonb))"),
        {**params, "p": payload, "r": json.dumps(result)},
    )
    return result


async def capacity(db, cfg, org):
    params = {"o": org}
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:o,1))"), params
    )
    count = await db.scalar(
        text(
            "SELECT count(*) FROM jobs WHERE org=:o AND state IN ('queued','retry','running')"
        ),
        params,
    )
    if count >= cfg.queue_limit:
        raise HTTPException(429, "Ingestion capacity reached")


async def enqueue(
    db, cfg, org, actor, key, data, company, year, kind, period, reference
):
    doc = fingerprint(org, company.casefold(), year, kind, period, reference)
    sha = digest(data)
    revision = pipeline(cfg)
    job = fingerprint(doc, sha, revision)
    params = dict(
        o=org,
        d=doc,
        j=job,
        h=sha,
        p=revision,
        c=company,
        y=year,
        k=kind,
        t=period,
        r=reference,
        a=actor,
    )

    async def submit():
        result = dict(
            document_id=doc,
            version_id=job,
            job_id=job,
            status_url="/api/v1/jobs/" + job,
        )
        await db.execute(
            text("""INSERT INTO filings(org,document_id,company,fiscal_year,kind,period,reference)
            VALUES (:o,:d,:c,:y,:k,:t,:r) ON CONFLICT DO NOTHING"""),
            params,
        )
        generation = await db.scalar(
            text(
                "SELECT generation FROM filings WHERE org=:o AND document_id=:d FOR UPDATE"
            ),
            params,
        )
        if await db.scalar(text("SELECT 1 FROM jobs WHERE org=:o AND id=:j"), params):
            return result
        await capacity(db, cfg, org)
        await db.execute(
            text(
                "INSERT INTO sources(org,digest,data) VALUES (:o,:h,:b) ON CONFLICT DO NOTHING"
            ),
            {**params, "b": data},
        )
        await db.execute(
            text("""INSERT INTO jobs(org,id,document_id,digest,pipeline,actor,base_generation)
            VALUES (:o,:j,:d,:h,:p,:a,:g)"""),
            {**params, "g": generation},
        )
        await event(db, org, job, actor, "queued")
        return result

    return await operation(
        db, org, actor, key or job, fingerprint("upload", doc, sha), submit
    )


async def lookup(db, org, job, actor, lock=False):
    query = """SELECT j.id AS job_id,j.document_id,j.digest,j.pipeline,j.state,j.progress,j.attempts,j.error_code,
        j.created,j.review_revision,f.company,f.fiscal_year,f.kind,f.period,f.reference,
        coalesce(f.active=j.id,false) AS active,f.generation,j.base_generation
        FROM jobs j JOIN filings f USING(org,document_id) WHERE j.org=:o AND j.id=:j
        AND (NOT f.restricted OR EXISTS(SELECT FROM document_acl da WHERE da.org=f.org
          AND da.document_id=f.document_id AND da.actor=:a AND da.permission='read'))"""
    row = (
        (
            await db.execute(
                text(query + (" FOR UPDATE OF f,j" if lock else "")),
                dict(o=org, j=job, a=actor),
            )
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404, "Job not found")
    return dict(row)


async def control(db, cfg, org, actor, job, action, key):

    async def change():
        row = await lookup(db, org, job, actor, True)
        if action == "cancel" and row["state"] in ("queued", "running", "retry"):
            state = "cancelled"
        elif action == "replay" and row["state"] in ("cancelled", "dead", "conflict"):
            await capacity(db, cfg, org)
            state = "queued"
        else:
            raise HTTPException(409, "Invalid state transition")
        await db.execute(
            text("""UPDATE jobs SET state=:s,lease=NULL,fence=fence+1,
            base_generation=:g,attempts=CASE WHEN :s='queued' THEN 0 ELSE attempts END,
            progress=0,error_code=NULL,available=now() WHERE org=:o AND id=:j"""),
            dict(s=state, o=org, j=job, g=row["generation"]),
        )
        await event(db, org, job, actor, action)
        return {"job_id": job, "state": state}

    return await operation(db, org, actor, key, fingerprint(action, job), change)
