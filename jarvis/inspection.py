"""Opt-in, local duplicate and freshness checks. No model output authorizes a write."""

from collections import defaultdict

from . import governance, insights, ledger, memory
from .capture import _check
from .engine import clean, signature
from .store import Conflict, _now

_VECTOR_LIMIT = 1500
_MERGE_TYPES = {"fragment", "knowledge", "method", "project"}


def _ordinary(n):
    return (
        n["type"] in _MERGE_TYPES
        and not n.get("fact_key")
        and not n.get("organize_key")
        and not n.get("digest_day")
    )


def _restriction(a, b, protected):
    if b.get("related_sources"):
        return "待归档笔记有关联资料，请保留该笔记或先处理关联"
    if not all(_ordinary(n) and not n.get("source_ref") for n in (a, b)):
        return "个人记录、事件、决定、资料提炼及整理成果请分别核对"
    if any(n.get("starred") or n.get("memory_mode", "normal") != "normal" for n in (a, b)):
        return "请先核对收藏或置顶状态"
    if b["id"] in protected:
        return "待归档的笔记仍被引用，可交换主笔记或先处理引用"
    if len(set(a["tags"] + b["tags"])) > 30:
        return "合并后的标签超过 30 个，请先精简"
    return ""


def _quotes(a, b):
    def facts(n):
        values = dict(insights._facts(n))
        lines = {}
        for line in n["body"][:8192].splitlines():
            if m := insights._FACT.fullmatch(line.strip()):
                key = insights._text(m[1])
                if values.get(key) == m[2].strip():
                    lines[key] = (values[key], line.strip())
        return lines

    left, right = facts(a), facts(b)
    for key, (value, line) in left.items():
        if key in right and value != right[key][0]:
            return {"left_quote": line, "right_quote": right[key][1]}
    return {}


def _pair(engine, notes, index, protected):
    by_id = {n["id"]: n for n in notes}
    found = {}

    def record(left, right, kind, reason, mode, **details):
        a, b = left, right
        key = frozenset((a, b))
        x, y = by_id[a], by_id[b]
        if key in found or x["scope"] != y["scope"] or engine._accepted(x, y):
            return
        if kind == "conflict" and not details.get("left_quote"):
            details.update(_quotes(x, y))
        found[key] = {
            "left": a,
            "right": b,
            "kind": kind,
            "reason": reason,
            "mode": mode,
            "expected_left": x["sha256"],
            "expected_right": y["sha256"],
            "merge_left": _restriction(x, y, protected),
            "merge_right": _restriction(y, x, protected),
            "protected_left": a in protected,
            "protected_right": b in protected,
            **details,
        }

    issues = engine._issues(notes)
    for p in issues:
        if p["kind"] == "conflict":
            record(**p, mode="rules")
    groups = defaultdict(list)
    exact = {}
    ordinary = [n for n in notes if _ordinary(n)]
    for n in ordinary:
        key = (n["scope"], insights.fingerprint(n))
        if key in exact:
            record(exact[key], n["id"], "duplicate", "同范围正文一致，标题或属性可能不同", "exact")
        exact[key] = n["id"]
    for p in issues:
        if p["kind"] != "conflict":
            record(**p, mode="rules")
    for a, b, score in insights._neighbors(ordinary, 0.53, scoped=True):
        record(a, b, "similar", f"正文用词重合 {score:.0%}，请核对差异", "terms", score=round(score, 4))

    candidates = [n for n in ordinary if len(n["body"].strip()) >= 10]
    warning, checked = "", 0
    if index is not None:
        for n in candidates[:_VECTOR_LIMIT]:
            groups[n["scope"]].append(n)
        try:
            comparable = [g for g in groups.values() if len(g) > 1]
            for a, b, score in index.neighbors(comparable):
                record(
                    a, b, "similar", f"本机语义相似度 {score:.2f}，请核对原文", "semantic", score=score
                )
            checked = sum(map(len, comparable))
        except ValueError:
            warning = "本机向量检查失败，已保留文字和冲突检查结果"
    pairs = sorted(
        found.values(),
        key=lambda p: (
            {"conflict": 0, "duplicate": 1, "similar": 2}[p["kind"]],
            -p.get("score", 0),
            p["left"],
            p["right"],
        ),
    )
    return pairs, {
        "checked": checked,
        "candidates": len(candidates),
        "warning": warning,
        "limited": len(candidates) > _VECTOR_LIMIT,
        "limit": _VECTOR_LIMIT,
    }


def _eligible(notes):
    return [n for n in notes if memory.eligible(n) and n["body"].strip() and governance._safe(n)]


