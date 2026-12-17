"""Private, version-bound material search and two-way links."""

import hashlib
import os
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from jarvis import governance, image_model, inspection, library
from jarvis.api import create_app
from jarvis.engine import Engine
from jarvis.store import Conflict


@pytest.fixture
def e(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_IMAGE_MODEL", str(tmp_path / "no-model"))
    return Engine(tmp_path / "vault")


def picture(kind):
    image = Image.new(
        "RGB", (280, 224), {"apple": "white", "moon": "#292a51", "sea": "#2190d8"}.get(kind, kind)
    )
    draw = ImageDraw.Draw(image)
    if kind == "apple":
        draw.ellipse((65, 50, 163, 192), fill="#da3129")
        draw.ellipse((111, 52, 209, 191), fill="#db362d")
        draw.line((135, 82, 138, 37), fill="#7a4d24", width=6)
        draw.ellipse((139, 27, 185, 46), fill="#568d36")
    if kind == "moon":
        draw.ellipse((158, 20, 222, 84), fill="#f9f4cf")
        for i in range(43):
            x, y = (37 * i + 3) % 280, (11 * i + 2) % 130
            draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill="white")
        draw.polygon(
            ((0, 153), (50, 107), (125, 176), (203, 140), (280, 184), (280, 224), (0, 224)),
            fill="#1d1f34",
        )
    if kind == "sea":
        draw.rectangle((0, 0, 280, 85), fill="#98dcee")
        draw.polygon(((0, 142), (79, 158), (180, 165), (280, 203), (280, 224), (0, 224)), fill="#fff0bf")
        draw.polygon(((175, 123), (204, 92), (204, 123)), fill="white")
        draw.polygon(((173, 125), (217, 125), (210, 129), (177, 129)), fill="#542d29")
    io = BytesIO()
    image.save(io, format="PNG")
    return io.getvalue()


def photo(e, kind="moon", name="a.png"):
    return e.ingest(name, picture(kind))[0]


def ref(n):
    return {"id": n["id"], "sha256": n["sha256"]}


def link(e, n, source, action="link"):
    return library.associate(e, n["id"], n["sha256"], source["id"], source["sha256"], action)


def test_search_finds_body_beyond_summary_and_caption_without_a_model(e):
    index = library.Library(e)
    n = photo(e)
    note = e.describe_image(n["id"], n["sha256"], "caption", "孤山上方是一轮满月，周围散布星星。")
    doc = e.ingest("年表.md", ("目录与内容。" * 99 + "\n\n登山应携带可折叠水壶。").encode())[0]
    assert not index.status()["ready"]
    [hit] = index.search("满月")["hits"]
    assert hit["via"] == "caption" and hit["sha256"] == note["sha256"]
    [hit] = index.search("水壶")["hits"]
    assert hit["id"] == doc["id"] and "水壶" in hit["excerpt"]
    assert not index.search("水壶", kind="image")["hits"]
    assert not index.search("满月", kind="document")["hits"]
    assert not index.search("没有这个关键词")["hits"]
    assert not (e.store.root / ".jarvis/governance.json").exists()


def test_similar_is_local_excludes_self_and_rejects_stale_images(e):
    red = photo(e, "#dd2529")
    other = photo(e, "#db2623", "b.png")
    photo(e, "#0028c0", "c.png")
    index = library.Library(e)
    data = index.search("", similar=ref(red))
    assert data["hits"][0]["id"] == other["id"]
    assert all(item["id"] != red["id"] and item["via"] == "pixels" for item in data["hits"])
    (e.store.root / other["original_file"]).write_bytes(b"replaced")
    next_view = index.search("", similar=ref(red))
    assert next_view["skipped"] == 1 and not any(i["id"] == other["id"] for i in next_view["hits"])
    e.describe_image(red["id"], red["sha256"], "keep", "")
    with pytest.raises(Conflict):
        index.search("", similar=ref(red))


