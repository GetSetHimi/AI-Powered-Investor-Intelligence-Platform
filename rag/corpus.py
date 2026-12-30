"""PostgreSQL is authoritative for ownership, active revisions and citation text."""

from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from ingestion.jobs import model

Mode = Literal["keyword", "vector", "hybrid", "reranked"]


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    question: str = Field(min_length=1, max_length=4000)
    company: str | None = Field(None, min_length=1, max_length=100)
    year: int | None = Field(None, ge=1000, le=2999)
    document_id: str | None = Field(None, pattern="^[0-9a-f]{64}$")
    kind: Literal["annual", "10-K", "10-Q", "transcript"] | None = None
    period: Literal["FY", "Q1", "Q2", "Q3", "Q4"] | None = None
    mode: Mode | None = None
    top_k: int = Field(5, ge=1, le=12)
    stream: bool = False


@dataclass(frozen=True)
class Scope:
    org: str
    actor: str


@dataclass(frozen=True)
class Chunk:
    document: str
    version: str
    company: str
    year: int
    period: str
    kind: str
    page: int
    ordinal: int
    parent: str
    heading: str
    content: str
    vector: list[float] | None = None

    @property
    def key(self):
        return f"{self.version}-{self.page}-{self.ordinal}"

    @property
    def passage(self):
        return f"{self.company} FY{self.year} {self.period} {self.heading} " + " ".join(
            self.content.split()
        )


# Active, successful filings are visible to organization members unless restricted.
READABLE = """FROM filings f JOIN jobs j ON j.org=f.org AND j.document_id=f.document_id
    AND j.id=f.active AND j.state='succeeded'
    AND (NOT f.restricted OR EXISTS(
      SELECT 1 FROM document_acl da WHERE da.org=f.org AND da.document_id=f.document_id
        AND da.actor=:actor AND da.permission='read'))"""
FILTERS = {
    "company": "lower(f.company)",
    "year": "f.fiscal_year",
    "period": "f.period",
    "kind": "f.kind",
    "document_id": "f.document_id",
}


async def load(sessions, cfg, scope, query, mode):
    args = {"org": scope.org, "actor": scope.actor, "limit": cfg.max_candidates + 1}
    predicates = ["f.org=:org"]
    for name, column in FILTERS.items():
        value = getattr(query, name)
        if value is not None:
            args[name] = value.lower() if name == "company" else value
            predicates.append(f"{column}=:{name}")
    dense = mode != "keyword"
    vec = "e.vector" if dense and cfg.search_provider == "postgres" else "NULL"
    join = ""
    if vec != "NULL":
        join = (
            "JOIN embeddings e ON e.org=c.org AND e.model=c.model AND e.digest=c.digest"
        )
    sql = f"""SELECT f.document_id,j.id,f.company,f.fiscal_year,f.period,f.kind,c.page,c.ordinal,c.parent,c.heading,c.content,{vec},c.model
       {READABLE} JOIN chunks c ON c.org=j.org AND c.job=j.id {join}
       WHERE {" AND ".join(predicates)} ORDER BY j.id,c.page,c.ordinal LIMIT :limit"""
    async with sessions() as db:
        rows = (await db.execute(text(sql), args)).all()
    if len(rows) > cfg.max_candidates:
        raise HTTPException(422, "Narrow the search by company, year or document.")
    if dense and rows:
        expected = model(cfg)
        if expected.startswith("lexical-") or any(row[-1] != expected for row in rows):
            raise HTTPException(
                409,
                "Reindex these filings with the configured dense model or use keyword mode.",
            )
    return [Chunk(*row[:-1]) for row in rows]


async def recheck(sessions, scope, versions):
    if not versions:
        return
    async with sessions() as db:
        found = dict(
            (
                await db.execute(
                    text(
                        f"SELECT j.id,j.review_revision {READABLE} WHERE f.org=:org AND j.id=ANY(:ids)"
                    ),
                    dict(org=scope.org, actor=scope.actor, ids=list(versions)),
                )
            ).all()
        )
    if found != versions:
        raise HTTPException(409, "Evidence changed. Repeat the query.")


async def page_context(sessions, scope, keys):
    """Expand only authorized page parents, including reviewed or raw row provenance."""
    if not keys:
        return {}
    args = dict(
        org=scope.org,
        actor=scope.actor,
        versions=list({v for v, _ in keys}),
        pages=list({n for _, n in keys}),
    )
    async with sessions() as db:
        result = await db.execute(
            text(f"""SELECT j.id,p.page,left(p.layout->>'text',600),p.layout->>'method',
          j.review_revision, (SELECT jsonb_agg(x) FROM jsonb_array_elements(
            CASE WHEN j.review_revision>0 THEN r.decisions->'approved' ELSE j.observations END
          ) x WHERE (x->>'page')::int=p.page) AS facts
          {READABLE} JOIN pages p ON p.org=j.org AND p.job=j.id
          LEFT JOIN reviews r ON r.org=j.org AND r.job=j.id AND r.revision=j.review_revision
          WHERE f.org=:org AND j.id=ANY(:versions) AND p.page=ANY(:pages)"""),
            args,
        )
        return {
            (v, n): dict(header=h, method=m, revision=rev, facts=facts or [])
            for v, n, h, m, rev, facts in result
            if (v, n) in keys
        }
