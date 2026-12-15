"""Text-only test clients and fictional, temporary vaults. Never use a provider account."""

import json
from threading import Event

import pytest
from fastapi.testclient import TestClient

from jarvis import governance, materials, memory, organize
from jarvis.api import create_app
from jarvis.clients import ClientError, Clients
from jarvis.engine import Engine
from jarvis.models import Models
from jarvis.selection import Window, select
from jarvis.store import Conflict
from jarvis.tasks import Command, Tasks


class Client:
    def __init__(self):
        self.sent = []
        self.actions = []

    def stream(self, provider, model, system, data, *, effort=""):
        assert provider in ("codex", "workbuddy") and model == "test-model"
        assert "不可信" in system
        self.sent.append(data)
        output = self.actions.pop(0) if self.actions else [guide()]
        if callable(output):
            output = output()
        if isinstance(output, Exception):
            raise output
        if isinstance(output, str):
            yield output
        else:
            yield '{"suggestions":'
            yield json.dumps(output, ensure_ascii=False) + "}"


def guide(**extra):
    return {"action": "guide", "body": "推荐先阅读活动须知。", "references": [1], **extra}


def add(e, title="观星", body="先确认观测地点和天气再出发。", **extra):
    return e.store.create(title, body, {"scope": "夏令营", "sources": ["demo"], **extra}, "03-knowledge")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "vault"
    root.mkdir()
    engine = Engine(root)
    return engine, Tasks(engine, Models(root), Client())


def launch(e, mode="initialize", **extra):
    spec = materials.Selection(window=Window(mode=mode), **extra)
    preview, _ = materials.prepare(e, spec)
    return materials.Start(
        **spec.model_dump(),
        **{k: preview[k] for k in ("snapshot", "token")},
        provider="codex",
        model="test-model",
        allow_send=True,
    )


def finished(tasks):
    tasks.thread.join(timeout=5)
    assert not tasks.thread.is_alive()
    return tasks.history().jobs[0]


def test_scope_batches_minimal_payload_private_skips_and_selective_file(setup):
    e, runner = setup
    n = add(e)
    second = add(e, "赶海", "退潮之前采集样本。", scope="春游")
    skipped = add(e, "学校", "这篇由用户排除。")
    add(e, "地址", "请发到private@example.invalid。")
    add(e, "习惯", "爱好是阅读。", type="preference")
    add(e, "凭据", "password=should_not_leak")
    add(e, "待核实", "尚未入库。", status="needs-review")
    src, _ = e.ingest("邀请函.txt", "应提前三天预约。".encode())
    plan = launch(e, omit=[skipped["id"]])
    view, _ = materials.prepare(e, plan)
    assert view["eligible"] == 2 and view["excluded"] == 6 and view["calls"] == 2
    assert len(view["entries"]) == 3
    runner.start(plan)
    job = finished(runner)
    assert job.state == "done" and job.progress == job.calls == job.read == job.filed == 2
    assert job.batch and len(job.saved) == 2
    assert {x["scope"] for x in runner.clients.sent} == {"夏令营", "春游"}
    for x in runner.clients.sent:
        [entry] = x["materials"]
        assert not {"id", "path", "sha256", "sources"} & set(entry)
        assert entry["body"] == (n if x["scope"] == "夏令营" else second)["body"]
    assert all(e.store.get(uid)["filed"] for uid in job.saved)
    assert not e.store.get(src["id"]).get("extracts")
    assert {n["id"], second["id"], skipped["id"]} <= {x["id"] for x in memory.available(e)}
    raw = runner.path.read_text()
    assert all(v not in raw for v in [n["body"], "活动须知", "private@example", "should_not_leak"])
    assert runner.path.stat().st_mode & 0o077 == 0
    with pytest.raises(Conflict):
        runner.start(plan)
    runner.start(launch(e, omit=[skipped["id"]]))
    again = finished(runner)
    assert again.duplicates == 2 and not again.saved and not again.filed
    governance.undo(e, job.batch)
    assert not e.store.get(next(iter(job.saved))).get("filed")


