"""Read-only financial tools shared by the graph and MCP-compatible API."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text

from rag.corpus import ChatRequest, Scope, recheck
from routes.chat import answer as chat_answer
from routes.security import member_role

FIELDS = (
    "revenue",
    "net_income",
    "operating_income",
    "cash_flow",
    "total_assets",
    "total_liabilities",
)
NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
Metric = Literal[
    "revenue",
    "net_income",
    "operating_income",
    "cash_flow",
    "total_assets",
    "total_liabilities",
]


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SearchArgs(ToolArgs):
    question: str = Field(min_length=1, max_length=4000)
    company: str | None = Field(None, max_length=100)
    year: int | None = Field(None, ge=1000, le=2999)
    mode: Literal["keyword", "vector", "hybrid", "reranked"] | None = None


class FinancialArgs(ToolArgs):
    company: str = Field(min_length=1, max_length=100)
    year: int = Field(ge=1000, le=2999)


class CompareArgs(ToolArgs):
    companies: list[str] = Field(min_length=2, max_length=6)
    year: int = Field(ge=1000, le=2999)
    metric: Metric = "revenue"


class RatioArgs(FinancialArgs):
    pass


class TrendArgs(ToolArgs):
    company: str = Field(min_length=1, max_length=100)
    metric: Metric
    years: list[int] = Field(min_length=2, max_length=6)


class VerifyArgs(FinancialArgs):
    claim: str = Field(min_length=1, max_length=4000)


class ReportArgs(ToolArgs):
    objective: str = Field(min_length=1, max_length=4000)
    findings: list["ReportFinding"] = Field(max_length=6)


class ReportCitation(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    document_id: str | None = None
    version_id: str = Field(min_length=1, max_length=128)
    page: int = Field(ge=1, le=100_000)
    quote: str | None = Field(None, max_length=2000)
    url: str | None = Field(None, max_length=500)


class ReportFinding(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    tool: str = Field(min_length=1, max_length=100)
    summary: str = Field(min_length=1, max_length=8000)
    citations: list[ReportCitation] = Field(default_factory=list, max_length=20)


def amount(value):
    if value is None:
        return None, None
    currency = value[:3] if re.match(r"^[A-Z]{3}\s", value) else None
    match = NUMBER.search(value)
    if not match:
        return None, currency
    try:
        return Decimal(match.group().replace(",", "")), currency
    except InvalidOperation:
        return None, currency


class FinancialTools:
    def __init__(self, request):
        self.request = request
        self.state = request.app.state
        self.scope = Scope(request.state.organization, request.state.actor)

    async def search_financial_documents(
        self, question, company=None, year=None, mode=None
    ):
        payload = ChatRequest(
            question=question,
            company=company,
            year=year,
            mode=mode,
            top_k=5,
        )
        result, versions = await asyncio.wait_for(
            chat_answer(payload, self.request, self.scope),
            timeout=min(6, self.state.cfg.timeout_seconds),
        )
        await recheck(self.state.sessions, self.scope, versions)
        return result.model_dump(mode="json")

    async def get_company_financials(self, company, year):
        async with self.state.sessions() as db:
            row = (
                (
                    await db.execute(
                        text("""SELECT m.company,m.year,m.revenue,m.net_income,m.operating_income,
                        m.cash_flow,m.total_assets,m.total_liabilities,m.source_job,m.source_revision,
                        COALESCE((SELECT jsonb_agg(jsonb_build_object('field',x->>'field','page',x->>'page','quote',x->>'quote'))
                          FROM reviews r CROSS JOIN LATERAL jsonb_array_elements(r.decisions->'approved') x
                          WHERE r.org=m.organization AND r.job=m.source_job AND r.revision=m.source_revision
                            AND x->>'field' = ANY(ARRAY['revenue','net_income','operating_income','cash_flow','total_assets','total_liabilities'])), '[]'::jsonb) AS source_evidence
                      FROM financial_metrics m
                      WHERE m.organization=:org AND lower(m.company)=lower(:company) AND m.year=:year
                        AND ((m.source_job IS NULL AND :role IN ('owner','admin')) OR EXISTS(
                          SELECT FROM filings f JOIN jobs j ON j.org=f.org AND j.id=f.active
                          WHERE f.org=m.organization AND j.id=m.source_job
                            AND j.review_revision=m.source_revision
                            AND (NOT f.restricted OR EXISTS(SELECT FROM document_acl da
                              WHERE da.org=f.org AND da.document_id=f.document_id
                                AND da.actor=:actor AND da.permission='read'))))
                      ORDER BY m.created_at DESC NULLS LAST,m.id DESC LIMIT 1"""),
                        dict(
                            org=self.scope.org,
                            actor=self.scope.actor,
                            role=self.request.state.role,
                            company=company,
                            year=str(year),
                        ),
                    )
                )
                .mappings()
                .first()
            )
        if not row:
            return {"company": company, "year": year, "found": False, "metrics": {}}
        return {
            "company": row["company"],
            "year": int(row["year"]),
            "found": True,
            "metrics": {key: row[key] for key in FIELDS if row[key] is not None},
            "source": {
                "version_id": row["source_job"],
                "review_revision": row["source_revision"],
                "evidence": row["source_evidence"],
            },
        }

    async def compare_companies(self, companies, year, metric="revenue"):
        if metric not in FIELDS:
            raise HTTPException(422, "Unsupported comparison metric")
        rows = [
            await self.get_company_financials(company, year) for company in companies
        ]
        currencies = {amount(row["metrics"].get(metric, ""))[1] for row in rows}
        values = [amount(row["metrics"].get(metric, ""))[0] for row in rows]
        comparable = (
            len(currencies) == 1
            and None not in currencies
            and all(v is not None for v in values)
        )
        return {
            "metric": metric,
            "year": year,
            "companies": rows,
            "difference": str(max(values) - min(values)) if comparable else None,
            "arithmetic_performed": comparable,
        }

    async def calculate_financial_ratios(self, company, year):
        row = await self.get_company_financials(company, year)
        metrics = row["metrics"]
        revenue, revenue_currency = amount(metrics.get("revenue"))
        operating, operating_currency = amount(metrics.get("operating_income"))
        net, net_currency = amount(metrics.get("net_income"))
        liabilities, liabilities_currency = amount(metrics.get("total_liabilities"))
        assets, assets_currency = amount(metrics.get("total_assets"))

        def percent(numerator, denominator, left_currency, right_currency):
            if (
                numerator is None
                or denominator in (None, Decimal(0))
                or (left_currency != right_currency)
            ):
                return None
            return str((numerator / denominator * 100).quantize(Decimal("0.01")))

        return {
            "company": company,
            "year": year,
            "operating_margin_percent": percent(
                operating, revenue, operating_currency, revenue_currency
            ),
            "net_margin_percent": percent(net, revenue, net_currency, revenue_currency),
            "liabilities_to_assets_percent": percent(
                liabilities, assets, liabilities_currency, assets_currency
            ),
            "source": row.get("source"),
        }

    async def analyze_financial_trends(self, company, metric, years):
        if metric not in FIELDS or not 2 <= len(years) <= 6:
            raise HTTPException(422, "Unsupported trend request")
        rows = [
            await self.get_company_financials(company, year)
            for year in sorted(set(years))
        ]
        points = [
            {"year": row["year"], "value": row["metrics"].get(metric)} for row in rows
        ]
        parsed = [amount(point["value"]) for point in points]
        changes = []
        for left, right in zip(parsed, parsed[1:], strict=False):
            a, ca = left
            b, cb = right
            changes.append(
                str(((b - a) / abs(a) * 100).quantize(Decimal("0.01")))
                if a not in (None, Decimal(0))
                and b is not None
                and (not ca or not cb or ca == cb)
                else None
            )
        return {
            "company": company,
            "metric": metric,
            "points": points,
            "growth_percent": changes,
            "sources": [row.get("source") for row in rows],
        }

    async def verify_financial_claim(self, claim, company, year):
        result = await self.search_financial_documents(claim, company, year)
        return {
            "claim": claim,
            "evidence_found": not result["abstained"],
            "answer": result["answer"],
            "citations": result["citations"],
            "evidence": result["evidence"],
        }

    def generate_research_report(self, objective, findings):
        sections = ["# Financial research draft", "", f"**Objective:** {objective}", ""]
        references = []
        for index, item in enumerate(findings, 1):
            sections.extend(
                [f"## Finding {index}: {item['tool']}", "", item["summary"], ""]
            )
            for citation in item.get("citations", []):
                references.append(citation)
            result = item.get("result", {})
            sourced = [result]
            sourced.extend(result.get("companies", []))
            sourced.extend({"source": source} for source in result.get("sources", []))
            for candidate in sourced:
                if isinstance(candidate.get("source"), dict):
                    source = candidate["source"]
                    for fact in source.get("evidence", []):
                        references.append(
                            {
                                "document_id": source.get("version_id"),
                                "version_id": source.get("version_id"),
                                "page": fact.get("page"),
                                "quote": fact.get("quote"),
                            }
                        )
        sections.append("## Sources")
        if references:
            unique: dict[tuple[object, object, object], dict[str, Any]] = {}
            for citation in references:
                if (
                    not isinstance(citation, dict)
                    or not citation.get("page")
                    or not citation.get("version_id")
                ):
                    continue
                identity = (
                    citation.get("version_id"),
                    citation.get("page"),
                    citation.get("quote"),
                )
                unique.setdefault(identity, citation)
            references = list(unique.values())
            for i, citation in enumerate(references, 1):
                page_url = citation.get("url") or (
                    f"/api/v1/jobs/{citation['version_id']}/pages/{citation['page']}"
                )
                sections.append(
                    f"- [{i}] [{citation.get('document_id', citation.get('version_id'))} · page {citation['page']}]({page_url}) · version `{citation['version_id']}`"
                )
        else:
            sections.append(
                "No page-level document citations were available for these structured results."
            )
        return {"markdown": "\n".join(sections), "citations": references}

    async def call(self, name, arguments):
        if self.state.cfg.multi_tenant and not await member_role(
            self.request, self.scope.org, self.scope.actor
        ):
            raise HTTPException(401, "Organization membership changed")
        methods: dict[str, Callable[..., Awaitable[object]]] = {
            "search_financial_documents": self.search_financial_documents,
            "get_company_financials": self.get_company_financials,
            "compare_companies": self.compare_companies,
            "calculate_financial_ratios": self.calculate_financial_ratios,
            "analyze_financial_trends": self.analyze_financial_trends,
            "verify_financial_claim": self.verify_financial_claim,
        }
        if name not in methods:
            raise HTTPException(404, "Unknown read-only tool")
        schemas: dict[str, type[ToolArgs]] = {
            "search_financial_documents": SearchArgs,
            "get_company_financials": FinancialArgs,
            "compare_companies": CompareArgs,
            "calculate_financial_ratios": RatioArgs,
            "analyze_financial_trends": TrendArgs,
            "verify_financial_claim": VerifyArgs,
        }
        try:
            arguments = schemas[name].model_validate(arguments).model_dump()
        except ValidationError as exc:
            raise HTTPException(422, "Invalid tool arguments") from exc
        return await asyncio.wait_for(
            methods[name](**arguments),
            timeout=min(7, self.state.cfg.timeout_seconds),
        )