def test_scan_cursor_rejects_drift_and_ignores_archived(e, monkeypatch):
    monkeypatch.setattr(library, "BATCH", 1)
    a = photo(e, "white")
    b = photo(e, "black", "b.png")
    c = photo(e, "gray", "c.png")
    extra = photo(e, "green", "d.png")
    e.edit(extra["id"], extra["sha256"], {"status": "archived"})
    index = library.Library(e)
    data = index.search("", similar=ref(a))
    assert data["total"] == 2 and data["next"]["offset"] == 1
    second = index.search("", similar=ref(a), cursor=data["next"])
    assert second["next"] is None and second["checked"] == 2
    with pytest.raises(Conflict):
        index.search("", similar=ref(b), cursor=data["next"])
    e.edit(c["id"], c["sha256"], {"starred": True})
    with pytest.raises(Conflict):
        index.search("", similar=ref(a), cursor=data["next"])


def test_manual_associations_roundtrip_and_never_promote_image_contents(e):
    n = e.capture("登山准备", "旅行前查好天气。")[0]
    image = photo(e)
    after = link(e, n, image)
    assert after["body"] == n["body"] and after["sources"] == n["sources"]
    assert after["related_sources"] == {image["id"]: image["sha256"]}
    assert e.store.get(image["id"]) == image
    view = Engine(e.store.root).snapshot()
    assert any(item.get("related_sources") == after["related_sources"] for item in view["notes"])
    [edge] = view["materialEdges"]
    assert edge["source"] == n["id"] and edge["target"] == image["id"]
    assert not view["edges"]  # display-only relations are not semantic retrieval inputs
    [hit] = library.Library(e).search("登山准备")["hits"]
    assert hit["id"] == image["id"] and hit["via"] == "link"
    assert link(e, after, image)["sha256"] == after["sha256"]
    assert not link(e, after, image, "unlink").get("related_sources")
    assert not library.Library(e).search("登山准备")["hits"]
    assert e.store.restore(n["id"], e.store.get(n["id"])["sha256"], e.store.history(n["id"])[0]["id"])[
        "related_sources"
    ]


def test_version_bound_association_and_automatic_picture_visibility(e):
    n = e.capture("红叶山", "红叶山游览需要提前预约。")[0]
    pic = photo(e)
    after = link(e, n, pic)
    with pytest.raises(Conflict):
        link(e, n, pic)
    with TestClient(
        create_app(e.store.root), base_url="http://127.0.0.1:7731", headers={"X-Jarvis": "1"}
    ) as api:

        def answer():
            import json

            data = api.post(
                "/api/ask/stream", json={"query": "红叶山需要预约吗？", "provider": "extract"}
            )
            return json.loads(data.text.splitlines()[-1])["result"]

        assert answer()["citations"][0]["picture"] == ref(pic)
        changed = e.describe_image(pic["id"], pic["sha256"], "caption", "山坡上的帐篷。")
        assert "picture" not in answer()["citations"][0]
        assert not e.snapshot()["materialEdges"]
        assert not library.Library(e).search("红叶山")["hits"]
        with pytest.raises(Conflict):
            link(e, after, pic)
        confirmed = link(e, after, changed)
        assert len(e.snapshot()["materialEdges"]) == 1
        assert answer()["citations"][0]["picture"] == ref(changed)
        e.edit(changed["id"], changed["sha256"], {"status": "archived"})
        assert not e.snapshot()["materialEdges"]
        assert "picture" not in answer()["citations"][0]
        assert not link(e, confirmed, changed, "unlink").get("related_sources")


def test_stale_materials_appear_in_governance_until_reviewed(e):
    note = e.capture("山顶", "集合后拍摄。", scope="摄影")[0]
    pic = photo(e)
    linked = link(e, note, pic)

    def alerts():
        return [item for item in governance.report(e, "摄影")["review"] if item["kind"] == "material"]

    assert not alerts()
    updated = e.describe_image(pic["id"], pic["sha256"], "caption", "远山。")
    assert alerts()[0]["id"] == note["id"]
    with pytest.raises(Conflict):
        link(e, linked, updated, "unlink")
    checked = link(e, linked, updated)
    assert not alerts()
    e.edit(updated["id"], updated["sha256"], {"status": "archived"})
    assert alerts()
    link(e, checked, updated, "unlink")
    assert not alerts()


