import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from jarvis.engine import Engine
from jarvis.ingest import MAX_BYTES
from jarvis.watcher import Inbox


@pytest.fixture
def pair(tmp_path):
    folder = tmp_path / "incoming"
    folder.mkdir()
    return Engine(tmp_path / "vault"), folder


def test_invalid_folder_without_side_effects(pair):
    engine, folder = pair
    root = engine.store.root
    root.mkdir()
    nested = root / "01-inbox"
    nested.mkdir()
    link = folder.parent / "shortcut"
    link.symlink_to(folder, target_is_directory=True)
    plain = folder / "not-a-folder.md"
    plain.write_text("text", encoding="utf-8")
    for path in (root, root.parent, nested, link, plain, folder / "missing"):
        with pytest.raises(ValueError):
            Inbox(engine, path)
    assert list(root.iterdir()) == [nested]
    assert not (folder / "missing").exists()


def test_wait_until_stable_avoid_reparsing_and_keep_original(pair):
    engine, folder = pair
    inbox = Inbox(engine, folder)
    original = folder / "阅读.MD"
    original.write_bytes(b"first")
    inbox.scan()
    original.write_bytes(b"longer")
    inbox.scan()
    assert not engine.store.root.exists()
    inbox.scan()
    inbox.scan()
    assert original.read_bytes() == b"longer"
    [note] = engine.store.all()
    assert note["body"] == "longer" and note["status"] == "source"
    assert inbox.status() == {"folder": "incoming", "imported": 1, "duplicates": 0, "errors": []}
    (folder / "duplicate.md").write_bytes(b"longer")
    original.write_bytes(b"another draft")
    inbox.scan()
    assert inbox.status()["duplicates"] == 0
    inbox.scan()
    assert len(engine.store.all()) == 2
    assert inbox.status() == {"folder": "incoming", "imported": 2, "duplicates": 1, "errors": []}


def test_skip_hidden_unsupported_and_linked_files(pair):
    engine, folder = pair
    outside = folder.parent / "outside.txt"
    outside.write_bytes(b"secret")
    (folder / "symlink.txt").symlink_to(outside)
    (folder / "hardlink.txt").hardlink_to(outside)
    os.mkfifo(folder / "pipe.txt")
    (folder / ".draft.md").write_bytes(b"hidden")
    (folder / "~$lock.docx").write_bytes(b"lock")
    (folder / "tmp.exe").write_bytes(b"unsupported")
    (folder / "sub").mkdir()
    (folder / "sub/deeper.txt").write_bytes(b"nested")
    inbox = Inbox(engine, folder)
    inbox.scan()
    inbox.scan()
    assert not engine.store.root.exists()
    assert inbox.status()["errors"] == []


def test_error_recorded_once_and_retried_after_change(pair, monkeypatch):
    engine, folder = pair
    inbox = Inbox(engine, folder)
    attempts = []
    ingest = engine.ingest

    def record(name, data):
        attempts.append(name)
        return ingest(name, data)

    monkeypatch.setattr(engine, "ingest", record)
    invalid = folder / "invalid.json"
    invalid.write_bytes(b"{")
    oversized = folder / "oversized.txt"
    with oversized.open("wb") as stream:
        stream.truncate(MAX_BYTES + 1)
    for _ in range(4):
        inbox.scan()
    assert attempts == ["invalid.json"]
    assert len(inbox.status()["errors"]) == 2
    assert any("20 MiB" in error for error in inbox.status()["errors"])
    oversized.unlink()
    invalid.write_bytes(b'{"name": "example"}')
    inbox.scan()
    inbox.scan()
    assert len(attempts) == 2
    assert inbox.status()["errors"] == []
    assert inbox.status()["imported"] == 1


def test_skip_replaced_directory(pair):
    engine, folder = pair
    inbox = Inbox(engine, folder)
    (folder / "draft.md").write_bytes(b"draft")
    inbox.scan()
    folder.rename(folder.parent / "previous")
    inbox.scan()
    assert inbox.status()["errors"]
    folder.mkdir()
    (folder / "draft.md").write_bytes(b"other")
    inbox.scan()
    inbox.scan()
    assert inbox.status()["errors"]
    assert not engine.store.root.exists()


def test_batch_limit_failures_do_not_starve_later_files(pair, monkeypatch):
    engine, folder = pair
    inbox = Inbox(engine, folder)
    calls = []

    def fail(name, data):
        calls.append(name)
        raise RuntimeError("private detail")

    monkeypatch.setattr(engine, "ingest", fail)
    for i in range(17):
        (folder / f"{i}.txt").write_text(str(i), encoding="utf-8")
    inbox.scan()
    inbox.scan()
    assert len(calls) == 8
    inbox.scan()
    inbox.scan()
    assert len(set(calls)) == len(calls) == 17
    assert len(inbox.status()["errors"]) == 10
    assert all("private detail" not in entry for entry in inbox.status()["errors"])


def test_scan_thread_safety(pair):
    engine, folder = pair
    inbox = Inbox(engine, folder)
    (folder / "input.md").write_bytes(b"content")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: inbox.scan(), range(6)))
    assert inbox.status()["imported"] == 1
    assert inbox.status()["duplicates"] == 0


def test_start_stop_nonblocking(pair, monkeypatch):
    engine, folder = pair
    inbox = Inbox(engine, folder)
    started, finish = Event(), Event()

    def scan():
        started.set()
        finish.wait(timeout=3)

    monkeypatch.setattr(inbox, "scan", scan)
    inbox.start()
    try:
        assert started.wait(timeout=1)
        inbox.stop()
        assert not finish.is_set()
    finally:
        finish.set()
