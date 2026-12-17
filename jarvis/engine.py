"""Shared policy for the web client and command line. Markdown is the only durable state."""

import hashlib
import re
from pathlib import Path

from . import distill, insights
from .ingest import IMAGE_EXTENSIONS, MAX_BYTES, extract
from .store import Conflict, Store, _now

FOLDERS = {
    "life": "02-memory/events",
    "work": "05-projects",
    "code": "03-knowledge/code",
    "learn": "03-knowledge/learning",
    "inbox": "01-inbox",
}


def category(note):
    value = note.get("category")
    if value and value not in FOLDERS:
        raise ValueError("未知分类")
    return insights.classify(note)


def signature(n):
    return hashlib.sha256(f"{n['title']}\n{n['scope']}\n{n['body']}".encode()).hexdigest()


def visible(note):
    return note["status"] == "active" and note["type"] != "source" and not note.get("duplicate_of")


def image_source(note):
    return (
        note["status"] == "source"
        and note["type"] == "source"
        and Path(note.get("filename") or "").suffix.lower() in IMAGE_EXTENSIONS
    )


def pending_image(note):
    return (
        image_source(note)
        and note.get("recognition") in (None, "image")
        and "仅存储原件，未识别图片内容" in note["body"]
    )


def source_content(store, note, expected):
    if (
        note["type"] != "source"
        or note["status"] != "source"
        or note["sha256"] != expected
        or not note.get("filename")
    ):
        raise Conflict("资料已变化，请刷新后重新选择")
    with store.verify_original(note).open("rb") as handle:
        content = handle.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES or hashlib.sha256(content).hexdigest() != note.get("content_sha256"):
        raise Conflict("原件已经变化，请核对版本")
    return content


def _image_content(store, note, expected):
    data = source_content(store, note, expected)
    # The Markdown may have been annotated outside Jarvis before this batch began.
    if not image_source(note) or (
        pending_image(note) and note["body"] != extract(note["filename"], data)["body"]
    ):
        raise Conflict("原始说明已经变化，请保留当前内容并核对原件")
    return data


def brief(note):
    fields = (
        "id",
        "title",
        "type",
        "status",
        "modified",
        "created",
        "sha256",
        "scope",
        "evidence",
        "agent",
        "capture_mode",
        "last_editor",
        "reviewed_at",
        "path",
        "as_of",
        "summary",
        "source_ref",
        "fact_key",
        "filename",
        "recognition",
        "web_url",
        "permalink",
        "duplicate_of",
        "organize_action",
        "organize_mode",
        "organize_from",
        "organize_until",
        "organize_category",
    )
    item = {k: str(note[k]) for k in fields if note.get(k) is not None}
    item.update(
        category=insights.classify(note),
        automatic=note.get("category") not in FOLDERS,
        starred=note.get("starred") is True,
        aliases=note.get("aliases", []),
        attachment=bool(note.get("original_file")),
        tags=[str(t) for t in note.get("tags") or []],
        excerpt=re.sub(r"\s+", " ", note["body"][:240]).strip(),
    )
    if note.get("filed"):
        item["filed"] = True
        if note.get("redundant"):
            item["redundant"] = True
    if note.get("extracts"):
        item["indexed"] = True
    if note.get("organized_category"):
        item["organized"] = True
    if note.get("related_sources"):
        item["related_sources"] = note["related_sources"]
    return item


def detail(note):
    return dict(
        brief(note),
        body=note["body"],
        extracts=note.get("extracts", []),
        sources=note.get("sources", []),
        aliases=note.get("aliases", []),
        recorded_at=note.get("recorded_at"),
        original_status=note.get("original_status"),
    )


def clean(title, body, tags):
    title, body = title.strip(), body.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not title or not body.strip() or len(title) > 180 or len(body) > 1_000_000:
        raise ValueError("请填写标题和正文，标题限 180 字，正文限 100 万字")
    if "\n" in title or "\r" in title or "\x00" in title + body:
        raise ValueError("标题不能换行，笔记不能包含空字符")
    tags = list(dict.fromkeys(t.strip().lstrip("#") for t in tags if t.strip().lstrip("#")))
    if len(tags) > 30 or any(len(t) > 60 or "\n" in t for t in tags):
        raise ValueError("最多 30 个标签，每个限 60 字")
    return title, body, tags


