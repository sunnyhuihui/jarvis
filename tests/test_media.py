"""Import synthetic material without calling Vision, a microphone or remote hosts."""

import json
import socket
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfWriter

from jarvis import clips, governance, media, memory
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.ingest import extract
from jarvis.store import Conflict


@pytest.fixture
def e(tmp_path):
    return Engine(tmp_path)


def local(e, **params):
    return TestClient(
        create_app(e.store.root, **params), base_url="http://127.0.0.1:7731", headers={"X-Jarvis": "1"}
    )


def picture():
    data = BytesIO()
    Image.new("RGB", (50, 30)).save(data, format="png")
    return data.getvalue()


def test_recognize_verified_original_and_preserve_history(e, monkeypatch):
    n, _ = e.ingest("image.png", picture())
    seen = []

    def ocr(data):
        seen.append(data)
        return {"1": "安全出口位于大厅东侧。"}

    monkeypatch.setattr(media, "recognize", ocr)
    with local(e) as client:
        path = "/api/notes/" + n["id"] + "/recognize"
        assert client.post(path, json={"expected": "0" * 64}).status_code == 409 and not seen
        result = client.post(path, json={"expected": n["sha256"]}).json()
        note = result["note"]
        assert note["body"] == "安全出口位于大厅东侧。" and note["recognition"] == "ocr"
        assert note["indexed"] and note["status"] == "source" and seen == [picture()]
        assert client.post(path, json={"expected": note["sha256"]}).status_code == 409
    assert e.store.history(n["id"])[0]["body"] == n["body"]
    assert e.store.verify_original(e.store.get(n["id"])).read_bytes() == picture()
    assert not memory.available(e)


def test_ocr_with_replaced_original_fails_before_inference(e, monkeypatch):
    n, _ = e.ingest("image.png", picture())
    e.store.verify_original(n).write_bytes(b"wrong version")
    monkeypatch.setattr(media, "recognize", lambda data: pytest.fail("never pass unverified bytes"))
    with pytest.raises(Conflict):
        e.recognize(n["id"], n["sha256"])


def test_pdf_keeps_pages_and_blank_markers_and_uses_only_missing_layers(monkeypatch):
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(150, 200)
    stream = BytesIO()
    writer.write(stream)

    def ocr(data, pages):
        assert pages == [1, 2, 3]
        return {"1": "第一篇。", "2": "", "3": "附录内容。"}

    monkeypatch.setattr(media, "recognize", ocr)
    doc = extract("schedule.pdf", stream.getvalue(), ocr=True)
    assert doc["recognition"] == "pdf-ocr"
    assert all("## 第 " + str(i) + " 页" in doc["body"] for i in (1, 2, 3))
    assert "请查看原件" in doc["body"] and "附录" in doc["summary"] and "第 2 页" not in doc["summary"]
    with pytest.raises(ValueError):
        extract("schedule.pdf", stream.getvalue())
    monkeypatch.setattr(
        "jarvis.ingest._worker", lambda ext, data: json.dumps(["已有文字。", "", "更多正文。"])
    )
    monkeypatch.setattr(
        media,
        "recognize",
        lambda data, pages: {"2": "中间。"} if pages == [2] else pytest.fail("page selection"),
    )
    assert "## 第 2 页\n\n中间。" in extract("notes.pdf", b"stub", ocr=True)["body"]


def test_voice_disabled_and_verified_timestamps(e, monkeypatch):
    monkeypatch.setattr(media, "_model", lambda: None)
    with pytest.raises(ValueError, match="voice"):
        e.ingest("note.wav", b"voice")
    monkeypatch.setattr(media, "transcript", lambda ext, data: "[00:01–00:04] 见面时间在明天上午。")
    with local(e) as client:
        value = client.post("/api/import?filename=note.m4a&indexed=true", content=b"dummy").json()
        assert value["note"]["recognition"] == "voice" and value["note"]["extracts"][0].startswith(
            "[00:01"
        )
        assert not memory.available(e)


