"""Read-only indicators with traceable examples, not inferred personal attributes."""

from collections import Counter, defaultdict
from datetime import timedelta

from . import memory
from .governance import _safe
from .insights import _GENERIC_TAGS, _text, fingerprint
from .practices import practices


def _eligible(n):
    return (
        memory.eligible(n)
        and n["type"] not in ("profile", "preference")
        and not n.get("fact_key")
        and not any(n.get(k) for k in ("source_ref", "organize_key", "digest_day"))
        and n["evidence"] in ("user-stated", "user-reviewed", "conversation-derived")
        and _safe(n)
    )


def report(engine, days=30, scope=None):
    if days not in (7, 30, 90) or (scope is not None and (not scope.strip() or len(scope) > 120)):
        raise ValueError("请选择 7、30 或 90 天和有效范围")
    today = memory._today()
    start = today - timedelta(days=days - 1)
    previous = start - timedelta(days=days)
    notes = engine.store.all()
    linked = {n["source_ref"] for n in notes if memory.eligible(n) and n.get("source_ref")}
    if scope is not None:
        notes = [n for n in notes if n["scope"] == scope]
    by_id = {n["id"]: n for n in notes}
    states = memory._records(engine, [n for n in notes if memory.eligible(n)], today)
    before, current = {}, {}
    seen = set()
    stamps = {n["id"]: memory._day(n.get("as_of") or n.get("created")) for n in notes}
    for n in sorted(notes, key=lambda n: (str(stamps[n["id"]] or ""), n["id"]), reverse=True):
        uid = n["id"]
        stamp = stamps[uid]
        if (
            not stamp
            or not previous <= stamp <= today
            or states.get(uid, {}).get("state") != "ready"
            or not _eligible(n)
        ):
            continue
        key = n["scope"], _text(n["title"]), fingerprint(n)
        if key in seen:
            continue
        seen.add(key)
        group = current if stamp >= start else before
        group[uid] = n

    names = {}
    topics = defaultdict(list)
    projects = defaultdict(list)
    dates = Counter(stamps[uid] for uid in current)
    by_day = defaultdict(list)
    for uid in current:
        by_day[stamps[uid].isoformat()].append(uid)
    for uid, n in (current | before).items():
        projects[n["scope"]].append(uid)
        unique = set()
        for tag in n.get("tags", []):
            name = tag.strip().lstrip("#").strip()
            label = _text(name)
            if label and label not in _GENERIC_TAGS and label not in unique:
                topics[label].append(uid)
                names.setdefault(label, name)
                unique.add(label)

    def compare(groups, field):
        result = []
        for key, ids in groups.items():
            count = sum(uid in current for uid in ids)
            result.append(
                {
                    field: names[key] if field == "tag" else key,
                    "current": count,
                    "previous": len(ids) - count,
                    "ids": ids[:6],
                }
            )
        return sorted(result, key=lambda r: (-r["current"], -r["previous"], r[field]))[:8]

    gaps = []

    def gap(kind, ids, scope=None):
        if ids:
            gaps.append({"kind": kind, "count": len(ids), "ids": ids[:5], "scope": scope})

    gap("verify", [uid for uid, s in states.items() if s["state"] in ("due", "conflict")])
    gap("source", [uid for uid, n in by_id.items() if n["status"] == "source" and uid not in linked])
    for name, ids in sorted(projects.items(), key=lambda pair: -len(pair[1])):
        recent = [uid for uid in ids if uid in current]
        if (
            name != "global"
            and len(recent) >= 3
            and len({stamps[uid] for uid in recent}) >= 2
            and not any(current[uid]["type"] == "method" for uid in recent)
        ):
            gap("method", recent, name)
            if len(gaps) >= 5:
                break

    patterns = practices(list(current.values()))
    for item in patterns:
        for example in item["examples"]:
            example["sha256"] = by_id[example["id"]]["sha256"]
    return {
        "date": today.isoformat(),
        "from": start.isoformat(),
        "previous_from": previous.isoformat(),
        "days": days,
        "count": len(current),
        "previous": len(before),
        "active_days": len(dates),
        "by_day": dict(by_day),
        "series": [dates[start + timedelta(days=i)] for i in range(days)],
        "topics": compare(topics, "tag"),
        "projects": compare(projects, "scope"),
        "decisions": [uid for uid, n in current.items() if n["type"] == "decision"],
        "methods": [uid for uid, n in current.items() if n["type"] == "method"],
        "practices": patterns,
        "gaps": gaps,
    }
