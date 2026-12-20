"""Long-term context is a projection of the current vault, never a second copy of notes."""

import re
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256

from .engine import Engine, signature
from .journal import _eligible, _stamp, _today
from .store import Conflict

# Only a prompt to check freshness. A deadline never deletes or archives a note.
_INTERVALS = {"todo": 14, "project": 90, "event": 90, "decision": 180}
_LOCAL_SOURCE = re.compile(r"^(?:/|~|file:|[a-z]:[\\/]|\\\\)", re.IGNORECASE)


def public_sources(note):
    return ["[local file]" if _LOCAL_SOURCE.match(s.strip()) else s[:240] for s in note["sources"][:8]]


def eligible(note):
    return (
        _eligible(note)
        and not note.get("needs_metadata")
        and not (note.get("capture_mode") == "suggested" and not note.get("reviewed_at"))
    )


def _day(value):
    stamp = _stamp(value)
    return stamp.date() if stamp else None


def _key(note):
    # An external kb edit must not inherit verification of a previous statement.
    return sha256(f"{signature(note)}\n{note.get('as_of') or ''}".encode()).hexdigest()


def _state(n, today):
    mode = n.get("memory_mode", "normal")
    checked = (
        _day(n.get("memory_checked_at"))
        if n.get("memory_checked_key") and n.get("memory_checked_key") == _key(n)
        else None
    )
    effective = _day(n.get("as_of"))
    base = checked or effective or _day(n["created"])
    deadline = _day(n.get("review_after"))
    bad_date = (n.get("review_after") and not deadline) or (n.get("as_of") and not effective)
    interval = _INTERVALS.get(n["type"])
    if not interval and n["evidence"] in {"memory-derived", "document-snapshot"}:
        interval = 90
    if interval and base and not deadline:
        deadline = base + timedelta(days=min(interval, (date.max - base).days))
    state, reason = "ready", "已核实" if checked else "当前有效"
    if mode not in ("normal", "pinned", "muted"):
        mode = "muted"
    if mode == "muted":
        state, reason = "muted", "已暂停召回"
    elif (effective or _day(n["created"]) or today) > today:
        state, reason = "future", "尚未到适用日期"
    elif not checked and (bad_date or not base or n["evidence"] == "inferred"):
        state, reason = "due", "缺少可靠日期或证据，请核实"
    elif deadline and deadline <= today:
        state, reason = (
            "due",
            "已到指定复核日" if n.get("review_after") else f"已满 {interval} 天，需复核",
        )
    return {
        "id": n["id"],
        "sha256": n["sha256"],
        "mode": mode,
        "state": state,
        "reason": reason,
        "review_after": deadline.isoformat() if deadline else "",
        "checked_at": checked.isoformat() if checked else "",
    }


def _records(engine, notes, today):
    # Only current statements can block each other. A draft cannot suppress verified knowledge.
    records = {n["id"]: _state(n, today) for n in notes}
    # A published guide or digest cannot bypass its sources' availability.
    by_id = {n["id"]: n for n in notes}
    proofs = {}
    derived = [n for n in notes if n.get("organize_key") or n.get("digest_day")]
    for n in derived:
        _check_references(engine, n, records, by_id, proofs)
    ready = [n for n in notes if records[n["id"]]["state"] == "ready"]
    for pair in engine._issues(ready):
        if pair["kind"] == "conflict":
            for uid in (pair["left"], pair["right"]):
                records[uid].update(state="conflict", reason="存在尚未解决的冲突，请先在智能整理中核对")
    for n in derived:
        _check_references(engine, n, records, by_id, proofs)
    return records


def _check_references(engine, n, records, by_id, proofs):
    from .organize import references

    record = records[n["id"]]
    if record["state"] in ("future", "muted"):
        return
    try:
        refs = references(n)
    except ValueError:
        refs = []
    blocked = not refs or len(refs) > 100 or len({r.id for r in refs}) != len(refs)
    changed, carried = [], []
    for ref in refs[:100]:
        source = by_id.get(ref.id)
        if (
            not source
            or source["scope"] != n["scope"]
            or records[ref.id]["state"] != "ready"
            or source.get("organize_key")
            or source.get("digest_day")
        ):
            blocked = True
        elif source["sha256"] != ref.sha256:
            key = ref.id, ref.sha256
            if key not in proofs:
                proofs[key] = engine.store.same_evidence(source, ref.sha256)
            (carried if proofs[key] else changed).append(ref.id)
    record["reference_check"] = {"blocked": blocked, "changed": changed, "carried": carried}
    if blocked:
        record.update(state="due", reason="引用原文暂不可用，已暂停依赖它的整理结果")
    elif changed:
        record.update(state="due", reason="引用原文已变化或无法追溯旧版本，请先比对新内容")


