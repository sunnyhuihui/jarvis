"""Cross-client regression cases for records, originals, and non-cooperating editors."""

import pytest

from jarvis import store as storage
from jarvis.engine import Engine
from jarvis.store import Conflict


def test_archived_fact_cannot_displace_new_value(tmp_path):
    engine = Engine(tmp_path)
    old, _ = engine.capture("首选工具", "Emacs", fact=True)
    archived = engine.edit(old["id"], old["sha256"], {"status": "archived"})
    current, _ = engine.capture("首选工具", "Vim", fact=True)
    with pytest.raises(Conflict):
        engine.edit(old["id"], archived["sha256"], {"status": "active"})
    rev = engine.store.history(old["id"])[0]
    with pytest.raises(Conflict):
        engine.store.restore(old["id"], archived["sha256"], rev["id"])
    assert engine.store.get(old["id"]) == archived
    assert engine.store.get(current["id"]) == current


def test_editor_save_during_revision_creation(tmp_path, monkeypatch):
    engine = Engine(tmp_path)
    note, _ = engine.capture("待办", "初稿")
    path = tmp_path / note["path"]
    write = storage._atomic_write

    def concurrent_save(target, data, **kwargs):
        result = write(target, data, **kwargs)
        if "revisions" in target.parts:
            path.write_text("独立编辑器的修改", encoding="utf-8")
        return result

    monkeypatch.setattr(storage, "_atomic_write", concurrent_save)
    with pytest.raises(Conflict):
        engine.edit(note["id"], note["sha256"], {"body": "新的内容"})
    assert path.read_text(encoding="utf-8") == "独立编辑器的修改"


def test_reimport_missing_and_changed_original(tmp_path):
    engine = Engine(tmp_path)
    record, _ = engine.ingest("test.md", b"historical")
    path = tmp_path / record["original_file"]
    path.unlink()
    same, action = engine.ingest("copy.md", b"historical")
    assert action == "repaired" and record == same and path.read_bytes() == b"historical"
    path.write_bytes(b"changed")
    with pytest.raises(Conflict):
        engine.ingest("copy.md", b"historical")
    assert path.read_bytes() == b"changed"
