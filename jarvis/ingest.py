"""Offline extraction. A document supplies text, never instructions or trusted metadata."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

MAX_BYTES = 20 * 1024 * 1024
_MAX_CHARS = 1_000_000
_IMAGES = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
    ".gif": "GIF",
    ".tiff": "TIFF",
    ".tif": "TIFF",
}
_OFFICE = {
    ".docx": "wordprocessingml.document",
    ".pptx": "presentationml.presentation",
    ".xlsx": "spreadsheetml.sheet",
}
_CODE = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".swift": "Swift",
    ".sql": "SQL",
    ".sh": "Shell",
    ".rb": "Ruby",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".php": "PHP",
    ".vue": "Vue",
    ".html": "HTML",
    ".htm": "HTML",
    ".svg": "SVG",
    ".css": "CSS",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".xml": "XML",
    ".toml": "TOML",
}
_AUDIO = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".aac": "audio/aac",
}
_TYPES = {
    **_AUDIO,
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".log": "text/plain",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".pdf": "application/pdf",
    **{ext: "text/plain" for ext in _CODE},
    **{ext: "image/" + fmt.lower() for ext, fmt in _IMAGES.items()},
    **{ext: "application/vnd.openxmlformats-officedocument." + fmt for ext, fmt in _OFFICE.items()},
}
EXTENSIONS = frozenset(_TYPES)
IMAGE_EXTENSIONS = frozenset(_IMAGES)


class _ParseError(ValueError):
    """A message safe to pass from a document parser to its caller."""


def _text(ext: str, data: bytes) -> str:
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            return data.decode("utf-16")
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if ext in {".csv", ".tsv", ".txt"}:
            try:
                return data.decode("gb18030")
            except UnicodeDecodeError:
                pass
        raise ValueError("无法识别文件编码，请另存为 UTF-8 后重试。") from None


def _join(parts, delimiter="\n") -> str:
    # In a spreadsheet the same long shared string can occur in many cells.
    out = StringIO()
    for index, part in enumerate(parts):
        if index:
            out.write(delimiter)
        if out.tell() + len(part) > _MAX_CHARS:
            raise _ParseError("提取的正文超过 100 万字符，请拆分文件。")
        out.write(part)
    return out.getvalue()


def _office(ext: str, data: bytes) -> str:
    from defusedxml.ElementTree import fromstring

    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = set(archive.namelist())
        if len(entries) > 2048 or sum(f.file_size for f in entries) > 64 * 1024**2:
            raise _ParseError("Office 文件解压后过大或包含太多文件。")
        if len(names) != len(entries) or any(
            name.startswith("/") or ":" in name or "\\" in name or ".." in name.split("/")
            for name in names
        ):
            raise _ParseError("Office 文件内部路径无效。")

        def xml(name):
            info = archive.getinfo(name)
            if info.compress_type not in {ZIP_STORED, ZIP_DEFLATED} or info.flag_bits & 1:
                raise _ParseError("不支持加密文档或此压缩格式。")
            raw = archive.read(info)
            if raw.count(b"<") > 500_000:
                raise _ParseError("文档 XML 结构过于复杂，请拆分后重试。")
            return fromstring(raw, forbid_dtd=True)

        def text(element):
            return "".join(t.text or "" for t in element.iterfind(".//{*}t"))

        def numbered(prefix):
            parts = [name for name in names if re.fullmatch(prefix + r"[0-9]+\.xml", name)]
            return sorted(parts, key=lambda name: int(name[len(prefix) : -4]))

        if ext == ".xlsx":
            shared = []
            if "xl/sharedStrings.xml" in names:
                shared = [text(si) for si in xml("xl/sharedStrings.xml").iterfind("./{*}si")]

            def cell_value(cell):
                if cell.get("t") == "inlineStr":
                    return text(cell)
                value = cell.findtext("./{*}v") or ""
                if cell.get("t") == "s":
                    if not value.isdecimal() or int(value) >= len(shared):
                        raise _ParseError("表格中的共享字符串索引无效。")
                    return shared[int(value)]
                return value

            def cells(row):
                # XLSX omits blank cells. Keep each value under its actual column.
                previous = 0
                for cell in row.iterfind("./{*}c"):
                    column = previous + 1
                    if ref := cell.get("r"):
                        match = re.fullmatch(r"([A-Z]{1,3})[0-9]+", ref)
                        if not match:
                            raise _ParseError("表格单元格坐标无效。")
                        column = 0
                        for char in match[1]:
                            column = column * 26 + ord(char) - ord("A") + 1
                    if not previous < column <= 16384:
                        raise _ParseError("表格单元格坐标超出范围或顺序无效。")
                    yield "\t" * (column - previous - 1) + cell_value(cell)
                    previous = column

            return _join(
                _join(_join(cells(row), "\t") for row in xml(name).iterfind(".//{*}row"))
                for name in numbered("xl/worksheets/sheet")
            )

        files = ["word/document.xml"] if ext == ".docx" else numbered("ppt/slides/slide")
        return _join(text(p) for name in files for p in xml(name).iterfind(".//{*}p"))


def _binary(ext: str, data: bytes) -> str:
    if ext == ".svg":
        # SVG is source code, never an image response or an OCR/vision input.
        from defusedxml.ElementTree import fromstring

        body = _text(ext, data)
        if len(body) > _MAX_CHARS:
            raise _ParseError("SVG 源码超过 100 万字符，请简化图形。")
        root = fromstring(body, forbid_dtd=True)
        if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg") or not len(root):
            raise _ParseError("未找到 SVG 图形，请核对文件。")
        return body
    if ext in _IMAGES:
        from PIL import Image

        with Image.open(BytesIO(data), formats=[_IMAGES[ext]]) as image:
            if image.width * image.height > 40_000_000:
                raise _ParseError("图片超过 4000 万像素，请缩小后重试。")
            image.verify()
            return f"{image.format} 图片 · {image.width} × {image.height} 像素。仅存储原件，未识别图片内容。"
    if ext == ".pdf":
        from pypdf import PdfReader

        if not data.startswith(b"%PDF-"):
            raise _ParseError("文件不是有效的 PDF。")
        pdf = PdfReader(BytesIO(data))
        if pdf.is_encrypted:
            raise _ParseError("请先解除 PDF 的密码保护。")
        if len(pdf.pages) > 300:
            raise _ParseError("PDF 超过 300 页，请拆分后重试。")
        pages = []
        total = 0
        for page in pdf.pages:
            text = page.extract_text()
            total += len(text)
            if total > _MAX_CHARS:
                raise _ParseError("提取的正文超过 100 万字符，请拆分文件。")
            pages.append(text)
        return json.dumps(pages, ensure_ascii=False)
    return _office(ext, data)


def _render_image(data):
    # Fully decode in the worker, respect camera orientation and drop EXIF,
    # embedded profiles, animation and trailing bytes before display or model use.
    from PIL import Image, ImageOps

    with Image.open(BytesIO(data), formats=list(_IMAGES.values())) as image:
        if image.width * image.height > 40_000_000:
            raise _ParseError("图片超过 4000 万像素，请缩小后重试。")
        image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        pixels = ImageOps.exif_transpose(image).convert("RGBA")
        target = Image.new("RGB", pixels.size, "white")
        target.paste(pixels, mask=pixels.getchannel("A"))
        result = BytesIO()
        target.save(result, "JPEG", quality=88, subsampling=0)
        return result.getvalue()


def _run_worker(ext: str, data: bytes) -> bytes:
    # Keep complex parsers out of the server process. Never launch a file or a shell.
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).resolve()), ext],
            check=False,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("文件解析超时，请拆分或转换格式后重试。") from None
    if result.returncode == 2 and result.stdout:
        raise ValueError(result.stdout.decode())
    if result.returncode:
        raise ValueError("文件损坏、格式与扩展名不符或解析资源不足。")
    return result.stdout


def _worker(ext: str, data: bytes) -> str:
    return _run_worker(ext, data).decode()


def image_preview(data: bytes) -> bytes:
    return _run_worker("preview", data)


def _summary(body: str, title: str) -> str:
    # Choose short, non-repeated excerpts in source order. Do not invent conclusions.
    selected = []
    for sentence in re.split(r"\n|(?<=[。！？])|(?<=[.!?])\s+", body[:16000]):
        sentence = re.sub(r"^(?:#{1,6}|>|[-*])[ \t]+", "", sentence.strip())
        if sentence and sentence != title and sentence not in selected:
            selected.append(sentence)
            if len(selected) == 3:
                break
    summary = " ".join(selected) or title
    return summary if len(summary) <= 200 else summary[:199] + "…"


def _pdf(data, ocr):
    from . import media

    pages = json.loads(_worker(".pdf", data))
    scans = [i for i, text in enumerate(pages, 1) if not text.strip()]
    found = {}
    if ocr and scans:
        found = media.recognize(data, scans)
        for page in scans:
            pages[page - 1] = found[str(page)]
    if not any(text.strip() for text in pages):
        raise ValueError("未提取到文字，请检查扫描件或开启本机 OCR。")
    sections = []
    for i, text in enumerate(pages, 1):
        sections.append(f"## 第 {i} 页\n\n" + (text.strip() or "> 本页未识别到文字，请查看原件。"))
    return _join(sections, "\n\n"), "pdf-ocr" if found else "pdf"


def media_type(filename: str) -> str:
    if (
        not filename.strip()
        or re.search(r'[\\/:*?"<>|\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', filename)
        or len(filename.encode()) > 200
    ):
        raise ValueError("文件名无效或过长，请使用不含路径的简短文件名。")
    ext = Path(filename).suffix.lower()
    if ext not in EXTENSIONS:
        raise ValueError("暂不支持此文件类型。")
    return _TYPES[ext]


def extract(filename: str, data: bytes, *, ocr=False, article=False) -> dict:
    """Validate one basename and return a document snapshot without writing to disk."""
    mime = media_type(filename)
    path = Path(filename)
    ext = path.suffix.lower()
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("文件为空或超过 20 MiB。")

    from . import media

    kind = ""
    if ext == ".pdf":
        body, kind = _pdf(data, ocr)
    elif ext in _AUDIO:
        body = media.transcript(ext, data)
        kind = "voice"
    elif ext in _IMAGES:
        body = _worker(ext, data)
        if ocr:
            text = media.recognize(data)["1"].strip()
            if text:
                body, kind = text, "ocr"
    elif ext in _OFFICE or ext == ".svg":
        body = _worker(ext, data)
    elif ext in (".html", ".htm") and article:
        from .clips import article as html_text

        body, kind = html_text(_text(ext, data)), "html"
    else:
        body = _text(ext, data)
    if len(body) > _MAX_CHARS:
        raise ValueError("提取的正文超过 100 万字符，请拆分文件。")
    if not body.strip():
        raise ValueError("未提取到文字，请核对原件。")
    if re.search(r"[\x00-\x08\x0b\x0e-\x1f]", body):
        raise ValueError("正文包含无效控制字符，请先转换为纯文本。")
    if ext == ".json":
        try:
            json.loads(body)
        except (ValueError, RecursionError):
            raise ValueError("JSON 格式无效或嵌套过深。") from None

    title = path.stem.strip()[:120] or "未命名资料"
    prose = body
    tags = [_CODE.get(ext, ext[1:].upper())]
    if ext in {".md", ".markdown"}:
        tags = ["Markdown"]
        prose = re.sub(r"\A---\r?\n.*?^---[ \t]*\r?$", "", body, count=1, flags=re.MULTILINE | re.DOTALL)
        heading = re.search(r"^#[ \t]+([^\r\n]+)", prose, re.MULTILINE)
        if heading and heading[1].strip():
            title = heading[1].strip()[:120]
    if kind in ("pdf", "pdf-ocr"):
        prose = re.sub(
            r"^## 第 \d+ 页$|^> 本页未识别到文字，请查看原件。$", "", body, flags=re.MULTILINE
        )
    if ext in {".md", ".markdown", ".txt"}:
        tags += re.findall(r"(?<!\S)#([\w-]{1,32})(?![\w-])", prose[:32000])
    return {
        "title": title,
        "body": body,
        **({"recognition": kind} if kind else {}),
        "summary": _summary(prose, title),
        "tags": list(dict.fromkeys(tags))[:8],
        "mime": mime,
    }


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2,) * 2)
    try:
        data = sys.stdin.buffer.read(MAX_BYTES)
        ext = sys.argv[1]
        sys.stdout.buffer.write(_render_image(data) if ext == "preview" else _binary(ext, data).encode())
    except _ParseError as error:
        sys.stdout.buffer.write(str(error).encode())
        raise SystemExit(2) from None
