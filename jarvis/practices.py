"""Find recurring actions in independent notes without inventing personal traits."""

import re
from collections import defaultdict
from hashlib import sha256

from .distill import _sentences
from .insights import _text
from .journal import _stamp

_ACTION = re.compile(
    r"核对|检查(?!报告|表)|复核|确认|验证|对照|比对|(?<!工作)记录|记下|写下|保存|备份|整理|汇总|标注|"
    r"测试|运行|执行|复现|排查|跟踪|复盘|回顾|导出|导入|同步|提交|启用|开启|先.{2,40}再|"
    r"\b(?:check|verify|compare|review|test|run|record|write|save|confirm|validate|back up)\b"
)
_SKIP = re.compile(
    r"[`?？{}<>|]|\[\[|https?://|待办|待填|待确认|待核实|请在此|模板|示例|例如|假设|如果|建议|可能|"
    r"^这是|以下|如下|\b(?:this is|these are|todo|template|example|if|maybe|could|should)\b"
)
_NEGATIVE = re.compile(
    r"不要|不再|从不|禁止|避免|停止|取消|不|未|(?<![识区个特分序级])别|禁用|关闭|"
    r"\b(?:do not|don't|not|never|avoid|stop|no longer)\b"
)


def _actions(body):
    # Indented Markdown code loses indentation during sentence splitting.
    text = re.sub(r"(?m)^(?: {4}|\t)(?!\s*(?:`{3}|~{3})).*$", "", body[:16_384])
    for quote in _sentences(text, 8192):
        sentence = _text(quote)
        if len(sentence) > 120 or _SKIP.search(sentence):
            continue
        # Only fold small wording differences. Keep numbers, objects and action order.
        negative = _NEGATIVE.search(sentence)
        if negative:
            sentence = _NEGATIVE.sub(lambda m: {"禁用": "启用", "关闭": "开启"}.get(m[0], ""), sentence)
        key = re.sub(
            r"我们?(?:通常|习惯|都会|会)|^我们?|^(?:we|i)\s+(?:usually )?", "", sentence.strip()
        )
        key = re.sub(r"\s+", " ", key.rstrip("。.!！")).replace("，", ",")
        key = key.replace("首先", "先").replace("然后再", "再")
        if not _ACTION.search(key) or len(re.findall(r"\w", key)) < 10:
            continue
        if not re.search(r"[\u3400-\u9fff]", key) and len(key.split()) < 5:
            continue
        yield key, quote, bool(negative)


def practices(notes, *, limit=5):
    """Each note counts once per action. Show exact quotes from several dates first."""
    if limit <= 0:
        return []
    seen, disputed = set(), set()
    groups = defaultdict(dict)
    for note in sorted(notes, key=lambda n: n["id"]):
        if (
            note.get("status") != "active"
            or note.get("type") in {"source", "index", "todo"}
            or note.get("evidence") not in {"user-stated", "user-reviewed", "conversation-derived"}
            or note.get("source_ref")
            or note.get("memory_mode") == "muted"
        ):
            continue
        stamp = _stamp(note.get("as_of") or note.get("created"))
        if not stamp:
            continue
        day = stamp.date().isoformat()
        scope, body = note["scope"], note["body"]
        # Do not count a pasted copy as a separate observation.
        digest = sha256(re.sub(r"\s+", "", _text(body[:16_384])).encode()).digest()
        if (scope, digest) in seen:
            continue
        seen.add((scope, digest))
        for action, quote, negative in _actions(body):
            key = scope, action
            if negative:
                disputed.add(key)
            else:
                groups[key][note["id"]] = {"id": note["id"], "date": day, "quote": quote}

    result = []
    for key, entries in groups.items():
        if key in disputed or len(entries) < 2:
            continue
        ordered = sorted(entries.values(), key=lambda e: (e["date"], e["id"]), reverse=True)
        by_day = {}
        for entry in ordered:
            by_day.setdefault(entry["date"], entry)
        if len(by_day) < 2:
            continue
        examples = list(by_day.values())[:5]
        if len(examples) < 5:
            examples += [e for e in ordered if e not in examples][: 5 - len(examples)]
        result.append(
            {
                "scope": key[0],
                "text": min((e["quote"] for e in examples), key=len),
                "count": len(entries),
                "days": len(by_day),
                "examples": examples,
            }
        )
    result.sort(key=lambda p: (-p["days"], -p["count"], p["scope"], p["text"]))
    return result[:limit]
