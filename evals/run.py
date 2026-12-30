"""Deterministic primary-page and extractive-answer regression on isolated local filings."""

import asyncio
import json
import math
import platform
import time
from pathlib import Path
from statistics import mean

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from config.runtime import Settings
from database.postgres_sql import make_engine
from rag.corpus import ChatRequest, Scope, load, page_context
from rag.grounding import assemble, unique_pages
from rag.models import MODELS, counter
from rag.retrieval import Local, cross, query_vectors, ranked

ROOT = Path(__file__).parent
K = 5


def retrieval_metrics(pages, gold, k=K):
    if gold not in pages[:k]:
        return dict(recall=0, precision=0, mrr=0, ndcg=0)
    rank = pages.index(gold) + 1
    return dict(recall=1, precision=1 / k, mrr=1 / rank, ndcg=1 / math.log2(rank + 1))


def assess(claims, page, value):
    if page is None:
        return dict(
            abstained=not claims,
            correct=not claims,
            citation=False,
            faithful=False,
            hallucinated=bool(claims),
        )
    expected = f"{int(value.replace(',', '')) * 1000000:,}"
    exact = len(claims) == 1 and expected in claims[0][0].split()
    result = dict(
        correct=exact,
        abstained=not claims,
        citation=False,
        faithful=False,
        hallucinated=bool(claims) and not exact,
    )
    if claims:
        _, ev = claims[0]
        result.update(
            citation=ev["page"] == page,
            faithful=exact
            and value in ev["quote"]
            and "million" in ev["basis"].lower(),
            hallucinated=not exact,
        )
    return result


def aggregate(rows):
    return {
        name: round(mean([float(r[name]) for r in rows if name in r]), 5)
        for name in sorted({k for r in rows for k in r})
    }


def percentile(values, p):
    ordered = sorted(values)
    if not ordered:
        return None
    return round(ordered[min(len(ordered) - 1, math.ceil(p * len(ordered)) - 1)], 2)


async def main():
    cfg = Settings()
    if cfg.environment != "local" or cfg.enable_azure or not cfg.model_dir:
        raise RuntimeError("Use local CPU models and a disposable Phase 3 database")
    scope = Scope(cfg.organization, cfg.operator)
    engine = make_engine(cfg)
    sessions = async_sessionmaker(engine)
    dataset = json.loads((ROOT / "labels.json").read_text())
    modes = ["keyword", "vector", "hybrid", "reranked"]
    cases = []
    versions = {}
    try:
        # Exclude local model initialization from the warm-query latency sample.
        count = counter(cfg.model_dir)
        from rag.models import encoder

        encoder(cfg.model_dir, "dense").predict(["retrieval warmup"])
        encoder(cfg.model_dir, "cross").predict(
            [("retrieval warmup", "retrieval warmup")]
        )
        for company, labels in dataset["issuers"].items():
            scope_query = ChatRequest(
                question="evaluation", company=company, year=dataset["year"]
            )
            chunks = await load(sessions, cfg, scope, scope_query, "hybrid")
            ids = {c.version for c in chunks}
            if len(ids) != 1:
                raise RuntimeError(f"Expected one active {company} filing")
            version = ids.pop()
            async with sessions() as db:
                row = (
                    await db.execute(
                        text(
                            "SELECT digest,review_revision FROM jobs WHERE org=:o AND id=:v"
                        ),
                        dict(o=scope.org, v=version),
                    )
                ).one()
                if row.digest != labels["sha256"] or row.review_revision:
                    raise RuntimeError(
                        "Evaluation requires original unreviewed fixtures"
                    )
            versions[company] = version
            parents = await page_context(
                sessions, scope, {(c.version, c.page) for c in chunks}
            )
            backend = Local(chunks)
            for gold, question, value in labels["rows"]:
                case = dict(company=company, question=question, gold=gold, results={})
                oracle = [next(c for c in chunks if c.page == gold)] if gold else []
                case["oracle"] = assess(
                    assemble(oracle, parents, question, cfg.context_tokens, count)[0],
                    gold,
                    value,
                )
                for mode in modes:
                    start = time.perf_counter()
                    order = ranked(
                        chunks,
                        question,
                        mode,
                        backend,
                        lambda q: query_vectors(cfg, None, q),
                        lambda pairs: cross(cfg, pairs),
                        cfg.rerank_depth,
                    )
                    picks = unique_pages(chunks, order, K)
                    pages = [c.page for c in picks]
                    claims, reason = assemble(
                        picks, parents, question, cfg.context_tokens, count
                    )
                    case["results"][mode] = dict(
                        pages=pages,
                        elapsed_ms=round(1000 * (time.perf_counter() - start), 2),
                        reason=reason,
                        retrieval=retrieval_metrics(pages, gold) if gold else {},
                        generation=assess(claims, gold, value),
                    )
                cases.append(case)
        summaries = {}
        for mode in modes:
            rows = [c["results"][mode] for c in cases]
            summaries[mode] = dict(
                retrieval=aggregate([r["retrieval"] for r in rows]),
                generation=aggregate([r["generation"] for r in rows]),
                abstention_accuracy=mean(
                    [
                        r["results"][mode]["generation"]["abstained"]
                        == (r["gold"] is None)
                        for r in cases
                    ]
                ),
                latency_ms={
                    f"p{int(p * 100)}": percentile([r["elapsed_ms"] for r in rows], p)
                    for p in (0.50, 0.95, 0.99)
                },
            )
        report = dict(
            k=K,
            models=MODELS,
            versions=versions,
            context_tokens=cfg.context_tokens,
            depth=cfg.rerank_depth,
            summary=summaries,
            oracle=aggregate([c["oracle"] for c in cases]),
            cases=cases,
            environment={
                "python": platform.python_version(),
                "platform": platform.platform(),
                "cpu": platform.processor(),
                "samples": len(cases),
                "answerable": sum(c["gold"] is not None for c in cases),
                "unanswerable": sum(c["gold"] is None for c in cases),
                "latency": "warm in-process CPU inference; local API/network excluded",
            },
        )
        (ROOT / "results").mkdir(exist_ok=True)
        (ROOT / "results" / "local.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )
        print(json.dumps(summaries))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
