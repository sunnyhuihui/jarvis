"""Evidence ranking for an already scoped, current set of long-term memories."""

import re

from .assistant import _QUESTION_WORDS, _terms
from .insights import _text, _values, _when, fingerprint, occurrence_date
from .retrieval import related

_TAG = re.compile(r"(?<![a-z0-9_])#([^\s,，。？！?！!、;；]+)")
_PHRASE = re.compile(r'["“]([^"“”]+)["”]')
_FILLER = re.compile(
    r"还记得|记得|想知道|回忆|回顾|帮忙|能不能|一下|以前|当时|这部分|找出来|"
    r"注意事项|相关记录|相关资料|操作步骤|解决方案"
)
_CHINESE_PHRASES = re.compile(r"(?=([\u3400-\u9fff]{4}))")
_CONTEXT = {
    "project": "项目背景",
    "decision": "已有决定",
    "method": "可复用方法",
    "preference": "个人偏好",
    "profile": "个人背景",
}
_SIZE = 260


def _windows(body):
    # Do not attribute a quote to the preceding section or PDF page. For long
    # paragraphs preserve the overlap and guards against partial Latin words.
    for paragraph in re.split(r"\n(?:[ \t]*\n+|(?=#{1,6}[ \t]))", body):
        lines = paragraph.split("\n", 1)
        if len(lines) > 1 and re.match(r"^#{1,6}\s", lines[0]):
            yield lines[0][:_SIZE], lines[0][: _SIZE + 1]
            paragraph = lines[1]
        for start in range(0, len(paragraph), 200):
            passage = paragraph[start : start + _SIZE]
            if passage.strip():
                yield passage, paragraph[max(0, start - 1) : start + _SIZE + 1]
            if start + _SIZE >= len(paragraph):
                break


def _lexical(note, words, phrases, tags, anchors):
    labels = {tag.lstrip("#") for tag in _values(note, "tags")}
    if not tags <= labels:
        return None
    title = _text(note["title"])
    aliases = _values(note, "aliases")
    names = [title, *aliases, *labels]
    body = note["body"].lstrip()
    if phrases:
        text = _text(body)
        if not all(p in text or any(p in name for name in names) for p in phrases):
            return None
    topic = words & _terms(title)
    metadata = words & _terms(" ".join([*labels, *aliases]))
    best = (-1, -1, -1)
    excerpt = body[:_SIZE]
    for passage, guard in _windows(body):
        hits = words & _terms(passage)
        # One extra character on both sides rejects a token cut out of a longer word.
        if hits and guard != passage:
            hits &= _terms(guard)
        literal = sum(p in _text(passage) for p in phrases)
        score = len(topic | metadata | hits), literal, len(hits)
        if score > best:
            best, excerpt = score, passage.strip()
        if not words and not phrases:
            break
    # A conversational question can contain many filler bigrams. Allow a
    # four-character phrase in one field, never scattered individual hits.
    partial = best[0] < 0.6 * len(words)
    if partial and (
        best[0] < max(3, 0.25 * len(words))
        or not any(anchor in field for field in [*names, _text(excerpt)] for anchor in anchors)
    ):
        return None
    reasons = []
    if tags:
        reasons.append("标签匹配")
    if phrases:
        reasons.append("短语匹配")
    if topic:
        reasons.append("标题匹配")
    elif metadata:
        reasons.append("别名或标签匹配")
    if best[2]:
        reasons.append("正文匹配")
    if partial:
        reasons.append("仅部分关键词匹配")
    return (best[0], len(topic), len(metadata), best[2]), excerpt, reasons


def _priority(note):
    return (
        note.get("memory_mode") == "pinned",
        note["type"] in _CONTEXT,
        note.get("evidence") == "user-stated",
        _when(note),
        note["id"],
    )


def _overview(notes):
    # Take a first pass across different kinds before filling the remaining slots.
    first, rest, seen = [], [], set()
    for note in sorted(notes, key=_priority, reverse=True):
        kind = note["type"]
        pinned = note.get("memory_mode") == "pinned"
        reason = _CONTEXT.get(kind, "其他记录")
        row = note, note["body"].lstrip()[:_SIZE], [reason], "pinned" if pinned else "overview"
        (first if pinned or kind not in seen else rest).append(row)
        seen.add(kind)
    return first + rest


def _search(notes, query, index, limit):
    tags = set(_TAG.findall(query))
    text = _TAG.sub(" ", query)
    phrases = [_text(s) for s in _PHRASE.findall(text) if s.strip()]
    clean = _QUESTION_WORDS.sub(" ", text)
    specific = _FILLER.sub(" ", clean)
    words = {w for w in (_terms(specific) or _terms(clean)) if len(w) > 1}
    anchors = set(_CHINESE_PHRASES.findall(specific))
    if not (tags or words or phrases):
        return [], ""
    matches = []
    for note in notes:
        hit = _lexical(note, words, phrases, tags, anchors)
        if hit:
            score, excerpt, reasons = hit
            matches.append((score, _priority(note), note, excerpt, reasons))
    matches.sort(reverse=True)
    # The semantic index is optional. Verify its full excerpt against this
    # caller's snapshot before using it even as a tie breaker.
    extra, warning = (
        ([], "") if tags or phrases or not index else related(notes, query, index, limit + len(matches))
    )
    by_id = {note["id"]: note for note in notes}
    support = {}
    for hit in extra:
        note = by_id.get(hit["id"])
        excerpt = hit.get("excerpt", "")
        if note and excerpt.strip() and excerpt in note["body"]:
            support.setdefault(note["id"], (len(support) + 1, excerpt[:_SIZE]))
    rows = []
    for position, (score, _, note, excerpt, reasons) in enumerate(matches, 1):
        # Reciprocal rank fusion only within the same lexical coverage and
        # field priority. Never promote a neighbor over a direct match.
        semantic = support.pop(note["id"], None)
        combined = 1 / (60 + position)
        if semantic:
            combined += 1 / (60 + semantic[0])
            reasons.append("语义与关键词同时匹配")
        rows.append(((score, combined), (note, excerpt, reasons, "direct")))
    result = [row for _, row in sorted(rows, key=lambda r: r[0], reverse=True)]
    for uid, (_, excerpt) in support.items():
        result.append((by_id[uid], excerpt, ["语义相近，需核对原文"], "related"))
    return result, warning


def rank(notes, query, *, limit=6, index=None):
    """Return verbatim excerpts and reasons. The caller controls scope and eligibility."""
    if limit <= 0:
        return [], ""
    notes = [n for n in notes if n["body"].strip()]
    query = _text(query)
    rows, warning = _search(notes, query, index, limit) if query else (_overview(notes), "")
    result, seen = [], set()
    for note, excerpt, reasons, match in rows:
        key = (_text(note["title"]), fingerprint(note), occurrence_date(note["type"], note.get("as_of")))
        if key in seen:
            continue
        seen.add(key)
        if note.get("memory_mode") == "pinned":
            reasons.insert(0, "已置顶")
        if note.get("evidence") == "user-stated":
            reasons.append("用户明确陈述")
        result.append({"id": note["id"], "excerpt": excerpt, "reasons": reasons, "match": match})
        if len(result) == limit:
            break
    return result, warning
