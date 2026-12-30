import asyncio
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver

from research.agent import run_graph
from research.tools import CompareArgs, FinancialTools, ReportArgs, amount


def test_amount_currency_and_decimal_parsing():
    assert amount("USD 1,234.50") == (1234.50, "USD")
    assert amount("unknown") == (None, None)


def test_tool_arguments_are_strict_and_bounded():
    assert (
        CompareArgs.model_validate({"companies": ["Acme", "Beta"], "year": 2025}).metric
        == "revenue"
    )
    with pytest.raises(ValueError):
        CompareArgs.model_validate(
            {"companies": ["Acme"], "year": 2025, "sql": "DROP TABLE jobs"}
        )
    with pytest.raises(ValueError):
        ReportArgs.model_validate(
            {
                "objective": "compare",
                "findings": [
                    {
                        "tool": "search",
                        "summary": "The report says 10.",
                        "citations": [{"page": 1}],
                    }
                ],
            }
        )


def test_decimal_company_comparison_refuses_currency_mismatch(monkeypatch):
    tool = object.__new__(FinancialTools)

    async def financials(self, company, year):
        currency = "USD" if company == "Acme" else "EUR"
        return {
            "company": company,
            "year": year,
            "found": True,
            "metrics": {"revenue": f"{currency} 100"},
        }

    monkeypatch.setattr(FinancialTools, "get_company_financials", financials)
    result = asyncio.run(tool.compare_companies(["Acme", "Beta"], 2025))
    assert result["difference"] is None
    assert result["arithmetic_performed"] is False


def test_ratios_use_deterministic_decimal_arithmetic(monkeypatch):
    tool = object.__new__(FinancialTools)

    async def financials(self, company, year):
        return {
            "company": company,
            "year": year,
            "found": True,
            "metrics": {
                "revenue": "USD 400",
                "operating_income": "USD 100",
                "net_income": "USD 50",
                "total_liabilities": "USD 300",
                "total_assets": "USD 600",
            },
            "source": {},
        }

    monkeypatch.setattr(FinancialTools, "get_company_financials", financials)
    result = asyncio.run(tool.calculate_financial_ratios("Acme", 2025))
    assert result["operating_margin_percent"] == "25.00"
    assert result["net_margin_percent"] == "12.50"
    assert result["liabilities_to_assets_percent"] == "50.00"


def test_research_graph_checkpoints_each_bounded_tool_step(monkeypatch):
    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, *_args):
            return SimpleNamespace(all=lambda: [("Acme", 2024), ("Beta", 2024)])

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                sessions=Session,
                cfg=SimpleNamespace(timeout_seconds=5),
            )
        ),
        state=SimpleNamespace(organization="org", actor="analyst"),
    )
    calls = []

    async def tool(self, name, arguments):
        calls.append((name, arguments))
        if name == "search_financial_documents":
            return {
                "answer": "USD 10 million [1]",
                "citations": [
                    {
                        "document_id": arguments["company"],
                        "version_id": "v1",
                        "page": 7,
                        "url": "/api/v1/jobs/v1/pages/7",
                    }
                ],
            }
        return {"metric": "revenue", "difference": "100"}

    monkeypatch.setattr(FinancialTools, "call", tool)
    saver = MemorySaver()

    async def scenario():
        state = await run_graph(
            request, saver, "run-1", "Compare revenue for Acme and Beta in 2024"
        )
        assert state["cursor"] == 3
        assert len(state["trace"]) == 3
        assert state["report"]["citations"]
        resumed = await run_graph(
            request, saver, "run-1", "Compare revenue for Acme and Beta in 2024"
        )
        assert resumed["cursor"] == 3
        assert len(calls) == 3

    asyncio.run(scenario())


def test_mcp_lists_only_read_tools_and_rejects_bad_inputs(client):
    initialized = client.post(
        "/api/v1/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    )
    assert initialized.status_code == 200
    listed = client.post(
        "/api/v1/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    ).json()["result"]["tools"]
    assert {tool["name"] for tool in listed} == {
        "search_financial_documents",
        "get_company_financials",
        "compare_companies",
        "calculate_financial_ratios",
        "analyze_financial_trends",
        "verify_financial_claim",
        "generate_research_report",
    }
    failed = client.post(
        "/api/v1/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "calculate_financial_ratios",
                "arguments": {"company": "Acme", "year": 2025, "write": True},
            },
        },
    ).json()["result"]
    assert failed["isError"] is True