class Engine:
    def __init__(self, root: Path):
        self.store = Store(root)
        self._analyzed = {}

    @staticmethod
    def _versions(a, b):
        return frozenset((n["id"], signature(n), n["type"], n["status"]) for n in (a, b))

    def analyze(self, model, port):
        notes = self.store.all()
        result = distill.contradictions(notes, model, port, accepted=self._accepted)
        by_id = {n["id"]: n for n in notes}
        if result["mode"] == "model":
            self._analyzed = {
                self._versions(by_id[p["left"]], by_id[p["right"]]): p for p in result["issues"]
            }
        else:
            self._analyzed = {}
        return {"mode": result["mode"], "warning": result["warning"]}

    def _issues(self, notes):
        # A pending rewrite or summary often quotes the original verbatim.
        # Its evidence is checked against the source version by governance.
        notes = [
            n
            for n in notes
            if not n.get("filed")
            and not n.get("duplicate_of")
            and not (
                n["status"] == "needs-review"
                and (n.get("digest_day") or n.get("organize_key") and n.get("organize_action"))
            )
        ]
        by_id = {n["id"]: n for n in notes}
        pairs = {}
        candidates = insights.issues(notes) + distill.contradictions(notes)["issues"]
        for versions, issue in self._analyzed.items():
            a, b = by_id.get(issue["left"]), by_id.get(issue["right"])
            if a and b and self._versions(a, b) == versions:
                candidates.append(issue)
        for item in candidates:
            a, b = by_id[item["left"]], by_id[item["right"]]
            if not self._accepted(a, b):
                pairs[frozenset((a["id"], b["id"]))] = item
        return list(pairs.values())

    def snapshot(self):
        from . import library, memory

        notes = sorted(self.store.all(), key=lambda n: str(n["modified"]), reverse=True)
        live = [n for n in notes if visible(n)]
        references = {n.get("source_ref") for n in live}
        waiting = [
            n["id"]
            for n in notes
            if (n["status"] == "needs-review" and not n.get("filed"))
            or (n["status"] == "source" and not n.get("extracts") and n["id"] not in references)
        ]
        day = memory._today()
        eligible = [n for n in live if memory.eligible(n)]
        if any(n.get("organize_key") or n.get("digest_day") for n in eligible):
            states = memory._records(self, eligible, day).values()
        else:
            states = (memory._state(n, day) for n in eligible)
        due = sum(
            r["state"] == "due" and not r.get("reference_check", {}).get("blocked") for r in states
        )
        linkable = {n["id"] for n in eligible}
        return {
            "notes": [dict(brief(n), linkable=n["id"] in linkable) for n in notes],
            "verificationDue": due,
            "edges": insights.graph(live),
            "materialEdges": library.material_edges(eligible, notes),
            "issues": self._issues(notes),
            "waiting": waiting,
            "warnings": list(self.store.warnings),
        }

    @staticmethod
    def _accepted(a, b):
        for one, other in [(a, b), (b, a)]:
            recorded = one.get("reviewed_pairs")
            if isinstance(recorded, dict) and recorded.get(other["id"]) == [
                signature(one),
                signature(other),
            ]:
                return True
        return False

    def capture(
        self,
        title,
        body,
        tags=(),
        category_id=None,
        scope="global",
        source_ref=None,
        expected=None,
        fact=False,
        personal=None,
    ):
        title, body, tags = clean(title, body, tags)
        scope = scope.strip()
        if not scope or len(scope) > 120:
            raise ValueError("请填写有效的适用范围")
        if personal not in (None, "preference", "profile") or (fact and personal):
            raise ValueError("请只选择一种个人记录类型")
        if (fact or personal) and source_ref is not None:
            raise ValueError("导入资料不能直接作为个人陈述")
        data = {"title": title, "body": body, "tags": tags, "scope": scope, "category": category_id}
        domain = category(data)
        meta = {
            "scope": scope,
            "tags": tags,
            "status": "active",
            "type": {"work": "project", "life": "event", "inbox": "fragment"}.get(domain, "knowledge"),
            "evidence": "user-stated",
            "sources": ["user:jarvis"],
        }
        if personal:
            meta["type"] = personal
        if category_id:
            meta["category"] = category_id
        with self.store.transaction():
            notes = [n for n in self.store.all() if visible(n) and n["scope"] == scope]
            if source_ref:
                src = self.store.get(source_ref)
                if src["status"] != "source" or src["sha256"] != expected:
                    raise Conflict("资料已变更，请重新打开")
                meta.update(
                    source_ref=source_ref,
                    evidence="source-derived",
                    sources=[src["path"], "user:jarvis-review"],
                )
            if fact:
                matches = [
                    n for n in notes if n.get("fact_key") == title and n["evidence"] == "user-stated"
                ]
                if len(matches) > 1:
                    raise Conflict("同一范围有多个同名事实，请在智能整理中核对")
                if matches:
                    old = matches[0]
                    if old["body"] == body:
                        return old, "duplicate"
                    if expected != old["sha256"]:
                        raise Conflict("该事实已存在或已变更，请核对旧值后再更新")
                    return self.edit(old["id"], expected, {"body": body}), "corrected"
                if expected:
                    raise Conflict("当前事实已变更，请重新读取")
                meta.update(fact_key=title, type="preference")
            for note in notes:
                if (
                    note["title"] == title
                    and bool(note.get("fact_key")) == fact
                    and (
                        not personal or (note["type"] == personal and note["evidence"] == "user-stated")
                    )
                    and note.get("source_ref") == source_ref
                    and insights.fingerprint(note) == insights.fingerprint(data)
                ):
                    return note, "duplicate"
            folder = "02-memory/profile" if fact or personal else FOLDERS[domain]
            return self.store.create(title, body, meta, folder), "created"

    def clip(self, clip):
        from .clips import document

        data, doc = document(clip)
        return self._source("网页摘录.json", data, doc)

    def recognize(self, uid, expected):
        n = self.store.get(uid)
        if n["sha256"] != expected or not pending_image(n):
            raise Conflict("当前资料无法重新识别，请核对版本")
        data = _image_content(self.store, n, expected)
        doc = extract(n["filename"], data, ocr=True)
        if doc.get("recognition") != "ocr":
            raise ValueError("图片中没有识别到清晰文字，已保留原件")
        with self.store.transaction():
            current = self.store.get(uid)
            return self.store._replace(
                current, expected, {**current, **{k: doc[k] for k in ("body", "summary", "recognition")}}
            )

    def describe_image(self, uid, expected, action, text):
        from .capture import _check

        n = self.store.get(uid)
        if not pending_image(n) and not (action == "caption" and n.get("recognition") == "caption"):
            raise Conflict("只能处理尚未识别的原图或手写图注")
        _image_content(self.store, n, expected)
        if action == "keep" and not text:
            changes = {"recognition": "image"}
        elif action == "caption" and text.strip():
            _check(text)
            changes = {"recognition": "caption", "body": text.strip(), "summary": text.strip()[:200]}
        else:
            raise ValueError("请填写图注或选择仅保留原图")
        return self.store.update(uid, expected, changes)

    def ingest(self, filename, data, *, ocr=False, article=False):
        if len(data) > MAX_BYTES:
            raise ValueError("单个文件不能超过 20 MiB")
        doc = extract(filename, data, ocr=ocr, article=article)
        return self._source(filename, data, doc)

    def _source(self, filename, data, doc):
        digest = hashlib.sha256(data).hexdigest()
        with self.store.transaction():
            for n in self.store.all():
                if n.get("content_sha256") == digest and n["type"] == "source":
                    try:
                        self.store.verify_original(n)
                    except KeyError:
                        if not n.get("original_file"):
                            raise Conflict("资料没有可恢复的原件路径") from None
                        self.store.verify_original(n, data)
                        return n, "repaired"
                    return n, "duplicate"
            path = self.store.save_original(filename, data)
            meta = {
                "id": "source-" + digest[:20],
                "content_sha256": digest,
                "filename": filename,
                "status": "source",
                "type": "source",
                "evidence": "document-snapshot",
                "scope": "import",
                "sources": [path, *([doc["web_url"]] if doc.get("web_url") else [])],
                **{k: doc[k] for k in ("recognition", "web_url") if k in doc},
                "original_file": path,
                "needs_distillation": True,
                "tags": doc["tags"],
                "summary": doc["summary"],
            }
            return self.store.create(doc["title"], doc["body"], meta, "90-sources/imports"), "imported"

    def edit(self, id, expected, changes):
        with self.store.transaction():
            note = self.store.get(id)
            if note.get("organize_key") and changes.get("status") == "active":
                if note["status"] == "needs-review":
                    raise Conflict("请在整理建议中核对原文版本并应用")
                if note.get("reviewed_at") and note.get("organize_action") in ("classify", "revise"):
                    raise Conflict("建议已应用，请从原笔记的版本历史恢复")
            if note["type"] == "source" and set(changes) - {"starred", "status"}:
                raise ValueError("保留资料原文，请提炼为笔记后编辑")
            if changes.keys() & {"body", "title", "tags"}:
                title, body, tags = clean(
                    *(changes.get(k, note.get(k, [])) for k in ("title", "body", "tags"))
                )
                if note.get("fact_key") and title != note["fact_key"]:
                    raise ValueError("事实名称不可更改")
                changes.update(title=title, body=body, tags=tags)
                if note.get("agent") and (title != note["title"] or body != note["body"]):
                    changes.update(
                        last_editor="jarvis",
                        as_of=None,
                        sources=list(dict.fromkeys([*note["sources"], "user:jarvis"])),
                    )
                if title != note["title"]:
                    changes["aliases"] = list(
                        dict.fromkeys([*(note.get("aliases") or []), note["title"]])
                    )
            if "category" in changes:
                category(changes)
            if "status" in changes:
                current = note["status"]
                if changes["status"] == "archived":
                    if current not in ("active", "source", "needs-review"):
                        raise Conflict("条目已归档")
                    changes["before_archive"] = current
                elif changes["status"] == "active":
                    if current == "archived":
                        changes["status"] = (
                            "source"
                            if note["type"] == "source"
                            else (
                                "needs-review"
                                if note.get("before_archive") == "needs-review"
                                or (
                                    note.get("capture_mode") == "suggested"
                                    and not note.get("reviewed_at")
                                )
                                else "active"
                            )
                        )
                    elif current != "needs-review" or note["type"] == "source":
                        raise ValueError("无法确认该条目")
                    elif note.get("capture_mode") == "suggested" and note.get("agent"):
                        changes["reviewed_at"] = _now()
                        changes["evidence"] = (
                            "user-stated"
                            if note["type"] in {"preference", "profile"}
                            else "user-reviewed"
                        )
                else:
                    raise ValueError("未知状态")
            return self.store.update(id, expected, changes)

    def resolve(self, left, right, expected_left, expected_right, keep):
        with self.store.transaction():
            a, b = self.store.get(left), self.store.get(right)
            if (a["sha256"], b["sha256"]) != (expected_left, expected_right) or left == right:
                raise Conflict("内容已变更，请重新核对")
            if not self._issues([a, b]):
                raise Conflict("这两条笔记已经没有待核对的问题")
            if keep == "both":
                pairs = dict(a.get("reviewed_pairs") or {})
                pairs[right] = [signature(a), signature(b)]
                return self.store.update(left, expected_left, {"reviewed_pairs": pairs})
            if keep not in ("left", "right"):
                raise ValueError("请选择要保留的笔记")
            kept, old = (a, b) if keep == "left" else (b, a)
            if not visible(kept):
                raise ValueError("请先确认要保留的笔记")
            return self.edit(old["id"], old["sha256"], {"status": "archived", "replaced_by": kept["id"]})
