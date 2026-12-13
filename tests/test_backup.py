import os
from hashlib import sha256
from zipfile import ZipFile

import pytest

from jarvis.backup import backup
from jarvis.engine import Engine
from jarvis.journal import PROGRESS, daily, review
from jarvis.store import Store


def put(root, relative, data=b"note"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_restore_to_new_vault_with_revisions_and_sources(tmp_path):
    engine = Engine(tmp_path / "vault")
    note, _ = engine.capture("夜间试读", "第一稿")
    changed = engine.edit(note["id"], note["sha256"], {"body": "第二稿"})
    source, _ = engine.ingest("报告.txt", b"original data")
    old = b"legacy original"
    legacy = f"90-sources/originals/{sha256(old).hexdigest()[:12]}-old.bin"
    root = engine.store.root
    put(root, legacy, old)
    put(root, "HOME.md")
    put(root, "02-memory/INDEX.md")
    put(root, "03-knowledge/topic/handwritten.md", b"---\nunknown: [\n---\nbody")
    (revision,) = engine.store.history(note["id"])
    expected = {
        "HOME.md",
        "02-memory/INDEX.md",
        "03-knowledge/topic/handwritten.md",
        note["path"],
        source["path"],
        source["original_file"],
        revision["path"],
        legacy,
    }
    target = tmp_path / "backup.zip"
    stats = backup(engine.store, target)
    assert stats["files"] == len(expected)
    assert stats["originals"] == 2
    assert stats["bytes"] == sum((root / name).stat().st_size for name in expected)
    assert target.stat().st_mode & 0o077 == 0
    restored = Store(tmp_path / "new")
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == expected
        archive.extractall(restored.root)
    assert restored.get(note["id"])["sha256"] == changed["sha256"]
    (snapshot,) = restored.history(note["id"])
    assert snapshot["body"] == "第一稿"
    assert restored.original(source["original_file"]).read_bytes() == b"original data"


def test_restore_review_schedule_without_other_hidden_files(tmp_path):
    store = Store(tmp_path / "vault")
    note = store.create("练习", "第一轮", {}, "03-knowledge")
    result = review(store, note["id"], note["sha256"], "good")
    for path in (
        ".jarvis/local.md",
        ".jarvis/.env",
        ".jarvis/archive/reviews.json",
        ".jarvis/archive/note.md",
        "02-memory/.jarvis/reviews.json",
        ".jarvis/reviews.json.bak",
    ):
        put(store.root, path, b"private")
    target = tmp_path / "new.zip"
    restored = Store(tmp_path / "restored")
    stats = backup(store, target)
    assert stats["files"] == 2
    assert stats["originals"] == 0
    with ZipFile(target) as archive:
        assert set(archive.namelist()) == {note["path"], PROGRESS.as_posix()}
        archive.extractall(restored.root)
    assert daily(restored)["next_due"] == {note["id"]: result["next_due"]}


@pytest.mark.parametrize("kind", ["directory-link", "symlink", "hardlink", "pipe"])
def test_skips_unsafe_progress(tmp_path, kind):
    root = tmp_path / "vault"
    put(root, "HOME.md")
    outside = put(tmp_path, "outside/reviews.json", b"foreign")
    progress = root / PROGRESS
    if kind == "directory-link":
        progress.parent.symlink_to(outside.parent, target_is_directory=True)
    else:
        progress.parent.mkdir()
        if kind == "symlink":
            progress.symlink_to(outside)
        elif kind == "hardlink":
            progress.hardlink_to(outside)
        else:
            os.mkfifo(progress)
    target = tmp_path / "new.zip"
    backup(Store(root), target)
    with ZipFile(target) as archive:
        assert archive.namelist() == ["HOME.md"]


def test_excludes_unrelated_paths_and_special_files(tmp_path):
    root = tmp_path / "vault"
    target = tmp_path / "local.zip"
    put(root, "01-inbox/share.md")
    for name in (
        "AGENTS.md",
        "other.md",
        "00-system/settings.md",
        "scripts/script.py",
        "tests/test.md",
        ".cache/settings.md",
        ".git/config",
        "01-inbox/.hidden.md",
        "04-playbooks/.history/temp.md",
        "02-memory/settings.json",
        "90-sources/originals/draft.md",
        "90-sources/originals/secret.txt",
        "99-archive/unknown.zip",
        "05-projects/script.py",
        "05-projects/..\\danger.md",
    ):
        put(root, name, b"unrelated")
    outside = put(tmp_path, "outside/secret.md", b"private")
    (root / "01-inbox/symlink.md").symlink_to(outside)
    (root / "01-inbox/linked").symlink_to(outside.parent, target_is_directory=True)
    (root / "01-inbox/hardlink.md").hardlink_to(outside)
    (root / "03-knowledge").symlink_to(outside.parent, target_is_directory=True)
    os.mkfifo(root / "01-inbox/pipe.md")
    stats = backup(Store(root), target)
    assert stats["skipped"] >= 3
    with ZipFile(target) as archive:
        assert archive.namelist() == ["01-inbox/share.md"]


def test_reject_existing_files_aliases_and_unsafe_destinations(tmp_path):
    store = Store(tmp_path / "vault")
    put(store.root, "HOME.md")
    alias = tmp_path / "alias"
    alias.symlink_to(store.root, target_is_directory=True)
    existing = put(tmp_path, "existing.zip", b"do not overwrite")
    shortcut = tmp_path / "link.zip"
    shortcut.symlink_to(tmp_path / "other.zip")
    for dest in (store.root / "in.zip", alias / "in.zip", existing, shortcut, tmp_path / "wrong.txt"):
        with pytest.raises(ValueError):
            backup(store, dest)
    assert existing.read_bytes() == b"do not overwrite"
    assert not (store.root / "in.zip").exists()
    assert not (tmp_path / "other.zip").exists()
    assert shortcut.is_symlink()


def test_error_does_not_publish_partial_archive(tmp_path, monkeypatch):
    store = Store(tmp_path / "vault")
    put(store.root, "HOME.md")
    before = list(tmp_path.iterdir())

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(ZipFile, "open", fail)
    with pytest.raises(OSError):
        backup(store, tmp_path / "test.zip")
    assert list(tmp_path.iterdir()) == before


def test_missing_source_rejected_without_creation(tmp_path):
    with pytest.raises(ValueError):
        backup(Store(tmp_path / "absent"), tmp_path / "test.zip")
    assert not list(tmp_path.iterdir())


def test_changed_file_aborts_and_cleans_up(tmp_path, monkeypatch):
    store = Store(tmp_path / "vault")
    path = put(store.root, "HOME.md")
    original = ZipFile.open

    def change(archive, *args, **kwargs):
        path.write_bytes(b"edited while copying")
        return original(archive, *args, **kwargs)

    monkeypatch.setattr(ZipFile, "open", change)
    with pytest.raises(ValueError, match="变化"):
        backup(store, tmp_path / "new.zip")
    assert list(tmp_path.iterdir()) == [store.root]


def test_no_overwrite_if_destination_appears_during_backup(tmp_path, monkeypatch):
    store = Store(tmp_path / "vault")
    put(store.root, "HOME.md")
    target = tmp_path / "new.zip"
    original = ZipFile.open

    def occupy(archive, *args, **kwargs):
        target.write_bytes(b"unrelated")
        return original(archive, *args, **kwargs)

    monkeypatch.setattr(ZipFile, "open", occupy)
    with pytest.raises(FileExistsError):
        backup(store, target)
    assert target.read_bytes() == b"unrelated"
    assert set(tmp_path.iterdir()) == {target, store.root}
