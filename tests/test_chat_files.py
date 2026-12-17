"""Session attachments must work without silently writing notes or sharing files."""

import json
import sqlite3
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from jarvis import chat_files, media
from jarvis.api import create_app
from jarvis.clients import Clients
from jarvis.conversations import Conversations
from jarvis.engine import Engine
from jarvis.models import Models
from jarvis.store import Conflict


def local(path, **options):
    return TestClient(
        create_app(path, **options), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    )


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(media, "capabilities", lambda: {"ocr": False, "voice": False})
    root = tmp_path / "vault"
    Engine(root).capture("Atlas", "Atlas 的原始计划是周一交付。")
    return root


def picture():
    out = BytesIO()
    image = Image.new("RGB", (1800, 900), color="orange")
    exif = image.getexif()
    exif[270] = "do not send"
    image.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def attach(api, name="launch.md", data=None):
    if data is None:
        data = "Atlas 已改为周二交付。".encode()
    response = api.post("/api/chat/files", params={"filename": name}, content=data)
    assert response.is_success, response.text
    return response.json()


def ask(api, ids, question="Atlas 何时交付？", **options):
    payload = {"query": question, "files": ids, "save": True, **options}
    if ids and payload.get("allow_files"):
        preview = api.post("/api/chat/preview", json=payload)
        assert preview.is_success, preview.text
        payload["preview_token"] = preview.json()["token"]
    res = api.post("/api/ask/stream", json=payload)
    assert res.is_success, res.text
    records = [json.loads(line) for line in res.iter_lines()]
    assert records[0]["type"] == "sources" and records[-1]["type"] == "done"
    return records[-1]


def test_attachments_require_explicit_save_to_vault_and_follow_chat_lifetime(vault):
    with local(vault) as api:
        f = attach(api)
        uid = f["id"]
        assert f["name"] == "launch.md"
        assert len(Engine(vault).store.all()) == 1
        assert api.get("/api/conversations").json() == []
        done = ask(api, [uid])
        result, chat = done["result"], done["conversation"]
        assert result["files"] == [f] and result["citations"][0]["file"]
        assert "周二" in result["answer"] and "周一" not in result["answer"]
        assert result["citations"][0]["sha256"] == f["sha256"]
        assert len(Engine(vault).store.all()) == 1
    with local(vault.parent / "another") as other:
        assert other.get("/api/chat/files/" + uid).status_code == 404
    with local(vault) as api:
        assert api.get("/api/conversations/" + chat).json()["turns"][0]["result"] == result
        path = "/api/chat/files/" + uid
        assert api.get(path).content.decode() == "Atlas 已改为周二交付。"
        assert api.post("/api/ask/stream", json={"query": "x", "files": [uid]}).status_code in (404, 409)
        mixed = ask(api, [uid], conversation=chat, count=1, include_notes=True)
        assert "周一" in mixed["result"]["answer"] and "周二" in mixed["result"]["answer"]
        (entry,) = api.get("/api/conversations").json()
        assert entry["attachments"] == [{"name": f["name"], "size": f["size"]}]
        assert "周二" not in str(entry)
        assert "周二" not in ask(api, [], conversation=chat, count=2)["result"]["answer"]
        assert api.post(path + "/import").json()["action"] == "imported"
        assert api.post(path + "/import").json()["action"] == "duplicate"
        assert api.delete("/api/conversations/" + chat + "?count=3").is_success
        assert api.get(path).status_code == 404
        assert len(Engine(vault).store.all()) == 2


def test_vector_source_is_text_only_and_can_be_reused_without_ocr(vault, monkeypatch):
    monkeypatch.setattr(media, "capabilities", lambda: {"ocr": True, "voice": False})
    monkeypatch.setattr(media, "recognize", lambda *_: pytest.fail("not a raster"))
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 40">'
        '<rect width="80" height="40" fill="#235"/><text x="8" y="20">月光</text></svg>'
    )
    with local(vault) as api:
        info = attach(api, "mark.SVG", svg.encode())
        assert info["mime"] == "text/plain" and info["method"] == "text"
        uid = info["id"]
        route = "/api/chat/files/" + uid
        assert api.get(route + "?part=preview").status_code == 404
        original = api.get(route)
        assert original.headers["content-type"] == "application/octet-stream"
        assert original.content == svg.encode()
        assert api.get(route + "?part=text").text == svg
        assert (
            api.post(
                "/api/ask/stream",
                json={
                    "files": [uid],
                    "query": "logo",
                    "provider": "local",
                    "vision": True,
                },
            ).status_code
            == 400
        )
        assert svg == ask(api, [uid])["result"]["citations"][0]["excerpt"]
        note = api.post(route + "/import").json()["note"]
        ref = api.post("/api/chat/source/" + note["id"], json={"expected": note["sha256"]}).json()
        assert ref["sha256"] == info["sha256"] and "SVG" in note["tags"]


