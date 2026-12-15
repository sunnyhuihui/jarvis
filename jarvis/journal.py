"""Daily review and a source-backed view of personal memories."""

import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from .engine import signature
from .insights import _GENERIC_TAGS, _text
from .store import LAYERS, TZ, Conflict, Store, _atomic_write

PROGRESS = Path(".jarvis/reviews.json")
_LIMIT = 5
_RATINGS = {"again", "good", "easy"}


def _today():
    return datetime.now(TZ).date()


def _stamp(value):
    try:
        stamp = datetime.fromisoformat(str(value))
        return stamp.astimezone(TZ) if stamp.tzinfo else stamp.replace(tzinfo=TZ)
    except (ValueError, OverflowError):
        return None


def _eligible(note):
    path = note.get("path")
    return (
        note.get("status") == "active"
        and note.get("type") not in {"source", "index"}
        and not note.get("duplicate_of")
        and (not path or path.split("/", 1)[0] in LAYERS)
    )


def _load(store):
    """Never truncate damaged or unsupported progress while processing a rating."""
    path = store._path(PROGRESS)
    if not path.exists():
        return [], None
    if not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("请检查 .jarvis/reviews.json 的文件类型和大小")
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        events = data["events"]
        if type(data["version"]) is not int or data["version"] != 1 or not isinstance(events, list):
            raise ValueError
        last_day, seen = None, set()
        for event in events:
            day = date.fromisoformat(event["date"])
            if last_day != day:
                if last_day and last_day > day:
                    raise ValueError
                last_day = day
                seen.clear()
            if (
                day.isoformat() != event["date"]
                or not re.fullmatch("[a-z0-9][a-z0-9-]{1,100}", event["id"])
                or not re.fullmatch("[0-9a-f]{64}", event["key"])
                or event["id"] in seen
                or len(seen) >= _LIMIT
                or event["rating"] not in _RATINGS
                or type(event["interval"]) is not int
                or not 1 <= event["interval"] <= 90
                or day > date.max - timedelta(days=event["interval"])
            ):
                raise ValueError
            seen.add(event["id"])
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("复习进度文件无效，请检查 .jarvis/reviews.json。原文件已保留。") from None
    return events, sha256(raw.encode()).hexdigest()


def _due(event):
    return date.fromisoformat(event["date"]) + timedelta(days=event["interval"])


def _streak(days, day):
    if day not in days:
        day -= timedelta(days=1)
    count = 0
    while day in days:
        count += 1
        day -= timedelta(days=1)
    return count


def daily(store: Store, day: date | None = None) -> dict:
    """Build the dashboard without writing a cache or taking a filesystem lock."""
    day = day or _today()
    records = store.all()
    notes = {n["id"]: n for n in records if _eligible(n)}
    summaries = sorted(
        (
            n
            for n in records
            if (n.get("digest_day") or n.get("organize_key"))
            and n["status"] in ("active", "needs-review")
        ),
        key=lambda n: n["created"],
        reverse=True,
    )
    events, _ = _load(store)
    days, latest, reviewed = set(), {}, []
    for event in events:
        when = date.fromisoformat(event["date"])
        if when > day:
            continue
        days.add(when)
        uid = event["id"]
        if when == day:
            reviewed.append(uid)
        latest[uid] = event

    week = [day - timedelta(days=i) for i in range(6, -1, -1)]
    created, modified = defaultdict(list), defaultdict(list)
    due, candidates = {}, []
    for uid, note in notes.items():
        first = _stamp(note["created"])
        last = _stamp(note["modified"])
        if first and first.date() > day:
            continue
        if first:
            created[first.date()].append((first, uid))
        if last and (not first or first.date() < last.date()):
            modified[last.date()].append((last, uid))
        event = latest.get(uid)
        if event and event["key"] == signature(note):
            due[uid] = _due(event)
        if uid in reviewed or (uid in due and due[uid] > day):
            continue
        # Scheduled reviews before discoveries, then favorites and reusable material.
        candidates.append(
            (
                due.get(uid, date.max),
                note.get("starred") is not True,
                note["type"] not in {"knowledge", "method"},
                (last or first).date() if last or first else date.max,
                uid,
            )
        )

    remaining = max(0, _LIMIT - len(reviewed))
    return {
        "date": day.isoformat(),
        "summaries": [n["id"] for n in summaries[:7]],
        "recent": [uid for _, uid in sorted(modified[day], reverse=True)],
        "created": [uid for _, uid in sorted(created[day], reverse=True)],
        "activity": [
            {"date": d.isoformat(), "created": len(created[d]), "modified": len(modified[d])}
            for d in week
        ],
        "queue": [row[-1] for row in sorted(candidates)[:remaining]],
        "reviewed": [uid for uid in reviewed if uid in notes],
        "overdue": sum(d < day for d in due.values()),
        "next_due": {uid: d.isoformat() for uid, d in due.items()},
        "streak": _streak(days, day),
    }


