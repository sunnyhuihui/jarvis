"""Local file discovery. A visual match is not evidence until the user selects the source."""

import json
import threading
from collections import OrderedDict, defaultdict
from hashlib import sha256
from io import BytesIO

from . import image_model, ingest, memory
from .engine import image_source, source_content
from .insights import _text, _when
from .store import Conflict

BATCH = 12
_MAX_LINKS = 12


def associate(engine, uid, expected, source_id, source_version, action):
    """A manual attachment is a versioned convenience link, never a factual citation."""
    store = engine.store
    with store.transaction():
        by_id = {n["id"]: n for n in store.all()}
        n, source = by_id.get(uid), by_id.get(source_id)
        if not n or not memory.eligible(n) or n["sha256"] != expected:
            raise Conflict("笔记已变化或不是正式笔记，请重新打开")
        links = dict(n.get("related_sources", {}))
        if action == "unlink":
            if links.get(source_id) != source_version:
                raise Conflict("关联已变化，请刷新")
            del links[source_id]
        elif action == "link":
            if (
                not source
                or source["status"] != "source"
                or source["type"] != "source"
                or source["sha256"] != source_version
                or not source.get("original_file")
                or n.get("source_ref") == source_id
            ):
                raise Conflict("资料已更新、已归档或已是原始出处，请重新核对")
            store.verify_original(source)
            links[source_id] = source_version
            if len(links) > _MAX_LINKS:
                raise ValueError("每篇笔记最多关联 12 份资料")
        else:
            raise ValueError("请选择关联或解除关联")
        return store._replace(n, expected, {**n, "related_sources": links})


def linked_sources(note, by_id):
    linked = []
    if original := by_id.get(note.get("source_ref")):
        linked.append(original)
    for uid, digest in note.get("related_sources", {}).items():
        if (ref := by_id.get(uid)) and ref["sha256"] == digest and ref not in linked:
            linked.append(ref)
    return linked


def material_edges(eligible, notes):
    sources = {n["id"]: n for n in notes if n["type"] == n["status"] == "source"}
    return [
        {
            "source": n["id"],
            "target": ref["id"],
            "kind": "material",
            "weight": 1,
            "label": "提炼出处" if n.get("source_ref") == ref["id"] else "关联资料",
        }
        for n in eligible
        for ref in linked_sources(n, sources)
    ]


def _kind(n):
    if image_source(n):
        return "image"
    if n.get("recognition") == "voice":
        return "audio"
    return "document"


def _pixels(preview):
    from PIL import Image

    with Image.open(BytesIO(preview), formats=["JPEG"]) as image:
        return image.convert("RGB").resize((12, 12), Image.Resampling.BILINEAR).tobytes()


def _text_hit(n, terms, backlinks):
    fields = [
        ("name", " ".join([n["title"], n.get("filename") or "", *n["tags"]])),
        (n.get("recognition") if n.get("recognition") in ("caption", "ocr") else "body", n["body"]),
        ("link", " · ".join(backlinks)),
    ]
    for via, raw in fields:
        text = _text(raw)
        if text and all(term in text for term in terms):
            first = min(text.index(term) for term in terms)
            start = max(0, first - 42)
            return {"via": via, "excerpt": raw[start : start + 155].strip()}
    return None


class Library:
    def __init__(self, engine):
        self.engine = engine
        self.root = image_model.directory()
        self._model = None
        self._vectors = OrderedDict()
        self._lock = threading.Lock()

    def status(self):
        return image_model.status(self.root)

    def _feature(self, n, model):
        store = self.engine.store
        key = (bool(model), n["sha256"])
        if key in self._vectors:
            # A file can change on disk independently of its Markdown record.
            store.verify_original(n)
            self._vectors.move_to_end(key)
            return self._vectors[key]
        preview = ingest.image_preview(source_content(store, n, n["sha256"]))
        value = model.image(preview) if model else _pixels(preview)
        if len(self._vectors) >= 2048:
            self._vectors.popitem(last=False)
        self._vectors[key] = value
        return value

    def search(self, query, *, kind="all", similar=None, cursor=None, visual=True):
        query = query.strip()
        if (
            bool(query) == bool(similar)
            or len(query) > 300
            or kind not in ("all", "image", "audio", "document")
            or (similar and (not visual or kind not in ("all", "image")))
        ):
            raise ValueError("请输入搜索词或选择一张图片")
        snapshot = self.engine.store.all()
        sources = {n["id"]: n for n in snapshot if n["status"] == n["type"] == "source"}
        probe = None
        if similar:
            probe = sources.get(similar["id"])
            if not probe or not image_source(probe) or probe["sha256"] != similar["sha256"]:
                raise Conflict("用来找相似图的原图已变化，请重新选择")
        items = sorted(
            (n for n in sources.values() if n is not probe and (kind == "all" or _kind(n) == kind)),
            key=lambda n: (-_when(n), n["id"]),
        )
        ready = visual and self.status()["ready"]
        images = [n for n in items if image_source(n) and (probe or ready)]
        offset = 0
        marker = None
        if images or cursor:
            state = [query, kind, similar, ready, sorted((n["id"], n["sha256"]) for n in snapshot)]
            marker = sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
        if cursor:
            offset = cursor["offset"]
            if cursor["snapshot"] != marker or not 0 < offset < len(images) or offset % BATCH:
                raise Conflict("资料或检索条件已变化，请重新搜索")
        hits = []
        if not probe and not offset:
            reverse = defaultdict(list)
            for n in memory.available(self.engine, snapshot=snapshot):
                for ref in linked_sources(n, sources):
                    reverse[ref["id"]].append(n["title"])
            terms = _text(query).split()
            for n in items:
                if hit := _text_hit(n, terms, reverse[n["id"]]):
                    hits.append({"id": n["id"], "sha256": n["sha256"], **hit})
        skipped, warning = 0, ""
        end = min(offset + BATCH, len(images))
        if images:
            with self._lock:
                model = None
                if ready:
                    try:
                        if self._model is None:
                            self._model = image_model.ChineseCLIP(self.root)
                        model = self._model
                        if not probe:
                            target = model.text(query)
                    except (OSError, ValueError):
                        model = None
                        warning = "图像模型暂不可用，请检查模型文件和 semantic 扩展"
                if probe:
                    target = self._feature(probe, model)
                elif not model:
                    # A text match remains useful even when inference is unavailable.
                    end = 0
                for n in images[offset:end]:
                    try:
                        vector = self._feature(n, model)
                    except (ValueError, KeyError, OSError):
                        skipped += 1
                        continue
                    if model:
                        score = float(vector @ target)
                        via = "similar" if probe else "visual"
                        minimum = 0.84 if probe else 0.40
                    else:
                        delta = sum(abs(x - y) for x, y in zip(vector, target, strict=True))
                        score = 1 - delta / (255 * len(vector))
                        via, minimum = "pixels", 0.80
                    if score >= minimum:
                        hits.append(
                            {
                                "id": n["id"],
                                "sha256": n["sha256"],
                                "via": via,
                                "score": round(min(score, 1.0), 4),
                            }
                        )
        hits.sort(key=lambda h: -h.get("score", 2))
        # A literal hit wins over a visual suggestion in the same batch.
        distinct = {}
        for hit in hits:
            distinct.setdefault(hit["id"], hit)
        return {
            "hits": list(distinct.values()),
            "skipped": skipped,
            "warning": warning,
            "next": {"offset": end, "snapshot": marker} if 0 < end < len(images) else None,
            "checked": end,
            "total": len(images),
        }
