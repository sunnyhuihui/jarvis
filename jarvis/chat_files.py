"""Chat-only files. No filesystem paths or file data are accepted from model output."""

import csv
import threading
import time
from dataclasses import dataclass
from hashlib import sha256
from io import StringIO
from uuid import uuid4

from . import assistant, ingest, media
from .capture import _check
from .engine import source_content

MAX_FILES = 6
MAX_TOTAL = 32 * 1024**2
_DRAFT_TTL = 3600


@dataclass(frozen=True)
class Attachment:
    id: str
    name: str
    content: bytes
    document: dict
    preview: bytes = b""
    source: str = ""

    @property
    def weight(self):
        return len(self.content) + len(self.preview) + 4 * len(self.document["body"])

    def summary(self):
        doc = self.document
        return {
            "id": self.id,
            "name": self.name,
            "size": len(self.content),
            "mime": doc["mime"],
            "method": doc.get("recognition") or ("image" if self.preview else "text"),
            "sha256": sha256(self.content).hexdigest(),
            "chars": len(doc["body"]) if not self.preview or doc.get("recognition") else 0,
            **({"source": self.source} if self.source else {}),
        }

    def cite(self, terms, limit):
        body = self.document["body"]
        start = 0
        if len(body) > limit and terms:
            # Search overlapping windows including the end, then quote one contiguous passage.
            start = max(
                range(0, len(body), limit // 2),
                key=lambda i: len(terms.intersection(assistant._terms(body[i : i + limit]))),
            )
            start = min(start, len(body) - limit)
        return {
            "id": self.id,
            "title": self.name,
            "file": True,
            "excerpt": body[start : start + limit],
            "truncated": len(body) > limit,
            "offset": start,
            "sha256": sha256(self.content).hexdigest(),
        }

    def table(self):
        separator = {"text/csv": ",", "text/tab-separated-values": "\t"}.get(self.document["mime"])
        if not separator:
            raise ValueError("该附件不是 CSV 或 TSV")
        rows = []
        truncated = False
        try:
            reader = csv.reader(
                StringIO(self.document["body"], newline=""), delimiter=separator, strict=True
            )
            for row in reader:
                if len(rows) == 100:
                    truncated = True
                    break
                if len(row) > 20 or any(len(cell) > 1024 for cell in row):
                    truncated = True
                rows.append([cell[:1024] for cell in row[:20]])
        except csv.Error:
            raise ValueError("表格格式不规则或单元格过长，请查看原文。") from None
        return {"rows": rows, "truncated": truncated}


def prepare(name, content):
    _check(name)
    ocr = media.capabilities()["ocr"]
    # Keep a usable image when no OCR component is installed or recognition is busy.
    doc = ingest.extract(name, content, ocr=ocr and name.lower().endswith(".pdf"))
    preview = b""
    if doc["mime"].startswith("image/"):
        preview = ingest.image_preview(content)
        if ocr:
            try:
                text = media.recognize(content)["1"].strip()
            except ValueError:
                text = ""
            if text:
                if len(text) > 1_000_000:
                    raise ValueError("图片文字过长，请裁剪图片后重试")
                doc.update(body=text, recognition="ocr", summary=ingest._summary(text, doc["title"]))
    _check(doc["body"])
    return Attachment(uuid4().hex, name, content, doc, preview)


def from_source(store, uid, expected):
    note = store.get(uid)
    content = source_content(store, note, expected)
    # Preserve the exact text the user saw, including OCR, captions and transcripts.
    # Reading a saved source must not require the original recognition engine.
    name = note["filename"]
    _check(name)
    _check(note["body"])
    mime = ingest.media_type(name)
    preview = ingest.image_preview(content) if mime.startswith("image/") else b""
    doc = {"mime": mime, "body": note["body"]}
    if note.get("recognition") in ("caption", "ocr", "pdf-ocr", "pdf", "voice"):
        doc["recognition"] = note["recognition"]
    return Attachment(uuid4().hex, name, content, doc, preview, uid)


class Drafts:
    """Bounded, per-server staging. Only completed private turns move to the chat DB."""

    def __init__(self, chats):
        self.chats = chats
        self.items = {}
        self.lock = threading.Lock()

    def _expire(self):
        cutoff = time.monotonic() - _DRAFT_TTL
        for uid, (stamp, _) in list(self.items.items()):
            if stamp < cutoff:
                del self.items[uid]

    def add(self, file):
        with self.lock:
            self._expire()
            used = sum(item.weight for _, item in self.items.values())
            if len(self.items) >= 128 or used + file.weight > 96 * 1024**2:
                raise ValueError("临时附件空间已满，请移除不用的附件或稍后重试")
            self.items[file.id] = (time.monotonic(), file)
        return file.summary()

    def discard(self, uid):
        with self.lock:
            self.items.pop(uid, None)

    def get(self, uid, *, chat=None, for_turn=False):
        with self.lock:
            self._expire()
            if uid in self.items:
                item = self.items[uid][1]
                self.items[uid] = (time.monotonic(), item)
                return item
        if not self.chats or (for_turn and not chat):
            raise KeyError(uid)
        return self.chats.file(uid, chat)

    def select(self, ids, chat):
        if len(ids) != len(set(ids)):
            raise ValueError("同一附件无需重复添加")
        selected = []
        size = 0
        for uid in ids:
            file = self.get(uid, chat=chat, for_turn=True)
            size += len(file.content)
            if size > MAX_TOTAL:
                raise ValueError("本轮附件合计不能超过 32 MiB")
            selected.append(file)
        return selected


def evidence(files, query, notes, *, vision):
    terms = assistant._terms(assistant._QUESTION_WORDS.sub(" ", query))
    limit = min(2400, 9000 // len(files))
    refs = [file.cite(terms, limit) for file in files]
    if notes:
        refs.extend(assistant._evidence(notes, query)[:3])
    return {
        "files": [file.summary() for file in files],
        "vision": vision,
        "mode": "extract",
        "citations": refs,
        "warning": "",
        "answer": "\n\n".join(f"[{i}] {ref['excerpt']}" for i, ref in enumerate(refs, 1)),
    }
