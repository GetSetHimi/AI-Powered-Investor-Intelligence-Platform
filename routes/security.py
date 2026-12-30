import asyncio
import base64
import binascii
import logging
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass

import jwt
from fastapi import Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from config.runtime import Settings


def error(request: Request, status: int, message: str):
    return JSONResponse(
        {
            "code": f"http_{status}",
            "message": message,
            "request_id": request.state.request_id,
        },
        status,
    )


@dataclass(frozen=True)
class Principal:
    actor: str
    organization: str


def authenticate(header: str, cfg: Settings) -> Principal | None:
    scheme, _, token = header.partition(" ")
    basic = scheme.lower() == "basic"
    try:
        if scheme.lower() == "basic":
            if cfg.environment != "local":
                return None
            login, _, token = (
                base64.b64decode(token, validate=True).decode("ascii").partition(":")
            )
            if login != cfg.operator:
                return None
        elif scheme.lower() != "bearer":
            return None
        claims = jwt.decode(
            token,
            cfg.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer="investor",
            audience="investor-api",
            options={"require": ["sub", "exp", "iat", "org"]},
        )
        actor, organization = claims["sub"], claims["org"]
        if (
            isinstance(actor, str)
            and isinstance(organization, str)
            and len(actor) <= 128
            and len(organization) <= 64
            and actor
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", organization)
            and not any(ord(char) < 32 for char in actor)
            and (
                (cfg.multi_tenant and not basic)
                or (organization == cfg.organization and actor == cfg.operator)
            )
        ):
            return Principal(actor, organization)
    except (jwt.InvalidTokenError, ValueError, binascii.Error, TypeError):
        return None
    return None


def identity(header: str, cfg: Settings) -> str | None:
    principal = authenticate(header, cfg)
    if (
        principal
        and principal.organization == cfg.organization
        and principal.actor == cfg.operator
    ):
        return principal.actor
    return None


async def member_role(request: Request, org: str, actor: str) -> str | None:
    async with request.app.state.sessions() as db:
        return await db.scalar(
            text(
                "SELECT role FROM memberships WHERE org=:org AND actor=:actor AND active"
            ),
            {"org": org, "actor": actor},
        )


def require_role(request: Request, allowed: set[str]):
    if request.state.role not in allowed:
        from fastapi import HTTPException

        raise HTTPException(403, "Role does not allow this action")


class Boundary:
    """One operator per deployment. Authenticate before parsing multipart data."""

    def __init__(self, app: ASGIApp):
        self.app = app
        self.calls: dict[tuple[str, str], deque[float]] = {}
        self.bodies = asyncio.Semaphore(4)

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def tracked(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.dispatch(scope, receive, tracked)
        except Exception as exc:
            if started:
                raise
            request = Request(scope)
            logging.getLogger(__name__).error(
                "Request failed request_id=%s type=%s",
                request.state.request_id,
                type(exc).__name__,
            )
            response = error(request, 500, "Internal error")
            response.headers["X-Request-ID"] = request.state.request_id
            await response(scope, receive, send)

    async def dispatch(self, scope: Scope, receive: Receive, send: Send):
        request = Request(scope)
        request.state.request_id = uuid.uuid4().hex

        async def respond(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).extend(
                    [
                        (b"x-request-id", request.state.request_id.encode()),
                        (b"cache-control", b"no-store"),
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                    ]
                )
            await send(message)

        async def reject(status, message, **headers):
            response = error(request, status, message)
            response.headers.update(headers)
            await response(scope, receive, respond)

        if scope["path"] in {"/health", "/live", "/ready", "/metrics"}:
            return await self.app(scope, receive, respond)
        cfg = request.app.state.cfg
        principal = authenticate(request.headers.get("authorization", ""), cfg)
        if not principal:
            return await reject(
                401,
                "Authentication required",
                **{"WWW-Authenticate": "Bearer"},
            )
        request.state.actor = principal.actor
        request.state.organization = principal.organization
        try:
            role = (
                await member_role(request, principal.organization, principal.actor)
                if cfg.multi_tenant
                else "owner"
            )
        except SQLAlchemyError:
            return await reject(503, "Access control unavailable")
        if not role:
            return await reject(401, "Active organization membership required")
        request.state.role = role
        now = time.monotonic()
        bucket_key = (principal.organization, principal.actor)
        bucket = self.calls.setdefault(bucket_key, deque())
        while bucket and bucket[0] <= now - 60:
            bucket.popleft()
        if len(bucket) >= cfg.requests_per_minute:
            return await reject(429, "Request limit reached", **{"Retry-After": "60"})
        bucket.append(now)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if (
                request.headers["authorization"].lower().startswith("basic ")
                and request.headers.get("x-investor-request") != "1"
            ):
                return await reject(403, "Missing browser request header")
            limit = (
                cfg.max_upload_bytes + 16384
                if scope["path"].endswith(("/upload", "/documents"))
                else 32768
            )
            length = request.headers.get("content-length", "")
            if not length.isascii() or not length.isdigit() or len(length) > 12:
                return await reject(411, "Content-Length required")
            if int(length) > limit:
                return await reject(413, "Body too large")
            # Check actual bytes too, before Starlette creates multipart spools.
            if self.bodies.locked():
                return await reject(
                    429, "Too many active requests", **{"Retry-After": "5"}
                )
            async with self.bodies:
                body = bytearray()
                try:
                    async with asyncio.timeout(cfg.timeout_seconds):
                        while True:
                            event = await receive()
                            if event["type"] == "http.disconnect":
                                return
                            body.extend(event["body"])
                            if len(body) > limit:
                                return await reject(413, "Body too large")
                            if not event.get("more_body"):
                                break
                except TimeoutError:
                    return await reject(408, "Body read timed out")
                if len(body) != int(length):
                    return await reject(400, "Invalid body length")
                sent = False

                async def replay():
                    nonlocal sent
                    if sent:
                        return await receive()
                    sent = True
                    return {
                        "type": "http.request",
                        "body": bytes(body),
                        "more_body": False,
                    }

                return await self.app(scope, replay, respond)
        return await self.app(scope, receive, respond)
