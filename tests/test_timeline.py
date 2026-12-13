import json

from jarvis.engine import Engine
from jarvis.store import REVISIONS, Store
from jarvis.timeline import timeline

WRITTEN = "2021-01-05T16:10:00Z"


def record(store, uid, body="本周五交付。", **meta):
    return store.create(
        "发布计划",
        body,
        {"id": uid, "modified": WRITTEN, "created": WRITTEN, **meta},
        "05-projects",
    )


def test_decision_versions_use_historical_sources_and_contiguous_quotes(tmp_path):
    store = Store(tmp_path)
    prefix = "背景说明。" * 130
    past = record(
        store,
        "launch",
        prefix + "周五全量发布。",
        type="decision",
        agent="codex",
        tags=["发布"],
        sources=["首次评审"],
        scope="desktop",
        as_of="2021-01-05",
    )
    new = store.update(
        past["id"],
        past["sha256"],
        {
            "body": prefix + "周日仅对内测组开放。",
            "agent": "workbuddy",
            "sources": ["复评"],
            "as_of": "2021-02-03",
            "scope": "sample",
        },
    )
    report = timeline(store)
    assert not report["warnings"]
    change, birth = report["events"]
    assert change["action"] == "updated" and birth["action"] == "created"
    assert birth["at"] == "2021-01-06T00:10:00+08:00"
    assert birth["scope"] == "desktop" and change["scope"] == "sample"
    assert birth["tags"] == ["发布"] and change["type"] == "decision"
    assert change["id"] == birth["id"] == change["version"] == new["id"]
    assert birth["version"] == change["before"]["version"] != new["id"]
    assert birth["sha256"] == change["sha256"] == new["sha256"]
    assert change["agent"] == "workbuddy" and change["as_of"] == "2021-02-03"
    assert change["sources"] == ["复评"]
    assert change["before"]["agent"] == "codex" and change["before"]["sources"] == ["首次评审"]
    assert change["before"]["as_of"] == "2021-01-05"
    assert change["truncated"] and "周日" in change["excerpt"] and change["excerpt"] in new["body"]
    assert "周五" in change["before"]["excerpt"] and change["before"]["excerpt"] in past["body"]


def test_fact_correction_archive_and_restoration(tmp_path):
    engine = Engine(tmp_path)
    fact, _ = engine.capture("默认编辑器", "Vim", fact=True)
    current, _ = engine.capture("默认编辑器", "Emacs", fact=True, expected=fact["sha256"])
    starred = engine.edit(current["id"], current["sha256"], {"starred": True})
    archived = engine.edit(starred["id"], starred["sha256"], {"status": "archived"})
    events = timeline(engine.store)["events"]
    assert [e["action"] for e in events] == ["archived", "metadata", "corrected", "created"]
    assert events[0]["status"] == "archived" and events[0]["agent"] == "jarvis"
    assert events[2]["before"]["excerpt"] == "Vim" and events[2]["excerpt"] == "Emacs"
    engine.edit(archived["id"], archived["sha256"], {"status": "active"})
    newest = timeline(engine.store)["events"][0]
    assert newest["status"] == "active" and newest["action"] == "restored"
    assert newest["before"]["status"] == "archived"
    assert engine.store.history(fact["id"])[0]["status"] == "superseded"


def test_unconfirmed_and_rejected_content_stays_out_of_timeline(tmp_path):
    store = Store(tmp_path)
    pending = record(store, "proposal", "不得展示的推断", status="needs-review")
    record(store, "rejected", "已驳回", status="archived", before_archive="needs-review")
    record(store, "raw", "原文", status="source", type="source")
    record(store, "old", "旧版", status="superseded")
    store.create("附件", "外部资料", {}, "90-sources/imports")
    assert not timeline(store)["events"]
    store.update(pending["id"], pending["sha256"], {"body": "核对过的内容", "status": "active"})
    [checked] = timeline(store)["events"]
    assert checked["action"] == "confirmed" and checked["before"] is None
    assert "不得展示" not in json.dumps(checked, ensure_ascii=False)


