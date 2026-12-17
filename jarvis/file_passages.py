"""Bounded, verbatim chat excerpts with stable offsets into each attachment snapshot."""

import itertools
import re
from bisect import bisect_right
from collections import defaultdict
from hashlib import sha256

from . import assistant, insights

_PAGE = re.compile(r"^## 第 (\d{1,3}) 页[ \t]*$", re.MULTILINE)
_CLOCK = re.compile(r"^\[(\d{2,3}:\d{2})–(\d{2,3}:\d{2})\] ", re.MULTILINE)


def _ranges(body, kind, terms, limit):
    if len(body) <= limit:
        return [(0, len(body))]
    # Start with small, overlapping windows so that distant matches can both be cited.
    edges = [m.start() for m in _PAGE.finditer(body)] if kind in {"pdf", "pdf-ocr"} else []
    edges = sorted({0, *edges, len(body)})
    width = limit // 3
    candidates = []
    for left, right in itertools.pairwise(edges):
        if not terms:
            break
        for start in range(left, right, width // 2):
            end = min(start + width, right)
            chunk = body[start:end]
            if chunk.strip():
                hits = terms & assistant._terms(chunk)
                if hits:
                    candidates.append((len(hits), start, end, hits))
            if end == right:
                break
    if not candidates:
        # An open-ended comparison needs a sample of the middle and end too.
        last = len(body) - width
        return [(s, s + width) for s in (0, last // 2, last) if body[s : s + width].strip()] or [
            (0, width)
        ]
    selected = []
    seen = set()
    while candidates and len(selected) < 3:
        _, start, end, hits = max(candidates, key=lambda c: (len(c[3] - seen), c[0], c[2] - c[1], -c[1]))
        seen.update(hits)
        selected.append((start, end))
        candidates = [c for c in candidates if c[2] <= start or c[1] >= end]
    # Spend the rest of this file's allowance on context around the best hits.
    # Split the available space between neighbours and respect page boundaries.
    quota = limit // len(selected)
    expanded = []
    for start, end in selected:
        page = bisect_right(edges, start)
        left, right = edges[page - 1], edges[page]
        for a, b in selected:
            if b <= start:
                left = max(left, (b + start) // 2)
            if a >= end:
                right = min(right, (end + a) // 2)
        begin = max(left, min(right - quota, (start + end - quota) // 2))
        expanded.append((begin, min(right, begin + quota)))
    return expanded


def _location(body, kind, start, end):
    if kind in ("image", "caption", "ocr"):
        return {"image": "图片信息", "caption": "手写图注", "ocr": "图片文字"}[kind]
    if kind in ("pdf", "pdf-ocr"):
        pages = [m[1] for m in _PAGE.finditer(body, 0, end) if m.start() >= start]
        before = [m[1] for m in _PAGE.finditer(body, 0, start)]
        if before and not _PAGE.match(body, start):
            pages.insert(0, before[-1])
        if pages:
            label = pages[0] if len(pages) == 1 else pages[0] + "–" + pages[-1]
            return f"第 {label} 页"
    if kind == "voice":
        stamps = list(_CLOCK.finditer(body, 0, end))
        if stamps:
            first = next((s for s in reversed(stamps) if s.start() <= start), stamps[0])
            return first[1] + "–" + stamps[-1][2]
    line = body.count("\n", 0, start) + 1
    last = line + body[start:end].rstrip("\n").count("\n")
    return f"第 {line} 行" if line == last else f"第 {line}–{last} 行"


def _kind(file):
    return file.document.get("recognition") or ("image" if file.preview else "text")


def excerpts(file, number, terms, limit):
    body = file.document["body"]
    kind = _kind(file)
    digest = sha256(file.content).hexdigest()
    return [
        {
            "id": file.id,
            "title": file.name,
            "file": True,
            "file_number": number,
            "excerpt": body[start:end],
            "offset": start,
            "truncated": len(body) > end - start,
            "file_location": _location(body, kind, start, end),
            "sha256": digest,
        }
        for start, end in _ranges(body, kind, terms, limit)
    ]


_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})([^\n]*)", re.MULTILINE)
_SCHEDULE = {"时间", "日期", "地点", "状态"}


def _complete_lines(body, start, end):
    # A window can begin inside a fenced example. Inspect preceding markers
    # without ever bringing text outside the excerpt into the comparison.
    markers = iter(_FENCE.finditer(body, 0, end))
    marker = next(markers, None)
    fence = None
    for line in re.finditer(r"(?m)^[^\n]{1,200}$", body[start:end]):
        offset = start + line.start()
        if offset and body[offset - 1] != "\n":
            continue
        if start + line.end() == end < len(body) and body[end] != "\n":
            continue
        while marker and marker.start() <= offset:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not marker[2].strip():
                fence = None
            marker = next(markers, None)
        if not fence and "`" not in line[0]:
            yield offset, line[0]


def comparison(files, refs):
    """Show matching literal field names across distinct files, never infer which value is true."""
    if len(files) < 2:
        return []
    fields = defaultdict(dict)
    for i, ref in enumerate(refs, 1):
        if not ref.get("file"):
            continue
        number = ref["file_number"]
        body = files[number - 1].document["body"]
        start = ref["offset"]
        end = start + len(ref["excerpt"])
        for offset, raw in _complete_lines(body, start, end):
            # A short decorative bullet is common on posters and schedules.
            match = insights._FACT.fullmatch(re.sub(r"^[^\w\s]{1,4}\s+", "", raw.strip()))
            if match and match[2].strip():
                key = match[1].strip()
                if key.isdecimal() or match[2].startswith("//"):
                    continue
                if insights._text(key) in insights._GENERIC_KEYS and key not in _SCHEDULE:
                    continue
                # Multiple different values in one file are ambiguous. Do not pick one silently.
                previous = fields[key].get(number)
                text = match[2].strip()
                if previous and previous["value"] != text:
                    fields[key][number] = None
                else:
                    fields[key].setdefault(
                        number,
                        {
                            "ref": i,
                            "value": text,
                            "offset": offset + raw.index(match[0]),
                            "quote": match[0],
                        },
                    )
    rows = []
    for name, values in fields.items():
        if len(values) >= 2 and all(values.values()):
            rows.append(
                {
                    "name": name,
                    "different": len({v["value"] for v in values.values()}) > 1,
                    "items": list(values.values()),
                }
            )
    rows = sorted(rows, key=lambda row: not row["different"])[:8]
    for row in rows:
        for item in row["items"]:
            ref = refs[item["ref"] - 1]
            file = files[ref["file_number"] - 1]
            start = item["offset"]
            item["location"] = _location(
                file.document["body"], _kind(file), start, start + len(item["quote"])
            )
    return rows
