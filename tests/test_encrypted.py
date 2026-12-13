"""Only synthetic vaults and passwords. Build hostile archives independently of the writer."""

import io
import os
import shutil
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from jarvis import encrypted
from jarvis.backup import backup
from jarvis.engine import Engine
from jarvis.journal import daily, review
from jarvis.store import Store

pytest.importorskip("cryptography.hazmat.primitives.kdf.argon2")
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

PASSWORD = " 测试代码里用的临时口令 🧋 "


def key(header):
    return Argon2id(salt=header[8:24], length=32, iterations=3, lanes=4, memory_cost=65536).derive(
        PASSWORD.encode()
    )


def seal(path, payload):
    header = b"JARVIS\x00\x01" + os.urandom(28)
    path.write_bytes(header + AESGCM(key(header)).encrypt(header[24:], payload, header))
    return path


def package(path, entries):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, mode in entries:
            item = ZipInfo(name)
            item.external_attr = (mode | 0o600) << 16
            archive.writestr(item, b"payload", compress_type=ZIP_DEFLATED)
    return seal(path, stream.getvalue())


@pytest.fixture
def vault(tmp_path):
    store = Store(tmp_path / "notes")
    store.root.mkdir()
    (store.root / "HOME.md").write_text("This is a private note.")
    return store


def test_full_roundtrip_matches_plain_backup(tmp_path, vault):
    e = Engine(vault.root)
    n, _ = e.capture("学习材料", "旧记录")
    new = e.edit(n["id"], n["sha256"], {"body": "新的记录"})
    review(e.store, n["id"], new["sha256"], "good")
    attachment = os.urandom(2_100_000)
    source, _ = e.ingest("示例.txt", b"example")
    (vault.root / "01-inbox").mkdir(exist_ok=True)
    (vault.root / "01-inbox" / "link.md").symlink_to(vault.root / "HOME.md")
    (vault.root / "03-knowledge").mkdir(exist_ok=True)
    (vault.root / "03-knowledge" / "large.md").write_bytes(attachment)
    (vault.root / ".jarvis" / "other.md").write_text("omitted")
    plain = tmp_path / "plain.zip"
    expected = backup(vault, plain)
    first = tmp_path / "private.jarvis"
    second = tmp_path / "second.jarvis"
    assert encrypted.encrypt(vault, first, PASSWORD) == expected
    assert encrypted.encrypt(vault, second, PASSWORD) == expected
    assert not first.stat().st_mode & 0o077
    assert first.read_bytes() != second.read_bytes()
    data = first.read_bytes()
    assert b"HOME.md" not in data and b"private note" not in data
    assert PASSWORD.encode() not in data
    assert data[:8] == b"JARVIS\x00\x01"
    decoded = AESGCM(key(data[:36])).decrypt(data[24:36], data[36:], data[:36])
    restored = Store(tmp_path / "restored")
    result = encrypted.restore(first, restored.root, PASSWORD)
    assert result == {**expected, "skipped": 0}
    assert expected["skipped"] == 1
    assert not restored.root.stat().st_mode & 0o077
    with ZipFile(io.BytesIO(decoded)) as content, ZipFile(plain) as reference:
        assert content.namelist() == reference.namelist()
        for name in content.namelist():
            path = restored.root / name
            assert path.read_bytes() == reference.read(name) == content.read(name)
            assert not path.stat().st_mode & 0o077
    assert restored.get(n["id"])["sha256"] == new["sha256"]
    assert restored.history(n["id"])[0]["body"] == n["body"]
    assert restored.original(source["original_file"]).read_bytes() == b"example"
    assert daily(restored) == daily(vault)


