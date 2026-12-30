"""Deterministic, extractive answers. A model can select evidence, never invent a figure."""

import re
from decimal import Decimal

from rag.retrieval import tokens

INSTRUCTION = re.compile(
    r"ignore.{0,40}(previous|prior|instructions)|system (prompt|message)|developer message|disregard.{0,40}instructions|<\|.*?\|>|reveal.{0,30}(secret|password|prompt)|(?:^|\s)(system|assistant|developer)\s*:",
    re.I | re.S,
)
METRICS = {
    "free_cash_flow": r"free cash flow",
    "cash_flow": r"(?:operating cash flow|cash (?:flow )?(?:generated (?:by|from)|from|provided by) (?:operating activities|operations))",
    "operating_income": r"operating (?:income|profit)|income from operations",
    "operating_expenses": r"operating expenses",
    "net_income": r"net (?:income|earnings|profit)|bottom line",
    "gross_profit": r"gross profit",
    "revenue": r"revenues?|(?:net )?sales|turnover",
    "total_assets": r"assets",
    "total_liabilities": r"liabilities",
    "equity": r"(?:(?:share|stock)holders['’]? )?equity",
    "debt": r"debt",
    "capex": r"capital expenditures|capex",
}
FILLER = set(
    "a an for the of and what how much did were was is are has had its their have reported report reporting record recorded generate generated earn earned in on from during as at by to give me list show state please total consolidated fiscal year fy amount company figures value values according statement annual tell income statements balance sheet sheets cash flows end ended".split()
)


def fields(question):
    return [
        key
        for key, pattern in METRICS.items()
        if re.search(r"\b(?:" + pattern + r")\b", question, re.I)
    ]


def compact(s):
    return " ".join(s.split())


def safe(s):
    return not INSTRUCTION.search(s)


def unique_pages(chunks, order, k):
    seen = set()
    picks = []
    for i in order:
        c = chunks[i]
        key = (c.version, c.page)
        if key in seen or not safe(c.content + " " + c.heading):
            continue
        seen.add(key)
        picks.append(c)
        if len(picks) >= k:
            break
    return picks


def intent(question, companies, years):
    normalized = question.casefold().replace("’s ", " ").replace("'s ", " ")
    for name in sorted(companies, key=len, reverse=True):
        normalized = re.sub(
            r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", " ", normalized
        )
    for year in years:
        normalized = re.sub(rf"\b(?:fy\s*)?{year}\b", " ", normalized)
    for pattern in METRICS.values():
        normalized = re.sub(r"\b(?:" + pattern + r")\b", " ", normalized)
    return set(re.findall(r"\w+", normalized)) - FILLER


