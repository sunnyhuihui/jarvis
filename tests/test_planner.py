"""Private reminders, durable task execution and project-scoped handoff."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from jarvis import planner
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.mcp_server import create_server
from jarvis.planner import Agenda, Change, Plan
from jarvis.store import TZ, Conflict


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "vault"
    root.mkdir()
    return Agenda(Engine(root))


def at(value):
    return datetime.fromisoformat(value).replace(tzinfo=TZ)


def act(desk, item, action, **kwargs):
    return desk.change(item["id"], Change(expected=item["version"], action=action, **kwargs))


def test_private_no_files_until_write(desk):
    assert desk.list()["items"] == [] and desk.notifications() == []
    desk.tick()
    assert not desk.path.exists()
    first = desk.create(Plan(title="  选照片  "))
    assert first["title"] == "选照片" and not first["shared"]
    assert not list(desk.engine.store.root.rglob("*"))
    assert desk.path.stat().st_mode & 0o077 == 0
    assert Agenda(desk.engine).list()["items"] == [first]
    second = act(desk, first, "complete")
    with pytest.raises(Conflict):
        act(desk, first, "delete")
    assert second["finished"]
    third = act(desk, second, "reopen")
    assert not third["finished"]
    updated = act(desk, third, "edit", plan=Plan(title="选好照片", priority=True))
    assert updated["title"] == "选好照片" and updated["priority"]
    act(desk, updated, "delete")
    assert desk.list()["items"] == []
    with pytest.raises(KeyError):
        act(desk, updated, "complete")


@pytest.mark.parametrize(
    "fields",
    [
        {"title": "  "},
        {"title": "跨\n行"},
        {"scope": "\x00"},
        {"scope": " "},
        {"title": "x" * 181},
        {"kind": "shell"},
        {"kind": "briefing"},
        {"repeat": "daily"},
        {"repeat": "hourly"},
        {"due": "2026-02-29T12:00"},
        {"due": "2026-01-01"},
        {"due": "2026-01-01T24:00"},
        {"due": "2026-01-01T12:00Z"},
        {"due": "2026-01-01T12:00", "kind": "health", "shared": True},
        {"due": "2026-01-03T09:00", "repeat": "weekdays"},
        {"title": "password: xyz000"},
        {"url": "abc"},
    ],
)
def test_reject_unsafe_or_inconsistent_fields(fields):
    with pytest.raises(ValidationError):
        Plan(**{"title": "提醒", **fields})


def test_concurrent_tick_snooze_and_ack(desk, monkeypatch):
    clock = at("2026-05-15T08:58")
    monkeypatch.setattr(planner, "now", lambda: clock)
    desk.create(Plan(title="出门", due="2026-05-15T09:00"))
    assert desk.notifications()[0]["at"] == "2026-05-15T09:00"
    desk.tick()
    assert not desk.list()["items"][0]["alert"]
    clock = at("2026-05-15T09:01")
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda _: Agenda(desk.engine).tick(), range(10)))
    [item] = desk.list()["items"]
    assert item["alert"] and not item["finished"] and not desk.notifications()
    assert len(desk.list()["runs"]) == 1
    snoozed = act(desk, item, "snooze", minutes=10)
    assert snoozed["next"] == "2026-05-15T09:11" and not snoozed["alert"]
    clock = at("2026-05-15T09:10")
    desk.tick()
    assert len(desk.list()["runs"]) == 1
    clock = at("2026-05-15T09:12")
    desk.tick()
    [item] = desk.list()["items"]
    assert item["alert"] and len(desk.list()["runs"]) == 2
    seen = act(desk, item, "dismiss")
    assert not seen["alert"] and not seen["finished"]
    desk.tick()
    assert len(desk.list()["runs"]) == 2


@pytest.mark.parametrize(
    ("repeat", "due", "resume", "last", "upcoming"),
    [
        ("daily", "2024-02-28T19:00", "2024-03-02T08:03", "2024-03-01T19:00", "2024-03-02T19:00"),
        ("weekdays", "2026-05-15T09:00", "2026-05-24T11:00", "2026-05-22T09:00", "2026-05-25T09:00"),
        ("weekly", "2026-05-15T09:00", "2026-06-05T09:00", "2026-06-05T09:00", "2026-06-12T09:00"),
        ("monthly", "2024-01-31T12:00", "2024-03-04T11:00", "2024-02-29T12:00", "2024-03-31T12:00"),
    ],
)
def test_missed_cycles_coalesce_and_preserve_wall_clock(
    desk, monkeypatch, repeat, due, resume, last, upcoming
):
    monkeypatch.setattr(planner, "now", lambda: at(resume))
    desk.create(Plan(title="例行回顾", due=due, repeat=repeat))
    desk.tick()
    desk.tick()
    [row] = desk.list()["items"]
    assert row["alert"] and row["due"] == last and row["next"] == upcoming
    assert len(desk.list()["runs"]) == 1
    result = act(desk, row, "complete")
    assert result["due"] == upcoming and not result["finished"] and not result["alert"]
    assert desk.notifications()[0]["at"] == upcoming
    assert desk.list()["runs"][0]["action"] == "complete"


def test_local_jobs_persist_bounded_results_no_model_calls(desk, monkeypatch):
    monkeypatch.setattr(planner, "now", lambda: at("2026-03-30T08:00"))
    desk.create(Plan(title="检查项目", kind="health", due="2026-03-28T08:00", scope="lab"))
    desk.create(
        Plan(title="汇总进度", kind="briefing", due="2026-03-28T08:00", repeat="daily", scope="lab")
    )
    desk.tick()
    second = Agenda(desk.engine)
    second.tick()
    check, report = sorted(second.list()["items"], key=lambda r: r["kind"], reverse=True)
    assert check["finished"] and check["alert"] and "健康" in check["result"]
    assert not report["finished"] and report["alert"] and "待办" in report["result"]
    assert report["due"] == "2026-03-31T08:00"
    assert len(second.list()["runs"]) == 2
    assert not list(desk.engine.store.root.rglob("*"))
    assert not act(second, check, "dismiss")["alert"]


def invoke(server, tool, **args):
    return asyncio.run(server.call_tool(tool, args))[1]


def test_agent_handoff_only_current_scoped_and_shared(desk):
    root = desk.engine.store.root
    read = create_server(root, agent="claude")
    writer = create_server(root, access="capture", agent="codex")
    peer = create_server(root, access="capture", agent="workbuddy")
    draft = create_server(root, access="suggest", agent="claude")
    desk.create(Plan(title="私人任务", scope="moon"))
    desk.create(Plan(title="另一范围", scope="sun", shared=True))
    note = {
        "title": "场地",
        "kind": "project",
        "scope": "moon",
        "body": "天文台集合",
        "source": "交接核验",
    }
    invoke(draft, "suggest_memory", memory={**note, "title": "候选", "body": "尚未确认的说法"})
    item = invoke(writer, "remember_memory", memory=note)
    fields = {"title": "检查天气", "scope": "moon", "due": "2030-09-10T17:00"}
    for s in (read, draft):
        with pytest.raises(ToolError):
            invoke(s, "add_todo", **fields)
    first = invoke(writer, "add_todo", **fields)
    assert first["id"] == invoke(peer, "add_todo", **fields)["id"]
    info = invoke(read, "project_brief", scope="moon")
    assert info["items"][0]["sha256"] == item["sha256"] and info["items"][0]["agent"] == "codex"
    assert [v["title"] for v in info["todos"]] == ["检查天气"]
    assert all(
        s not in json.dumps(info, ensure_ascii=False)
        for s in ["尚未确认", "私人任务", "另一范围", str(root)]
    )
    args = {"scope": "moon", "todo_id": first["id"], "expected": first["version"]}
    with pytest.raises(ToolError):
        invoke(peer, "finish_todo", **{**args, "scope": "sun"})
    assert invoke(peer, "finish_todo", **args)["finished"]
    with pytest.raises(ToolError):
        invoke(writer, "finish_todo", **args)
    assert not invoke(read, "project_brief", scope="moon")["todos"]
    invoke(writer, "manage_memory", note_id=item["id"], expected=item["sha256"], action="mute")
    assert not invoke(read, "project_brief", scope="moon")["items"]


def test_planner_http_and_private_boundary(desk):
    root = desk.engine.store.root
    args = {"base_url": "http://127.0.0.1", "headers": {"X-Jarvis": "1"}}
    with TestClient(create_app(root), **args) as c:
        path = "/api/planner"
        assert (
            c.post(path, json={"title": "秘密"}, headers={"origin": "https://example.org"}).status_code
            == 403
        )
        item = c.post(path, json={"title": "个人安排"}).json()
        assert item["id"] == c.get(path).json()["items"][0]["id"]
        assert c.get(path + "/project?scope=lab").json()["todos"] == []
        update = {"action": "complete", "expected": item["version"]}
        assert c.post(path + "/" + item["id"], json=update).json()["finished"]
        assert c.post(path + "/" + item["id"], json=update).status_code == 409
        assert c.post(path, json={"title": "bad", "command": "whoami"}).status_code == 422
    with TestClient(create_app(root, read_only=True), **args) as c:
        assert c.get(path).json()["items"] == []
        assert c.post(path, json={"title": "私有"}).status_code == 403
    with TestClient(create_app(root, demo=True), **args) as c:
        assert c.get(path).json()["items"] == []
        assert c.post(path, json={"title": "临时"}).status_code == 200
    assert len(desk.list()["items"]) == 1


def test_notifications_replenish_bound_and_respect_prior_month_and_snooze(desk, monkeypatch):
    clock = at("2024-01-31T09:05")
    monkeypatch.setattr(planner, "now", lambda: clock)
    desk.create(Plan(title="私人薪资单", scope="财务", due="2024-01-31T09:00", repeat="monthly"))
    desk.tick()
    [task] = desk.list()["items"]
    item = act(desk, task, "snooze", minutes=10)
    preview = desk.notifications()
    assert len(preview) == 48
    assert [row["at"] for row in preview[:4]] == [
        "2024-01-31T09:15",
        "2024-02-29T09:00",
        "2024-03-31T09:00",
        "2024-04-30T09:00",
    ]
    assert all(set(row) == {"at", "id", "kind"} for row in preview)
    assert "财务" not in str(preview) and "私人" not in str(preview)
    once = desk.create(Plan(title="补充", due="2024-02-01T09:00"))
    assert desk.notifications()[1]["id"] == once["id"]
    act(desk, item, "delete")
    assert len(desk.notifications()) == 1
    act(desk, once, "complete")
    assert not desk.notifications()


def test_briefing_orders_actionable_counts_without_copying_private_data(desk, monkeypatch):
    clock = at("2026-05-15T09:30")
    monkeypatch.setattr(planner, "now", lambda: clock)
    scoped = {"scope": "研究计划"}
    for title, due in [
        ("逾期的私人任务", "2026-05-12T08:15"),
        ("当天的重要任务", "2026-05-15T10:30"),
        ("明天", "2026-05-16T08:30"),
        ("未排期", None),
    ]:
        desk.create(Plan(**scoped, title=title, due=due, priority="重要" in title))
    desk.create(Plan(title="别的项目", due="2026-05-13T08:00"))
    desk.create(
        Plan(**scoped, title="周五简报", kind="briefing", due="2026-05-15T09:30", repeat="weekly")
    )
    desk.tick()
    report = next(i for i in desk.list()["items"] if i["kind"] == "briefing")
    assert all(x in report["result"] for x in ("4 项待办", "逾期 1", "今天 1", "重要 1"))
    assert "私人任务" not in report["result"]
    assert not desk.project("研究计划")["todos"]
    # A job moved to another scope must not display the old project's result.
    moved = act(
        desk,
        report,
        "edit",
        plan=Plan(title="周五简报", kind="briefing", due=report["due"], repeat="weekly", scope="别处"),
    )
    assert not moved["result"] and not moved["alert"]


def test_invalidated_schedule_cannot_commit_during_inspection(desk, monkeypatch):
    monkeypatch.setattr(planner, "now", lambda: at("2026-05-15T09:00"))
    start = desk.create(Plan(title="自动检查", kind="health", due="2026-05-14T09:00"))

    def inspect(item):
        act(desk, start, "edit", plan=Plan(title="新时间", kind="health", due="2026-05-16T10:00"))
        return "stale"

    monkeypatch.setattr(desk, "_summary", inspect)
    desk.tick()
    [updated] = desk.list()["items"]
    assert updated["title"] == "新时间" and not updated["result"]
    assert not desk.list()["runs"] and not updated["alert"]


def test_shared_todo_unsharing_revokes_old_authority_and_snooze_is_visible(desk, monkeypatch):
    monkeypatch.setattr(planner, "now", lambda: at("2026-05-15T09:00"))
    desk.create(Plan(title="共享任务", scope="alpha", due="2026-05-15T08:59", shared=True))
    desk.tick()
    [task] = desk.list()["items"]
    snoozed = act(desk, task, "snooze", minutes=60)
    [shared] = desk.project("alpha")["todos"]
    assert shared["due"] == "2026-05-15T08:59" and shared["snoozed_until"] == "2026-05-15T10:00"
    changed = act(desk, snoozed, "edit", plan=Plan(title="已收回", scope="alpha", due=task["due"]))
    assert not desk.project("alpha")["todos"]
    with pytest.raises(KeyError):
        desk.change(
            task["id"],
            Change(action="complete", expected=changed["version"]),
            actor="codex",
            shared_scope="alpha",
        )
    assert not desk.list()["items"][0]["finished"]


def test_distinct_mcp_processes_share_only_confirmed_context_and_opt_in_tasks(desk):
    """Run actual stdio transports. Clients have no shared process state or HTTP service."""
    import sys
    from contextlib import AsyncExitStack
    from pathlib import Path

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    root = desk.engine.store.root
    hidden = desk.create(Plan(title="私人待办", scope="studio"))

    async def run():
        async with AsyncExitStack() as stack:

            async def connect(agent, role, number):
                args = [
                    "-m",
                    "jarvis.cli",
                    "--vault",
                    str(root),
                    "mcp",
                    "--access",
                    role,
                    "--agent",
                    agent,
                ]
                params = StdioServerParameters(
                    command=sys.executable, args=args, env={"HOME": str(Path.home())}
                )
                streams = await stack.enter_async_context(stdio_client(params))
                client = await stack.enter_async_context(ClientSession(*streams))
                await client.initialize()
                tools = {t.name: t for t in (await client.list_tools()).tools}
                assert len(tools) == number
                assert tools["project_brief"].annotations.readOnlyHint
                assert ("add_todo" in tools) == ("finish_todo" in tools) == (role == "capture")
                return client

            codex = await connect("codex", "capture", 17)
            buddy = await connect("workbuddy", "suggest", 11)
            claude = await connect("claude", "read", 8)
            note = {
                "scope": "studio",
                "body": "先小范围预览",
                "title": "验收标准",
                "source": "演练",
                "kind": "decision",
            }
            saved = await codex.call_tool("remember_memory", {"memory": note})
            assert not saved.isError
            task = await codex.call_tool("add_todo", {"scope": "studio", "title": "核对试用反馈"})
            assert not task.isError
            for client in (buddy, claude):
                response = await client.call_tool("project_brief", {"scope": "studio"})
                assert not response.isError
                context = response.structuredContent
                assert hidden["id"] not in str(context) and hidden["title"] not in str(context)
                assert context["items"][0]["sha256"] == saved.structuredContent["sha256"]
                [todo] = context["todos"]
                assert todo["id"] == task.structuredContent["id"] and todo["agent"] == "codex"
            args = {"scope": "studio", "todo_id": todo["id"], "expected": todo["version"]}
            assert (await buddy.call_tool("finish_todo", args)).isError
            assert not (await codex.call_tool("finish_todo", args)).isError
            assert (await codex.call_tool("finish_todo", args)).isError
            assert (await claude.call_tool("project_brief", {"scope": "studio"})).structuredContent[
                "todos"
            ] == []

    asyncio.run(run())
    assert len(desk.engine.store.all()) == 1
    assert [i for i in desk.list()["items"] if not i["finished"]] == [hidden]
