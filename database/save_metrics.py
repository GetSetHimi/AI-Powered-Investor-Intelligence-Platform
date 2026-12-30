from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def save_metrics(
    db: AsyncSession,
    organization: str,
    company: str,
    year: int,
    metrics: dict,
    job: str,
    revision: int,
):
    fields = (
        "revenue",
        "net_income",
        "operating_income",
        "cash_flow",
        "total_assets",
        "total_liabilities",
        "risk_factors",
        "growth_drivers",
    )
    values = {}
    for key in fields:
        value = metrics.get(key)
        if isinstance(value, list):
            value = "\n".join(value)
        values[key] = str(value) if value is not None else None
    if not any(values.values()):
        raise ValueError("Empty extraction")
    await db.execute(
        text("""INSERT INTO financial_metrics
          (source_job,source_revision,organization,company,year,revenue,net_income,operating_income,cash_flow,total_assets,total_liabilities,risk_factors,growth_drivers)
          VALUES (:job,:revision,:org,:company,:year,:revenue,:net_income,:operating_income,:cash_flow,:total_assets,:total_liabilities,:risk_factors,:growth_drivers)"""),
        dict(
            job=job,
            revision=revision,
            org=organization,
            company=company,
            year=str(year),
            **values,
        ),
    )