def compare_reference(engine, uid, source_id):
    """Inspect the exact historical citation only when a publication needs rechecking."""
    from .organize import references

    notes = [n for n in engine.store.all() if eligible(n)]
    by_id = {n["id"]: n for n in notes}
    check = _records(engine, notes, _today()).get(uid, {}).get("reference_check") or {}
    if check.get("blocked") or source_id not in check.get("changed", []):
        raise Conflict("引用状态有变化，请刷新后重新核对")
    ref = next(r for r in references(by_id[uid]) if r.id == source_id)
    current = by_id[source_id]
    previous = engine.store.evidence_version(current, ref.sha256)

    def excerpt(note):
        return {
            k: note.get(k) for k in ("sha256", "title", "body", "type", "evidence", "as_of", "sources")
        }

    return {"current": excerpt(current), "previous": excerpt(previous) if previous else None}


def recheck(engine, uid, expected, references):
    """The reader must explicitly attest to the current versions, not just the publication."""
    from .organize import references as citations

    store = engine.store
    with store.transaction():
        notes = [n for n in store.all() if eligible(n)]
        by_id = {n["id"]: n for n in notes}
        n = by_id.get(uid)
        today = _today()
        status = _records(engine, notes, today).get(uid, {}).get("reference_check", {})
        if (
            not n
            or n["sha256"] != expected
            or not status.get("changed")
            or status.get("blocked")
            or store.warnings
        ):
            raise Conflict("请先检查当前笔记与原文状态")
        ids = [r.id for r in citations(n)]
        if [(r.id, r.sha256) for r in references] != [(k, by_id[k]["sha256"]) for k in ids]:
            raise Conflict("原文版本已变化，请重新核对")
        sources = [src for src in n["sources"] if not src.startswith("note:")]
        sources.extend(f"note:{r.id}@{r.sha256}" for r in references)
        return store.update(
            uid,
            expected,
            {
                "sources": sources,
                "last_editor": "jarvis",
                "memory_checked_at": today.isoformat(),
                "memory_checked_key": _key(n),
            },
        )


def available(engine, *, snapshot=None):
    """Shared guard for automatic answers, including semantic hits and linked notes."""
    notes = [n for n in (engine.store.all() if snapshot is None else snapshot) if eligible(n)]
    records = _records(engine, notes, _today())
    return [n for n in notes if records[n["id"]]["state"] == "ready"]


def _name_pattern(name):
    return re.compile(r"(?<![a-z0-9_#-])" + re.escape(name) + r"(?![a-z0-9_-])", re.IGNORECASE)


def _resolve(scopes, scope, project, query):
    if scope is not None:
        if project is not None or not scope.strip():
            raise ValueError("请选择一个明确范围，或只提供项目名")
        return scope, "explicit"
    if project is not None:
        if not project.strip() or any(c in project for c in "/\\\r\n"):
            raise ValueError("请只提供项目短名，不要传递路径")
        matches = [s for s in scopes if s.casefold() == project.strip().casefold()]
    else:
        # ASCII boundaries allow a Chinese sentence containing an English project name.
        matches = [s for s in scopes if s != "global" and len(s) >= 2 and _name_pattern(s).search(query)]
        if not matches:
            return "global", "default"
    if len(matches) != 1:
        return "", "ambiguous" if matches else "unknown"
    return matches[0], "project" if project else "query"


def rank_ready(ready, target, query, limit, index):
    from .recall import rank

    if target != "global" and not any(c in query for c in '"“”'):
        query = _name_pattern(target).sub(" ", query).strip()
    return rank(ready, query.strip(), limit=limit, index=index)


