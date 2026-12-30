"""A review replaces the entire approved snapshot without changing observations."""

import json
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from database.postgres_sql import session
from database.save_metrics import save_metrics
from ingestion.finance import Observation, checks, derived_metrics
from ingestion.jobs import event, fingerprint, lookup, operation
from routes.ingestion import Key
from routes.security import require_role

router = APIRouter()


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    index: int = Field(ge=0)
    currency: Literal["USD", "EUR", "GBP", "INR", "CAD", "AUD", "JPY", "CNY"] | None = (
        None
    )
    corrected_value: str | None = Field(None, pattern=r"^-?\d{1,27}(\.\d{1,8})?$")


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=500)
    selected: list[Decision] = Field(max_length=100)


@router.get("/jobs/{job}/extraction")
async def extraction(request: Request, job: str, db=Depends(session)):
    args = {"o": request.state.organization, "j": job}
    result = (
        (
            await db.execute(
                text("""SELECT j.id,j.state,j.pipeline,j.observations,j.checks,j.review_revision,
        f.company,f.fiscal_year,f.period,f.kind,coalesce(f.active=j.id,false) AS active,
        coalesce((SELECT jsonb_agg(to_jsonb(r)-'org' ORDER BY r.revision)
        FROM reviews r WHERE r.org=j.org AND r.job=j.id),'[]') AS history
        FROM jobs j JOIN filings f USING(org,document_id) WHERE j.org=:o AND j.id=:j
          AND (NOT f.restricted OR EXISTS(SELECT FROM document_acl da WHERE da.org=f.org
            AND da.document_id=f.document_id AND da.actor=:a AND da.permission='read'))"""),
                {**args, "a": request.state.actor},
            )
        )
        .mappings()
        .first()
    )
    if not result:
        raise HTTPException(404, "Unknown job")
    return dict(result)


def resolve(snapshot, review):
    accepted: list[Observation] = []
    seen = set()
    for choice in review.selected:
        if choice.index >= len(snapshot):
            raise HTTPException(422, "Unknown observation")
        item = Observation.model_validate_json(json.dumps(snapshot[choice.index]))
        if choice.index in seen or (
            item.value is not None and any(i.field == item.field for i in accepted)
        ):
            raise HTTPException(422, "Select one candidate per amount")
        seen.add(choice.index)
        if item.value is None:
            if choice.currency or choice.corrected_value:
                raise HTTPException(422, "Narrative cannot be numeric")
        else:
            item = item.model_copy(
                update={
                    "currency": choice.currency or item.currency,
                    "value": Decimal(choice.corrected_value)
                    if choice.corrected_value is not None
                    else item.value,
                }
            )
        accepted.append(item)
    if checks(accepted):
        raise HTTPException(422, "Resolve currency and accounting checks first")
    return accepted


@router.post("/reviews/{job}")
async def review_job(
    request: Request, job: str, review: Review, key: Key, db=Depends(session)
):
    require_role(request, {"owner", "admin", "reviewer"})
    org = request.state.organization
    actor = request.state.actor
    args = dict(o=org, j=job)

    async def apply():
        row = await lookup(db, org, job, actor, True)
        if not row["active"] or row["review_revision"] != review.expected_revision:
            raise HTTPException(409, "Stale extraction or revision")
        snapshot = await db.scalar(
            text("SELECT observations FROM jobs WHERE org=:o AND id=:j"), args
        )
        accepted = resolve(snapshot, review)
        revision = review.expected_revision + 1
        details = {
            "selected": review.model_dump()["selected"],
            "derived": derived_metrics(accepted),
            "approved": [i.model_dump(mode="json") for i in accepted],
        }
        await db.execute(
            text("""INSERT INTO reviews(org,job,revision,actor,reason,decisions)
            VALUES (:o,:j,:r,:a,:reason,CAST(:data AS jsonb))"""),
            {
                **args,
                "r": revision,
                "a": actor,
                "reason": review.reason,
                "data": json.dumps(details),
            },
        )
        await db.execute(
            text("UPDATE jobs SET review_revision=:r WHERE org=:o AND id=:j"),
            {**args, "r": revision},
        )
        if row["period"] == "FY" and row["kind"] != "transcript":
            metrics: dict = {}
            for i in accepted:
                if i.value is not None:
                    metrics[i.field] = f"{i.currency} {i.value:f}"
                else:
                    metrics.setdefault(i.field, []).append(i.raw)
            if metrics.keys() & {
                "revenue",
                "net_income",
                "operating_income",
                "cash_flow",
                "total_assets",
                "total_liabilities",
                "risk_factors",
                "growth_drivers",
            }:
                await save_metrics(
                    db, org, row["company"], row["fiscal_year"], metrics, job, revision
                )
        await event(db, org, job, actor, "reviewed")
        return {"job_id": job, "revision": revision}

    async with db.begin():
        return await operation(
            db, org, actor, key, fingerprint("review", job, review.model_dump()), apply
        )