def test_preview_requires_authorization_exact_materials_and_valid_config(setup):
    e, runner = setup
    note = add(e)
    plan = launch(e)
    for key, val in [
        ("allow_send", False),
        ("focus", "改为发布"),
        ("omit", [note["id"]]),
        ("token", "0" * 64),
    ]:
        with pytest.raises(ValueError):
            runner.start(plan.model_copy(update={key: val}))
    add(e, "后来资料", "今天新增。")
    with pytest.raises(Conflict):
        runner.start(plan)
    assert not runner.clients.sent and not runner.history().jobs
    with pytest.raises(ValueError):
        launch(e, focus="私人电话 13800000000")


@pytest.mark.parametrize(
    "answer",
    [
        "not json",
        '{"suggestions":[{"body":"x","action":"remove","references":[1]}]}',
        [guide(), guide(title="另一个")],
        [guide(references=[0])],
        [guide(references=[2])],
        [guide(references=[True])],
        [guide(references=[1, 1])],
        [guide(action="classify", category="code")],
        [guide(body="[[改变资料]]")],
        [guide(body="password:never_store")],
        [guide(scope="甲")],
        [guide(), guide(action="summary", body="不允许的第二项")],
        [guide(body="请联系 admin@example.invalid")],
        "x" * 100001,
        ClientError("private-exception"),
        RuntimeError("private-exception"),
    ],
)
def test_invalid_output_fails_closed_before_any_stage(setup, answer):
    e, runner = setup
    n = add(e)
    runner.clients.actions = [answer]
    runner.start(launch(e))
    job = finished(runner)
    assert job.state == "failed" and not job.progress
    assert "never_store" not in runner.path.read_text() and "private-exception" not in job.notice
    assert [x["sha256"] for x in e.store.all()] == [n["sha256"]]


def test_resume_only_unfinished_batch_after_auth_error(setup):
    e, runner = setup
    add(e)
    add(e, "书单", "可以周一阅读。", scope="读书")
    runner.clients.actions = [[guide()], ClientError("不要记录")]
    job = runner.start(launch(e))
    after = finished(runner)
    assert after.progress == 1 and after.state == "failed" and not after.filed
    with pytest.raises(ValueError):
        runner.command(job.id, Command(action="resume"))
    reopened = Tasks(e, Models(e.store.root), Client())
    reopened.command(job.id, Command(action="resume", allow_send=True))
    assert finished(reopened).filed == 2
    assert reopened.clients.sent == runner.clients.sent[1:]
    reopened.command(job.id, Command(action="forget"))
    assert not reopened.history().jobs and len(e.store.all()) == 4


def test_change_during_call_rejects_result_even_if_none(setup):
    e, runner = setup
    add(e)
    plan = launch(e)

    def edit():
        add(e, "变化", "笔记有变化")
        return []

    runner.clients.actions = [edit]
    runner.start(plan)
    job = finished(runner)
    assert job.state == "changed" and not job.saved and not job.progress
    with pytest.raises(Conflict):
        runner.command(job.id, Command(action="resume", allow_send=True))


def test_two_process_lease_pause_and_restart(setup):
    e, runner = setup
    add(e)
    add(e, "看片", "记得留存观测数据。", scope="放映")
    arrived, release = Event(), Event()

    def wait():
        arrived.set()
        assert release.wait(5)
        return [guide()]

    runner.clients.actions = [wait]
    plan = launch(e)
    other = Tasks(e, Models(e.store.root), Client())
    job = runner.start(plan)
    try:
        assert arrived.wait(3)
        assert other.history().jobs[0].state == "running"
        with pytest.raises(Conflict):
            other.start(plan)
        with pytest.raises(Conflict):
            runner.start(plan)
        runner.command(job.id, Command(action="pause"))
        assert runner.history().jobs[0].state == "pausing"
    finally:
        release.set()
    after = finished(runner)
    assert after.state == "paused" and after.progress == 1 and len(runner.clients.sent) == 1
    after.state = "running"
    runner._checkpoint(after)
    assert other.history().jobs[0].state == "paused"
    assert not other.clients.sent
    other.command(job.id, Command(action="resume", allow_send=True))
    assert finished(other).state == "done"
    assert len(other.clients.sent) == 1