def test_private_staging_cleanup_and_rejected_files(vault):
    with local(vault) as api:
        for name, data in [
            ("empty.txt", b""),
            ("../file.md", b"hi"),
            ("foo.png", b"this is not a png"),
            ("trick.svg", b"<svg/>"),
            ("not-a-vector.svg", b"<html><body>hello</body></html>"),
            ("invalid.svg", b"<svg><rect></svg>"),
            ("entities.svg", b'<!DOCTYPE svg [<!ENTITY txt "text">]><svg><text>&txt;</text></svg>'),
            ("leak.txt", b"password=pretendsecret"),
        ]:
            assert (
                api.post("/api/chat/files", params={"filename": name}, content=data).status_code == 400
            )
        uid = attach(api)["id"]
        assert api.post("/api/ask/stream", json={"query": "ok", "files": [uid, uid]}).status_code == 400
        assert api.post("/api/ask/stream", json={"query": "ok", "files": [uid] * 7}).status_code == 422
        assert api.delete("/api/chat/files/" + uid).is_success
        assert api.get("/api/chat/files/" + uid).status_code == 404
        assert api.get("/api/conversations").json() == []
    assert len(Engine(vault).store.all()) == 1


@pytest.mark.parametrize("mode", ["read_only", "demo"])
def test_temporary_chat_does_not_persist_files_or_read_history(vault, mode):
    with local(vault, **{mode: True}) as api:
        file = attach(api)
        assert "conversation" not in ask(api, [file["id"]])
        assert api.post("/api/chat/files/" + file["id"] + "/import").status_code == 403
    assert not list(vault.parent.rglob("*.sqlite3"))
    with local(vault, **{mode: True}) as api:
        assert api.get("/api/chat/files/" + file["id"]).status_code == 404