def review(store: Store, id: str, expected: str, rating: str) -> dict:
    if rating not in _RATINGS:
        raise ValueError("请选择有效的复习结果")
    with store.transaction():
        note = store.get(id)
        if note["sha256"] != expected:
            raise Conflict("笔记已变更，请重新阅读后再评分")
        if not _eligible(note):
            raise ValueError("只能复习当前有效的笔记")
        today = _today()
        events, digest = _load(store)
        if events and events[-1]["date"] > today.isoformat():
            raise Conflict("复习记录晚于今天，请核对系统时间")
        if sum(e["date"] == today.isoformat() for e in events) >= _LIMIT:
            raise Conflict("今日复习已完成")
        previous = next((event for event in reversed(events) if event["id"] == id), None)
        key = signature(note)
        interval = 0
        if previous:
            if previous["date"] == today.isoformat():
                raise Conflict("今天已经复习过这条笔记")
            if previous["key"] == key:
                if _due(previous) > today:
                    raise Conflict("这条笔记尚未到复习时间")
                interval = previous["interval"]
        gap = {"again": 1, "good": max(3, interval * 2), "easy": max(7, interval * 3)}[rating]
        result = {"id": id, "date": today.isoformat(), "rating": rating, "interval": min(90, gap)}
        events.append({**result, "key": key})
        content = json.dumps({"version": 1, "events": events}, separators=(",", ":")) + "\n"
        _atomic_write(store._path(PROGRESS), content.encode(), expected=digest)
    return {**result, "next_due": _due(result).isoformat()}


def profile(notes: list[dict]) -> dict:
    """Show stated facts and separate, frequency-only topic suggestions."""
    facts, preferences, profiles = [], [], []
    topics, names = defaultdict(list), {}
    stated = [
        n
        for n in notes
        if _eligible(n) and n.get("evidence") == "user-stated" and not n.get("source_ref")
    ]
    # External edits can create two active values under the same key.
    counts = Counter((n.get("scope"), n["fact_key"]) for n in stated if n.get("fact_key"))
    oldest = datetime.min.replace(tzinfo=TZ)
    for note in sorted(stated, key=lambda n: _stamp(n.get("modified")) or oldest, reverse=True):
        uid = note["id"]
        if note.get("fact_key"):
            if counts[note.get("scope"), note["fact_key"]] > 1:
                continue
            facts.append(uid)
        elif note.get("type") == "preference":
            preferences.append(uid)
        elif note.get("type") == "profile":
            profiles.append(uid)
        seen = set()
        for tag in note.get("tags") or []:
            name = tag.strip().lstrip("#").strip()
            key = _text(name)
            if key and key not in _GENERIC_TAGS and key not in seen:
                names.setdefault(key, name)
                topics[key].append(uid)
                seen.add(key)
    common = sorted((k for k in topics if len(topics[k]) >= 2), key=lambda k: (-len(topics[k]), k))
    return {
        "facts": facts,
        "preferences": preferences,
        "profiles": profiles,
        "interests": [{"tag": names[k], "count": len(topics[k]), "ids": topics[k]} for k in common[:8]],
    }
