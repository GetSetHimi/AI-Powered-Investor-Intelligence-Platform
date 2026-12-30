from decimal import Decimal

import pytest
from fastapi import HTTPException

from ingestion.finance import candidates, checks, derived_metrics
from ingestion.layout import sections
from routes.reviews import Review, resolve


def observations(text):
    return list(candidates([dict(page=3, text=text)], 2024))


def test_year_and_decimal():
    items = observations(
        "USD in millions\nYear Ended June 30, 2025 2024 2023\nRevenue 1 1,234.56 3\nNet income 2 (0.5) 1\nOperating expenses 1 0 4\nDebt 10 — 1"
    )
    assert [i.value for i in items] == [
        Decimal("1234560000"),
        Decimal("-500000"),
        Decimal(0),
    ]
    assert all(i.page == 3 and i.currency == "USD" and i.year == 2024 for i in items)
    assert not observations("2023 2022\nRevenue 2 3")
    assert not observations("Revenue 1,00\nRevenue 15%\nTotal assets -\nNet income n/a")
    assert observations("Revenue $55")[0].currency is None


def test_checks():
    items = observations(
        "USD in millions\nRevenue 10\nRevenue 20\nTotal assets 77\nTotal liabilities 42\nEquity 10\nOperating cash flow 10\nCapital expenditures (3)\nFree cash flow 5"
    )
    assert set(checks(items)) == {
        "balance_mismatch",
        "conflict:revenue",
        "free_cash_flow_mismatch",
    }
    assert derived_metrics(items[:-1])[0]["value"] == "7000000"
    with pytest.raises(HTTPException):
        resolve(
            [i.model_dump(mode="json") for i in items],
            Review(
                expected_revision=0,
                reason="check",
                selected=[dict(index=i) for i in range(2, 5)],
            ),
        )


def test_table_and_parent():
    pages = [
        dict(
            page=2,
            text="INCOME STATEMENT\nNet sales\n\nRevenue",
            tables=[
                dict(rows=[["Metric", "2024", "2023"], ["Total revenue", "20", "10"]])
            ],
        )
    ]
    row = list(candidates(pages, 2024))[0]
    assert (row.value, row.table, row.line) == (Decimal(20), 0, 2)
    chunks = sections(pages, "version")
    assert all(
        c["heading"] == "INCOME STATEMENT" and c["parent"] == chunks[0]["parent"]
        for c in chunks
    )
    assert "2024" in chunks[-1]["content"]


def test_categories():
    items = observations(
        "USD in thousands\nRevenue 1\nGross profit 2\nNet income 3\nOperating profit 4\nOperating expenses 5\nTotal assets 6\nTotal liabilities 7\nStockholders’ equity 8\nNet cash from operations 9\nFree cash flow 10\nTotal debt 11\nRisk factors: supply costs\nGrowth drivers: higher volumes"
    )
    assert len({i.field for i in items}) == 13
    assert items[-1].raw == "higher volumes" and items[-1].value is None


@pytest.mark.parametrize(
    "issuer,page,sha,raw,normalized",
    [
        (
            "Apple",
            16,
            "9a14cd13fc2f70f75b1b996cf21a5f164801092bfb83102b539f04569766f1b1",
            "391,035",
            "391035000000",
        ),
        (
            "Microsoft",
            24,
            "1484f45d91c90610cf17002ca0eee4fa068d6b07273fd0c0794298d54bf53312",
            "245,122",
            "245122000000",
        ),
        (
            "Tesla",
            10,
            "6966e0db9f5191c6dd16bd255385e1a1ff43dd9e96d1a3239fdb0c0af7257383",
            "97,690",
            "97690000000",
        ),
    ],
)
def test_bundled_income_statement(issuer, page, sha, raw, normalized):
    """Physical PDF pages and consolidated revenue labels frozen for parser regression."""
    from pathlib import Path

    import pymupdf

    from ingestion.jobs import digest

    path = Path("data/raw_pdfs") / f"2024_{issuer}.pdf"
    assert digest(path.read_bytes()) == sha
    with pymupdf.open(path) as doc:
        text = doc[page - 1].get_text(sort=True)
    revenue = [
        i
        for i in candidates([dict(page=page, text=text)], 2024)
        if i.field == "revenue"
    ]
    assert len(revenue) == 1
    assert raw in revenue[0].quote and revenue[0].value == Decimal(normalized)
    assert revenue[0].scale == 1000000
