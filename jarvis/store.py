"""Local Markdown vault with optimistic concurrency and versioned edits (POSIX)."""

import fcntl
import json
import os
import re
import tempfile
import threading
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from hashlib import file_digest, sha256
from pathlib import Path
from uuid import uuid4

import yaml

from . import ledger

LAYERS = ("01-inbox", "02-memory", "03-knowledge", "04-playbooks", "05-projects")
ORIGINALS = Path("90-sources/originals")
REVISIONS = Path("99-archive/revisions")
STABLE = {"id", "created", "permalink", "path", "sha256"}
VIRTUAL = {"path", "sha256", "body", "needs_metadata", *ledger.VIEWS}
REVISION = {"original_id", "original_path", "original_status", "recorded_at"}
REQUIRED = {
    "id",
    "title",
    "type",
    "status",
    "scope",
    "evidence",
    "sources",
    "created",
    "modified",
    "permalink",
}
TYPES = {
    "fragment",
    "profile",
    "preference",
    "event",
    "decision",
    "knowledge",
    "method",
    "project",
    "todo",
    "source",
}
STATES = {"active", "needs-review", "archived", "superseded", "source"}
TZ = timezone(timedelta(hours=8))


class Conflict(ValueError):
    """A stale edit or an identity collision."""


class _FrontMatter(yaml.SafeLoader):
    # Self-referential YAML aliases are unsafe to serialize to a JSON API.
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("元数据中不支持 YAML 引用")
        return super().compose_node(parent, index)


def _now():
    return datetime.now(TZ).isoformat(timespec="microseconds")


def _name(value):
    cleaned = re.sub(r'[\\/:*?"<>|\[\]#\x00-\x1f]', "-", value).strip(" .")
    return cleaned or "untitled"


def _validate(note):
    if not all(isinstance(note.get(k), str) and note[k].strip() for k in REQUIRED - {"sources"}):
        raise ValueError("笔记元数据缺失或为空")
    if not re.fullmatch("[a-z0-9][a-z0-9-]{1,100}", note["id"]):
        raise ValueError("笔记 ID 只能包含小写字母、数字和连字符")
    if note["type"] not in TYPES or note["status"] not in STATES:
        raise ValueError("未知的笔记类型或状态")
    for field in ("tags", "aliases", "sources"):
        values = note.get(field, [])
        if not isinstance(values, list) or not all(isinstance(x, str) and x.strip() for x in values):
            raise ValueError(f"{field} 应为字符串列表")
    for field in ("category", "source_ref", "original_file", "fact_key", "filename"):
        if note.get(field) is not None and not isinstance(note[field], str):
            raise ValueError(f"{field} 应为字符串")
    if not isinstance(note.get("reviewed_pairs", {}), dict):
        raise TypeError("reviewed_pairs 应为键值对")
    related = note.get("related_sources", {})
    if (
        not isinstance(related, dict)
        or len(related) > 12
        or not all(
            isinstance(uid, str)
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,100}", uid)
            and isinstance(digest, str)
            and re.fullmatch(r"[0-9a-f]{64}", digest)
            for uid, digest in related.items()
        )
    ):
        raise ValueError("关联资料应为最多 12 个资料 ID 与版本的键值对")
    if not note["sources"]:
        raise ValueError("请保留至少一条来源")
    if not isinstance(note.get("body"), str) or "\x00" in note["body"]:
        raise ValueError("正文必须是文本")


def _encode(note):
    _validate(note)
    meta = {k: v for k, v in note.items() if k not in VIRTUAL}
    header = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True)
    body = note["body"].strip("\n")
    return f"---\n{header}---\n\n{body}\n".encode()