def test_offline_web_clips_deduplicate_and_keep_only_safe_identifiers(e, monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("web capture must not open a socket")

    monkeypatch.setattr(socket, "create_connection", deny)
    data = {
        "url": "https://example.invalid/article?id=42&source=campaign&session=abc#intro",
        "text": "先校对指南的原文。",
    }
    with local(e) as client:
        note = client.post("/api/clips", json=data).json()["note"]
        assert note["indexed"] and note["web_url"] == "https://example.invalid/article?id=42"
        assert note["title"] == "example.invalid"
        data["url"] = note["web_url"]
        assert client.post("/api/clips", json=data).json()["action"] == "duplicate"
        assert client.get("/api/notes/" + note["id"] + "/original").json() == {
            **data,
            "title": note["title"],
        }
        assert client.post("/api/clips", json={**data, "text": "api_key=not_allowed"}).status_code == 400
    with local(e, read_only=True) as client:
        assert client.post("/api/clips", json=data).status_code == 403
    [batch] = governance.report(e)["history"]
    governance.undo(e, batch["id"])
    assert not e.store.get(note["id"]).get("extracts")


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp",
        "javascript:alert(1)",
        "https://name@example.invalid",
        "https://u:pass@site.invalid",
        "http://",
        "http://[broken",
        "https://a.invalid:99999/",
        "http://a/b\\c",
        "https://site.invalid/a?password%3D123456",
    ],
)
def test_reject_bad_web_addresses(url):
    with pytest.raises(ValueError):
        clips.address(url)


def test_html_article_ignores_executable_content_but_keeps_original(e):
    html = b"<html><head><title>secret</title></head><body><nav>links</nav><article><h1>Article</h1><p>A &amp; B</p><script>bad()</script><div hidden><div>hidden</div>foo</div></article></body></html>"
    assert extract("saved.html", html)["body"] == html.decode()
    n, _ = e.ingest("saved.html", html, article=True)
    assert n["body"] == "Article\n\nA & B" and n["recognition"] == "html"
    assert e.store.verify_original(n).read_bytes() == html


def test_recognition_capabilities_do_not_expose_paths_or_accept_fake_models(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_WHISPER_MODEL", str(tmp_path))
    monkeypatch.setattr(media, "find_spec", lambda name: object())
    monkeypatch.setenv("JARVIS_VISION_HELPER", str(tmp_path))
    assert media.capabilities() == {"voice": False, "ocr": False}
    for name in ("model.bin", "tokenizer.json", "config.json"):
        (tmp_path / name).touch()
    assert media.capabilities()["voice"]
    monkeypatch.setattr(media, "_vision", lambda: ["swift"])
    with pytest.raises(ValueError, match="50"):
        media.recognize(b"", range(51))


@pytest.mark.parametrize("settings", [{}, {"demo": True}, {"read_only": True}])
def test_dictation_is_only_an_editable_draft(e, settings, monkeypatch):
    seen = []

    def recognize(extension, data, *, dictation=False):
        seen.append((extension, data, dictation))
        return "[00:01–00:05] 明天十点\n\n[00:06–00:07] 提醒我开会。"

    monkeypatch.setattr(media, "transcript", recognize)
    audio = b"\x1aE\xdf\xa3" + bytes(400)
    with local(e, **settings) as client:
        path = "/api/dictate"
        assert client.post(path, content=b"not-a-recording").status_code == 400
        assert (
            client.post(path, content=audio, headers={"origin": "https://example.org"}).status_code
            == 403
        )
        assert client.post(path, content=audio * 11000).status_code == 413
        assert client.post(path, content=audio).json() == {"text": "明天十点 提醒我开会。"}
        assert seen == [(".webm", audio, True)]
    assert not e.store.all() and not list(e.store.root.rglob("*"))
