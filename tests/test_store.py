import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
import yaml

from jarvis.store import Conflict, Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "vault")


def add(store, **metadata):
    return store.create("方法 / 示例", "第一行  \n第二行", metadata, "04-playbooks")


def test_empty_store_and_read_only_discovery(store):
    assert store.all() == []
    assert not store.root.exists()
    for name in (
        "01-inbox/test.md",
        "01-inbox/INDEX.md",
        "00-system/settings.md",
        "HOME.md",
        "90-sources/originals/raw.md",
        "99-archive/revisions/aa/old.md",
        "05-projects/.tmp/t.md",
    ):
        path = store.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("手写笔记", encoding="utf-8")
    (note,) = store.all()
    assert note["path"] == "01-inbox/test.md"
    assert note["status"] == "needs-review"
    assert note["id"] == "file-" + hashlib.sha256(note["path"].encode()).hexdigest()[:20]
    assert not (store.root / ".cache").exists()
    assert (store.root / note["path"]).read_text(encoding="utf-8") == "手写笔记"


def test_incomplete_metadata_and_review(store):
    path = store.root / "01-inbox/capture.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\ntitle: 标题\ntags: [练习]\n---\n内容", encoding="utf-8")
    (note,) = store.all()
    assert note["tags"] == ["练习"]
    assert note["status"] == "needs-review"
    reviewed = store.update(note["id"], note["sha256"], {"status": "active"})
    assert reviewed["id"] == note["id"]
    assert reviewed["status"] == "active"
    assert not reviewed.get("needs_metadata")


def test_sha_and_cache_invalidation(store):
    note = add(store, tags=["手册"], custom={"rating": 5})
    path = store.root / note["path"]
    assert note["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert note["created"].endswith("+08:00")
    assert note["body"] == "第一行  \n第二行"
    note["tags"].append("cache leak")
    assert store.get(note["id"])["tags"] == ["手册"]
    path.write_text(path.read_text(encoding="utf-8") + "Changed", encoding="utf-8")
    assert store.get(note["id"])["body"].endswith("Changed")
    with pytest.raises(Conflict):
        store.update(note["id"], note["sha256"], {"body": "覆盖"})
    assert not store.history(note["id"])
    path.unlink()
    with pytest.raises(KeyError):
        store.get(note["id"])


def test_revisions_and_restore(store):
    first = add(store, status="needs-review", tags=["初稿"], scope="demo")
    same = store.update(first["id"], first["sha256"], {"body": first["body"]})
    assert same == first
    assert store.history(first["id"]) == []
    second = store.update(
        first["id"],
        first["sha256"],
        {
            "title": "修改标题",
            "tags": ["完成"],
            "body": "修正",
            "status": "active",
            "category": "工作",
        },
    )
    third = store.update(first["id"], second["sha256"], {"status": "archived"})
    latest, earliest = store.history(first["id"])
    assert latest["status"] == "superseded"
    assert latest["original_status"] == "active"
    assert latest["original_path"] == first["path"]
    assert earliest["original_id"] == first["id"]
    with pytest.raises(Conflict):
        store.restore(first["id"], second["sha256"], earliest["id"])
    restored = store.restore(first["id"], third["sha256"], earliest["id"])
    for key in ("id", "body", "path", "created", "permalink", "title", "tags", "status", "scope"):
        assert restored[key] == first[key]
    assert "category" not in restored
    assert len(store.history(first["id"])) == 3


def test_legacy_snapshot_without_original_status(store):
    first = add(store, id="demo-method")
    folder = store.root / "99-archive/revisions/demo-method"
    folder.mkdir(parents=True)
    stamp = "20260101T123456001122"
    meta = {k: v for k, v in first.items() if k not in {"sha256", "body", "path"}}
    meta.update(
        id=first["id"] + "-r-" + stamp.lower(),
        status="superseded",
        permalink=first["permalink"] + "-r-" + stamp.lower(),
        original_id=first["id"],
        original_path=first["path"],
        recorded_at=first["created"],
    )
    (folder / (stamp + ".md")).write_text("---\n" + yaml.safe_dump(meta) + "---\n旧版", encoding="utf-8")
    restored = store.restore(first["id"], first["sha256"], meta["id"])
    assert restored["body"] == "旧版"
    assert restored["status"] == "active"
    assert "recorded_at" not in restored


def test_duplicate_and_stable_identity(store):
    first = add(store)
    with pytest.raises(Conflict):
        add(store, id=first["id"])
    with pytest.raises(Conflict):
        add(store, permalink=first["permalink"])
    for key in ("id", "path", "permalink", "created", "sha256"):
        with pytest.raises(ValueError):
            store.update(first["id"], first["sha256"], {key: "changed"})
    assert store.get(first["id"]) == first
    assert store.history(first["id"]) == []


def test_invalid_entries_do_not_break_discovery(store):
    first = add(store)
    base = (store.root / first["path"]).parent
    for name, header in (("loop", "val: &ref [*ref]"), ("bad", "bad: ["), ("bad-id", "id: ../path")):
        (base / (name + ".md")).write_text(f"---\n{header}\n---\nbody", encoding="utf-8")
    assert store.all() == [first]
    assert len(store.warnings) == 3
    copy = base / "copy.md"
    copy.write_bytes((store.root / first["path"]).read_bytes())
    assert not store.all()
    with pytest.raises(Conflict):
        add(store, id=first["id"])


def test_transaction_serializes_shared_and_independent_instances(store):
    note = add(store)

    def attempt(i):
        target = Store(store.root) if i % 2 else store
        with target.transaction():
            try:
                target.update(note["id"], note["sha256"], {"body": f"edit {i}"})
            except Conflict:
                return False
            return True

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(attempt, range(12))) == 1
    assert len(store.history(note["id"])) == 1