def _parse(text, relative, mtime):
    meta, body = {}, text
    if text.startswith("---\n"):
        match = re.match(r"---\n(.*?)\n---(?:\n|$)", text, re.DOTALL)
        if not match or len(match[1]) > 256_000:
            raise ValueError("元数据未闭合或过长")
        meta = yaml.load(match[1], Loader=_FrontMatter)
        if not isinstance(meta, dict):
            raise ValueError("元数据应为键值对")
        for key, value in meta.items():
            if isinstance(value, date):
                meta[key] = value.isoformat()
        # Handwritten numeric tags (e.g. 2025) are parsed as numbers by YAML.
        for key in ("tags", "aliases"):
            if isinstance(meta.get(key), list):
                meta[key] = [str(x) if isinstance(x, (int, float, date)) else x for x in meta[key]]
        for key in ledger.VIEWS:
            meta.pop(key, None)
        json.dumps(meta, allow_nan=False)
        body = text[match.end() :]
    if meta.get("type") == "index":
        return None
    if not REQUIRED.issubset(meta):
        identity = "file-" + sha256(relative.encode()).hexdigest()[:20]
        time = datetime.fromtimestamp(mtime, TZ).isoformat(timespec="seconds")
        meta = {
            "id": identity,
            "title": Path(relative).stem,
            "type": "fragment",
            "scope": "global",
            "evidence": "unclassified-file",
            "sources": [relative],
            "created": time,
            "modified": time,
            "permalink": "note/" + identity,
            **meta,
            "status": "needs-review",
            "needs_metadata": True,
        }
    note = {
        "tags": [],
        "aliases": [],
        **meta,
        "body": body.strip("\n"),
        "path": relative,
        "sha256": sha256(text.encode()).hexdigest(),
    }
    _validate(note)
    return note


