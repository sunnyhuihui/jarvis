"""Manual search and repeatable, scope-bound recall checks. Queries are never saved."""

import re

from pydantic import BaseModel, ConfigDict, Field

from . import insights, memory
from .recall import _PHRASE, _SIZE, _TAG, _windows, rank


def locate(body, excerpt):
    """Only locate a verbatim quote. Lines are one-based in the Markdown body."""
    start = body.find(excerpt)
    if not excerpt.strip() or start < 0:
        return None
    before = body[:start]
    line = before.count("\n") + 1
    heading, page = "", None
    for match in re.finditer(r"^#{1,6}[ \t]+([^\n]+)", before, re.MULTILINE):
        heading = match[1].strip()[:100]
        if m := re.fullmatch(r"第 (\d{1,6}) 页", heading):
            page = int(m[1])
    return {
        "line": line,
        "end_line": line + excerpt.count("\n"),
        "heading": heading,
        "page": page,
        "repeated": body.find(excerpt, start + 1) >= 0,
    }


def lookup(engine, query, index=None, *, scope=None, ready=False, limit=100):
    notes = (
        memory.available(engine)
        if ready
        else [
            n
            for n in engine.store.all()
            if n["status"] not in ("archived", "superseded") and not n.get("duplicate_of")
        ]
    )
    if scope is not None:
        notes = [n for n in notes if n["scope"] == scope]
    by_id = {n["id"]: n for n in notes}
    hits, warning = rank(notes, query, index=index, limit=limit)
    # Manual search also accepts single characters, partial filenames and scope
    # names. Keep quoted phrases strict and out of automatic memory matching.
    exact = [] if _PHRASE.search(query) else insights.search(notes, query, limit)
    direct = {h["id"]: h for h in hits if h["match"] == "direct"}
    terms = insights._text(_TAG.sub(" ", query)).split()
    for uid in exact:
        if uid in direct:
            continue
        n = by_id[uid]
        body = n["body"]
        passage = max(
            (part.strip() for part, _ in _windows(body)),
            key=lambda p: sum(t in insights._text(p) for t in terms),
            default=body[:_SIZE],
        )
        direct[uid] = {"id": uid, "match": "direct", "excerpt": passage, "reasons": ["字面匹配"]}
    ordered = dict.fromkeys([*exact, *direct])
    ordered.update({h["id"]: None for h in hits if h["match"] == "related"})
    results = {h["id"]: h for h in hits} | direct
    items = []
    for uid in list(ordered)[:limit]:
        hit, n = results[uid], by_id[uid]
        items.append({**hit, "sha256": n["sha256"], "location": locate(n["body"], hit["excerpt"])})
    return {"items": items, "warning": warning}


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=500)
    scope: str = Field(min_length=1, max_length=120)
    expected: str = Field(min_length=1, max_length=200)


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cases: list[Case] = Field(min_length=1, max_length=20)


def evaluate(engine, data: Evaluation, index=None):
    ready = memory.available(engine)
    results = []
    for case in data.cases:
        notes = [n for n in ready if n["scope"] == case.scope]
        versions = {n["id"]: n["sha256"] for n in notes}
        if case.expected not in versions:
            results.append({"rank": None, "hits": [], "warning": "目标不在当前范围的有效记忆中"})
            continue
        hits, warning = memory.rank_ready(notes, case.scope, case.query, 3, index)
        position = next((i for i, h in enumerate(hits, 1) if h["id"] == case.expected), 0)
        results.append(
            {
                "rank": position,
                "hits": [{**h, "sha256": versions[h["id"]]} for h in hits],
                "warning": warning,
            }
        )
    ranks = [r["rank"] for r in results if r["rank"] is not None]
    count = len(ranks)
    return {
        "results": results,
        "count": count,
        "skipped": len(results) - count,
        "hit1": ranks.count(1) / count if count else None,
        "hit3": sum(bool(r) for r in ranks) / count if count else None,
        "mrr": sum(1 / r for r in ranks if r) / count if count else None,
    }
