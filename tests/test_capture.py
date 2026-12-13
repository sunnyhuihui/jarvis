"""Cross-client writes use synthetic vaults and never need a running desktop."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from jarvis.api import create_app
from jarvis.assistant import ask
from jarvis.capture import Memory, Text, capture, correct
from jarvis.engine import Engine
from jarvis.journal import profile
from jarvis.store import Conflict, Store


def item(**kwargs):
    data = {
        "title": "验收方法",
        "body": "先运行静态检查，再跑浏览器验收。",
        "kind": "method",
        "source": "复盘讨论",
        "scope": "studio",
    }
    return Memory(**(data | kwargs))


def test_cross_client_dedup_and_review(tmp_path):
    e = Engine(tmp_path)
    first = capture(e.store, "codex", item())
    assert first["action"] == "suggested" and first["status"] == "needs-review"
    assert first["verified"] and first["path"].startswith("04-playbooks/")
    assert first["id"] in e.snapshot()["waiting"]
    assert not ask(e.store.all(), "静态检查")["citations"]
    assert capture(Store(tmp_path), "workbuddy", item())["action"] == "duplicate"
    assert len(e.store.all()) == 1
    approved = capture(Store(tmp_path), "workbuddy", item(source="用户确认"), confirmed=True)
    assert approved["action"] == "confirmed" and approved["id"] == first["id"]
    assert approved["agent"] == "workbuddy" and approved["evidence"] == "conversation-derived"
    assert e.store.get(first["id"])["sources"] == [
        "agent:codex",
        "复盘讨论",
        "agent:workbuddy",
        "用户确认",
    ]
    assert not e.snapshot()["waiting"]
    assert len(ask(e.store.all(), "静态检查")["citations"]) == 1
    assert capture(e.store, "codex", item())["action"] == "duplicate"
    assert capture(e.store, "codex", item(scope="garden"))["action"] == "suggested"


def test_approval_and_rejection_are_versioned(tmp_path):
    e = Engine(tmp_path)
    pending = capture(e.store, "workbuddy", item(kind="preference"))
    assert not profile(e.store.all())["preferences"]
    api = TestClient(create_app(tmp_path), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"})
    desktop = api.get("/api/desktop").json()
    assert desktop["vault_id"] == sha256(str(tmp_path.resolve()).encode()).hexdigest()
    url = "/api/notes/" + pending["id"]
    assert api.patch(url, json={"expected": "stale", "status": "active"}).status_code == 409
    active = api.patch(url, json={"expected": pending["sha256"], "status": "active"}).json()
    assert active["capture_mode"] == "suggested" and active["reviewed_at"]
    assert profile(e.store.all())["preferences"] == [pending["id"]]
    assert e.store.history(active["id"])[0]["status"] == "superseded"
    draft = capture(e.store, "codex", item(kind="decision"))
    archived = e.edit(draft["id"], draft["sha256"], {"status": "archived"})
    assert capture(e.store, "codex", item(kind="decision"))["action"] == "dismissed"
    restored = e.edit(draft["id"], archived["sha256"], {"status": "active"})
    assert restored["status"] == "needs-review" and restored["evidence"] == "inferred"


def test_agent_guardrails(tmp_path):
    store = Store(tmp_path)
    for params in [
        {"user_stated": True},
        {"kind": "fact"},
        {"body": "示例 [[没有这个文件]]"},
        {"body": "打开会话", "source": "password=example-secret"},
        {"expected": "1" * 64},
    ]:
        with pytest.raises(ValueError):
            capture(store, "codex", item(**params))
    with pytest.raises(ValueError):
        capture(store, "codex", item(kind="profile"), confirmed=True)
    assert not store.all()
    raw, _ = Engine(tmp_path).capture("手写记录", "保留内容")
    with pytest.raises(ValueError):
        correct(store, "workbuddy", raw["id"], raw["sha256"], Text(body="另一段", source="改动"))
    assert store.get(raw["id"])["body"] == "保留内容"


def test_corrections_prevent_stale_overwrites_and_keep_sources(tmp_path):
    store = Store(tmp_path)
    first = capture(store, "codex", item(as_of="2026-04-01"), confirmed=True)
    change = Text(body="改用命令行测试。", source="更新复盘")
    revised = correct(store, "workbuddy", first["id"], first["sha256"], change)
    assert revised["action"] == "corrected" and not revised.get("as_of")
    assert store.history(first["id"])[0]["body"] == item().body
    with pytest.raises(Conflict):
        correct(store, "codex", first["id"], first["sha256"], change)
    fact = item(kind="fact", title="首选编辑器", body="Vim", user_stated=True)
    value = capture(store, "codex", fact, confirmed=True)
    other = fact.model_copy(update={"body": "Emacs"})
    with pytest.raises(Conflict):
        capture(store, "workbuddy", other, confirmed=True)
    updated = capture(
        store, "workbuddy", other.model_copy(update={"expected": value["sha256"]}), confirmed=True
    )
    assert updated["id"] == value["id"] and updated["action"] == "corrected"
    assert store.get(value["id"])["body"] == "Emacs"


def test_concurrent_matching_writes_collapse(tmp_path):
    def save(agent):
        return capture(Store(tmp_path), agent, item(), confirmed=True)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, ["codex", "workbuddy"]))
    assert {n["action"] for n in results} == {"created", "duplicate"}
    assert len({n["id"] for n in results}) == 1


def test_stdin_contract_no_echo_on_error(tmp_path):
    command = [
        sys.executable,
        "-m",
        "jarvis.cli",
        "--vault",
        str(tmp_path),
        "capture",
        "--agent",
        "codex",
    ]
    body = "包含引号、换行和 '$HOME'。\n第二行。"
    done = subprocess.run(
        [*command, "--confirmed"],
        text=True,
        capture_output=True,
        input=item(body=body).model_dump_json(),
        check=True,
    )
    result = json.loads(done.stdout)
    assert result["verified"] and Store(tmp_path).get(result["id"])["body"] == body
    error = subprocess.run(
        command,
        text=True,
        check=False,
        capture_output=True,
        input=json.dumps({"body": "never-print-this-text"}),
    )
    assert error.returncode and "never-print-this-text" not in error.stderr


def test_confirmed_metadata_is_authoritative_and_crlf_dedupes(tmp_path):
    e = Engine(tmp_path)
    body = "已决定只在周五讨论跨团队的版本排期。\r\n其余安排见通知。"
    draft = item(kind="preference", body=body, as_of="2020-04-01", tags=["猜测"])
    first = capture(e.store, "codex", draft)
    assert capture(e.store, "workbuddy", draft)["action"] == "duplicate"
    direct = item(kind="preference", body=body, user_stated=True, tags=["排期"])
    renamed = direct.model_copy(update={"title": "全新标题"})
    second = capture(e.store, "workbuddy", renamed, confirmed=True)
    assert second["id"] != first["id"]
    approved = capture(e.store, "workbuddy", direct, confirmed=True)
    n = e.store.get(approved["id"])
    assert n["id"] == first["id"] and not n.get("as_of") and n["tags"] == ["排期"]
    assert capture(e.store, "codex", direct, confirmed=True)["action"] == "duplicate"


def test_user_statement_is_not_swallowed_by_prior_inference(tmp_path):
    e = Engine(tmp_path)
    draft = item(kind="preference", user_stated=True)
    old = e.store.create(
        draft.title,
        draft.body,
        {"type": "preference", "scope": draft.scope, "evidence": "memory-derived"},
        "02-memory",
    )
    saved = capture(e.store, "codex", draft, confirmed=True)
    assert saved["id"] != old["id"]
    assert profile(e.store.all())["preferences"] == [saved["id"]]


def test_web_edits_preserve_origins_without_reusing_outdated_date(tmp_path):
    e = Engine(tmp_path)
    draft = item(kind="fact", user_stated=True, as_of="2026-02-01")
    old = capture(e.store, "codex", draft, confirmed=True)
    new, _ = e.capture(draft.title, "修改后的日期", scope=draft.scope, fact=True, expected=old["sha256"])
    assert new["last_editor"] == "jarvis" and not new["as_of"] and "user:jarvis" in new["sources"]
    assert e.store.history(old["id"])[0]["as_of"] == "2026-02-01"


def test_legacy_archive_does_not_bypass_review_and_corrections_can_fix_date(tmp_path):
    e = Engine(tmp_path)
    draft = capture(e.store, "codex", item())
    old = e.store.update(draft["id"], draft["sha256"], {"status": "archived"})
    revived = e.edit(old["id"], old["sha256"], {"status": "active"})
    assert revived["status"] == "needs-review"
    first = capture(e.store, "codex", item(as_of="2026-02-01"), confirmed=True)
    changed = correct(
        e.store,
        "codex",
        first["id"],
        first["sha256"],
        Text(body=item().body, source="日期纠正", as_of="2026-03-01"),
    )
    assert changed["action"] == "corrected" and changed["as_of"] == "2026-03-01"


@pytest.mark.parametrize("kind", ["event", "decision"])
def test_repeat_occurrences_keep_their_dates(tmp_path, kind):
    e = Engine(tmp_path)
    first = item(kind=kind, title="季度复盘", body="完成季度复盘。", as_of="2026-01-23")
    second = first.model_copy(update={"as_of": "2026-04-23"})
    old = capture(e.store, "codex", first, confirmed=True)
    new = capture(e.store, "workbuddy", second, confirmed=True)
    assert new["id"] != old["id"] and new["as_of"] == second.as_of
    assert capture(e.store, "codex", second)["id"] == new["id"]
    assert not e.snapshot()["issues"]
    third = first.model_copy(update={"as_of": "2026-07-23"})
    pending = capture(e.store, "workbuddy", third)
    assert pending["status"] == "needs-review"
    e.edit(pending["id"], pending["sha256"], {"status": "archived"})
    assert capture(e.store, "codex", third)["action"] == "dismissed"
    fourth = first.model_copy(update={"as_of": "2026-10-23"})
    assert capture(e.store, "codex", fourth)["action"] == "suggested"


def test_markdown_code_indentation_survives_confirmation(tmp_path):
    store = Store(tmp_path)
    proposed = capture(store, "codex", item(body="    print(42)"))
    saved = capture(store, "workbuddy", item(body="print(42)"), confirmed=True)
    assert saved["id"] != proposed["id"]
    assert store.get(saved["id"])["body"] == "print(42)"
    assert store.get(proposed["id"])["body"] == "    print(42)"