def test_external_modification_does_not_invent_a_previous_value(tmp_path):
    store = Store(tmp_path)
    record(store, "manual", modified="2021-01-10T13:20:00", sources=["codex 目录中的资料"])
    current, created = timeline(store)["events"]
    assert current["at"] == "2021-01-10T13:20:00+08:00"
    assert current["action"] == "updated" and current["agent"] == "unknown"
    assert not current["before"] and created["action"] == "created"
    assert not created["version"] and not created["excerpt"] and not created["sources"]


def test_timeline_never_writes_or_rescans_every_note(tmp_path, monkeypatch):
    store = Store(tmp_path / "vault")
    assert timeline(store) == {"events": [], "warnings": []}
    assert not store.root.exists()
    for i in range(6):
        note = record(store, f"plan-{i}")
        store.update(note["id"], note["sha256"], {"body": "已延期。"})
    paths = {p: p.stat().st_mtime_ns for p in store.root.rglob("*")}
    calls = []
    read_all = store.all

    def once():
        calls.append(1)
        return read_all()

    monkeypatch.setattr(store, "all", once)
    assert len(timeline(store)["events"]) == 12
    assert len(calls) == 1
    assert paths == {p: p.stat().st_mtime_ns for p in store.root.rglob("*")}


def test_unreadable_snapshot_and_symlink_do_not_leak_or_break_other_notes(tmp_path):
    store = Store(tmp_path / "vault")
    note = record(store, "release", "不应显示的旧正文。")
    store.update(note["id"], note["sha256"], {"body": "有效版本。"})
    folder = store.root / REVISIONS / note["id"]
    [snapshot] = folder.glob("*.md")
    external = tmp_path / "external.md"
    snapshot.rename(external)
    snapshot.symlink_to(external)
    (folder / "bad.md").write_text("---\nunreadable")
    record(store, "bad-date", modified="2021-02-31")
    report = timeline(store)
    assert len(report["warnings"]) == 3
    assert "不应显示" not in json.dumps(report, ensure_ascii=False)
    assert report["events"][0]["excerpt"] == "有效版本。"


def test_proposal_reviewed_after_dismissal_and_cross_client_decision_change(tmp_path):
    from jarvis.capture import Memory, Text, capture, correct

    engine = Engine(tmp_path)
    store = engine.store
    suggestion = capture(
        store, "codex", Memory(title="发布窗口", kind="decision", body="周三提交", source="会议原文")
    )
    assert timeline(store)["events"] == []
    note = engine.edit(suggestion["id"], suggestion["sha256"], {"status": "archived"})
    assert timeline(store)["events"] == []
    note = engine.edit(note["id"], note["sha256"], {"status": "active"})
    assert timeline(store)["events"] == []
    approved = engine.edit(note["id"], note["sha256"], {"status": "active"})
    [decision] = timeline(store)["events"]
    assert decision["action"] == "confirmed" and decision["evidence"] == "user-reviewed"
    assert decision["agent"] == "codex" and decision["type"] == "decision"
    correct(
        store,
        "workbuddy",
        approved["id"],
        approved["sha256"],
        Text(body="改为下周一提交", source="复核记录"),
    )
    latest, previous = timeline(store)["events"]
    assert latest["before"]["version"] == previous["version"]
    assert latest["agent"] == "workbuddy" and previous["agent"] == "codex"
    assert latest["before"]["sources"] == ["agent:codex", "会议原文"]
    assert "复核记录" in latest["sources"] and latest["excerpt"] == "改为下周一提交"


def test_legacy_snapshots_do_not_claim_current_status(tmp_path):
    store = Store(tmp_path)
    note = record(store, "early")
    store.update(note["id"], note["sha256"], {"body": "新版本"})
    # Some legacy writers did not save the previous status.
    [snapshot] = (store.root / REVISIONS / note["id"]).glob("*.md")
    snapshot.write_text(snapshot.read_text().replace("original_status: active\n", ""))
    latest, earliest = timeline(store)["events"]
    assert earliest["status"] == "unknown" and earliest["version"] != earliest["id"]
    assert latest["before"]["status"] == "unknown" and latest["status"] == "active"
