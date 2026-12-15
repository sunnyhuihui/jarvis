"""Historical assistant publications must not silently outlive their evidence."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from jarvis import governance as gov
from jarvis import memory, organize
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.selection import Window
from jarvis.store import Conflict


def ref(n):
    return {"id": n["id"], "sha256": n["sha256"]}


def publication(e, agent="codex", title="夜游", apply=True):
    n = e.store.create(title, "早上安排参观。", {"scope": "lab", "sources": ["test"]}, "03-knowledge")
    w = Window(mode="initialize")
    snap = organize.Snapshot(**organize.brief(e, w)["snapshot"])
    receipt = organize.save(
        e,
        agent,
        w,
        snap,
        organize.Proposal(
            scope="lab", action="guide", title=title + "导览", body="先查时间。", references=[ref(n)]
        ),
    )
    return n, organize.apply(e, receipt["id"], receipt["sha256"]) if apply else receipt


def test_only_same_content_and_attribution_are_carried_forward(tmp_path):
    e = Engine(tmp_path)
    src, pub = publication(e)
    classified = e.edit(src["id"], src["sha256"], {"category": "code"})
    official = e.store.get(pub["id"])
    assert pub["id"] in {x["id"] for x in memory.available(e)}
    assert gov.report(e)["review"] == []
    assert gov.report(e)["carried"] == 1
    assert official["sha256"] == pub["sha256"]
    e.edit(src["id"], classified["sha256"], {"body": "下午安排参观。"})
    assert pub["id"] not in {x["id"] for x in memory.available(e)}
    assert [r["kind"] for r in gov.report(e)["review"]] == ["recheck"]
    with pytest.raises(Conflict):
        memory.manage(e, pub["id"], pub["sha256"], "verify")
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1:7731", headers={"x-jarvis": "1"}
    ) as client:
        path = "/api/notes/" + pub["id"]
        note = client.get(path).json()
        assert note["reference_check"]["changed"] == [src["id"]]
        comparison = client.get(path + "/references/" + src["id"]).json()
        assert comparison["previous"]["body"] == "早上安排参观。"
        assert comparison["current"]["body"] == "下午安排参观。"
        assert comparison["previous"]["title"] == src["title"]
        assert client.get(path + "/references/" + pub["id"]).status_code == 409
        args = {"expected": pub["sha256"], "references": [ref(classified)]}
        assert client.post(path + "/recheck", json=args).status_code == 409
        args["references"] = [ref(e.store.get(src["id"]))]
        result = client.post(path + "/recheck", json=args)
        assert result.status_code == 200
        assert result.json()["body"] == pub["body"]
        assert client.post(path + "/recheck", json=args).status_code == 409
    assert pub["id"] in {x["id"] for x in memory.available(e)}
    assert e.store.history(pub["id"])[0]["sources"] == pub["sources"]


def test_paused_source_blocks_dependent_memory_and_rebinding(tmp_path):
    e = Engine(tmp_path)
    src, pub = publication(e)
    n = memory.manage(e, src["id"], src["sha256"], "mute")
    assert not memory.available(e)
    record = memory.context(e, scope="lab", panel=True)["records"]
    assert next(r for r in record if r["id"] == pub["id"])["reference_check"]["blocked"]
    with pytest.raises(Conflict):
        memory.recheck(e, pub["id"], pub["sha256"], [organize.Reference(**ref(n))])
    assert not gov.report(e)["review"]
    latest = memory.manage(e, src["id"], n["sha256"], "resume")
    assert pub["id"] in {x["id"] for x in memory.available(e)}
    e.store.update(src["id"], latest["sha256"], {"evidence": "source-derived"})
    assert pub["id"] not in {x["id"] for x in memory.available(e)}


def test_missing_history_does_not_imply_safety(tmp_path):
    e = Engine(tmp_path)
    src, pub = publication(e)
    p = tmp_path / src["path"]
    p.write_text(p.read_text().replace("早上安排参观。", "下午安排参观。"))
    assert pub["id"] not in {x["id"] for x in memory.available(e)}
    assert not e.store.history(src["id"])
    comparison = memory.compare_reference(e, pub["id"], src["id"])
    assert comparison["previous"] is None
    assert comparison["current"]["sha256"] != src["sha256"]


def test_comparison_requires_an_active_source_in_the_same_scope(tmp_path):
    e = Engine(tmp_path)
    src, pub = publication(e)
    other = e.store.create("活动", "别的项目。", {"scope": "other"}, "03-knowledge")
    for target in (other["id"], src["id"]):
        with pytest.raises(Conflict):
            memory.compare_reference(e, pub["id"], target)
    edited = e.edit(src["id"], src["sha256"], {"body": "下午安排参观。"})
    memory.manage(e, src["id"], edited["sha256"], "mute")
    with pytest.raises(Conflict):
        memory.compare_reference(e, pub["id"], src["id"])


def test_restrict_mcp_auto_filing_to_verified_suggestions(tmp_path):
    pytest.importorskip("mcp")
    from mcp.server.fastmcp.exceptions import ToolError

    from jarvis.mcp_server import create_server

    e = Engine(tmp_path)
    a, p = publication(e, apply=False)
    _, other = publication(e, "workbuddy", "园艺", False)
    e.ingest("信件.txt", "手写信件的内容。".encode())
    server = create_server(tmp_path, access="capture", agent="codex")

    def call(receipts):
        return asyncio.run(
            server.call_tool("govern_knowledge", {"token": gov.report(e)["token"], "receipts": receipts})
        )[1]

    for group in ([], [ref(a)], [ref(other)], [ref(p), ref(p)], [{**ref(p), "sha256": "f" * 64}]):
        with pytest.raises(ToolError):
            call(group)
    assert call([ref(p)])["counts"] == {"file": 1}
    assert gov.summary(e)["automatic"] == {"file": 1, "extract": 1}
    assert "receipts" in organize.prompt(Window(), auto_file=True)
    assert "govern_knowledge" not in organize.prompt(Window())


def test_agent_cannot_get_a_paused_derived_guide_via_raw_search(tmp_path):
    pytest.importorskip("mcp")
    from mcp.server.fastmcp.exceptions import ToolError

    from jarvis.mcp_server import create_server

    e = Engine(tmp_path)
    src, pub = publication(e)
    server = create_server(tmp_path)

    def search():
        return asyncio.run(server.call_tool("find_notes", {"query": "夜游导览"}))[1]["notes"]

    assert [n["id"] for n in search()] == [pub["id"]]
    muted = memory.manage(e, src["id"], src["sha256"], "mute")
    assert not search()
    with pytest.raises(ToolError):
        asyncio.run(server.call_tool("read_note", {"note_id": pub["id"]}))
    resumed = memory.manage(e, src["id"], muted["sha256"], "resume")
    assert [n["id"] for n in search()] == [pub["id"]]
    e.edit(src["id"], resumed["sha256"], {"body": "下午安排参观。"})
    assert not search()
    assert e.store.get(pub["id"])["status"] == "active"