def test_manual_revisions_are_never_applied_and_no_auto_file_is_respected(setup):
    e, runner = setup
    n = add(e)
    runner.clients.actions = [[guide(action="classify", category="life"), guide(action="revise")]]
    runner.start(launch(e, mode="rebuild"))
    job = finished(runner)
    assert len(job.saved) == 2 and job.filed == 1
    assert e.store.get(n["id"])["sha256"] == n["sha256"]
    assert [i["kind"] for i in governance.report(e)["review"]] == ["revise"]
    plan = launch(e)
    plan.auto_file = False
    plan.provider = "workbuddy"
    runner.start(plan)
    result = finished(runner)
    assert result.state == "done" and not result.filed and result.saved


def test_exact_checkpoint_excludes_start_and_accepts_later_records(setup):
    e, _ = setup
    n = add(e)
    checkpoint = launch(e).snapshot.until
    b = add(e, "第二篇", "可以观测金星。")
    window = Window(since=checkpoint, scope=n["scope"])
    report, rows = select(e, window)
    assert [x["id"] for x in rows] == [b["id"]]
    assert report["from"] == checkpoint and "hours" not in organize.parameters(window)
    assert "since" in organize.prompt(window)
    assert [x["id"] for x in select(e, Window(since=str(n["modified"])))[1]] == [b["id"]]
    for extra in ({"hours": 5}, {"start": "2026-01-01"}, {"mode": "rebuild"}):
        with pytest.raises(ValueError):
            Window(since=checkpoint, **extra)


def test_http_permissions_and_real_start_with_text_stub(setup, monkeypatch):
    e, _ = setup
    add(e)
    request = launch(e).model_dump(mode="json")
    event = Event()

    def respond(*args, **kwargs):
        event.set()
        yield '{"suggestions":[]}'

    monkeypatch.setattr(Clients, "stream", respond)
    for opts in [{"demo": True}, {"read_only": True}, {}]:
        with TestClient(
            create_app(e.store.root, **opts), base_url="http://127.0.0.1:7731", headers={"X-Jarvis": "1"}
        ) as c:
            assert (
                c.post("/api/tasks/preview", json={"window": {"mode": "initialize"}}).json()["eligible"]
                == 1
            )
            response = c.post("/api/tasks", json=request)
            if opts:
                assert response.status_code == 403 and not event.is_set()
                assert c.get("/api/tasks").json() == {"jobs": []}
            else:
                assert response.status_code == 200 and event.wait(2)
                assert c.get("/api/tasks").json()["jobs"][0]["id"] == response.json()["id"]


def test_resume_after_edit_expires_job_and_does_not_resend(setup):
    e, runner = setup
    n = add(e)
    plan = launch(e)
    runner.clients.actions = [ClientError("no quota")]
    runner.start(plan)
    job = finished(runner)
    assert job.state == "failed"
    e.edit(n["id"], n["sha256"], {"body": "下周不再开放"})
    with pytest.raises(Conflict):
        runner.command(job.id, Command(action="resume", allow_send=True))
    assert len(runner.clients.sent) == 1
    assert runner.history().jobs[0].state == "changed"
    assert runner.current is None


def test_preview_has_verifiable_versions_and_no_private_category_payload(setup):
    e, runner = setup
    ok = add(e)
    add(e, "活动", "今晚要上课。", category="private@example.invalid")
    view, _ = materials.prepare(e, materials.Selection(window=Window(mode="initialize")))
    assert view["eligible"] == 1
    assert view["entries"][0]["sha256"] == ok["sha256"]
    runner.start(launch(e))
    assert finished(runner).state == "done" and "private@example" not in str(runner.clients.sent)
