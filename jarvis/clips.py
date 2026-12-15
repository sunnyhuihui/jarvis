"""Keep a user-selected web excerpt and its source, without making a network request."""

import json
import re
from html.parser import HTMLParser
from typing import ClassVar
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field

from .capture import _check
from .ingest import _summary


class Clip(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    url: str = Field(min_length=1, max_length=2048)
    title: str = Field(default="", max_length=140)
    text: str = Field(min_length=1, max_length=1_000_000)


def address(url):
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.port == 0
            or re.search(r"[\s\\\x00-\x1f\x7f]", url)
            or "%" in parsed.netloc
        ):
            raise ValueError
        query = parse_qsl(parsed.query, max_num_fields=100)
    except ValueError:
        raise ValueError("请粘贴不含账号或密码的 http 或 https 网页地址。") from None
    _check(unquote(url))
    # Only preserve common content identifiers. Do not save tracking,
    # session parameters or fragment text from a browser selection.
    allowed = {"id", "p", "v", "page", "article_id", "item_id", "story"}
    safe = [(k, v) for k, v in query if k.lower() in allowed and re.fullmatch(r"[\w.-]{1,80}", v)]
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(safe), ""))


def document(clip):
    url = address(clip.url)
    title = clip.title or urlsplit(url).hostname
    if (
        len(title) > 140
        or re.search(r"[\x00-\x1f\x7f]", title)
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", clip.text)
    ):
        raise ValueError("请检查网页标题和文字格式")
    _check(title + "\n" + clip.text)
    text = clip.text.replace("\r\n", "\n").replace("\r", "\n")
    source = {"url": url, "title": title, "text": text}
    data = json.dumps(source, ensure_ascii=False, indent=2).encode()
    return data, {
        "title": title,
        "body": text,
        "summary": _summary(text, title),
        "tags": ["网页摘录"],
        "web_url": url,
    }


class _Article(HTMLParser):
    skip: ClassVar[set[str]] = {
        "head",
        "style",
        "script",
        "template",
        "svg",
        "noscript",
        "iframe",
        "object",
        "nav",
        "footer",
        "form",
        "audio",
        "video",
        "canvas",
    }
    blocks: ClassVar[set[str]] = {
        "body",
        "main",
        "article",
        "div",
        "section",
        "p",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "li",
        "br",
        "tr",
        "blockquote",
    }

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if (
            tag in self.skip
            or (
                tag in self.blocks
                and any(k == "hidden" or (k == "aria-hidden" and v == "true") for k, v in attrs)
            )
            or self.hidden
            and tag == self.hidden[-1]
        ):
            self.hidden.append(tag)
        if not self.hidden and tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if not self.hidden and tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def article(raw):
    if len(raw) > 2_000_000:
        raise ValueError("网页过长，请复制所需片段")
    reader = _Article()
    reader.feed(raw)
    reader.close()
    return "\n\n".join(s.strip() for s in "".join(reader.parts).splitlines() if s.strip())