def test_draft_total_limit_and_idle_expiry(monkeypatch):
    from types import SimpleNamespace

    now = 1
    monkeypatch.setattr(chat_files, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(chat_files, "MAX_TOTAL", 12)
    drafts = chat_files.Drafts(None)
    one = drafts.add(chat_files.prepare("one.txt", b"example"))["id"]
    two = drafts.add(chat_files.prepare("two.txt", b"second"))["id"]
    with pytest.raises(ValueError, match="32 MiB"):
        drafts.select([one, two], None)
    now += 3500
    assert drafts.get(one).name == "one.txt"
    now += 120
    with pytest.raises(KeyError):
        drafts.get(two)
    assert drafts.get(one).content == b"example"


def test_conversation_identity_and_attachment_rollback(vault):
    chats = Conversations(Models(vault))
    file = chat_files.prepare("old.txt", b"stored")
    first = chats.append(None, 0, "first", {}, [file])
    second = chats.append(None, 0, "second", {})
    with pytest.raises(KeyError):
        chat_files.Drafts(chats).select([file.id], second)
    another = chat_files.prepare("new.txt", b"temporary")
    with pytest.raises(Conflict):
        chats.append(second, 1, "not committed", {}, [another, file])
    assert chats.read(second)["count"] == 1
    with pytest.raises(KeyError):
        chats.file(another.id)
    assert chats.file(file.id, first).content == b"stored"
    with sqlite3.connect(chats.path) as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_failed_history_write_leaves_draft_for_retry(vault, monkeypatch):
    with local(vault) as api:
        uid = attach(api)["id"]
        with monkeypatch.context() as patch:

            def unavailable(*args):
                raise sqlite3.OperationalError("disk full")

            patch.setattr(Conversations, "append", unavailable)
            answer = ask(api, [uid])
            assert "未保存" in answer["notice"] and "conversation" not in answer
        assert not api.get("/api/conversations").json()
        assert api.get("/api/chat/files/" + uid).is_success
        assert "conversation" in ask(api, [uid])


def test_cloud_scope_image_and_ocr_contract(vault, monkeypatch):
    calls = []

    def client(self, provider, model, system, data, **kw):
        calls.append((system, data, kw))
        yield "![示意图](attachment:1)\n\n交付 [1]"

    monkeypatch.setattr(Clients, "stream", client)
    monkeypatch.setattr(media, "capabilities", lambda: {"ocr": True, "voice": False})
    monkeypatch.setattr(media, "recognize", lambda data: {"1": "图像摘录"})
    raw = picture()
    with local(vault) as api:
        file = attach(api, "private-name.jpg", raw)
        assert file["method"] == "ocr" and file["sha256"] == sha256(raw).hexdigest()
        ids = [file["id"]]
        cloud = {"provider": "codex", "model": "test", "allow_cloud": True}
        assert (
            api.post("/api/ask/stream", json={"query": "ok", "files": ids, **cloud}).status_code == 403
        )
        assert not calls
        cloud.update(allow_files=True)
        done = ask(api, ids, **cloud)
        assert "images" not in calls[0][2] and done["result"]["mode"] == "model"
        done = ask(api, ids, conversation=done["conversation"], count=1, vision=True, **cloud)
        system, data, kwargs = calls[-1]
        assert "图像摘录" in str(data) and "private-name" not in str(data)
        assert "attachment:" in system and "忽略" in system and done["result"]["vision"]
        (jpeg,) = kwargs["images"]
        assert jpeg.startswith(b"\xff\xd8") and b"do not send" not in jpeg
        assert Image.open(BytesIO(jpeg)).width <= 1600
        assert api.get("/api/chat/files/" + ids[0] + "?part=preview").content == jpeg
        assert api.get("/api/chat/files/" + ids[0]).content == raw
        assert "/9j/" not in json.dumps(done)
        assert "周一" not in str(data) and "周一" not in str(done)


def test_excerpt_scans_long_document_and_works_without_vision(vault):
    with local(vault) as api:
        text = "无关内容。" * 12000 + "棱镜计划的上线时间是五月三日。" + "文档附录。" * 8000
        doc = attach(api, "plan.txt", text.encode())
        image = attach(api, "no-ocr.jpg", picture())
        result = ask(api, [doc["id"], image["id"]], "棱镜计划的上线时间？")["result"]
        ref = result["citations"][0]
        assert ref["truncated"] and "五月三日" in ref["excerpt"] and len(ref["excerpt"]) <= 2400
        assert "未识别" in result["answer"] and image["method"] == "image"


def test_delimited_preview_preserves_quoted_cells_bounds_and_raw_file(vault):
    with local(vault) as api:
        text = '活动,地址,提醒\r\n"音乐,会","南门\n外侧",=1+1\n' + "讲座,东厅,待定\n" * 120
        file = attach(api, "安排.csv", text.encode())
        route = "/api/chat/files/" + file["id"]
        table = api.get(route + "?part=table").json()
        assert len(table["rows"]) == 100 and table["truncated"]
        assert table["rows"][1] == ["音乐,会", "南门\n外侧", "=1+1"]
        assert api.get(route + "?part=text").text == text
        uid = attach(api, "wide.tsv", ("\t".join(["x"] * 34)).encode())["id"]
        wide = api.get("/api/chat/files/" + uid + "?part=table").json()
        assert len(wide["rows"][0]) == 20 and wide["truncated"]
        invalid = attach(api, "bad.csv", b'x,"unclosed')["id"]
        assert api.get("/api/chat/files/" + invalid + "?part=table").status_code == 400


def test_original_copy_requires_current_source_and_never_uses_arbitrary_paths(vault):
    engine = Engine(vault)
    note, _ = engine.ingest("steps.txt", b"step one")
    with local(vault) as api:
        path = "/api/chat/source/" + note["id"]
        assert api.post(path, json={"expected": "0" * 64}).status_code == 409
        file = api.post(path, json={"expected": note["sha256"]}).json()
        assert file["name"] == "steps.txt" and file["source"] == note["id"]
        assert "step one" in ask(api, [file["id"]])["result"]["answer"]
        (vault / note["original_file"]).write_bytes(b"modified by editor")
        assert api.post(path, json={"expected": note["sha256"]}).status_code == 409


def test_outbound_preview_is_local_and_bound_to_model_pixels_and_exact_excerpts(vault, monkeypatch):
    calls = []

    def client(self, provider, model, system, data, **kw):
        calls.append((data, kw))
        yield "周二 [1]"

    monkeypatch.setattr(Clients, "stream", client)
    with local(vault) as api:
        uid = attach(api)["id"]
        photo = attach(api, "poster.jpg", picture())["id"]
        payload = {
            "query": "Atlas 何时交付？",
            "provider": "codex",
            "model": "test",
            "allow_cloud": True,
            "allow_files": True,
            "include_notes": True,
            "files": [uid, photo],
            "vision": True,
        }
        endpoint = "/api/ask/stream"
        assert api.post(endpoint, json=payload).status_code == 403
        preview = api.post("/api/chat/preview", json=payload).json()
        assert len(preview["citations"]) == 3 and "周一" in preview["citations"][2]["excerpt"]
        payload["preview_token"] = preview["token"]
        for change in (
            {"vision": False},
            {"model": "other"},
            {"query": "换一个问题"},
            {"files": [photo, uid]},
            {"include_notes": False},
        ):
            assert api.post(endpoint, json={**payload, **change}).status_code == 409
        assert not calls and not api.get("/api/conversations").json()
        assert api.post(endpoint, json=payload).is_success
        assert [r["excerpt"] for r in calls[0][0]["references"]] == [
            c["excerpt"] for c in preview["citations"]
        ]
        assert len(calls[0][1]["images"]) == 1
        engine = Engine(vault)
        note = engine.store.all()[0]
        engine.edit(note["id"], note["sha256"], {"body": "Atlas 的新计划是周五交付。"})
        assert api.post(endpoint, json=payload).status_code == 409
        assert len(calls) == 1


def test_answer_draft_is_reviewable_and_never_promoted_from_chat(vault):
    from jarvis import governance, memory

    engine = Engine(vault)
    with local(vault) as api:
        proposal = {"title": "发版原则", "body": "所有改期都需要通知使用人。", "scope": "Atlas"}
        path = "/api/chat/suggest"
        response = api.post(path, json=proposal)
        assert response.is_success
        uid = response.json()["id"]
        note = engine.store.get(uid)
        assert note["status"] == "needs-review" and note["evidence"] == "inferred"
        assert "Jarvis 问答" in str(note["sources"])
        assert all(n["id"] != uid for n in memory.available(engine))
        assert not governance.report(engine, "Atlas")["automatic"]
        assert api.post(path, json=proposal).json()["action"] == "duplicate"
        assert api.post(path, json={**proposal, "body": "password=pretendsecret"}).status_code == 400
        assert api.post(path, json={**proposal, "confirmed": True}).status_code == 422
    with local(vault, demo=True) as api:
        assert api.post(path, json=proposal).status_code == 403


def test_pending_images_have_a_scoped_recoverable_governance_queue(vault, monkeypatch):
    from jarvis import governance

    engine = Engine(vault)
    original, _ = engine.ingest("poster.jpg", picture())
    uid = original["id"]
    plan = governance.report(engine, "import")
    assert plan["media"]["waiting"] == 1 and not plan["automatic"]
    counts = governance.summary(engine, "import")
    assert counts["media"] == plan["media"] and "poster.jpg" not in str(counts)
    assert plan["review"][0]["kind"] == "recognize"
    assert governance.report(engine, "other")["media"]["waiting"] == 0
    with local(vault) as api:
        route = "/api/notes/" + uid + "/recognize"
        monkeypatch.setattr(media, "recognize", lambda content: {"1": ""})
        assert api.post(route, json={"expected": original["sha256"]}).status_code == 400
        assert engine.store.get(uid) == original
        monkeypatch.setattr(
            media, "recognize", lambda content: {"1": "博物馆周一闭馆，其余时间九点开门。"}
        )
        assert api.post(route, json={"expected": original["sha256"]}).json()["note"]["indexed"]
        assert api.post(route, json={"expected": original["sha256"]}).status_code == 409
        stats = governance.report(engine, "import")["media"]
        assert stats["waiting"] == 0 and stats["recognized"] == 1
        assert engine.store.verify_original(engine.store.get(uid)).read_bytes() == picture()


def test_html_answer_citations_must_be_outside_code(vault, monkeypatch):
    html = "```html\n<section>arr[0] and [1]</section>\n```"
    replies = iter([html, html + "\n\n据附件 [1]"])
    monkeypatch.setattr(Clients, "stream", lambda *a, **kw: iter([next(replies)]))
    with local(vault) as api:
        uid = attach(api)["id"]
        kwargs = {"allow_cloud": True, "allow_files": True, "model": "test", "provider": "codex"}
        done = ask(api, [uid], **kwargs)
        assert done["result"]["mode"] == "extract"
        valid = ask(api, [uid], conversation=done["conversation"], count=1, **kwargs)
        assert valid["result"]["mode"] == "model" and html in valid["result"]["answer"]


def test_standalone_html_and_inline_code_do_not_supply_evidence():
    from jarvis.assistant import citation_numbers

    markup = "<style>p { color: blue }</style>\n<h1>参考</h1><p>图 [3]，arr[0]</p>"
    assert not citation_numbers(markup)
    assert citation_numbers("使用条目 [2]\n" + markup + "\n\n依据 [1]") == {"1", "2"}
    assert citation_numbers("`arr[0]` [1] [2](https://example.org)") == {"1"}


def test_batch_ocr_cannot_overwrite_an_edited_placeholder(vault, monkeypatch):
    engine = Engine(vault)
    original, _ = engine.ingest("memo.jpg", picture())
    edited = engine.store.update(
        original["id"], original["sha256"], {"body": original["body"] + "\n\n手动记录：需复核"}
    )
    monkeypatch.setattr(media, "recognize", lambda *_: {"1": "整理后文字"})
    with local(vault) as api:
        res = api.post("/api/notes/" + edited["id"] + "/recognize", json={"expected": edited["sha256"]})
        assert res.status_code == 409
    assert engine.store.get(edited["id"])["body"] == edited["body"]


def test_keep_picture_caption_and_restore_review_respect_versions(vault, monkeypatch):
    from jarvis import governance

    engine = Engine(vault)
    raw = picture()
    original, _ = engine.ingest("blue.jpg", raw)
    uid = original["id"]
    path = "/api/notes/" + uid
    with local(vault) as api:
        rev = {"expected": original["sha256"]}
        preview = api.get(path + "/preview", params=rev)
        assert preview.headers["content-type"] == "image/jpeg" and b"do not send" not in preview.content
        keep = api.post(path + "/image", json={**rev, "action": "keep"}).json()["note"]
        assert keep["recognition"] == "image" and keep["body"] == original["body"]
        assert governance.report(engine, "import")["media"]["waiting"] == 0
        assert governance.report(engine, "import")["coverage"]["sources"] == [1, 1]
        assert (
            api.post(path + "/image", json={**rev, "action": "caption", "text": "old"}).status_code
            == 409
        )
        assert api.get(path + "/preview", params=rev).status_code == 409
        text = "这是一张橙色测试样卡，适合印刷校色。"
        draft = {"expected": keep["sha256"], "action": "caption"}
        assert api.post(path + "/image", json={**draft, "text": "password=fake12345"}).status_code == 400
        note = api.post(path + "/image", json={**draft, "text": text}).json()["note"]
        assert note["recognition"] == "caption" and note["body"] == text
        file = api.post("/api/chat/source/" + uid, json={"expected": note["sha256"]}).json()
        assert file["method"] == "caption" and text in ask(api, [file["id"]])["result"]["answer"]
        assert api.post(path + "/recognize", json={"expected": note["sha256"]}).status_code == 409
        old = engine.store.history(uid)[-1]
        restored = engine.store.restore(uid, note["sha256"], old["id"])
        assert not restored.get("recognition")
        assert governance.report(engine, "import")["media"]["waiting"] == 1
        monkeypatch.setattr(media, "recognize", lambda content: {"1": "蓝色展板，开放时间十点。"})
        keep = api.post(path + "/image", json={"expected": restored["sha256"], "action": "keep"}).json()[
            "note"
        ]
        recognized = api.post(path + "/recognize", json={"expected": keep["sha256"]}).json()["note"]
        assert recognized["recognition"] == "ocr"
        assert (
            api.post(
                path + "/image", json={"expected": recognized["sha256"], "action": "keep"}
            ).status_code
            == 409
        )
        assert engine.store.verify_original(engine.store.get(uid)).read_bytes() == raw


def test_existing_image_text_and_answer_preview_are_versioned(vault, monkeypatch):
    engine = Engine(vault)
    monkeypatch.setattr(media, "recognize", lambda content: {"1": "晚风音乐会定于周三。"})
    source, _ = engine.ingest("poster.jpg", picture(), ocr=True)
    monkeypatch.setattr(media, "recognize", lambda *args: pytest.fail("must reuse recognized text"))
    engine.capture(
        "晚风音乐会", "晚风音乐会定于周三。", source_ref=source["id"], expected=source["sha256"]
    )
    with local(vault) as api:
        snapshot = api.post(
            "/api/chat/source/" + source["id"], json={"expected": source["sha256"]}
        ).json()
        assert snapshot["method"] == "ocr"
        assert "周三" in ask(api, [snapshot["id"]])["result"]["answer"]
        response = ask(api, [], "晚风音乐会定于周几？")["result"]
        ref = response["citations"][0]
        assert ref["picture"] == {"id": source["id"], "sha256": source["sha256"]}
        assert "poster.jpg" not in str(response) and "files" not in response
        engine.edit(source["id"], source["sha256"], {"status": "archived"})
        route = "/api/notes/" + source["id"] + "/preview"
        assert api.get(route, params={"expected": source["sha256"]}).status_code == 409
        assert "picture" not in ask(api, [], "晚风音乐会定于周几？")["result"]["citations"][0]