def context(
    engine: Engine, query="", *, scope=None, project=None, limit=6, index=None, panel=False, day=None
):
    """One scope per invocation. Only the local management UI may enumerate scopes and hidden IDs."""
    from .passages import locate
    from .practices import practices

    if len(query) > 500 or not 1 <= limit <= 12:
        raise ValueError("查询最多 500 个字符，条数为 1 至 12")
    today = day or _today()
    notes = [n for n in engine.store.all() if eligible(n)]
    counts = Counter(n["scope"] for n in notes)
    counts.setdefault("global", 0)
    target, via = _resolve(counts, scope, project, query)
    scoped = [n for n in notes if n["scope"] == target]
    catalog = _records(engine, notes if panel else scoped, today)
    records = {n["id"]: catalog[n["id"]] for n in scoped}
    ready = [n for n in scoped if records[n["id"]]["state"] == "ready"]
    by_id = {n["id"]: n for n in ready}
    items, warning = [], ""
    if not target:
        warning = "无法唯一确定项目，请指定准确的 scope。"
    elif target not in counts:
        warning = "此范围暂无已确认的记忆。"
    elif ready:
        # A scope name need not occur in every note filed under that project.
        items, warning = rank_ready(ready, target, query, limit, index)
        if target != "global" and not any(c in query for c in '"“”'):
            query = _name_pattern(target).sub(" ", query).strip()
    for item in items:
        n = by_id[item["id"]]
        item.update(
            title=n["title"],
            location=locate(n["body"], item["excerpt"]),
            agent=n.get("agent"),
            modified=n["modified"],
            type=n["type"],
            sha256=n["sha256"],
            scope=target,
            as_of=str(n.get("as_of") or ""),
            evidence=n["evidence"],
            sources=public_sources(n),
            checked_at=records[n["id"]]["checked_at"],
            review_after=records[n["id"]]["review_after"],
        )
    habits = practices(ready, limit=5)
    if not panel and query.strip():
        hits = {i["id"] for i in items}
        habits = [p for p in habits if any(ex["id"] in hits for ex in p["examples"])]
    result = {
        "date": today.isoformat(),
        "scope": target,
        "resolved_by": via,
        "items": items,
        "practices": habits[: 5 if panel else 2],
        "warning": warning,
        "pending_review": sum(r["state"] in ("due", "conflict") for r in records.values()),
    }
    if panel:
        due = Counter(n["scope"] for n in notes if catalog[n["id"]]["state"] == "due")
        result["records"] = list(records.values())
        result["scopes"] = [
            {"scope": k, "count": v, "due": due[k]}
            for k, v in sorted(counts.items(), key=lambda kv: (kv[0] != "global", -kv[1], kv[0]))
        ]
    return result


def manage(engine, note_id, expected, action, review_after=None, *, actor="jarvis"):
    today = _today()
    store = engine.store
    with store.transaction():
        note = store.get(note_id)
        if note["sha256"] != expected:
            raise Conflict("记忆已更改，请刷新后核对原文")
        if not eligible(note):
            raise ValueError("只可管理已确认的有效笔记")
        if (action == "schedule") != (review_after is not None):
            raise ValueError("设置复核时需单独提供日期")
        peers = [n for n in store.all() if eligible(n) and n["scope"] == note["scope"]]
        record = _records(engine, peers, today)[note_id]
        state, mode = record["state"], record["mode"]
        check = record.get("reference_check", {})
        if action == "verify" and (check.get("changed") or check.get("blocked")):
            raise Conflict("请先打开整理成果，核对引用原文")
        if action == "pin" and state == "ready":
            changes = {"memory_mode": "pinned"}
        elif action == "mute":
            changes = {"memory_mode": "muted"}
        elif (action == "resume" and mode == "muted") or (action == "unpin" and mode == "pinned"):
            changes = {"memory_mode": "normal"}
        elif action == "verify" and state in ("ready", "due"):
            changes = {
                "memory_checked_at": today.isoformat(),
                "memory_checked_key": _key(note),
                "review_after": None,
            }
        elif action == "schedule" and state == "ready":
            when = _day(review_after)
            if not when or when.isoformat() != review_after or when <= today:
                raise ValueError("请选择今天以后的复核日期")
            changes = {"review_after": when.isoformat()}
        else:
            raise ValueError("当前状态不支持此操作，请先检查记忆状态")
        changes["last_editor"] = actor
        return store.update(note_id, expected, changes)