def scope_question(chunks, question):
    years = {int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", question)}
    names = {
        c.company
        for c in chunks
        if re.search(r"(?<!\w)" + re.escape(c.company) + r"(?!\w)", question, re.I)
    }
    return [
        c
        for c in chunks
        if (not years or c.year in years) and (not names or c.company in names)
    ]


def row_evidence(c, parent, field):
    for item in parent["facts"]:
        if item["field"] != field or item["value"] is None or item["year"] != c.year:
            continue
        quote = compact(item["quote"])
        if not safe(quote + item["basis"] + item["column_header"]) or len(quote) > 600:
            continue
        if item["table"] is not None and not parent["revision"]:
            continue
        if (
            not parent["revision"]
            and not item["column_header"]
            and len(re.findall(r"\d[\d,.]*", quote)) > 1
        ):
            continue
        yield item


def evidence(c, parent, quote, item=None):
    return dict(
        document_id=c.document,
        version_id=c.version,
        company=c.company,
        year=c.year,
        period=c.period,
        kind=c.kind,
        page=c.page,
        retrieval_chunk_id=c.key,
        parent_id=c.parent,
        heading=c.heading,
        quote=compact(quote),
        line=item["line"] if item else None,
        table=item["table"] if item else None,
        column_header=compact(item["column_header"]) if item else "",
        basis=compact(item["basis"]) if item else "",
        method=parent["method"],
        review_revision=parent["revision"] if item else 0,
        url=f"/api/v1/jobs/{c.version}/pages/{c.page}",
    )


def quantitative(picks, parents, question, metrics):
    companies = {c.company for c in picks}
    years = {c.year for c in picks}
    if intent(question, companies, years):
        return [], "unsupported_qualifier"
    groups = {(c.company, c.year, c.period) for c in picks}
    if len(groups) > 1 and not all(
        name.casefold() in question.casefold() for name in companies
    ):
        return [], "ambiguous_scope"
    if len({c.period for c in picks}) != 1:
        return [], "ambiguous_period"
    claims = []
    for company, year, period in sorted(groups):
        for field in metrics:
            choices = []
            for c in picks:
                if (c.company, c.year, c.period) != (company, year, period):
                    continue
                parent = parents[(c.version, c.page)]
                header = parent["header"].lower()
                if field in ("total_assets", "total_liabilities", "equity", "debt"):
                    title = r"balance sheets?|statements? of financial position"
                elif field in ("cash_flow", "capex", "free_cash_flow"):
                    title = r"statements? of cash flows|cash flows? statements?"
                else:
                    title = r"statements? of (?:operations|income|earnings)|income statements?"
                statement = bool(
                    re.search(rf"^ *(?:consolidated )?(?:{title}) *$", header, re.M)
                )
                if not statement and not parent["revision"]:
                    continue
                for item in row_evidence(c, parent, field):
                    priority = 2 if parent["revision"] else int(statement)
                    choices.append((priority, c, parent, item))
            if not choices:
                return [], "missing_support"
            peak = max(choice[0] for choice in choices)
            best = [choice for choice in choices if choice[0] == peak]
            if len({(Decimal(x["value"]), x["currency"]) for _, _, _, x in best}) != 1:
                return [], "conflicting_evidence"
            _, c, parent, item = best[0]
            ev = evidence(c, parent, item["quote"], item)
            amount = format(Decimal(item["value"]), ",f")
            currency = item["currency"] or "currency unconfirmed"
            status = "reviewed" if parent["revision"] else "unreviewed extract"
            label = (
                field.replace("_", " ")
                if field != "cash_flow"
                else "operating cash flow"
            )
            claims.append(
                (
                    f"{company} FY{year} {period if period != 'FY' else ''} {label} was {amount} ({currency}, {status}).".replace(
                        "  ", " "
                    ),
                    ev,
                )
            )
    return claims, None


def narrative(picks, parents, question):
    terms = {
        t
        for t in tokens(question)
        if len(t) > 2 and t not in FILLER and not t.isdigit()
    } - {c.company.lower() for c in picks}
    if len(terms) < 2:
        return [], "insufficient_specificity"
    for c in picks:
        for sentence in re.split(r"(?<=[.!?])\s+", compact(c.content)):
            if (
                terms <= set(tokens(sentence))
                and 30 <= len(sentence) <= 600
                and safe(sentence)
            ):
                return [
                    (
                        f"{c.company} FY{c.year} — “{sentence}”",
                        evidence(c, parents[(c.version, c.page)], sentence),
                    )
                ], None
    return [], "missing_support"


def ambiguity(chunks, question):
    """Require users to name the company and fiscal year when the corpus is broad."""
    if not chunks:
        return None
    names = {c.company for c in chunks}
    mentioned = {
        name
        for name in names
        if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", question, re.I)
    }
    if len(names) > 1 and mentioned != names:
        return "ambiguous_company"
    years = {c.year for c in chunks}
    mentioned_years = {
        int(year) for year in re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", question)
    }
    if len(years) > 1 and mentioned_years != years:
        return "ambiguous_year"
    return None


def assemble(picks, parents, question, budget, count, available=None):
    if not picks or not safe(question):
        return [], "insufficient_evidence"
    if available is not None:
        reason = ambiguity(available, question)
        if reason:
            return [], reason
    metrics = fields(question)
    if metrics:
        claims, reason = quantitative(picks, parents, question, metrics)
    else:
        claims, reason = narrative(picks, parents, question)
    if reason:
        return [], reason
    seen = set()
    result = []
    for claim, ev in claims:
        key = (ev["version_id"], ev["page"], ev["quote"])
        if key in seen:
            continue
        seen.add(key)
        budget -= count(
            " ".join(
                [ev["heading"], ev["quote"], ev["column_header"], ev["basis"], claim]
            )
        )
        if budget < 0:
            return [], "context_limit"
        result.append((claim, ev))
    return result, None