def test_associations_restrict_types_and_merge_prevents_lost_links(e):
    image = photo(e)
    draft = e.store.create("登山", "未核实。", {"status": "needs-review"}, "01-inbox")
    n = e.capture("清单", "带好帐篷和备用衣物。")[0]
    b = e.capture("准备事项", n["body"])[0]
    for a, target in ((image, image), (draft, image), (b, n)):
        with pytest.raises(Conflict):
            link(e, a, target)
    linked = link(e, b, image)
    with pytest.raises(Conflict):
        inspection.reconcile(
            e, n["id"], b["id"], n["sha256"], linked["sha256"], "merge", "新版", "帐篷。"
        )
    assert not governance.report(e)["history"]


def test_library_routes_are_local_and_read_only_safe(e):
    n = e.capture("山海", "活动现场。")[0]
    image = photo(e)
    for readonly in [True, False]:
        with TestClient(
            create_app(e.store.root, read_only=readonly),
            base_url="http://127.0.0.1:7731",
            headers={"X-Jarvis": "1"},
        ) as api:
            assert (
                api.post("/api/library/search", json={"query": "a.png"}).json()["hits"][0]["id"]
                == image["id"]
            )
            assert (
                api.post(
                    "/api/library/search", json={"query": "", "similar": ref(image), "path": "/tmp"}
                ).status_code
                == 422
            )
            url = "/api/notes/" + n["id"] + "/sources"
            result = api.post(
                url, json={"action": "link", "expected": n["sha256"], "source": ref(image)}
            )
            assert result.status_code == (403 if readonly else 200), result.text
            if not readonly:
                assert (
                    api.post(
                        url, json={"action": "link", "expected": n["sha256"], "source": ref(image)}
                    ).status_code
                    == 409
                )


def test_model_install_verifies_bytes_preserves_existing_and_never_downloads_on_search(e, monkeypatch):
    from io import BytesIO

    target = Path(os.environ["JARVIS_IMAGE_MODEL"])
    calls = []
    data = b"fictional ONNX"
    monkeypatch.setattr(
        image_model,
        "FILES",
        {"onnx/model_quantized.onnx": (len(data), hashlib.sha256(data).hexdigest())},
    )

    def fetch(url, **_):
        calls.append(url)
        return BytesIO(b"wrong")

    monkeypatch.setattr(image_model, "urlopen", fetch)
    assert not library.Library(e).search("未知")["hits"] and not calls
    with pytest.raises(ValueError):
        image_model.install()
    assert len(calls) == 1 and not list(target.rglob("*.onnx"))
    monkeypatch.setattr(image_model, "urlopen", lambda *a, **k: BytesIO(data))
    image_model.install()
    path = target / "onnx/model_quantized.onnx"
    assert path.read_bytes() == data
    path.write_bytes(b"do not touch")
    with pytest.raises(ValueError):
        image_model.install()
    assert path.read_bytes() == b"do not touch"


@pytest.mark.skipif(not os.environ.get("JARVIS_TEST_CLIP"), reason="optional local Chinese-CLIP weights")
def test_real_local_text_to_pixels_retrieval_with_no_ocr_or_captions(e, monkeypatch):
    monkeypatch.setenv("JARVIS_IMAGE_MODEL", os.environ["JARVIS_TEST_CLIP"])
    index = library.Library(e)
    items = [photo(e, name, f"{i}.png") for i, name in enumerate(["apple", "moon", "sea"])]
    assert all("recognition" not in n for n in items)
    assert index.status()["ready"]
    for query, n in zip(["红苹果", "夜晚的月亮", "帆船和沙滩"], items, strict=True):
        result = index.search(query)
        hit = result["hits"][0]
        assert hit["id"] == n["id"] and hit["via"] == "visual" and hit["score"] > 0.38
    assert not index.search("会议纪要")["hits"]
    assert not index.search("集合地点")["hits"]
    assert not index.search("红苹果", visual=False)["hits"]
    assert not index.search("", similar=ref(items[1]))["hits"]
    alt = Image.open(BytesIO(picture("moon")))
    ImageDraw.Draw(alt).ellipse((42, 63, 49, 70), fill="white")
    raw = BytesIO()
    alt.save(raw, format="PNG")
    another = e.ingest("4.png", raw.getvalue())[0]
    [hit] = index.search("", similar=ref(items[1]))["hits"]
    assert hit["via"] == "similar" and hit["id"] == another["id"]
