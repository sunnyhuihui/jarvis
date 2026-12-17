"""Local, scoped health checks and reversible governance. Models cannot choose writes."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from uuid import uuid4

from . import distill, insights, ledger, memory, organize
from .capture import _check
from .engine import pending_image, visible
from .ledger import Batch, Change, Target
from .store import Conflict, _encode, _now, _restore_fields

AUTOMATIC = ("classify", "file", "collapse", "extract")
_PERSONAL = {"preference", "profile"}
_FILE = {"guide", "merge", "summary"}


def _target(n):
    return Target(id=n["id"], sha256=n["sha256"])


def _safe(n):
    try:
        for key, value in n.items():
            _check(f"{key}: {value}")
    except ValueError:
        return False
    return True


def _spans(n):
    if "仅存储原件，未识别图片内容" in n["body"] or not _safe(n):
        return []
    text = n["body"]
    if len(text) <= 24_000:
        quotes = distill.propose(n)["excerpts"]
    else:
        # Include both ends of a large manual and sample the interior. Only
        # complete original sentences, never a fragment cut at a byte limit.
        quotes = list(dict.fromkeys(distill._sentences(text, len(text))))
        if len(quotes) > 6:
            quotes = [quotes[round(i * (len(quotes) - 1) / 5)] for i in range(6)]
    spans = []
    for quote in quotes:
        start = text.find(quote)
        if start >= 0:
            spans.append([start, start + len(quote)])
    return spans


def _refs(n, ready):
    if not (n.get("organize_key") or n.get("digest_day")) or not _safe(n):
        return []
    try:
        refs = organize.references(n)
        if not refs or len(refs) > 100 or len({r.id for r in refs}) != len(refs):
            return []
        notes = [ready[r.id] for r in refs]
        if any(
            a["sha256"] != r.sha256 or a["scope"] != n["scope"] or not _safe(a)
            for a, r in zip(notes, refs, strict=True)
        ):
            return []
        return notes
    except (KeyError, ValueError):
        return []


def _item(kind, n, reason, **props):
    return {"kind": kind, "id": n["id"], "reason": reason, **props}


def _duplicates(ready, protected):
    groups = defaultdict(list)
    for n in sorted(ready.values(), key=lambda n: (n["created"], n["id"])):
        if (
            n["type"] not in {"fragment", "knowledge", "method"}
            or n.get("starred")
            or n.get("fact_key")
            or n.get("memory_mode", "normal") != "normal"
            or n.get("organize_key")
            or n.get("source_ref")
            or n.get("related_sources")
            or n.get("reviewed_pairs")
            or not n["body"].strip()
            or not _safe(n)
        ):
            continue
        groups[(n["scope"], n["title"], insights.fingerprint(n))].append(n)
    pairs = {}
    for group in groups.values():
        group.sort(key=lambda n: n["id"] not in protected)
        kept = group[0]
        for n in group[1:]:
            if n["id"] not in protected and ledger.same(n, kept):
                pairs[n["id"]] = kept
    return pairs


def _plan(engine, scope):
    store = engine.store
    notes = store.all()
    all_notes = notes
    log, version = ledger.load(store)
    if store.governance_version != version:
        raise Conflict("整理结果已更新，请刷新")
    if scope is not None:
        if not scope.strip() or len(scope) > 120:
            raise ValueError("请提供有效范围")
        notes = [n for n in notes if n["scope"] == scope]
    today = memory._today()
    catalog = memory._records(engine, [n for n in notes if memory.eligible(n)], today)
    ready = {n["id"]: n for n in notes if catalog.get(n["id"], {}).get("state") == "ready"}
    work = [
        n
        for n in notes
        if n["status"] in ("active", "needs-review", "source")
        and not n.get("duplicate_of")
        and catalog.get(n["id"], {}).get("state") not in ("muted", "future")
    ]
    reduced = [n for n in work if not n.get("filed")]
    issues = engine._issues(reduced)
    affected = set()
    review = []
    automatic = []
    changes = []
    organized = []
    inputs = {n["id"] for n in work}
    linked = {n.get("source_ref") for n in all_notes if visible(n)}
    source_versions = {n["id"]: n["sha256"] for n in all_notes if n["type"] == n["status"] == "source"}
    protected = ledger.protected(all_notes)
    blocked = {i[k] for i in issues if i["kind"] == "conflict" for k in ("left", "right")}
    duplicates = _duplicates(ready, protected | blocked)
    targets = Counter(
        src
        for n in reduced
        if n.get("organize_action") == "classify"
        for src in n["sources"]
        if src.startswith("note:")
    )

    def suggest(n, kind, reason, **options):
        affected.add(n["id"])
        review.append(_item(kind, n, reason, **options))

    def auto(n, kind, reason, refs=(), category=None, spans=None):
        affected.add(n["id"])
        changes.append(
            Change(
                **_target(n).model_dump(),
                kind=kind,
                refs=[_target(x) for x in refs],
                category=category,
                spans=spans or [],
            )
        )
        automatic.append(
            _item(kind, n, reason, other=refs[0]["id"] if refs else None, category=category)
        )

    carried = 0
    by_id = {n["id"]: n for n in work}
    paired = set()
    for issue in issues:
        a, b = issue["left"], issue["right"]
        if a in duplicates or b in duplicates:
            continue
        paired.update((a, b))
        affected.add(b)
        suggest(by_id[a], issue["kind"], issue["reason"], other=b)
    for n in sorted(work, key=lambda n: n["id"]):
        uid = n["id"]
        if uid in catalog and n.get("related_sources"):
            stale = sum(
                source_versions.get(key) != digest for key, digest in n["related_sources"].items()
            )
            if stale:
                suggest(n, "material", f"{stale} 份关联资料已更新或不可用，请核对新版或解除关联")
        kind = "summary" if n.get("digest_day") else n.get("organize_action")
        check = catalog.get(uid, {}).get("reference_check", {})
        if check.get("blocked"):
            organized.append(_item("blocked", n, catalog[uid]["reason"]))
            continue
        if check.get("changed"):
            suggest(n, "recheck", catalog[uid]["reason"])
            continue
        if check.get("carried"):
            carried += 1
        if n.get("redundant"):
            organized.append(_item("redundant", n, "与已有手工分类或原文完全一致，没有重复写入"))
        elif n.get("filed") or n.get("extracts"):
            organized.append(
                _item(
                    "extract" if n.get("extracts") else kind,
                    n,
                    "原句摘录" if n.get("extracts") else "按引用版本收纳",
                )
            )
        elif n["type"] == "source" and n["status"] == "source":
            if uid in linked:
                continue
            if pending_image(n):
                if n.get("recognition") == "image":
                    organized.append(_item("image", n, "按选择仅保留原图，仍可识别或补写图注"))
                else:
                    suggest(n, "recognize", "可本机识别、补写图注或仅保留原图")
                continue
            spans = _spans(n)
            if spans:
                auto(n, "extract", f"提取 {len(spans)} 条原句，保留出处，不写入个人记忆", spans=spans)
            else:
                suggest(n, "source", "缺少可安全摘录的完整句子，检查原件或手动提炼")
        elif n["status"] == "needs-review":
            personal = n.get("fact_key") or n["type"] in _PERSONAL
            refs = _refs(n, ready)
            if kind and not refs:
                suggest(n, "stale", "出处版本有变化、不可用或含敏感信息，需要重新整理", dismiss=True)
            elif uid in paired:
                continue
            elif (
                not personal
                and isinstance(kind, str)
                and kind in _FILE
                and (kind != "merge" or len(refs) > 1)
            ):
                auto(n, "file", "收纳为参考内容，可查阅和转正，不自动当成事实", refs)
            elif not personal and len(refs) == 1 and ledger.redundant(n, refs[0]):
                auto(n, "file", "与已有手工分类或原文完全一致，只收纳，不重复写入", refs)
            elif not personal and kind == "classify" and len(refs) == 1:
                target = refs[0]
                proposed = n.get("organize_category")
                if (
                    not target.get("category")
                    and not target.get("organized_category")
                    and proposed in ("code", "life", "work", "learn", "inbox")
                    and target["type"] not in _PERSONAL
                    and not target.get("fact_key")
                    and targets[f"note:{target['id']}@{target['sha256']}"] == 1
                ):
                    auto(n, "classify", "采用助手建议的展示分类，不移动文件", refs, category=proposed)
                else:
                    suggest(n, "classify", "已有指定分类、建议不一致或涉及个人记录", dismiss=True)
            elif kind == "revise":
                suggest(n, "revise", "将替换完整正文，请对照原文", dismiss=True)
            else:
                simple = not personal and not kind and not n.get("needs_metadata") and _safe(n)
                suggest(
                    n,
                    "check",
                    "请核实个人陈述" if personal else "缺少可自动验证的依据",
                    approve=simple,
                    dismiss=not personal,
                )
        elif uid in duplicates:
            auto(n, "collapse", "同范围的正文、标题、来源和属性完全相同，只折叠显示", [duplicates[uid]])
        elif uid in catalog and catalog[uid]["state"] == "due":
            suggest(n, "due", catalog[uid]["reason"])
    organized.extend(
        _item("collapse", n, "与保留项一致", other=n["duplicate_of"])
        for n in notes
        if n.get("duplicate_of")
    )
    sources = [n for n in work if n["status"] == "source"]
    recognized = Counter(str(n.get("recognition")) for n in sources)
    citations = [r["reference_check"] for r in catalog.values() if "reference_check" in r]
    coverage = {
        "memory": [len(ready), sum(uid in catalog for uid in inputs)],
        "sources": [
            sum(
                n["id"] in linked or bool(n.get("extracts")) or n.get("recognition") == "image"
                for n in sources
            ),
            len(sources),
        ],
        "citations": [sum(not c["changed"] and not c["blocked"] for c in citations), len(citations)],
        "automation": [len(automatic), len(affected)],
    }
    total = len(inputs)
    score = round(100 * (total - len(affected)) / total) if total else None
    signature = [
        scope,
        str(today),
        version,
        sorted((n["id"], n["sha256"]) for n in notes),
        issues,
        automatic,
        review,
        store.warnings,
    ]
    token = sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    history = [_batch(b) for b in reversed(log.batches) if scope is None or b.scope == scope]
    result = {
        "token": token,
        "scope": scope,
        "total": total,
        "score": score,
        "affected": len(affected),
        "ready": len(ready),
        "carried": carried,
        "coverage": coverage,
        "media": {
            "waiting": sum(item["kind"] == "recognize" for item in review),
            "recognized": recognized["ocr"],
            "kept": recognized["image"],
            "captioned": recognized["caption"],
            "scanned": recognized["pdf-ocr"],
            "voice": recognized["voice"],
        },
        "automatic": automatic,
        "review": review,
        "organized": organized,
        "history": history[:50],
        "warnings": list(store.warnings),
        "excluded": len(notes) - total,
    }
    return result, changes, log, version, by_id


def _batch(batch):
    return {
        "id": batch.id,
        "created": batch.created,
        "actor": batch.actor,
        "scope": batch.scope,
        "changed": len(batch.changes),
        "counts": dict(Counter(c.kind for c in batch.changes)),
        "items": [{"id": c.id, "kind": c.kind} for c in batch.changes],
        "undone": batch.undone,
        "interrupted": batch.interrupted or bool(batch.reverting and not batch.undone),
    }


def report(engine, scope=None):
    return _plan(engine, scope)[0]


def summary(engine, scope=None):
    view = report(engine, scope)
    return {
        **{
            k: view[k]
            for k in (
                "score",
                "total",
                "affected",
                "ready",
                "token",
                "excluded",
                "coverage",
                "carried",
                "media",
            )
        },
        "automatic": dict(Counter(x["kind"] for x in view["automatic"])),
        "review": dict(Counter(x["kind"] for x in view["review"])),
        "warnings": len(view["warnings"]),
    }


def _check_plan(engine, token, scope):
    view, changes, log, version, by_id = _plan(engine, scope)
    if token != view["token"]:
        raise Conflict("知识库或治理记录已变化，请刷新后重新核对")
    if view["warnings"]:
        raise Conflict("有文件无法读取，请先处理文件告警再治理")
    return view, changes, log, version, by_id


def execute(engine, token, *, scope=None, rules=AUTOMATIC, actor="jarvis", receipts=None):
    """The client supplies only rule names, never file locations, target notes or new content."""
    if not rules or set(rules) - set(AUTOMATIC):
        raise ValueError("请选择可用的自动治理规则")
    with engine.store.transaction():
        _, changes, log, version, by_id = _check_plan(engine, token, scope)
        if receipts is not None:
            versions = {r.id: r.sha256 for r in receipts}
            if (
                not versions
                or len(versions) != len(receipts)
                or any(
                    (n := by_id.get(uid)) is None
                    or n["sha256"] != digest
                    or n.get("agent") != actor
                    or not n.get("organize_key")
                    for uid, digest in versions.items()
                )
            ):
                raise Conflict("仅能收纳本助手在相同范围内提交、版本未变化的整理回执")
            changes = [
                c for c in changes if versions.get(c.id) == c.sha256 and c.kind in ("classify", "file")
            ]
        actions = [c for c in changes if c.kind in rules]
        if not actions:
            return {"changed": 0, "counts": {}}
        batch = Batch(id=uuid4().hex, created=_now(), actor=actor, scope=scope, changes=actions)
        log.batches.append(batch)
        ledger.save(engine.store, log, version)
        return _batch(batch)


def apply_new(engine, versions, *, scope, actor):
    """Apply only reversible views on the exact records just created by this workflow."""
    if not versions:
        return {"changed": 0}
    with engine.store.transaction():
        view, changes, log, version, _ = _plan(engine, scope)
        if view["warnings"]:
            raise Conflict("有文件无法读取，请先处理文件告警再治理")
        selected = [
            c
            for c in changes
            if c.kind in ("file", "classify", "extract") and versions.get(c.id) == c.sha256
        ]
        if not selected:
            return {"changed": 0}
        batch = Batch(id=uuid4().hex, created=_now(), actor=actor, scope=scope, changes=selected)
        log.batches.append(batch)
        ledger.save(engine.store, log, version)
        return _batch(batch)


def review(engine, token, ids, action, scope=None):
    """Explicit human decisions only. No in-place revisions or personal facts in a bulk approval."""
    if not 1 <= len(ids) <= 100 or len(ids) != len(set(ids)) or action not in ("approve", "dismiss"):
        raise ValueError("每批请选择 1 至 100 条不同建议")
    store = engine.store
    with store.transaction():
        view, _, log, version, by_id = _check_plan(engine, token, scope)
        allowed = {r["id"] for r in view["review"] if r.get(action)}
        if not set(ids) <= allowed:
            raise Conflict("选择中包含需要单独确认或已变化的内容")
        stamp = _now()
        writes = []
        for uid in ids:
            n = by_id[uid]
            updates = (
                {"status": "active", "evidence": "user-reviewed", "reviewed_at": stamp}
                if action == "approve"
                else {"status": "archived", "before_archive": "needs-review"}
            )
            writes.append((n, updates, action))
        return _commit_review(store, log, version, scope, stamp, writes)


def _commit_review(store, log, version, scope, stamp, writes, *, unchanged=()):
    """The caller holds the vault lock and has checked every input version."""
    batch = Batch(
        id=uuid4().hex, created=stamp, actor="jarvis", scope=scope, changes=[], interrupted=True
    )
    prepared = []
    for n, updates, action in writes:
        new = {**n, **updates, "modified": stamp, "governance_batch": batch.id}
        batch.changes.append(
            Change(
                **_target(n).model_dump(),
                kind=action,
                refs=[_target(n) for n in unchanged],
                after=sha256(_encode(new)).hexdigest(),
                original=sha256(_encode(n)).hexdigest(),
            )
        )
        prepared.append((n, new))
    log.batches.append(batch)
    # Persist intent before any write. A crash still leaves an undoable batch.
    checkpoint = ledger.save(store, log, version)
    for n, new in prepared:
        store._replace(n, n["sha256"], new, stamp=stamp)
    batch.interrupted = False
    ledger.save(store, log, checkpoint)
    return _batch(batch)


def undo(engine, batch_id):
    store = engine.store
    with store.transaction():
        log, version = ledger.load(store)
        batch = next((b for b in log.batches if b.id == batch_id), None)
        if not batch or batch.undone:
            raise Conflict("该批次不存在或已经撤销")
        restore = []
        stamp = batch.reverting or _now()
        manual = [c for c in batch.changes if c.kind not in AUTOMATIC]
        current = {n["id"]: n for n in store.all()} if manual else {}
        for c in manual:
            n = current.get(c.id)
            if not n:
                raise Conflict("批次中的笔记已移除，请先核对")
            if batch.interrupted and n["sha256"] == c.sha256:
                continue
            if batch.reverting and c.restored and n["sha256"] == c.restored:
                continue
            if any(current.get(r.id, {}).get("sha256") != r.sha256 for r in c.refs):
                raise Conflict("核对的另一篇笔记已变化，请在原笔记历史中单独恢复")
            if n["sha256"] != c.after or n.get("governance_batch") != batch.id:
                raise Conflict("批次中的笔记后来有修改，未覆盖新版本，请从原笔记历史单独恢复")
            history = next(
                (
                    rev
                    for rev in store._revisions(c.id)
                    if rev.get("recorded_at") == n["modified"]
                    and rev.get("original_status")
                    == ("needs-review" if c.kind in ("approve", "dismiss") else "active")
                ),
                None,
            )
            if not history:
                raise Conflict("找不到对应的历史版本，请单独恢复")
            previous = _restore_fields(n, history)
            if c.original and sha256(_encode(previous)).hexdigest() != c.original:
                raise Conflict("历史内容发生变化，请检查对应版本")
            previous["modified"] = stamp
            digest = sha256(_encode(previous)).hexdigest()
            if c.restored and digest != c.restored:
                raise Conflict("待恢复版本发生变化，请核对")
            c.restored = digest
            restore.append((n, previous))
        if restore:
            # A second crash, even after replacing a file but before updating
            # the ledger, can be recovered without applying its change twice.
            batch.reverting = stamp
            version = ledger.save(store, log, version)
            for n, previous in restore:
                store._replace(n, n["sha256"], previous, stamp=stamp)
        batch.undone = _now()
        ledger.save(store, log, version)
        return _batch(batch)