def test_original_hash_dedup_and_path_limits(store):
    raw = b"raw"
    original = store.save_original("附件.txt", raw)
    assert store.original(original).read_bytes() == raw
    assert store.save_original("new.txt", raw) == original
    assert store.save_original("附件.txt", b"more") != original
    for unsafe in (
        "../foo",
        original + "/../bar",
        str(store.root / original),
        "00-system/secret",
        "90-sources/originals/../../00-system/secret",
    ):
        with pytest.raises(ValueError):
            store.original(unsafe)
    assert not store.all()


@pytest.mark.parametrize(
    "folder",
    [
        "../secret",
        "/tmp",
        "01-inbox/../0",
        "01-inbox/.hidden",
        "99-archive/revisions",
        "90-sources/originals",
        "00-system",
    ],
)
def test_forbidden_paths(store, folder):
    with pytest.raises(ValueError):
        store.create("x", "text", {}, folder)


def test_symlinks_rejected(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    store.root.mkdir()
    (store.root / "04-playbooks").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        add(store)
    (store.root / "90-sources").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        store.save_original("file.txt", b"raw")
    second = Store(tmp_path / "other")
    second.root.mkdir()
    (second.root / ".cache").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError), second.transaction():
        pass
    (outside / "secret.md").write_text("hidden", encoding="utf-8")
    assert store.all() == []
    assert sorted(x.name for x in outside.iterdir()) == ["secret.md"]


def test_live_store_rejects_missing_or_replaced_vault(store, tmp_path):
    original = add(store)
    moved = store.root.rename(tmp_path / "offline")
    with pytest.raises(Conflict, match="目录"):
        add(store)
    assert not store.root.exists()
    store.root.mkdir()
    with pytest.raises(Conflict, match="目录"):
        store.all()
    with pytest.raises(Conflict, match="目录"):
        add(store)
    assert not list(store.root.iterdir())
    store.root.rmdir()
    moved.rename(store.root)
    assert store.get(original["id"])["sha256"] == original["sha256"]