def _atomic_write(path, data, *, expected=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".jarvis-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if expected is None:
            try:
                os.link(name, path)
            except FileExistsError as exc:
                raise Conflict("目标文件已存在，请重新读取") from exc
        else:
            # Other editors do not necessarily participate in the advisory lock.
            # Recheck after both the history entry and the temporary file have synced.
            if (
                path.is_symlink()
                or not path.is_file()
                or path.stat().st_size > 32 * 1024 * 1024
                or sha256(path.read_text(encoding="utf-8").encode()).hexdigest() != expected
            ):
                raise Conflict("保存期间文件已改变，已放弃覆盖并保留历史")
            os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _restore_fields(current, snapshot):
    restored = {k: v for k, v in snapshot.items() if k not in REVISION}
    restored.update({k: current[k] for k in STABLE})
    restored["status"] = snapshot.get("original_status", current["status"])
    return restored


def _layouts(old):
    yield old
    order = (
        "id",
        "type",
        "scope",
        "status",
        "tags",
        "aliases",
        "evidence",
        "sources",
        "permalink",
        "created",
        "modified",
    )
    yield {**{k: old[k] for k in order if k in old}, **old}
    for field in ("permalink", "as_of"):
        if field not in old:
            continue
        variant = {}
        for k, v in old.items():
            if k not in ("tags", "aliases"):
                variant[k] = v
            if k == field:
                variant.update(tags=old["tags"], aliases=old["aliases"])
        yield variant


class Store:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self.warnings: list[str] = []
        self._lock = threading.RLock()
        self._writing = False
        self._cache = {}
        self._root_info = None
        self.check_root()

    def check_root(self):
        """Do not silently follow a replacement folder or recreate a disconnected vault."""
        with self._lock:
            try:
                current = self.root.stat()
            except FileNotFoundError:
                if self._root_info is None:
                    return  # A brand new vault is created lazily on the first write.
                raise Conflict("知识库目录暂时不可用，请恢复原目录后重试") from None
            if self._root_info is None:
                self._root_info = current
            elif not os.path.samestat(current, self._root_info):
                raise Conflict("知识库目录已被替换，请核对内容后重新启动 Jarvis")

    def _path(self, relative):
        parts = Path(relative)
        if not parts.parts or parts.is_absolute() or ".." in parts.parts:
            raise ValueError("路径必须在知识库内部")
        path = self.root
        for part in parts.parts:
            path = path / part
            if path.is_symlink():
                raise ValueError("知识库内不支持符号链接")
        return path

    @contextmanager
    def transaction(self):
        """Serialize a group of writes, including through the companion kb CLI."""
        with self._lock:
            self.check_root()
            if self._writing:
                yield
                return
            lock = self._path(".cache/write.lock")
            lock.parent.mkdir(parents=True, exist_ok=True)
            self.check_root()
            with lock.open("a") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                self.check_root()
                self._writing = True
                try:
                    yield
                finally:
                    self._writing = False

    def _read(self, path):
        info = path.stat()
        key = (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
        if path not in self._cache or self._cache[path][0] != key:
            if not path.is_file() or info.st_size > 32 * 1024 * 1024:
                raise ValueError("不是普通文件或笔记超过 32 MiB")
            text = path.read_text(encoding="utf-8")
            note = _parse(text, str(path.relative_to(self.root)), info.st_mtime)
            self._cache[path] = key, note
        return deepcopy(self._cache[path][1])

    def _files(self):
        for layer in (*LAYERS, "90-sources", "99-archive"):
            base = self.root / layer
            if base.is_symlink():
                self.warnings.append(f"{layer}：已跳过符号链接")
                continue
            for folder, dirs, files in os.walk(base):
                dirs[:] = sorted(
                    d for d in dirs if not d.startswith(".") and d not in {"originals", "revisions"}
                )
                for name in sorted(files):
                    if name.endswith(".md") and not name.startswith(".") and name.lower() != "index.md":
                        yield Path(folder) / name

    def all(self) -> list[dict]:
        with self._lock:
            self.check_root()
            self.warnings = []
            notes, paths = [], set()
            for path in self._files():
                relative = str(path.relative_to(self.root))
                try:
                    note = self._read(self._path(relative))
                    paths.add(path)
                    if note is not None:
                        notes.append(note)
                except (ValueError, OSError, TypeError, RecursionError, yaml.YAMLError):
                    self.warnings.append(f"{relative}：无法读取文件或元数据")
            for stale in self._cache.keys() - paths:
                del self._cache[stale]
            self._ids = Counter(n["id"] for n in notes)
            self._links = Counter(n["permalink"] for n in notes)
            unique = []
            for note in notes:
                if self._ids[note["id"]] > 1 or self._links[note["permalink"]] > 1:
                    self.warnings.append(f"{note['path']}：ID 或永久链接重复")
                else:
                    unique.append(note)
            self.check_root()
            try:
                log, self.governance_version = ledger.load(self)
                ledger.project(log, unique)
            except (ValueError, OSError):
                self.governance_version = None
                self.warnings.append("治理记录不可用，已显示原始笔记，请检查 .jarvis/governance.json")
            return unique

    def get(self, id: str) -> dict:
        for note in self.all():
            if note["id"] == id:
                return note
        raise KeyError(id)

    @staticmethod
    def _check_fact(note, existing):
        if (
            note["status"] == "active"
            and note.get("fact_key")
            and any(
                n["id"] != note["id"]
                and n["status"] == "active"
                and n["scope"] == note["scope"]
                and n.get("fact_key") == note["fact_key"]
                for n in existing
            )
        ):
            raise Conflict("同一范围已有同名个人事实，请先核对现行记录")

    def create(self, title: str, body: str, meta: dict, folder: str) -> dict:
        dest = Path(folder)
        if (
            not dest.parts
            or (dest.parts[0] not in LAYERS and dest.parts[:2] != ("90-sources", "imports"))
            or any(p.startswith(".") or p in {"originals", "revisions"} for p in dest.parts)
        ):
            raise ValueError("需要选择知识内容目录")
        identity = meta.get("id", "kb-" + uuid4().hex[:16])
        now = _now()
        note = {
            "id": identity,
            "type": "fragment",
            "scope": "global",
            "status": "active",
            "tags": [],
            "aliases": [],
            "evidence": "user-stated",
            "sources": ["user:" + now],
            "permalink": f"note/{identity}",
            "created": now,
            "modified": now,
            **meta,
            "title": title,
            "body": body,
        }
        data = _encode(note)
        filename = f"{_name(title)[:42]}-{identity[-8:]}.md"
        with self.transaction():
            self._check_fact(note, self.all())
            path = self._path(dest / filename)
            if identity in self._ids or note["permalink"] in self._links or path.exists():
                raise Conflict("笔记 ID、永久链接或文件名已存在")
            _atomic_write(path, data)
            return self._read(path)

    def update(self, id: str, expected: str, changes: dict) -> dict:
        if STABLE.intersection(changes):
            raise ValueError("不可更改笔记身份、创建时间或文件路径")
        with self.transaction():
            old = self.get(id)
            return self._replace(old, expected, {**old, **changes})

    def _replace(self, old, expected, note, *, stamp=None):
        if not expected or old["sha256"] != expected:
            raise Conflict("笔记已经变化，请重新读取后再保存")
        if note == old:
            return old
        note["modified"] = stamp or _now()
        if note.get("fact_key"):
            self._check_fact(note, self.all())
        data = _encode(note)
        stamp = datetime.now(TZ).strftime("%Y%m%dT%H%M%S%f")
        # Keep the revision ID within the same length limit as every note.
        revision_id = f"{old['id']}-r-{stamp.lower()}"
        if len(revision_id) > 101:
            revision_id = "rev-" + sha256(revision_id.encode()).hexdigest()
        revision = {
            **old,
            "id": revision_id,
            "permalink": f"{old['permalink']}-r-{stamp.lower()}",
            "status": "superseded",
            "original_id": old["id"],
            "original_path": old["path"],
            "original_status": old["status"],
            "recorded_at": note["modified"],
        }
        backup = self._path(REVISIONS / old["id"] / (stamp + ".md"))
        if backup.exists():
            raise Conflict("版本时间重复，请重试")
        path = self._path(old["path"])
        _atomic_write(backup, _encode(revision))
        _atomic_write(self._path(old["path"]), data, expected=expected)
        return self._read(path)

    def history(self, id: str) -> list[dict]:
        with self._lock:
            self.get(id)
            return self._revisions(id)

    def _revisions(self, id: str, limit=None):
        with self._lock:
            directory = self._path(REVISIONS / id)
            results = []
            for path in sorted(directory.glob("*.md"), reverse=True)[:limit]:
                snapshot = self._read(self._path(path.relative_to(self.root)))
                if snapshot and snapshot.get("original_id") == id and snapshot["status"] == "superseded":
                    results.append(snapshot)
            return results

    def evidence_version(self, current, digest):
        """Return only a revision that reproduces the full historical file hash.

        The legacy parser put tags and aliases first. Try only known serialization
        orders. A missing or unprovable version is never used as the evidence.
        """
        try:
            for snapshot in self._revisions(current["id"], limit=24):
                old = _restore_fields(current, snapshot)
                if any(sha256(_encode(v)).hexdigest() == digest for v in _layouts(old)):
                    return {**old, "sha256": digest}
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return None

    def same_evidence(self, current, digest):
        ignore = {
            "category",
            "starred",
            "modified",
            "last_editor",
            "applied_proposal",
            "memory_mode",
            "memory_checked_at",
            "memory_checked_key",
            "review_after",
            "reviewed_pairs",
            *VIRTUAL,
        } - {"body"}

        def evidence(n):
            return {k: v for k, v in n.items() if k not in ignore}

        previous = self.evidence_version(current, digest)
        return previous is not None and evidence(previous) == evidence(current)

    def restore(self, id: str, expected: str, revision_id: str) -> dict:
        with self.transaction():
            current = self.get(id)
            for snapshot in self.history(id):
                if snapshot["id"] == revision_id:
                    restored = _restore_fields(current, snapshot)
                    return self._replace(current, expected, restored)
            raise KeyError(revision_id)

    def save_original(self, filename: str, data: bytes) -> str:
        digest = sha256(data).hexdigest()
        with self.transaction():
            directory = self._path(ORIGINALS)
            for path in directory.glob(digest[:12] + "*"):
                relative = str(path.relative_to(self.root))
                if self.original(relative).read_bytes() == data:
                    return relative
            filename = _name(Path(filename).name)
            extension = Path(filename).suffix[:16]
            stem = Path(filename).stem.encode()[:160].decode(errors="ignore")
            relative = str(ORIGINALS / f"{digest}-{stem}{extension}")
            path = self._path(relative)
            if path.exists():
                raise Conflict("同名原件内容已发生变化")
            _atomic_write(path, data)
            return relative

    def verify_original(self, note, replacement: bytes | None = None) -> Path:
        relative = note.get("original_file")
        if not relative:
            raise KeyError("original_file")
        digest = note.get("content_sha256")
        try:
            path = self.original(relative)
        except KeyError:
            if replacement is None:
                raise
            name = Path(relative).name
            if (
                not digest
                or sha256(replacement).hexdigest() != digest
                or not name.startswith((digest + "-", digest[:12] + "-"))
            ):
                raise Conflict("原件路径与哈希不符，无法补回") from None
            path = self._path(relative)
            _atomic_write(path, replacement)
        if digest:
            with path.open("rb") as handle:
                if file_digest(handle, "sha256").hexdigest() != digest:
                    raise Conflict("原件已变更，请检查磁盘中的原件，未覆盖")
        return path

    def original(self, relative: str) -> Path:
        if Path(relative).parent != ORIGINALS:
            raise ValueError("只能访问原件目录")
        path = self._path(relative)
        if not path.is_file():
            raise KeyError(relative)
        return path
