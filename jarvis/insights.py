"""Deterministic local suggestions. Nothing in this module modifies a note."""

import hashlib
import itertools
import re
import unicodedata
from collections import Counter, defaultdict, deque
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import PurePosixPath


# Separate ASCII boundaries from Chinese: e.g. “用Python调试” must match Python.
def _rule(zh, en):
    return re.compile(rf"(?:{zh})|(?<![a-z0-9])(?:{en})(?![a-z0-9])")


_RULES = {
    "life": _rule(
        "生活|个人日常|日记|家人|家庭|亲子|健康|饮食|睡眠|运动|跑步|健身|旅行|旅游|徒步|摄影|食谱|菜谱|购物|理财|周末|假期|电影|宠物",
        "life|personal|diary|journal|family|health|fitness|running|workout|travel|recipes?|holidays?|hiking",
    ),
    "work": _rule(
        "工作|项目|团队|业务|客户|产品|会议|周报|月报|年报|日报|汇报|复盘|评审|排期|进度|里程碑|需求|迭代|同事|绩效|预算|合同|运营|采购|职场|办公",
        "work|meetings?|clients?|business|projects?|team|roadmap|product|okr|kpi|sprint|stakeholders?|deadline",
    ),
    "code": _rule(
        r"代码|编程|程序员|程序设计|开发|调试|排障|脚本|编译|前端|后端|数据库|索引优化|算法|接口|部署|单元测试|函数|架构|缓存|容器|框架|源码|工程化|```\w+",
        r"code|coding|programming|developer|software|python|javascript|typescript|rust|golang|java|c\+\+|c#|sql|git|github|api|sdk|docker|kubernetes|node\.js|react|vue|debug|linux|redis|postgresql|mysql|sqlite|html|css",
    ),
    "learn": _rule(
        "学习|课程|课堂|读书|阅读|论文|研究|知识点|原理|理论|实验|方法论|认知|数学|英语|单词|考试|复习|文献|教材|教程|书摘|笔记整理|心理学|经济学",
        "learning|reading|study|research|lectures?|courses?|papers?|books?|tutorial|science|theory",
    ),
}


def _text(value):
    return unicodedata.normalize("NFC", str(value or "")).casefold().strip()


def _values(note, key):
    values = note.get(key) or []
    if isinstance(values, str):
        values = [values]
    return [_text(v) for v in values if v] if isinstance(values, (list, tuple)) else []


def classify(note: dict) -> str:
    """Respect a manual category. Leave ambiguous or unknown captures in the inbox."""
    selected = note.get("category") or note.get("organized_category")
    if isinstance(selected, str) and (selected == "inbox" or selected in _RULES):
        return selected
    scores = Counter()
    if note.get("type") == "project" or str(note.get("path", "")).startswith("05-projects/"):
        scores["work"] += 1
    for text, weight in [
        (" ".join(_values(note, "tags")), 4),
        (_text(note.get("title")), 3),
        (_text(note.get("scope")), 2),
        (_text(note.get("body", "")[:4096]), 1),
    ]:
        for category, pattern in _RULES.items():
            hits = {m[0] for m in pattern.finditer(text)}
            scores[category] += min(2, len(hits)) * weight
    (best, first), (_, second) = scores.most_common(2)
    return best if first > second else "inbox"


def _when(note):
    stamp = note.get("modified") or note.get("created")
    try:
        date = datetime.fromisoformat(str(stamp))
    except ValueError:
        return 0
    return (date if date.tzinfo else date.replace(tzinfo=UTC)).timestamp()


# Split Chinese/ASCII boundaries without breaking symbols in C++, C# or Node.js.
_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[\u3400-\u9fff])|(?<=[\u3400-\u9fff])(?=[a-z0-9])")


