"""Membership and document ACL administration."""

import json
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from database.postgres_sql import session
from ingestion.jobs import fingerprint, operation
from routes.ingestion import Key
from routes.security import require_role

router = APIRouter()
ORG = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
ACTOR = re.compile(r"^[^\x00-\x1f]{1,128}$")


class MemberCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    actor: str = Field(min_length=1, max_length=128)
    role: Literal["admin", "analyst", "reviewer", "reader"]


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["admin", "analyst", "reviewer", "reader"]
    active: bool = True


class AccessPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    restricted: bool
    readers: list[str] = Field(max_length=200)


def admin(request, org):
    if org != request.state.organization:
        raise HTTPException(404, "Organization not found")
    require_role(request, {"owner", "admin"})


@router.get("/organizations/{org}/members")
async def list_members(org: str, request: Request, db=Depends(session)):
    admin(request, org)
    result = await db.execute(
        text(
            "SELECT actor,role,active,created,updated FROM memberships WHERE org=:org ORDER BY actor"
        ),
        {"org": org},
    )
    return result.mappings().all()


@router.post("/organizations/{org}/members", status_code=201)
async def add_member(
    org: str, payload: MemberCreate, request: Request, key: Key, db=Depends(session)
):
    admin(request, org)
    if not ACTOR.fullmatch(payload.actor):
        raise HTTPException(422, "Invalid actor identifier")
    if payload.role == "admin" and request.state.role != "owner":
        raise HTTPException(403, "Only an owner can grant admin role")

    async def apply():
        exists = await db.scalar(
            text("SELECT 1 FROM memberships WHERE org=:org AND actor=:actor"),
            {"org": org, "actor": payload.actor},
        )
        if exists:
            raise HTTPException(409, "Membership already exists")
        await db.execute(
            text("INSERT INTO memberships(org,actor,role) VALUES (:org,:actor,:role)"),
            {"org": org, "actor": payload.actor, "role": payload.role},
        )
        await db.execute(
            text(
                "INSERT INTO tenant_events(org,actor,action,target,details) VALUES (:org,:actor,'member_added',:target,CAST(:details AS jsonb))"
            ),
            {
                "org": org,
                "actor": request.state.actor,
                "target": payload.actor,
                "details": json.dumps({"role": payload.role}),
            },
        )
        return {
            "organization": org,
            "actor": payload.actor,
            "role": payload.role,
            "active": True,
        }

    async with db.begin():
        return await operation(
            db,
            org,
            request.state.actor,
            key,
            fingerprint("member_add", org, payload.model_dump()),
            apply,
        )


@router.put("/organizations/{org}/members/{actor}")
async def update_member(
    org: str,
    actor: str,
    payload: MemberUpdate,
    request: Request,
    key: Key,
    db=Depends(session),
):
    admin(request, org)
    if payload.role == "admin" and request.state.role != "owner":
        raise HTTPException(403, "Only an owner can grant admin role")

    async def apply():
        result = await db.execute(
            text(
                "SELECT role,active FROM memberships WHERE org=:org AND actor=:actor FOR UPDATE"
            ),
            {"org": org, "actor": actor},
        )
        previous = result.first()
        if not previous:
            raise HTTPException(404, "Membership not found")
        if previous.role == "owner" and (payload.role != "admin" or not payload.active):
            owners = await db.scalar(
                text(
                    "SELECT count(*) FROM memberships WHERE org=:org AND role='owner' AND active"
                ),
                {"org": org},
            )
            if owners <= 1:
                raise HTTPException(409, "Cannot disable or demote the last owner")
        await db.execute(
            text(
                "UPDATE memberships SET role=:role,active=:active,updated=now() WHERE org=:org AND actor=:actor"
            ),
            {
                "org": org,
                "actor": actor,
                "role": payload.role,
                "active": payload.active,
            },
        )
        if not payload.active:
            await db.execute(
                text("DELETE FROM document_acl WHERE org=:org AND actor=:actor"),
                {"org": org, "actor": actor},
            )
        await db.execute(
            text(
                "INSERT INTO tenant_events(org,actor,action,target,details) VALUES (:org,:actor,'member_updated',:target,CAST(:details AS jsonb))"
            ),
            {
                "org": org,
                "actor": request.state.actor,
                "target": actor,
                "details": json.dumps(payload.model_dump()),
            },
        )
        return {"organization": org, "actor": actor, **payload.model_dump()}

    async with db.begin():
        return await operation(
            db,
            org,
            request.state.actor,
            key,
            fingerprint("member_update", org, actor, payload.model_dump()),
            apply,
        )


@router.put("/documents/{document}/access")
async def set_document_access(
    document: str,
    payload: AccessPolicy,
    request: Request,
    key: Key,
    db=Depends(session),
):
    require_role(request, {"owner", "admin"})
    if not payload.restricted and payload.readers:
        raise HTTPException(422, "Readers are only used for restricted documents")
    org = request.state.organization

    async def apply():
        found = await db.scalar(
            text(
                "SELECT 1 FROM filings WHERE org=:org AND document_id=:doc FOR UPDATE"
            ),
            {"org": org, "doc": document},
        )
        if not found:
            raise HTTPException(404, "Document not found")
        readers = set(payload.readers)
        if any(not ACTOR.fullmatch(actor) for actor in readers):
            raise HTTPException(422, "Invalid actor identifier")
        if readers:
            count = await db.scalar(
                text(
                    "SELECT count(*) FROM memberships WHERE org=:org AND actor=ANY(:actors) AND active"
                ),
                {"org": org, "actors": list(readers)},
            )
            if count != len(readers):
                raise HTTPException(422, "Every reader must be an active member")
        await db.execute(
            text(
                "UPDATE filings SET restricted=:restricted WHERE org=:org AND document_id=:doc"
            ),
            {"org": org, "doc": document, "restricted": payload.restricted},
        )
        await db.execute(
            text("DELETE FROM document_acl WHERE org=:org AND document_id=:doc"),
            {"org": org, "doc": document},
        )
        for actor in sorted(readers):
            await db.execute(
                text(
                    "INSERT INTO document_acl(org,document_id,actor,permission,granted_by) VALUES (:org,:doc,:actor,'read',:by)"
                ),
                {
                    "org": org,
                    "doc": document,
                    "actor": actor,
                    "by": request.state.actor,
                },
            )
        await db.execute(
            text(
                "INSERT INTO tenant_events(org,actor,action,target,details) VALUES (:org,:actor,'document_access_changed',:target,CAST(:details AS jsonb))"
            ),
            {
                "org": org,
                "actor": request.state.actor,
                "target": document,
                "details": json.dumps(payload.model_dump()),
            },
        )
        return {"document_id": document, **payload.model_dump()}

    async with db.begin():
        return await operation(
            db,
            org,
            request.state.actor,
            key,
            fingerprint("document_access", org, document, payload.model_dump()),
            apply,
        )


@router.get("/organizations/{org}/events")
async def tenant_events(org: str, request: Request, db=Depends(session)):
    admin(request, org)
    result = await db.execute(
        text(
            "SELECT id,actor,action,target,details,created FROM tenant_events WHERE org=:org ORDER BY id DESC LIMIT 100"
        ),
        {"org": org},
    )
    return result.mappings().all()
