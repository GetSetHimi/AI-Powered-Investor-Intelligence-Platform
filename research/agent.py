"""One bounded LangGraph: plan one read-only task at a time, then report."""

import asyncio
import re
import time
from typing import NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy
from sqlalchemy import text

from rag.corpus import READABLE
from research.tools import FinancialTools


class ResearchState(TypedDict):
    run_id: str
    objective: str
    tasks: list[dict]
    cursor: int
    findings: list[dict]
    trace: list[dict]
    report: NotRequired[dict]


def metric_for(objective):
    value = objective.lower()
    for names, metric in (
        (("revenue", "sales", "turnover"), "revenue"),
        (("net income", "net profit"), "net_income"),
        (("operating income", "operating profit"), "operating_income"),
        (("cash flow", "cash from operations"), "cash_flow"),
        (("assets",), "total_assets"),
        (("liabilities", "debt"), "total_liabilities"),
    ):
        if any(term in value for term in names):
            return metric
    return "revenue"


def task_text(task):
    result = task["result"]
    if isinstance(result, dict) and "answer" in result:
        return result["answer"]
    return "\n".join(f"{key}: {value}" for key, value in result.items())


async def build_graph(request, checkpointer):
    tools = FinancialTools(request)

    async def plan(state: ResearchState):
        async with request.app.state.sessions() as db:
            rows = (
                await db.execute(
                    text(f"""SELECT DISTINCT f.company,f.fiscal_year {READABLE}
                      WHERE f.org=:org ORDER BY f.company,f.fiscal_year"""),
                    {
                        "org": request.state.organization,
                        "actor": request.state.actor,
                    },
                )
            ).all()
        objective = state["objective"].strip()
        lowered = objective.casefold()
        companies = sorted(
            {company for company, _ in rows if company.casefold() in lowered}
        )
        available = sorted({company for company, _ in rows})
        if not companies:
            companies = available if len(available) == 1 else []
        years = sorted(
            {int(value) for value in re.findall(r"\b(?:19|20|21)\d{2}\b", objective)}
        )
        if not years and companies:
            years_by_company = {
                company: {
                    int(year) for row_company, year in rows if row_company == company
                }
                for company in companies
            }
            if any(
                term in lowered
                for term in ("trend", "growth", "over time", "year over year")
            ):
                years = sorted(set.union(*years_by_company.values()))[-6:]
            elif "compare" in lowered and len(companies) > 1:
                common = set.intersection(*years_by_company.values())
                years = [max(common)] if common else []
            else:
                candidates = set.union(*years_by_company.values())
                years = [next(iter(candidates))] if len(candidates) == 1 else []
        metric = metric_for(objective)
        tasks = []
        if not companies or not years:
            tasks.append(
                {
                    "tool": "search_financial_documents",
                    "arguments": {"question": objective},
                }
            )
        elif "compare" in lowered and len(companies) > 1:
            tasks.append(
                {
                    "tool": "compare_companies",
                    "arguments": {
                        "companies": companies,
                        "year": years[-1],
                        "metric": metric,
                    },
                }
            )
            for company in companies:
                tasks.append(
                    {
                        "tool": "search_financial_documents",
                        "arguments": {
                            "question": objective,
                            "company": company,
                            "year": years[-1],
                        },
                    }
                )
        elif any(term in lowered for term in ("margin", "ratio", "leverage")):
            tasks = [
                {
                    "tool": "calculate_financial_ratios",
                    "arguments": {"company": company, "year": years[-1]},
                }
                for company in companies
            ]
        elif (
            any(
                term in lowered
                for term in ("trend", "growth", "over time", "year over year")
            )
            and len(years) > 1
        ):
            tasks = [
                {
                    "tool": "analyze_financial_trends",
                    "arguments": {
                        "company": company,
                        "metric": metric,
                        "years": years[-6:],
                    },
                }
                for company in companies
            ]
        elif any(
            term in lowered for term in ("financials", "financial statements", "kpis")
        ):
            tasks = [
                {
                    "tool": "get_company_financials",
                    "arguments": {"company": company, "year": years[-1]},
                }
                for company in companies
            ]
        else:
            tasks = [
                {
                    "tool": "search_financial_documents",
                    "arguments": {
                        "question": objective,
                        "company": company,
                        "year": years[-1],
                    },
                }
                for company in companies
            ]
        return {"tasks": tasks[:6], "cursor": 0, "findings": [], "trace": []}

    async def execute_task(state: ResearchState):
        task = state["tasks"][state["cursor"]]
        started = time.perf_counter()
        result = await asyncio.wait_for(
            tools.call(task["tool"], task["arguments"]),
            timeout=min(8, request.app.state.cfg.timeout_seconds),
        )
        summary = task_text({"result": result})
        source_evidence = []
        if isinstance(result, dict) and isinstance(result.get("source"), dict):
            source = result["source"]
            source_evidence = [
                {
                    "document_id": source.get("version_id"),
                    "version_id": source.get("version_id"),
                    "page": fact.get("page"),
                    "quote": fact.get("quote"),
                }
                for fact in source.get("evidence", [])
            ]
        finding = {
            "tool": task["tool"],
            "result": result,
            "summary": summary,
            "citations": (
                result.get("citations", []) if isinstance(result, dict) else []
            )
            or source_evidence,
        }
        trace = {
            "step": state["cursor"] + 1,
            "tool": task["tool"],
            "status": "succeeded",
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
            "arguments": task["arguments"],
        }
        return {
            "cursor": state["cursor"] + 1,
            "findings": [*state["findings"], finding],
            "trace": [*state["trace"], trace],
        }

    def next_step(state: ResearchState):
        return "execute_task" if state["cursor"] < len(state["tasks"]) else "report"

    def report(state: ResearchState):
        draft = tools.generate_research_report(state["objective"], state["findings"])
        return {"report": draft}

    graph = StateGraph(ResearchState)
    graph.add_node("plan", plan)
    graph.add_node(
        "execute_task",
        execute_task,
        retry_policy=RetryPolicy(
            max_attempts=2, initial_interval=0.2, max_interval=1.0
        ),
    )
    graph.add_node("report", report)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", next_step)
    graph.add_conditional_edges("execute_task", next_step)
    graph.add_edge("report", END)
    return graph.compile(checkpointer=checkpointer)


async def run_graph(request, checkpointer, run_id, objective, resume=None):
    graph = await build_graph(request, checkpointer)
    config = {
        "configurable": {
            "thread_id": f"{request.state.organization}:{request.state.actor}:{run_id}"
        },
        "recursion_limit": 16,
        "max_concurrency": 1,
    }
    checkpoint = await checkpointer.aget_tuple(config)
    initial = (
        None
        if (resume is True or checkpoint is not None)
        else {
            "run_id": run_id,
            "objective": objective,
            "tasks": [],
            "cursor": 0,
            "findings": [],
            "trace": [],
        }
    )
    return await graph.ainvoke(initial, config=config)
