"""Private per-vault agenda. Times are minute-precision Beijing wall times, like daily review."""

import calendar
import heapq
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import governance, memory
from .capture import _SECRET
from .models import Models
from .store import TZ, Conflict

Repeat = Literal["once", "daily", "weekdays", "weekly", "monthly"]
_FORMAT = "%Y-%m-%dT%H:%M"


def now():
    return datetime.now(TZ).replace(second=0, microsecond=0)


def _time(value):
    return datetime.strptime(value, _FORMAT).replace(tzinfo=TZ)


def _stamp(stamp):
    return stamp.strftime(_FORMAT)


def _next(time, repeat, anchor):
    if repeat == "once":
        return None
    if repeat == "monthly":
        year, month = time.year + (time.month == 12), time.month % 12 + 1
        return time.replace(year=year, month=month, day=min(anchor, calendar.monthrange(year, month)[1]))
    days = 7 if repeat == "weekly" else 3 if repeat == "weekdays" and time.weekday() == 4 else 1
    return time + timedelta(days=days)


def _cycle(item, current):
    """Return latest missed (or first scheduled) occurrence and its successor. Never drift on snooze."""
    due = _time(item["due"])
    repeat = item["repeat"]
    if due < current and repeat != "once":
        days = (current - due).days
        if repeat == "monthly":
            months = (current.year - due.year) * 12 + current.month - due.month
            if months > 1:
                year, month = current.year - (current.month == 1), (current.month - 2) % 12 + 1
                due = due.replace(
                    year=year, month=month, day=min(item["anchor"], calendar.monthrange(year, month)[1])
                )
        else:
            due += timedelta(days=days if repeat == "daily" else days // 7 * 7)
    future = _next(due, repeat, item["anchor"])
    while future and future <= current:
        due, future = future, _next(future, repeat, item["anchor"])
    return _stamp(due), _stamp(future) if future else None


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=180)
    scope: str = Field(default="global", min_length=1, max_length=120)
    due: str | None = None
    repeat: Repeat = "once"
    kind: Literal["todo", "briefing", "health", "morning", "evening"] = "todo"
    priority: bool = False
    shared: bool = False

    @field_validator("title", "scope")
    @classmethod
    def line(cls, value):
        if not value.isprintable() or _SECRET.search(value):
            raise ValueError("请使用单行文字，移除凭证和特殊控制字符")
        return value

    @model_validator(mode="after")
    def calendar(self):
        if self.kind in ("morning", "evening") and self.scope != "global":
            raise ValueError("晨晚报汇总本机各项目的安排")
        if self.kind != "todo" and self.shared:
            raise ValueError("定时检查只在本机执行")
        if self.due is None:
            if self.repeat != "once" or self.kind != "todo":
                raise ValueError("请指定第一次执行时间")
        else:
            time = _time(self.due)
            if _stamp(time) != self.due or not 2000 <= time.year <= 2100:
                raise ValueError("请指定有效的北京时间 YYYY-MM-DDTHH:MM")
            if self.repeat == "weekdays" and time.weekday() >= 5:
                raise ValueError("工作日提醒的第一次执行日期应为周一至周五")
        return self


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plans: list[Plan] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def private(self):
        if any(plan.shared or plan.kind != "todo" for plan in self.plans):
            raise ValueError("批量输入仅支持私人待办")
        return self