def test_wrong_password_and_tampering_never_reach_zip(tmp_path, vault, monkeypatch):
    file = tmp_path / "backup.jarvis"
    encrypted.encrypt(vault, file, PASSWORD)
    original = file.read_bytes()
    target = tmp_path / "restored"

    def fail(*args, **kwargs):
        pytest.fail("Archive interpreted before authentication")

    monkeypatch.setattr(encrypted, "ZipFile", fail)
    with pytest.raises(ValueError, match="口令"):
        encrypted.restore(file, target, PASSWORD.strip())
    bad = [b"", original[:22], original[:-1], original + b"more"]
    for index in [0, 7, 10, 25, 37, len(original) - 1]:
        bad.append(original[:index] + bytes([original[index] ^ 1]) + original[index + 1 :])
    for damaged in bad:
        file.write_bytes(damaged)
        with pytest.raises(ValueError):
            encrypted.restore(file, target, PASSWORD)
        assert set(tmp_path.iterdir()) == {file, vault.root}


@pytest.mark.parametrize(
    "name, mode",
    [
        ("../escape.md", stat.S_IFREG),
        ("01-inbox/../../escape.md", stat.S_IFREG),
        ("01-inbox//item.md", stat.S_IFREG),
        ("01-inbox/./item.md", stat.S_IFREG),
        ("01-inbox/..\\escape.md", stat.S_IFREG),
        ("01-inbox/item:link.md", stat.S_IFREG),
        ("/03-knowledge/escape.md", stat.S_IFREG),
        (".jarvis/secrets.md", stat.S_IFREG),
        ("03-knowledge/.hidden.md", stat.S_IFREG),
        ("01-inbox/exe.py", stat.S_IFREG),
        ("90-sources/originals/other.md", stat.S_IFREG),
        ("01-inbox/link.md", stat.S_IFLNK),
        ("01-inbox/socket.md", stat.S_IFSOCK),
        ("01-inbox/folder.md", stat.S_IFDIR),
        ("HOME.md", stat.S_IFIFO),
    ],
)
def test_restore_rejects_authenticated_unsafe_members(tmp_path, name, mode):
    file = package(tmp_path / "bad.jarvis", [(name, mode)])
    with pytest.raises(ValueError):
        encrypted.restore(file, tmp_path / "new", PASSWORD)
    assert list(tmp_path.iterdir()) == [file]


def test_invalid_zip_duplicate_names_and_limits_fail_cleanly(tmp_path, monkeypatch):
    file = tmp_path / "bad.jarvis"
    target = tmp_path / "restored"
    seal(file, b"no valid zip here")
    with pytest.raises(ValueError):
        encrypted.restore(file, target, PASSWORD)
    with pytest.warns(UserWarning, match="Duplicate name"):
        package(file, [("HOME.md", stat.S_IFREG)] * 2)
    with pytest.raises(ValueError):
        encrypted.restore(file, target, PASSWORD)
    package(file, [("HOME.md", stat.S_IFREG), ("03-knowledge/a.md", stat.S_IFREG)])
    monkeypatch.setattr(encrypted, "_MAX_FILES", 1)
    with pytest.raises(ValueError):
        encrypted.restore(file, target, PASSWORD)
    assert list(tmp_path.iterdir()) == [file]


def test_existing_targets_empty_password_links_and_vault_alias(tmp_path, vault):
    archive = tmp_path / "copy.jarvis"
    for empty in ("", "  "):
        with pytest.raises(ValueError, match="口令"):
            encrypted.encrypt(vault, archive, empty)
    alias = tmp_path / "alias"
    alias.symlink_to(vault.root)
    existing = tmp_path / "occupied"
    existing.write_bytes(b"original")
    directory = tmp_path / "empty"
    directory.mkdir()
    link = tmp_path / "dangling"
    link.symlink_to(tmp_path / "elsewhere")
    for path in [alias / "copy.jarvis", vault.root / "x.jarvis", directory, link, existing]:
        with pytest.raises(ValueError):
            encrypted.encrypt(vault, path, PASSWORD)
    encrypted.encrypt(vault, archive, PASSWORD)
    for path in [existing, directory, alias, link, archive]:
        with pytest.raises(ValueError):
            encrypted.restore(archive, path, PASSWORD)
    linked_archive = tmp_path / "linked"
    linked_archive.symlink_to(archive)
    with pytest.raises((ValueError, OSError)):
        encrypted.restore(linked_archive, tmp_path / "new", PASSWORD)
    hardlinked_archive = tmp_path / "hardlinked"
    hardlinked_archive.hardlink_to(archive)
    with pytest.raises(ValueError):
        encrypted.restore(hardlinked_archive, tmp_path / "new", PASSWORD)
    assert not (tmp_path / "new").exists()
    assert existing.read_bytes() == b"original" and link.is_symlink()
    assert list(directory.iterdir()) == []


