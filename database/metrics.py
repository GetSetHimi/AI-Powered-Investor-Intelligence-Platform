from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def get_metrics(
    db: AsyncSession,
    organization: str,
    actor: str,
    role: str,
    limit: int | None = None,
    before: int | None = None,
):
    query = text("""
        WITH latest AS (
          SELECT DISTINCT ON (company,year) id, company, year, revenue, net_income,
            operating_income,cash_flow,total_assets,total_liabilities,risk_factors,
            growth_drivers,source_job,source_revision,created_at, 1 AS rn
          FROM financial_metrics
          WHERE organization=:org AND company IS NOT NULL AND year IS NOT NULL
            AND ((source_job IS NULL AND :role IN ('owner','admin')) OR EXISTS(
                SELECT FROM filings f JOIN jobs j ON j.org=f.org AND j.id=f.active
                WHERE f.org=:org AND j.id=source_job AND j.review_revision=source_revision
                  AND (NOT f.restricted OR EXISTS(
                    SELECT FROM document_acl da WHERE da.org=f.org AND da.document_id=f.document_id
                      AND da.actor=:actor AND da.permission='read'))
            ))
          ORDER BY company,year,created_at DESC NULLS LAST,id DESC
        )
        SELECT * FROM latest WHERE CAST(:before AS bigint) IS NULL OR id < :before
        ORDER BY id DESC LIMIT :limit
    """)
    result = await db.execute(
        query,
        {
            "org": organization,
            "actor": actor,
            "role": role,
            "before": before,
            "limit": limit,
        },
    )
    return [dict(row) for row in result.mappings()]