class Slot(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    version: int = Field(ge=1, le=2**53 - 1)
    due: str = Field(max_length=16)


class Arrange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start: str = Field(default="09:00", pattern=r"^\d{2}:\d{2}$")
    end: str = Field(default="18:00", pattern=r"^\d{2}:\d{2}$")
    minutes: Literal[15, 30, 45, 60] = 30
    lunch: bool = True
    overdue: bool = False
    scope: str = Field(default="", max_length=120)
    confirm: list[Slot] | None = Field(default=None, min_length=1, max_length=96)

    @model_validator(mode="after")
    def validate_range(self):
        start, end = _time(self.date + "T" + self.start), _time(self.date + "T" + self.end)
        if start >= end or self.date < _stamp(now())[:10] or start.year > 2100:
            raise ValueError("请选择今天或以后的有效时段")
        if self.confirm and len({s.id for s in self.confirm}) != len(self.confirm):
            raise ValueError("不能重复安排同一个待办")
        return self


def _occurrences(item, day):
    """Project a single Beijing day without advancing the real schedule."""
    if not item["due"]:
        return set()
    stamps = set()
    if item["snoozed"] and item["next"][:10] == day:
        stamps.add(item["next"])
    due, _ = _cycle(item, _time(day + "T23:59"))
    if due[:10] == day and (not item["snoozed"] or due != item["due"]):
        stamps.add(due)
    return stamps


def _suggest(items, prefs, current):
    start = _time(prefs.date + "T" + prefs.start)
    end = _time(prefs.date + "T" + prefs.end)
    gap = timedelta(minutes=prefs.minutes)
    noon = start.replace(hour=12, minute=0)
    queue, occupied = [], []
    days = {_stamp(d)[:10] for d in (start - gap, start, end + gap)}
    for item in items:
        due = item["next"] if item["snoozed"] else item["due"]
        late = due and due < _stamp(current) and not item["snoozed"] and item["repeat"] == "once"
        if (not prefs.scope or item["scope"] == prefs.scope) and (not due or (late and prefs.overdue)):
            queue.append(item)
        if due:
            for day in days:
                occupied.extend(_time(at) for at in _occurrences(item, day))
    queue.sort(key=lambda t: (not t["priority"], t["due"] or "z", t["created"]))
    slots = []
    while start + gap <= end and len(slots) < len(queue):
        lunch = prefs.lunch and start < noon + timedelta(hours=1) and start + gap > noon
        if start > current and not lunch and all(abs(start - t) >= gap for t in occupied):
            item = queue[len(slots)]
            slots.append(Slot(id=item["id"], version=item["version"], due=_stamp(start)))
        start += gap
    return slots, len(queue) - len(slots)


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["edit", "complete", "reopen", "delete", "snooze", "dismiss"]
    expected: int = Field(ge=1, le=2**53 - 1)
    plan: Plan | None = None
    minutes: Literal[10, 60] | None = None

    @model_validator(mode="after")
    def fields(self):
        if (self.action == "edit") != bool(self.plan) or (self.action == "snooze") != bool(self.minutes):
            raise ValueError("请选择与操作匹配的参数")
        return self


def _item(row):
    item = dict(row)
    for key in ("shared", "priority", "alert", "snoozed"):
        item[key] = bool(item[key])
    return item


def _schedule(plan):
    return {
        **plan.model_dump(),
        "next": plan.due,
        "anchor": _time(plan.due).day if plan.due else 0,
        "alert": False,
        "snoozed": False,
        "finished": None,
        "result": "",
    }


class Agenda:
    """Only explicit shared todos enter MCP. Neither the database nor job runs are knowledge."""

    def __init__(self, engine, directory: Path | None = None):
        self.engine = engine
        account = Models(engine.store.root)
        folder = directory or account.path.parent.parent / "planner"
        self.path = folder / (account.account + ".sqlite3")
        self.warning = ""

    @contextmanager
    def _db(self, *, write=False):
        path = self.path
        if (
            path.is_symlink()
            or path.parent.is_symlink()
            or path.resolve().is_relative_to(self.engine.store.root)
        ):
            raise ValueError("请将待办保存在知识库外的本机目录")
        if not write and not path.exists():
            yield None
            return
        if write:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                path.touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                pass
        db = sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                if write:
                    db.execute("""CREATE TABLE IF NOT EXISTS plans (
                        id TEXT PRIMARY KEY, title TEXT, scope TEXT, due TEXT, repeat TEXT, kind TEXT,
                        priority INTEGER, shared INTEGER, agent TEXT, created TEXT, finished TEXT, version INTEGER,
                        anchor INTEGER, next TEXT, alert INTEGER, snoozed INTEGER, result TEXT
                    )""")
                    db.execute("""CREATE TABLE IF NOT EXISTS runs (
                        id INTEGER PRIMARY KEY, plan TEXT REFERENCES plans(id) ON DELETE CASCADE,
                        action TEXT, stamp TEXT, result TEXT, actor TEXT
                    )""")
                elif not db.execute("SELECT 1 FROM sqlite_master WHERE name='plans'").fetchone():
                    # An overlapping first create may have opened the file before its transaction.
                    yield None
                    return
                yield db
        finally:
            db.close()

    @staticmethod
    def _completed(db, date):
        # Reopening a one-off task must remove it from both today's count and the evening brief.
        return [
            dict(r)
            for r in db.execute(
                """SELECT id,title,scope,finished AS at FROM plans
               WHERE kind='todo' AND substr(finished,1,10)=?
               UNION ALL
               SELECT p.id,p.title,p.scope,r.stamp AS at FROM runs r JOIN plans p ON p.id=r.plan
               WHERE r.action='complete' AND substr(r.stamp,1,10)=?
               AND p.kind='todo' AND p.repeat!='once' ORDER BY at DESC""",
                (date, date),
            )
        ]

    def list(self):
        stamp = _stamp(now())
        with self._db() as db:
            completed = [r["id"] for r in self._completed(db, stamp[:10])] if db else []
            items = (
                [_item(r) for r in db.execute("SELECT * FROM plans ORDER BY rowid DESC")] if db else []
            )
            runs = (
                [dict(r) for r in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 60")]
                if db
                else []
            )
        return {
            "now": stamp,
            "items": items,
            "runs": runs,
            "completed_today": completed,
            "warning": self.warning,
        }

    def project(self, scope, *, query="", limit=6, index=None):
        result = memory.context(self.engine, query, scope=scope, limit=limit, index=index)
        with self._db() as db:
            rows = (
                db.execute(
                    """SELECT id,title,due,repeat,priority,version,agent,
                       CASE WHEN snoozed THEN next END AS snoozed_until FROM plans
                   WHERE scope=? AND shared=1 AND kind='todo' AND finished IS NULL
                   ORDER BY priority DESC, due IS NULL, due, rowid DESC LIMIT 31""",
                    (scope,),
                ).fetchall()
                if db
                else []
            )
        result["todos"] = [dict(row, priority=bool(row["priority"])) for row in rows[:30]]
        result["todos_truncated"] = len(rows) > 30
        return result

    def create(self, plan, *, actor="jarvis"):
        with self._db(write=True) as db:
            return self._insert(db, plan, actor)

    @staticmethod
    def _insert(db, plan, actor):
        existing = db.execute(
            """SELECT * FROM plans WHERE finished IS NULL AND
            title=? AND scope=? AND due IS ? AND repeat=? AND kind=? AND shared=?""",
            (plan.title, plan.scope, plan.due, plan.repeat, plan.kind, plan.shared),
        ).fetchone()
        if existing:
            return _item(existing)
        item = dict(_schedule(plan), id=uuid4().hex, agent=actor, created=_stamp(now()), version=1)
        db.execute(
            """INSERT INTO plans VALUES (
            :id,:title,:scope,:due,:repeat,:kind,:priority,:shared,:agent,:created,:finished,:version,
            :anchor,:next,:alert,:snoozed,:result)""",
            item,
        )
        return _item(item)

    def batch(self, request):
        with self._db(write=True) as db:
            for plan in request.plans:
                self._insert(db, plan, "jarvis")
            return {"created": db.total_changes, "duplicates": len(request.plans) - db.total_changes}

    def arrange(self, request):
        """Recompute and validate the selected slots under the same lock as the writes."""
        with self._db(write=bool(request.confirm)) as db:
            items = (
                [
                    _item(r)
                    for r in db.execute(
                        "SELECT * FROM plans WHERE kind='todo' AND finished IS NULL ORDER BY rowid"
                    )
                ]
                if db
                else []
            )
            slots, remaining = _suggest(items, request, now())
            if not request.confirm:
                return {"slots": [s.model_dump() for s in slots], "remaining": remaining}
            if any(choice not in slots for choice in request.confirm):
                raise Conflict("空档或待办已变化，请重新预览排期")
            lookup = {item["id"]: item for item in items}
            for choice in request.confirm:
                item = lookup[choice.id]
                item.update(
                    due=choice.due,
                    next=choice.due,
                    anchor=_time(choice.due).day,
                    alert=False,
                    snoozed=False,
                )
                self._save(db, item)
            return {"scheduled": len(request.confirm)}

    def report(self, period):
        """Live details stay in this vault's private view. Persist only the numeric summary."""
        current = now()
        stamp = _stamp(current)
        date = stamp[:10]
        tomorrow = _stamp(current + timedelta(days=1))[:10]
        late, today, upcoming, done = [], [], [], []
        unscheduled = 0
        with self._db() as db:
            if db:
                done = self._completed(db, date)
                for row in db.execute("SELECT * FROM plans WHERE kind='todo' AND finished IS NULL"):
                    item = {
                        "id": row["id"],
                        "title": row["title"],
                        "scope": row["scope"],
                        "priority": bool(row["priority"]),
                    }
                    due = row["next"] if row["snoozed"] else row["due"]
                    if not due:
                        unscheduled += 1
                        continue
                    if due < stamp:
                        late.append(dict(item, at=due))
                    for at in _occurrences(row, date):
                        if at >= stamp:
                            today.append(dict(item, at=at))
                    for at in _occurrences(row, tomorrow):
                        upcoming.append(dict(item, at=at))
        for group in (late, today, upcoming):
            group.sort(key=lambda t: (t["at"], not t["priority"]))
        if period == "morning":
            summary = f"晨报 · 今日还有 {len(today)} 项，逾期 {len(late)} 项，未排期 {unscheduled} 项。"
        else:
            summary = f"晚报 · 今日完成 {len(done)} 次，今日待处理 {len(late) + len(today)} 项，明日 {len(upcoming)} 项。"
        return {
            "summary": summary,
            "now": stamp,
            "late": late,
            "today": today,
            "tomorrow": upcoming,
            "done": done,
            "unscheduled": unscheduled,
        }

    @staticmethod
    def _save(db, item):
        item["version"] += 1
        db.execute(
            """UPDATE plans SET title=:title,scope=:scope,due=:due,repeat=:repeat,
            kind=:kind,priority=:priority,shared=:shared,finished=:finished,version=:version,
            anchor=:anchor,next=:next,alert=:alert,snoozed=:snoozed,result=:result WHERE id=:id""",
            item,
        )
        return _item(item)

    @staticmethod
    def _log(db, item, action, stamp, actor):
        db.execute(
            "INSERT INTO runs(plan,action,stamp,result,actor) VALUES (?,?,?,?,?)",
            (item["id"], action, stamp, item["result"], actor),
        )
        db.execute("DELETE FROM runs WHERE id <= (SELECT MAX(id)-500 FROM runs)")

    def change(self, uid, update, *, actor="jarvis", shared_scope=None):
        with self._db(write=True) as db:
            row = db.execute("SELECT * FROM plans WHERE id=?", (uid,)).fetchone()
            if not row or (
                shared_scope is not None
                and (
                    not row["shared"]
                    or row["scope"] != shared_scope
                    or row["kind"] != "todo"
                    or update.action != "complete"
                )
            ):
                raise KeyError(uid)
            item = _item(row)
            if item["version"] != update.expected:
                raise Conflict("待办已在别处更新，请刷新后再操作")
            current = now()
            action = update.action
            if action == "delete":
                db.execute("DELETE FROM plans WHERE id=?", (uid,))
                return {"deleted": True}
            if action == "dismiss" and item["alert"]:
                item["alert"] = False
            elif action == "reopen" and item["finished"] and item["kind"] == "todo":
                item.update(
                    finished=None, next=item["due"] if (item["due"] or "") > _stamp(current) else None
                )
            elif item["finished"]:
                raise ValueError("任务已结束")
            elif action == "edit":
                plan = update.plan
                same_job = plan.kind == "todo" or plan.scope == item["scope"]
                if same_job and (plan.due, plan.repeat, plan.kind) == (
                    item["due"],
                    item["repeat"],
                    item["kind"],
                ):
                    item.update(plan.model_dump())
                else:
                    item.update(_schedule(plan))
            elif action == "complete" and item["kind"] == "todo":
                item.update(alert=False, snoozed=False)
                if item["repeat"] == "once":
                    item.update(finished=_stamp(current), next=None)
                else:
                    _, future = _cycle(item, current)
                    item.update(due=future, next=future)
                self._log(db, item, action, _stamp(current), actor)
            elif (
                action == "snooze"
                and item["kind"] == "todo"
                and item["due"]
                and item["due"] <= _stamp(current)
            ):
                later = _stamp(current + timedelta(minutes=update.minutes))
                _, future = _cycle(item, current)
                item.update(next=min(future or later, later), alert=False, snoozed=True)
            else:
                raise ValueError("当前状态不支持这项操作")
            return self._save(db, item)

    def _summary(self, item):
        scope = item["scope"]
        if item["kind"] in ("morning", "evening"):
            return self.report(item["kind"])["summary"]
        if item["kind"] == "health":
            info = governance.summary(self.engine, scope)
            score = info["score"]
            value = f"{score}%" if score is not None else "暂无数据"
            return (
                f"健康度 {value}，{info['total']} 条记录，{info['affected']} 条待处理。"
                f"可自动处理 {sum(info['automatic'].values())} 项，需复核 {sum(info['review'].values())} 项。"
            )
        info = memory.context(self.engine, scope=scope)
        stamp = _stamp(now())
        with self._db() as db:
            count, late, today, priority = db.execute(
                """WITH queue AS (
                       SELECT CASE WHEN snoozed THEN next ELSE due END AS at_time, priority
                       FROM plans WHERE scope=? AND kind='todo' AND finished IS NULL
                   ) SELECT COUNT(*), COUNT(*) FILTER (WHERE at_time < ?),
                       COUNT(*) FILTER (WHERE at_time >= ? AND substr(at_time,1,10)=?),
                       COUNT(*) FILTER (WHERE priority) FROM queue""",
                (scope, stamp, stamp, stamp[:10]),
            ).fetchone()
        return (
            f"{count} 项待办，逾期 {late} 项，今天 {today} 项未到期，重要 {priority} 项。"
            f"{info['pending_review']} 条记忆需核对，可回看 {len(info['items'])} 条项目依据。"
        )

    @contextmanager
    def running(self):
        stopped = Event()

        def poll():
            while not stopped.is_set():
                try:
                    if self.path.exists():
                        self.engine.store.check_root()
                        self.tick()
                    self.warning = ""
                except (OSError, ValueError, sqlite3.Error):
                    self.warning = "待办暂时无法检查，请核对目录与磁盘权限。稍后会重试。"
                stopped.wait(10)

        worker = Thread(target=poll, name="jarvis-agenda", daemon=True)
        worker.start()
        try:
            yield
        finally:
            stopped.set()
            worker.join()

    def tick(self):
        """Run due local checks outside the write lock. Only a still-current occurrence can commit."""
        current = now()
        stamp = _stamp(current)
        with self._db() as db:
            if not db:
                return
            pending = db.execute(
                "SELECT * FROM plans WHERE next<=? ORDER BY next LIMIT 100", (stamp,)
            ).fetchall()
        for row in pending:
            item = _item(row)
            due, future = _cycle(item, current)
            task = item["kind"] != "todo"
            action = "run" if task else "remind"
            if task:
                try:
                    item["result"] = self._summary(item)
                except (OSError, ValueError, KeyError, sqlite3.Error):
                    action = "failed"
                    item["result"] = "本机检查失败，请核对知识库状态后重试。"
            with self._db(write=True) as db:
                valid = db.execute(
                    "SELECT 1 FROM plans WHERE id=? AND version=?", (item["id"], item["version"])
                ).fetchone()
                if not valid:
                    continue
                item.update(
                    next=future,
                    due=future if task and future else due,
                    finished=stamp if task and not future else None,
                    snoozed=False,
                    alert=True,
                )
                self._save(db, item)
                self._log(db, item, action, stamp, "jarvis")

    def notifications(self):
        """Give the native client only opaque identifiers and the nearest 48 individual fire dates."""
        stamp = _stamp(now())
        queue = []
        with self._db() as db:
            if not db:
                return []
            for row in db.execute(
                "SELECT * FROM plans WHERE next>? ORDER BY next,id LIMIT 48", (stamp,)
            ):
                heapq.heappush(queue, (row["next"], row["id"], row))
        schedule = []
        while queue and len(schedule) < 48:
            fire, uid, row = heapq.heappop(queue)
            schedule.append({"id": uid, "at": fire, "kind": row["kind"]})
            if row["repeat"] != "once":
                _, following = _cycle(row, _time(fire))
                heapq.heappush(queue, (following, uid, row))
        return schedule
