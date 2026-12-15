import json
import re
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from jarvis.api import create_app
from jarvis.demo import seed
from jarvis.engine import Engine
from jarvis.store import Store


def test_seed_safe_and_coherent(tmp_path):
    engine = Engine(tmp_path / "new")
    seed(engine.store)
    notes = engine.store.all()
    snap = engine.snapshot()
    by_id = {note["id"]: note for note in notes}
    titles = {note["title"] for note in notes}
    assert len(titles) == len(notes) == 64
    assert Counter(n["category"] for n in notes) == {"learn": 16, "code": 16, "life": 16, "work": 16}
    assert all(link in titles for n in notes for link in re.findall(r"\[\[(.+?)\]\]", n["body"]))
    assert not snap["warnings"]
    assert len(snap["waiting"]) == 2
    assert sum(n["starred"] for n in notes) == 4
    [problem] = snap["issues"]
    assert problem["kind"] == "conflict"
    assert by_id[problem["right"]]["title"] == "评审改期"
    assert 110 <= len(snap["edges"]) <= 135
    pairs = {(e["source"], e["target"]) for e in snap["edges"]}
    assert 8 <= sum(by_id[a]["category"] != by_id[b]["category"] for a, b in pairs) <= 12
    assert any((b, a) in pairs for a, b in pairs)
    degree = Counter(note_id for pair in pairs for note_id in pair)
    assert {by_id[k]["title"] for k, _ in degree.most_common(4)} == {
        "知识管理",
        "产品设计",
        "AI 工程",
        "生活记录",
    }
    with pytest.raises(ValueError):
        seed(engine.store)
    assert engine.store.all() == notes


def test_demo_review_question_waits_for_manual_resolution(tmp_path):
    seed(Store(tmp_path))
    with TestClient(
        create_app(tmp_path, demo=True), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    ) as client:
        query = {"query": "原型评审什么时候？"}
        stream = client.post("/api/ask/stream", json=query).text
        assert "周三" not in stream and "周四" not in stream
        assert json.loads(stream.splitlines()[-1])["result"]["mode"] == "empty"

        workspace = client.get("/api/workspace").json()
        [issue] = workspace["issues"]
        versions = {n["id"]: n["sha256"] for n in workspace["notes"]}
        left, right = issue["left"], issue["right"]
        decision = {
            "left": left,
            "right": right,
            "expected_left": versions[left],
            "expected_right": versions[right],
            "keep": "right",
        }
        assert client.post("/api/resolve", json=decision).status_code == 200
        assert not client.get("/api/workspace").json()["issues"]
        stream = client.post("/api/ask/stream", json=query).text
        [citation] = json.loads(stream.splitlines()[-1])["result"]["citations"]
        assert citation["id"] == right and "周四 10:00" in citation["excerpt"]


@pytest.mark.parametrize(
    "path", [".hidden", "root.md", "03-knowledge/note.md", "90-sources/originals/file.bin"]
)
def test_seed_refuses_unindexed_content_without_creating_files(tmp_path, path):
    original = tmp_path / path
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_bytes(b"unchanged")
    before = list(tmp_path.rglob("*"))
    with pytest.raises(ValueError):
        seed(Store(tmp_path))
    assert original.read_bytes() == b"unchanged"
    assert list(tmp_path.rglob("*")) == before


def test_showcase_can_govern_then_undo_offline(tmp_path):
    from jarvis import governance
    from jarvis.demo import showcase

    engine = Engine(tmp_path)
    showcase(engine)
    preview = governance.summary(engine)
    versions = {n["id"]: n["sha256"] for n in engine.store.all()}
    assert preview["automatic"] == {"extract": 2, "file": 1}
    batch = governance.execute(engine, preview["token"])
    clean = governance.summary(engine)
    assert not clean["automatic"]
    assert clean["score"] > preview["score"]
    assert clean["review"] == preview["review"]
    assert clean["ready"] == preview["ready"]
    governance.undo(engine, batch["id"])
    assert governance.summary(engine)["automatic"] == preview["automatic"]
    assert {n["id"]: n["sha256"] for n in engine.store.all()} == versions
