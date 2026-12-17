"""Version-bound organization views. No note text, secrets or executable actions are persisted here."""

from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

PATH = Path(".jarvis/governance.json")
MAX_SIZE = 32 * 1024**2
VIEWS = {"filed", "redundant", "duplicate_of", "organized_category", "extracts"}


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Target(Record):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,100}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Change(Target):
    kind: Literal[
        "classify",
        "file",
        "collapse",
        "extract",
        "approve",
        "dismiss",
        "combine",
        "supersede",
        "distinct",
    ]
    refs: list[Target] = Field(default_factory=list, max_length=100)
    category: Literal["work", "life", "code", "learn", "inbox"] | None = None
    spans: list[list[int]] = Field(default_factory=list, max_length=6)
    after: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    original: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    restored: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")


class Batch(Record):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    created: str
    actor: str
    scope: str | None
    changes: list[Change]
    undone: str = ""
    interrupted: bool = False
    reverting: str = ""


class Ledger(Record):
    version: Literal[1] = 1
    batches: list[Batch] = Field(default_factory=list)


def load(store):
    path = store._path(PATH)
    if not path.exists():
        return Ledger(), None
    if not path.is_file() or path.stat().st_size > MAX_SIZE:
        raise ValueError("治理记录异常，请检查 .jarvis/governance.json")
    try:
        data = path.read_text(encoding="utf-8")
        return Ledger.model_validate_json(data), sha256(data.encode()).hexdigest()
    except (ValidationError, UnicodeError) as exc:
        raise ValueError("治理记录损坏，请从备份恢复 .jarvis/governance.json") from exc


def save(store, log, expected):
    from .store import _atomic_write

    raw = log.model_dump_json(exclude_defaults=True).encode()
    if len(raw) > MAX_SIZE:
        raise ValueError("治理日志已达容量上限，请先备份并整理历史记录")
    _atomic_write(store._path(PATH), raw, expected=expected)
    return sha256(raw).hexdigest()


def redundant(draft, target):
    """The exact proposal is already present. Never treat a similar rewrite as a match."""
    if target.get("fact_key") or target["type"] in ("profile", "preference"):
        return False
    if draft.get("organize_action") == "classify":
        return bool(target.get("category")) and target["category"] == draft.get("organize_category")
    return draft.get("organize_action") == "revise" and draft["body"] == target["body"]


def same(a, b):
    """Conservative identity. Even a different source or a single space matters."""
    skip = {"id", "path", "sha256", "permalink", "created", "modified", *VIEWS}
    return {k: v for k, v in a.items() if k not in skip} == {k: v for k, v in b.items() if k not in skip}


def protected(notes):
    from .insights import graph

    cited = {src[5:].split("@")[0] for n in notes for src in n["sources"] if src.startswith("note:")}
    active = [n for n in notes if n["status"] == "active" and n["type"] != "source"]
    return cited | {edge["target"] for edge in graph(active, explicit_only=True)}


def project(log, notes):
    """Project only matches on current hashes. Never grant a note a trusted state."""
    by_id = {n["id"]: n for n in notes}
    linked = None
    for batch in log.batches:
        if batch.undone:
            continue
        for c in batch.changes:
            n = by_id.get(c.id)
            if (
                not n
                or n["sha256"] != c.sha256
                or any(by_id.get(ref.id, {}).get("sha256") != ref.sha256 for ref in c.refs)
            ):
                continue
            if c.kind == "extract" and n["type"] == "source" and c.spans:
                if all(
                    len(pair) == 2
                    and 0 <= pair[0] < pair[1] <= len(n["body"])
                    and pair[1] - pair[0] <= 220
                    for pair in c.spans
                ):
                    n["extracts"] = [n["body"][start:end] for start, end in c.spans]
            elif c.kind == "collapse" and len(c.refs) == 1:
                kept = by_id[c.refs[0].id]
                if linked is None:
                    linked = protected(notes)
                if (
                    c.id not in linked
                    and kept != n
                    and same(n, kept)
                    and n["status"] == "active"
                    and not kept.get("duplicate_of")
                ):
                    n["duplicate_of"] = kept["id"]
            elif n["status"] == "needs-review" and (n.get("organize_key") or n.get("digest_day")):
                if c.kind == "file" and (
                    n.get("organize_action") in ("guide", "merge", "summary") or n.get("digest_day")
                ):
                    n["filed"] = True
                elif c.kind == "file" and len(c.refs) == 1 and redundant(n, by_id[c.refs[0].id]):
                    n["filed"] = n["redundant"] = True
                elif (
                    c.kind == "classify" and n.get("organize_action") == "classify" and len(c.refs) == 1
                ):
                    target = by_id[c.refs[0].id]
                    if (
                        c.category
                        and c.category == n.get("organize_category")
                        and not target.get("category")
                    ):
                        target["organized_category"] = c.category
                        n["filed"] = True
