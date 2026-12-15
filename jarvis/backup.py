"""Portable plaintext ZIP of selected vault files, published without overwrites."""

import os
import re
import stat
import tempfile
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .journal import PROGRESS
from .ledger import PATH as GOVERNANCE
from .store import LAYERS, ORIGINALS, Store

_CONTENT = {*LAYERS, "90-sources", "99-archive"}
_ORIGINAL = re.compile(r"(?:[a-f0-9]{12}|[a-f0-9]{64})-.+")


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _copy_file(archive, directory, relative):
    info = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    changed = "备份期间源文件发生了变化，请暂停写入后重试"
    fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        if _stamp(os.fstat(fd)) != _stamp(info):
            raise ValueError(changed)
        date = time.localtime(info.st_mtime)[:6]
        entry = ZipInfo(relative.as_posix(), date if 1980 <= date[0] <= 2107 else (1980, 1, 1, 0, 0, 0))
        entry.external_attr = (stat.S_IFREG | 0o600) << 16
        entry.compress_type = ZIP_DEFLATED
        entry.file_size = info.st_size
        remaining = info.st_size
        with archive.open(entry, "w") as output:
            while remaining:
                data = stream.read(min(remaining, 1024 * 1024))
                if not data:
                    raise ValueError(changed)
                output.write(data)
                remaining -= len(data)
        latest = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
        if _stamp(latest) != _stamp(info):
            raise ValueError(changed)
    return info.st_size


def _raise(error):
    raise error


def _write(store, archive):
    totals = {"files": 0, "bytes": 0, "originals": 0, "skipped": 0}
    for path, dirs, files, fd in os.fwalk(store.root, onerror=_raise, follow_symlinks=False):
        folder = Path(path).relative_to(store.root)
        if not folder.parts:
            dirs[:] = sorted(d for d in dirs if d in _CONTENT or d == PROGRESS.parent.name)
            files = [f for f in files if f == "HOME.md"]
        elif folder == PROGRESS.parent:
            dirs.clear()
            files = [f for f in files if f in (PROGRESS.name, GOVERNANCE.name)]
        elif folder == ORIGINALS:
            dirs.clear()
        else:
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and (d != "originals" or folder / d == ORIGINALS)
            )
        for name in sorted(files):
            relative = folder / name
            original = folder == ORIGINALS
            if original:
                if not _ORIGINAL.fullmatch(name):
                    continue
            elif relative not in (PROGRESS, GOVERNANCE) and not name.endswith(".md"):
                continue
            if relative not in (PROGRESS, GOVERNANCE) and any(
                part.startswith((".", "~$")) or re.search(r"[\\:\x00-\x1f]", part)
                for part in relative.parts
            ):
                totals["skipped"] += 1
                continue
            size = _copy_file(archive, fd, relative)
            if size is None:
                totals["skipped"] += 1
                continue
            totals["files"] += 1
            totals["bytes"] += size
            totals["originals"] += int(original)
    return totals


def backup(store: Store, destination: Path) -> dict:
    """Hold the shared write lock and atomically publish a new private file."""
    if not store.root.is_dir() or store.root.is_symlink():
        raise ValueError("知识库目录不存在或已更换")
    path = Path(destination).expanduser()
    parent = path.parent.resolve(strict=True)
    target = parent / path.name
    if not parent.is_dir() or target.suffix.lower() != ".zip":
        raise ValueError("请指定已有目录中的 ZIP 文件名")
    if (
        path.absolute().is_relative_to(store.root)
        or parent.is_relative_to(store.root)
        or any(p.samefile(store.root) for p in (parent, *parent.parents))
    ):
        raise ValueError("备份文件必须放在知识库外")
    if os.path.lexists(target):
        raise ValueError("备份目标已存在，请使用新的文件名")
    with tempfile.NamedTemporaryFile(dir=parent, prefix=".jarvis-backup-") as temporary:
        with store.transaction(), ZipFile(temporary, "w") as archive:
            totals = _write(store, archive)
            if not totals["files"]:
                raise ValueError("没有找到可备份的内容")
        temporary.flush()
        os.fsync(temporary.fileno())
        # Link fails if another process claimed the name since the initial check.
        os.link(temporary.name, target)
    return totals
