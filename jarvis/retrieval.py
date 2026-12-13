"""Combine lexical matches and optional local semantic candidates without conflating them."""

from . import insights


def related(notes, query, index, limit):
    query = query.strip()
    if index is None or len(query) < 2 or any(t.startswith("#") for t in query.split()):
        return [], ""
    try:
        return index.search(notes, query, limit=limit), ""
    except ValueError:
        return [], "语义检索暂不可用，已保留关键词检索。"


def find(notes, query, index=None, limit=100):
    if not query.strip():
        raise ValueError("请输入关键词")
    exact = insights.search(notes, query, limit)
    count = min(8, max(0, limit))
    hits, warning = related(notes, query, index, count + len(exact))
    extra = [h for h in hits if h["id"] not in exact][:count]
    return {"exact": exact, "related": extra, "warning": warning}