def search(notes: list[dict], query: str, limit: int = 50) -> list[str]:
    """Rank by all terms, then by recency. The caller selects the visibility scope."""
    if limit <= 0:
        return []
    query = _text(query)
    terms = set(query.split())
    words = set(_BOUNDARY.sub(" ", " ".join(t for t in terms if not t.startswith("#"))).split())
    required = {t[1:] for t in terms if t.startswith("#")}
    ranked = []
    for note in notes:
        tags = {tag.lstrip("#") for tag in _values(note, "tags")}
        if not required <= tags:
            continue
        title = _text(note.get("title"))
        aliases = _values(note, "aliases")
        labels = " ".join([*tags, *aliases, _text(note.get("scope"))])
        body = _text(note.get("body")) if words else ""
        score = 20 if query == title else 10 if query in aliases else 0
        for word in words:
            if word in title:
                score += 8
            elif word in labels:
                score += 5
            elif word in body:
                score += 1
            else:
                break
        else:
            ranked.append((-score, -_when(note), note["id"]))
    return [item[2] for item in sorted(ranked)[:limit]]


def occurrence_date(kind, as_of):
    """Separate recurring events and decisions even when their wording is identical."""
    return str(as_of or "") if kind in {"decision", "event"} else ""


def fingerprint(note: dict) -> str:
    """Only line endings are canonicalised. Whitespace may be executable syntax."""
    body = note.get("body", "").replace("\r\n", "\n")
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _prose(body):
    """Skip common fenced and inline Markdown examples when extracting assertions."""
    fence = None
    for line in body.splitlines():
        line = line.strip()
        if fence:
            if line.startswith(fence) and not line[len(fence) :].strip(fence[0]):
                fence = None
        elif marker := re.match(r"`{3,}|~{3,}", line):
            fence = marker[0]
        elif line:
            yield re.sub(r"`+[^`\n]*`+", " ", line) if "`" in line else line


@lru_cache(maxsize=256)
def _tokens(body):
    tokens = set()
    for token in re.findall(r"[\u3400-\u9fff]+|[a-z0-9_]+", _text(body)):
        if "\u3400" <= token[0] <= "\u9fff":
            tokens.update(token[i : i + 2] for i in range(len(token) - 1))
        elif len(token) > 1 or token.isdecimal():
            tokens.add(token)
    return tokens


def _neighbors(notes, threshold, *, scoped=False):
    # A bounded inverted index keeps large collections of boilerplate out of O(n²).
    buckets = defaultdict(lambda: deque(maxlen=8))
    signatures = {}
    for note in notes:
        body = note.get("body", "")
        if len(body) > 4096:
            continue
        signature = _tokens(body)
        if len(signature) < 12:
            continue
        scope = (_scope(note), occurrence_date(note.get("type"), note.get("as_of"))) if scoped else ""
        keys = [(scope, word) for word in sorted(signature)[:8]]
        candidates = {item for key in keys for item in buckets[key]}
        best = None
        for old in sorted(candidates):
            previous = signatures[old]
            overlap = len(previous & signature)
            score = overlap / (len(previous) + len(signature) - overlap)
            if score >= threshold and (best is None or score > best[2]):
                best = (old, note["id"], score)
        if best:
            yield best
        signatures[note["id"]] = signature
        for key in keys:
            buckets[key].append(note["id"])


_GENERIC_TAGS = {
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
    "index",
    "inbox",
    "markdown",
    "pdf",
    "txt",
    "docx",
    "pptx",
    "xlsx",
    "csv",
    "json",
    "text",
    "md",
    "png",
    "jpg",
    "jpeg",
    "待整理",
}
_WIKI = re.compile(r"(?<!\\)\[\[([^\[\]\n]{1,500})\]\]")


