"""Structured agent writes. All clients share the vault lock, IDs and revision chain."""

import re
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .engine import FOLDERS, category, clean
from .insights import occurrence_date
from .store import LAYERS, Conflict, Store, _now

Agent = Literal["codex", "workbuddy", "claude", "other"]
Kind = Literal[
    "knowledge", "method", "decision", "project", "event", "fragment", "preference", "profile", "fact"
]
_DESTINATIONS = {
    "fragment": "01-inbox",
    "fact": "02-memory/profile",
    "preference": "02-memory/profile",
    "profile": "02-memory/profile",
    "event": "02-memory/events",
    "decision": "02-memory/decisions",
    "method": "04-playbooks",
    "project": "05-projects",
}
_PERSONAL = {"profile", "preference", "fact"}
_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:sk-|gh[pousr]_)[\w-]{20,}|"
    r"\bBearer\s+[\w.\-+/=]{12,}|(?:password|api[_-]?key|access[_-]?token|密码|密钥)\s*[:=：]\s*\S{5,}",
    re.IGNORECASE,
)


class Text(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    body: str = Field(min_length=1, max_length=64_000)
    source: str = Field(
        min_length=1,
        max_length=300,
        description="Short source label or a thread reference. Do not copy entire chats.",
    )
    as_of: str | None = Field(
        default=None, description="Date the information applies to, YYYY-MM-DD. Omit if unknown."
    )

    @field_validator("source")
    @classmethod
    def source_line(cls, value):
        if not value.strip() or len(value.strip().splitlines()) != 1:
            raise ValueError("请提供简短的单行来源")
        return value.strip()

    @field_validator("as_of")
    @classmethod
    def iso_date(cls, value):
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("日期格式为 YYYY-MM-DD")
        return value


class Memory(Text):
    title: str = Field(min_length=1, max_length=180)
    kind: Kind = "knowledge"
    scope: str = Field(default="global", min_length=1, max_length=120)
    tags: list[str] = Field(default_factory=list, max_length=30)
    user_stated: bool = Field(
        default=False, description="True only for a direct statement made by the user."
    )
    expected: str | None = Field(
        default=None,
        pattern="^[0-9a-f]{64}$",
        description="Required for changing an existing single-value fact.",
    )


def _check(text):
    if "\x00" in text or _SECRET.search(text):
        raise ValueError("包含疑似密钥、密码或无效字符，请先脱敏")


def _links(store, body):
    if "[[" not in body:
        return
    plain = re.sub(r"```[\s\S]*?```|`[^`\n]*`", "", body)
    keys = set()
    for p in store._files():
        if p.is_symlink():
            continue
        keys.update((p.stem, p.relative_to(store.root).with_suffix("").as_posix()))
    for link in re.findall(r"\[\[([^\]]+)\]\]", plain):
        target = link.replace("\\|", "|").split("|")[0].split("#")[0].removesuffix(".md")
        if target not in keys:
            raise ValueError("知识链接需要指向已有 Markdown 文件名，未确认的引用请使用普通文本")


def _receipt(store, n, action):
    current = store.get(n["id"])
    if current["sha256"] != n["sha256"]:
        raise Conflict("写入后内容又有变化，请回读核对")
    fields = (
        "id",
        "title",
        "status",
        "type",
        "path",
        "sha256",
        "evidence",
        "agent",
        "scope",
        "as_of",
        "memory_mode",
        "review_after",
    )
    return {"action": action, "verified": True, **{key: n[key] for key in fields if key in n}}


def _sources(agent, source):
    return [f"agent:{agent}", source]


def _check_destination(store, agent):
    if not store.root.is_dir() or agent not in ("codex", "workbuddy", "claude", "other"):
        raise ValueError("请指定已存在的知识库和有效的助手名称")


def capture(store: Store, agent: Agent, item: Memory, *, confirmed=False) -> dict:
    """Confirmed writes require user intent. A suggestion can never replace active knowledge."""
    _check_destination(store, agent)
    title, body, tags = clean(item.title, item.body, item.tags)
    scope = item.scope.strip()
    if not scope or len(scope.splitlines()) != 1:
        raise ValueError("请填写有效的单行适用范围")
    if (not confirmed and (item.user_stated or item.kind == "fact")) or (
        item.expected and (not confirmed or item.kind != "fact")
    ):
        raise ValueError("候选不能声明用户事实或覆盖既有值")
    if confirmed and item.kind in _PERSONAL and not item.user_stated:
        raise ValueError("仅用户本人明确陈述后才能直接写入背景、偏好或事实")
    _check("\n".join([title, body, *tags, scope, item.source]))
    kind = "preference" if item.kind == "fact" else item.kind
    evidence = (
        ("user-stated" if item.user_stated else "conversation-derived") if confirmed else "inferred"
    )
    meta = {
        "type": kind,
        "tags": tags,
        "scope": scope,
        "agent": agent,
        "status": "active" if confirmed else "needs-review",
        "evidence": evidence,
        "sources": _sources(agent, item.source),
        "capture_mode": "explicit" if confirmed else "suggested",
    }
    if item.as_of:
        meta["as_of"] = item.as_of
    if item.kind == "fact":
        meta["fact_key"] = title
    with store.transaction():
        notes = [
            n
            for n in store.all()
            if n["scope"] == scope and Path(n["path"]).parts[0] in LAYERS and n["type"] != "source"
        ]
        _links(store, body)
        if item.kind == "fact":
            facts = [n for n in notes if n["status"] == "active" and n.get("fact_key") == title]
            if len(facts) > 1:
                raise Conflict("同名事实有多个现行值，请先在智能整理中核对")
            if facts:
                old = facts[0]
                if old["evidence"] != "user-stated" or old.get("source_ref"):
                    raise Conflict("请在客户端核对原事实来源")
                if old["body"] == body and (item.as_of is None or item.as_of == old.get("as_of")):
                    return _receipt(store, old, "duplicate")
                if old["sha256"] != item.expected:
                    raise Conflict("已有同名事实，请先读取当前内容与版本再更正")
                updated = _revise(store, old, item.expected, body, item, agent)
                return _receipt(store, updated, "corrected")
            if item.expected:
                raise Conflict("原事实已变更，请重新读取")
        else:
            for old in sorted(notes, key=lambda n: n["status"] != "active"):
                if old["type"] != kind or old.get("fact_key") or old["body"] != body:
                    continue
                if occurrence_date(kind, item.as_of) != occurrence_date(kind, old.get("as_of")):
                    continue
                if old["title"] != title:
                    continue
                if old["status"] == "active":
                    if (
                        confirmed
                        and item.kind in _PERSONAL
                        and (old["evidence"] != "user-stated" or old.get("source_ref"))
                    ):
                        continue
                    return _receipt(store, old, "duplicate")
                if old.get("capture_mode") != "suggested":
                    continue
                if old["status"] == "archived" and not confirmed:
                    return _receipt(store, old, "dismissed")
                if old["status"] != "needs-review":
                    continue
                if not confirmed:
                    return _receipt(store, old, "duplicate")
                if old.get("organize_key"):
                    raise Conflict("请在整理建议中核对原文后再应用")
                changes = {
                    "agent": agent,
                    "status": "active",
                    "evidence": evidence,
                    "sources": list(dict.fromkeys(old["sources"] + meta["sources"])),
                    "reviewed_at": _now(),
                    "tags": tags,
                    "as_of": item.as_of,
                    "last_editor": agent,
                }
                return _receipt(store, store.update(old["id"], old["sha256"], changes), "confirmed")
        domain = category({**meta, "title": title, "body": body})
        folder = _DESTINATIONS.get(item.kind, FOLDERS[domain])
        n = store.create(title, body, meta, folder)
        return _receipt(store, n, "created" if confirmed else "suggested")


def _revise(store, n, expected, body, item, agent):
    changes = {
        "body": body,
        "agent": agent,
        "last_editor": agent,
        "sources": list(dict.fromkeys(n["sources"] + _sources(agent, item.source))),
    }
    if item.as_of:
        changes["as_of"] = item.as_of
    elif n.get("as_of"):
        changes["as_of"] = None
    return store.update(n["id"], expected, changes)


def correct(store: Store, agent: Agent, note_id: str, expected: str, item: Text) -> dict:
    """Only revise active agent-created notes. Never mutate files, imported text or unrelated records."""
    _check_destination(store, agent)
    _check(item.body + "\n" + item.source)
    with store.transaction():
        n = store.get(note_id)
        if (
            n["status"] != "active"
            or n.get("capture_mode") not in ("explicit", "suggested")
            or n.get("source_ref")
            or n.get("fact_key")
            or n["type"] == "source"
            or Path(n["path"]).parts[0] not in LAYERS
        ):
            raise ValueError("仅可更正已确认的助手笔记，单值事实请使用事实更正")
        if not expected or n["sha256"] != expected:
            raise Conflict("版本已变化，请重新读取并核对差异")
        _, body, _ = clean(n["title"], item.body, n["tags"])
        _links(store, body)
        if body == n["body"] and (item.as_of is None or item.as_of == n.get("as_of")):
            return _receipt(store, n, "duplicate")
        return _receipt(store, _revise(store, n, expected, body, item, agent), "corrected")
