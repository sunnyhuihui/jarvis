"""One read-only snapshot for organization previews, assistant pages and draft validation."""

import json
import re
from collections import Counter
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import memory
from .capture import _check
from .journal import _stamp
from .store import TZ

PAGE_SIZE = 20
_DAY = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
_INSTANT = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)"
)


def _now():
    return datetime.now(TZ)


class Window(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["incremental", "initialize", "rebuild"] = "incremental"
    hours: int | None = Field(default=None, ge=1, le=87600)
    start: str | None = Field(default=None, pattern=_DAY)
    end: str | None = Field(default=None, pattern=_DAY)
    since: str | None = Field(default=None, max_length=48)
    scope: str | None = Field(default=None, min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_window(self):
        if self.scope is not None:
            if self.scope.strip() != self.scope or len(self.scope.splitlines()) != 1:
                raise ValueError("范围应为非空单行文本，全部范围请省略 scope")
            _check(self.scope)
        if self.mode != "incremental":
            if any(value is not None for value in (self.hours, self.start, self.end, self.since)):
                raise ValueError("全量整理无需时间参数")
        elif self.since is not None:
            if any(x is not None for x in (self.start, self.end, self.hours)) or not _INSTANT.fullmatch(
                self.since
            ):
                raise ValueError("补漏请单独指定上次任务的截止时间")
            if not (start := _stamp(self.since)) or start > _now():
                raise ValueError("补漏时间无效")
        elif self.start or self.end:
            if not self.start or not self.end or self.hours is not None:
                raise ValueError("请选择最近小时数，或同时指定起止日期")
            if not date.fromisoformat(self.start) <= date.fromisoformat(self.end) <= _now().date():
                raise ValueError("起止日期应按顺序且不晚于今天")
        return self


def _bounds(window, until):
    now = _now()
    stop = now
    if until is not None:
        if not isinstance(until, str) or not _INSTANT.fullmatch(until):
            raise ValueError("请使用首次读取时返回的截止时间")
        stop = _stamp(until)
        if not stop or stop > now:
            raise ValueError("截止时间无效或晚于当前时间")
    if window.mode != "incremental":
        return None, stop
    if window.since:
        start = _stamp(window.since)
        if start is None or start >= stop:
            raise ValueError("补漏时间必须早于截止时间")
        return start, stop
    if window.start:
        start = datetime.combine(date.fromisoformat(window.start), time.min, TZ)
        end = datetime.combine(date.fromisoformat(window.end), time.max, TZ)
        if until is not None and stop.date() != end.date():
            raise ValueError("截止时间与结束日期不符")
        return start, min(stop, end)
    try:
        return stop - timedelta(hours=window.hours or 168), stop
    except OverflowError:
        raise ValueError("时间范围无效") from None


def _excluded(note, available, start, stop, calendar):
    if note.get("duplicate_of"):
        return "已折叠副本"
    if "digest_day" in note or "organize_key" in note:
        return "已有整理结果"
    if note["id"] not in available:
        if note["status"] in ("archived", "superseded"):
            return "已归档或被替代"
        if note["type"] == "source" or note["status"] == "source":
            return "来源资料"
        if not memory.eligible(note):
            return "待核实"
        state = memory._state(note, memory._today())["state"]
        # An otherwise ready record withheld by memory.available is in conflict.
        return {"muted": "暂停召回", "future": "尚未生效", "due": "待复核"}.get(state, "冲突")
    if start is not None:
        changed = _stamp(note["modified"])
        if changed is None:
            return "修改时间无效"
        if changed > stop or changed < start or (changed == start and not calendar):
            return "时间范围外"
    try:
        for field, value in note.items():
            _check(f"{field}: {value}")
    except ValueError:
        return "疑似凭据"
    scope = note["scope"]
    if len(scope) > 120 or scope.strip() != scope or len(scope.splitlines()) != 1:
        return "范围无效"
    return None


def select(engine, window: Window, *, until: str | None = None) -> tuple[dict, list[dict]]:
    """Only the caller's explicit public projection of notes may be sent to the assistant."""
    start, stop = _bounds(window, until)
    snapshot = engine.store.all()
    available = {n["id"] for n in memory.available(engine, snapshot=snapshot)}
    breakdown = Counter()
    notes = []
    for n in snapshot:
        if window.scope is not None and n["scope"] != window.scope:
            continue
        reason = _excluded(n, available, start, stop, bool(window.start))
        if reason:
            breakdown[reason] += 1
        else:
            notes.append(n)
    notes.sort(key=lambda n: (n["scope"], n["id"]))
    versions = [(n["scope"], n["id"], n["sha256"]) for n in notes]
    return {
        "eligible": len(notes),
        "excluded": sum(breakdown.values()),
        "pages": (len(notes) + PAGE_SIZE - 1) // PAGE_SIZE,
        "scopes": len({n["scope"] for n in notes}),
        "from": start.isoformat() if start else None,
        "until": stop.isoformat(),
        "breakdown": dict(breakdown),
        "fingerprint": sha256(json.dumps(versions, separators=(",", ":")).encode()).hexdigest(),
    }, notes