def scan(engine, scope=None, days=180, index=None):
    """Age is a review hint, independent from the existing deadlines and health score."""
    if not 1 <= days <= 3650 or scope is not None and (not scope.strip() or len(scope) > 120):
        raise ValueError("请检查范围和复核天数（1 至 3650）")
    all_notes = engine.store.all()
    notes = [n for n in all_notes if scope is None or n["scope"] == scope]
    eligible = _eligible(notes)
    today = memory._today()
    states = memory._records(engine, eligible, today)
    aging, current = [], []
    for n in sorted(eligible, key=lambda n: (-insights._when(n), n["id"])):
        state = states[n["id"]]
        if state["state"] in {"muted", "future"}:
            continue
        if state["state"] != "due":
            current.append(n)
        base = (
            memory._day(state["checked_at"]) or memory._day(n.get("as_of")) or memory._day(n["created"])
        )
        age = (today - base).days if base else 0
        due = state["state"] == "due"
        if due or (state["state"] == "ready" and age >= days and not n.get("review_after")):
            aging.append(
                {
                    "id": n["id"],
                    "sha256": n["sha256"],
                    "days": age,
                    "date": str(base or ""),
                    "state": "due" if due else "aging",
                    "review_after": state["review_after"],
                    "verify": not any(
                        state.get("reference_check", {}).get(k) for k in ("changed", "blocked")
                    ),
                    "reason": state["reason"] if due else f"已有 {age} 天未核实，仍可召回",
                }
            )
    aging.sort(key=lambda item: (item["state"] != "due", -item["days"], item["id"]))
    pairs, vectors = _pair(engine, current, index, ledger.protected(all_notes))
    return {
        "scope": scope,
        "days": days,
        "pairs": pairs,
        "aging": aging,
        "current": len(current),
        "vectors": vectors,
        "semantic": index is not None,
        "warnings": list(engine.store.warnings),
    }


def comparison(engine, left, right, index=None, *, notes=None):
    """Check again on the server. A stale or unrelated pair grants no merge rights."""
    if notes is None:
        notes = engine.store.all()
    by_id = {n["id"]: n for n in notes}
    a, b = by_id.get(left), by_id.get(right)
    if not a or not b or left == right or a["scope"] != b["scope"] or len(_eligible([a, b])) != 2:
        return None
    peers = [n for n in notes if n["scope"] == a["scope"] and memory.eligible(n)]
    states = memory._records(engine, peers, memory._today())
    if any(states[n["id"]]["state"] not in ("ready", "conflict") for n in (a, b)):
        return None
    protected = ledger.protected(notes)
    pairs, _ = _pair(engine, [a, b], None, protected)
    if not pairs and index:
        pairs, _ = _pair(engine, [a, b], index, protected)
    if not pairs:
        return None
    match = pairs[0]
    if match["left"] != left:
        for prefix, suffix in (
            ("", ""),
            ("expected_", ""),
            ("", "_quote"),
            ("merge_", ""),
            ("protected_", ""),
        ):
            x, y = prefix + "left" + suffix, prefix + "right" + suffix
            if x in match and y in match:
                match[x], match[y] = match[y], match[x]
    return match


def _merged(a, b, title, body, stamp):
    title, body, tags = clean(title, body, a["tags"] + b["tags"])
    _check(title)
    _check(body)
    aliases = [*a["aliases"], *b["aliases"], a["title"], b["title"]]
    sources = [*a["sources"], *b["sources"], f"note:{b['id']}@{b['sha256']}", "user:jarvis-review"]
    return {
        "title": title,
        "body": body,
        "tags": tags,
        "evidence": "user-reviewed",
        "aliases": list(dict.fromkeys(name for name in aliases if name != title)),
        "sources": list(dict.fromkeys(sources)),
        "reviewed_at": stamp,
        "last_editor": "jarvis",
        "summary": None,
        "as_of": None,
        "memory_checked_key": memory._key({**a, "title": title, "body": body, "as_of": None}),
        "memory_checked_at": memory._today().isoformat(),
        "review_after": min((n["review_after"] for n in (a, b) if n.get("review_after")), default=None),
    }


def reconcile(engine, left, right, expected_left, expected_right, keep, title="", body="", index=None):
    """Resolve a fresh pair only. Never accept a client-supplied match or confidence score."""
    if keep not in {"left", "right", "both", "merge"} or keep != "merge" and (title or body):
        raise ValueError("请核对处理方式，只有合并需要标题和正文")
    store = engine.store
    with store.transaction():
        notes = store.all()
        log, version = ledger.load(store)
        if store.warnings or store.governance_version != version:
            raise Conflict("知识库有文件告警或已更新，请刷新后核对")
        by_id = {n["id"]: n for n in notes}
        a, b = by_id.get(left), by_id.get(right)
        if (
            not a
            or not b
            or left == right
            or a["scope"] != b["scope"]
            or (a["sha256"], b["sha256"]) != (expected_left, expected_right)
        ):
            raise Conflict("笔记或范围已变化，请重新检查")
        match = comparison(engine, left, right, index, notes=notes)
        if not match:
            raise Conflict("这两条笔记已不符合核对条件，请重新检查")
        stamp = _now()
        writes = []
        if keep == "both":
            pairs = {**a.get("reviewed_pairs", {}), right: [signature(a), signature(b)]}
            writes.append((a, {"reviewed_pairs": pairs}, "distinct"))
        else:
            if keep == "right":
                a, b = b, a
            secondary = "right" if keep != "right" else "left"
            if match["protected_" + secondary]:
                raise Conflict("待归档笔记仍被引用，请先核对关联内容")
            if keep == "merge":
                if reason := match["merge_left"]:
                    raise Conflict(reason)
                writes.append((a, _merged(a, b, title, body, stamp), "combine"))
            writes.append(
                (
                    b,
                    {"status": "archived", "before_archive": "active", "replaced_by": a["id"]},
                    "supersede",
                )
            )
        unchanged = [b] if keep == "both" else [] if keep == "merge" else [a]
        return governance._commit_review(
            store, log, version, a["scope"], stamp, writes, unchanged=unchanged
        )