def graph(notes: list[dict], *, explicit_only=False) -> list[dict]:
    """Resolve unique targets, then add a bounded number of inferred associations."""
    ordered = sorted(notes, key=lambda n: n["id"])
    targets = defaultdict(set)
    tags = defaultdict(list)
    for note in ordered:
        uid = note["id"]
        for name in [uid, note.get("title"), note.get("permalink"), *_values(note, "aliases")]:
            if name:
                targets[_text(name)].add(uid)
        if note.get("path"):
            parts = PurePosixPath(_text(note["path"]).removesuffix(".md")).parts
            for start in range(len(parts)):
                targets["/".join(parts[start:])].add(uid)
        for tag in {tag.lstrip("#") for tag in _values(note, "tags")} - _GENERIC_TAGS:
            if tag:
                tags[tag].append(uid)

    edges = []
    linked = set()
    for note in ordered:
        uid = note["id"]
        body = note.get("body", "")
        if "[[" not in body:
            continue
        for line in _prose(body):
            for raw in _WIKI.findall(line):
                name = raw.replace("\\|", "|").split("|")[0].split("#")[0]
                key = _text(name).removeprefix("./").lstrip("/").removesuffix(".md")
                options = targets.get(key, ())
                if len(options) != 1:
                    continue
                other = next(iter(options))
                if uid != other and (uid, other) not in linked:
                    linked.add((uid, other))
                    edges.append(
                        {
                            "source": uid,
                            "target": other,
                            "kind": "link",
                            "label": "笔记链接",
                            "weight": 1.0,
                        }
                    )

    if explicit_only:
        return edges
    degree = Counter()

    def infer(a, b, kind, label, score):
        if max(degree[a], degree[b]) >= 3 or (a, b) in linked or (b, a) in linked:
            return
        degree[a] += 1
        degree[b] += 1
        linked.add((a, b))
        edges.append({"source": a, "target": b, "kind": kind, "label": label, "weight": round(score, 3)})

    for tag, group in sorted(tags.items(), key=lambda item: (len(item[1]), item[0])):
        for a, b in itertools.pairwise(group):
            infer(a, b, "tag", "#" + tag, 0.7)
    for a, b, score in _neighbors(ordered, 0.35):
        infer(a, b, "similar", f"内容相似 {score:.0%}", score * 0.6)
    return edges


def _scope(note):
    return str(note.get("scope") or "global")


_FACT = re.compile(r"(?:[-*+]\s+)?([\w\u3400-\u9fff][\w./ -]{1,39}?)\s*[:：=]\s*([^=\s].{0,119})")
_GENERIC_KEYS = {
    "标题",
    "日期",
    "时间",
    "地点",
    "来源",
    "状态",
    "备注",
    "示例",
    "例如",
    "摘要",
    "说明",
    "边界",
    "适用条件",
    "已知限制",
    "验证方式",
    "限制",
    "结论",
    "计划",
    "目标",
    "负责人",
    "版本",
    "更新",
    "参考",
    "链接",
    "title",
    "date",
    "time",
    "location",
    "source",
    "status",
    "note",
    "example",
    "summary",
    "description",
    "version",
    "http",
    "https",
}


def _facts(note):
    body = note.get("body", "")
    if note.get("fact_key"):
        yield _text(note["fact_key"]), body.strip()
        return
    if len(body) > 8192:
        body = body[:8192].rpartition("\n")[0]
    for line in _prose(body):
        if match := _FACT.fullmatch(line):
            key = _text(match[1])
            if key not in _GENERIC_KEYS and not key.isdecimal():
                yield key, match[2].strip()


def issues(notes: list[dict]) -> list[dict]:
    """Suggest review pairs, older first. No conflict authorises a destructive write."""
    eligible = [
        n
        for n in notes
        if n.get("status", "active") in {"active", "needs-review"}
        and n.get("type") not in {"source", "index"}
        and n.get("body", "").strip()
    ]
    eligible.sort(key=lambda n: (_when(n), n["id"]))
    pairs = {}
    by_title = {}
    by_content = {}
    facts = {}

    def suggest(a, b, kind, reason):
        if a != b:
            pairs.setdefault((a, b), {"left": a, "right": b, "kind": kind, "reason": reason})

    for note in eligible:
        uid = note["id"]
        scope = _scope(note)
        title = (
            scope,
            str(note.get("title") or "").strip(),
            occurrence_date(note.get("type"), note.get("as_of")),
        )
        content = (title, fingerprint(note))
        if content in by_content:
            suggest(by_content[content], uid, "duplicate", "同一范围内标题与正文一致")
        if title[1] and title in by_title:
            suggest(by_title[title], uid, "conflict", "同一范围内标题相同，正文不同")
        by_title[title] = by_content[content] = uid
        for key, value in _facts(note):
            old, previous = facts.get((scope, key), (None, None))
            if old and value != previous:
                suggest(old, uid, "conflict", f"“{key}”的取值不同，请核对适用时间和来源")
            facts[scope, key] = (uid, value)

    for a, b, score in _neighbors(eligible, 0.78, scoped=True):
        suggest(a, b, "similar", f"正文用词相似度 {score:.0%}，请核对差异")
    return list(pairs.values())