def test_no_follow_if_member_parent_is_swapped(tmp_path, monkeypatch):
    file = package(tmp_path / "vault.jarvis", [("01-inbox/note.md", stat.S_IFREG)])
    outside = tmp_path / "outside"
    outside.mkdir()
    extract = encrypted._extract

    def race(archive, folder):
        (folder / "01-inbox").symlink_to(outside, target_is_directory=True)
        extract(archive, folder)

    monkeypatch.setattr(encrypted, "_extract", race)
    with pytest.raises(OSError):
        encrypted.restore(file, tmp_path / "new", PASSWORD)
    assert not list(outside.iterdir())
    assert set(tmp_path.iterdir()) == {file, outside}


def test_empty_vault_missing_source_and_hard_size_limit(tmp_path, monkeypatch):
    store = Store(tmp_path / "empty")
    file = tmp_path / "empty.jarvis"
    with pytest.raises(ValueError, match="不存在"):
        encrypted.encrypt(store, file, PASSWORD)
    assert not store.root.exists()
    store.root.mkdir()
    with pytest.raises(ValueError, match="为空"):
        encrypted.encrypt(store, file, PASSWORD)
    (store.root / "HOME.md").write_bytes(os.urandom(256))
    monkeypatch.setattr(encrypted, "_MAX_BYTES", 64)
    with pytest.raises(ValueError, match="限制"):
        encrypted.encrypt(store, file, PASSWORD)
    assert list(tmp_path.iterdir()) == [store.root]


def test_destination_claimed_during_operation(tmp_path, vault, monkeypatch):
    file = tmp_path / "backup.jarvis"
    dest = tmp_path / "new"
    finish = encrypted._EncryptedStream.finish

    def race(self):
        finish(self)
        file.write_bytes(b"occupied")

    with monkeypatch.context() as ctx:
        ctx.setattr(encrypted._EncryptedStream, "finish", race)
        with pytest.raises(FileExistsError):
            encrypted.encrypt(vault, file, PASSWORD)
    assert file.read_bytes() == b"occupied"
    file.unlink()
    encrypted.encrypt(vault, file, PASSWORD)
    extract = encrypted._extract

    def claim(archive, folder):
        extract(archive, folder)
        dest.mkdir()

    monkeypatch.setattr(encrypted, "_extract", claim)
    with pytest.raises(FileExistsError):
        encrypted.restore(file, dest, PASSWORD)
    assert not list(dest.iterdir())
    assert set(tmp_path.iterdir()) == {file, vault.root, dest}


def test_failed_write_or_publish_cleans_temporary_artifacts(tmp_path, vault, monkeypatch):
    file = tmp_path / "out.jarvis"
    dest = tmp_path / "new"

    def disk_full(*args, **kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as ctx:
        ctx.setattr(encrypted, "_write", disk_full)
        with pytest.raises(OSError):
            encrypted.encrypt(vault, file, PASSWORD)
    assert list(tmp_path.iterdir()) == [vault.root]
    encrypted.encrypt(vault, file, PASSWORD)
    for module, name in [(shutil, "copyfileobj"), (os, "replace")]:
        with monkeypatch.context() as ctx:
            ctx.setattr(module, name, disk_full)
            with pytest.raises(OSError):
                encrypted.restore(file, dest, PASSWORD)
        assert set(tmp_path.iterdir()) == {file, vault.root}


def test_missing_crypto_has_actionable_error(monkeypatch, tmp_path, vault):
    monkeypatch.setattr(encrypted, "Argon2id", None)
    with pytest.raises(ValueError, match="crypto"):
        encrypted.encrypt(vault, tmp_path / "new.jarvis", PASSWORD)
    assert list(tmp_path.iterdir()) == [vault.root]
