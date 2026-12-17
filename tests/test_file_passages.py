"""References remain verbatim, distinct and traceable after a multi-file answer."""

import json
from uuid import uuid4

from jarvis import chat_files
from jarvis.clients import Clients
from jarvis.models import _prompt


def file(body, kind="text"):
    return chat_files.Attachment(
        uuid4().hex,
        "private-" + kind,
        body.encode(),
        {"body": body, "mime": "text/plain", "recognition": kind},
    )


def test_spread_out_pdf_evidence_stable_file_numbers_and_locations():
    a = file(
        "## 第 1 页\n\n🌃 集合时间：18:30\n"
        + "页首内容。" * 450
        + "\n\n## 第 2 页\n\n"
        + "无关附录。" * 450
        + "\n\n## 第 3 页\n\n返程地点：西门",
        "pdf",
    )
    b = file("集合时间：19:30\n返程地点：西门")
    result = chat_files.evidence([a, b], "集合时间和返程地点有什么变化？", [], vision=False)
    refs = result["citations"]
    assert [r["id"] for r in refs[:2]] == [a.id, b.id]
    first = [r for r in refs if r["id"] == a.id]
    assert len(first) == 2 and all(r["file_number"] == 1 for r in first)
    assert any("第 1 页" in r["file_location"] and "18:30" in r["excerpt"] for r in first)
    assert any("第 3 页" in r["file_location"] and "西门" in r["excerpt"] for r in first)
    for r in first:
        assert a.document["body"][r["offset"] :][: len(r["excerpt"])] == r["excerpt"]
        assert r["truncated"]
    fields = {f["name"]: f for f in result["comparison"]}
    assert fields["集合时间"]["different"] and not fields["返程地点"]["different"]
    assert {item["value"] for item in fields["集合时间"]["items"]} == {"18:30", "19:30"}
    for f in fields.values():
        for entry in f["items"]:
            assert entry["value"] in refs[entry["ref"] - 1]["excerpt"]
    data = _prompt("行程", refs)
    assert [r["file_number"] for r in data["references"]] == [1, 2, 1]
    assert "private-" not in str(data) and a.id not in str(data) and "sha256" not in str(data)


def test_budget_stable_across_six_long_files_and_emoji_offsets():
    items = [
        file("🌠" * 1600 + f"集合时间：{i} 点\n" + "天气晴朗。" * 1800 + "\n返程地点：北站\n")
        for i in range(6)
    ]
    data = chat_files.evidence(items, "集合时间和返程地点", [], vision=False)
    refs = data["citations"]
    assert len(refs) == 12 and sum(len(r["excerpt"]) for r in refs) <= 9000
    assert [r["file_number"] for r in refs[:6]] == list(range(1, 7))
    for item in items:
        a, b = sorted([r for r in refs if r["id"] == item.id], key=lambda r: r["offset"])
        assert "集合时间" in a["excerpt"] and "返程地点" in b["excerpt"]
        assert a["offset"] + len(a["excerpt"]) <= b["offset"]
        assert item.document["body"][a["offset"] :].startswith(a["excerpt"])
    # A clipped line must not become a complete field.
    assert not any(row["name"] == "集合时间" for row in data.get("comparison", []))


def test_locations_transcript_repeated_text_and_untimed_content():
    voice = file("[00:10–00:21] 星座辨认\n\n[01:30–01:45] 集合在西门。", "voice")
    data = chat_files.evidence([voice, file("线路 A\n线路 B")], "行程", [], vision=False)
    stamps, lines = data["citations"]
    assert "00:10" in stamps["file_location"] and "01:45" in stamps["file_location"]
    assert "1" in lines["file_location"] and "2" in lines["file_location"]
    assert not data.get("comparison")


def test_multifile_remote_preview_is_bound_and_history_preserves_extra_excerpts(tmp_path, monkeypatch):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from jarvis.api import create_app

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    calls = []

    def fake(self, provider, model, system, data, **kw):
        calls.append((system, data))
        yield "出发时间有调整 [1][2]，返程到西门 [3]。"

    monkeypatch.setattr(Clients, "stream", fake)
    root = tmp_path / "vault"
    root.mkdir()
    with TestClient(create_app(root), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}) as api:
        ids = [
            api.post(
                "/api/chat/files", params={"filename": f"private-{i}.txt"}, content=text.encode()
            ).json()["id"]
            for i, text in enumerate(
                [
                    "集合时间：18:30\n" + "天气晴朗。\n" * 1000 + "返程地点：西门",
                    "集合时间：19:30\n返程地点：西门",
                ]
            )
        ]
        args = {
            "query": "集合时间和返程地点",
            "files": ids,
            "save": True,
            "provider": "codex",
            "model": "test",
            "allow_files": True,
            "allow_cloud": True,
        }
        preview = api.post("/api/chat/preview", json=args).json()
        assert len(preview["citations"]) == 3 and not calls
        result = api.post("/api/ask/stream", json={**args, "preview_token": preview["token"]})
        turn = json.loads(result.text.splitlines()[-1])
        assert "file_number" in calls[0][0] and "private-" not in str(calls[0][1])
        assert [r["excerpt"] for r in calls[0][1]["references"]] == [
            r["excerpt"] for r in preview["citations"]
        ]
        assert turn["result"]["mode"] == "model" and turn["result"]["cited"] == [1, 2, 3]
        saved = api.get("/api/conversations/" + turn["conversation"]).json()["turns"][0]["result"]
        assert saved["citations"] == preview["citations"] and saved["comparison"]


def test_sampling_unfocused_comparison_covers_changes_at_end_and_points_to_exact_line():
    a = file("序章 🚆\n" + "背景。\n" * 2500 + "路线：步行\n日期：周一\n")
    b = file("说明\n" + "背景。\n" * 1800 + "路线：骑行\n日期：周一\n")
    answer = chat_files.evidence([a, b], "逐项对比", [], vision=False)
    refs = answer["citations"]
    assert len(refs) == 6 and sum(len(r["excerpt"]) for r in refs) <= 4800
    route, day = answer["comparison"]
    assert route["different"] and not day["different"]
    for item in route["items"]:
        cited = refs[item["ref"] - 1]
        text = [a, b][cited["file_number"] - 1].document["body"]
        assert text[item["offset"] :].startswith(item["quote"])
        assert item["quote"] == "路线：" + item["value"] and item["quote"] in cited["excerpt"]


def test_one_match_uses_remaining_context_without_crossing_pdf_or_code_fences():
    pdf = file(
        "## 第 1 页\n\n"
        + "无。" * 1800
        + "\n\n## 第 2 页\n\n"
        + "页内段落。" * 220
        + "\n车辆安排：乘地铁\n"
        + "页内段落。" * 280,
        "pdf",
    )
    ref = chat_files.evidence([pdf], "车辆安排", [], vision=False)["citations"][0]
    assert ref["file_location"] == "第 2 页" and 2000 < len(ref["excerpt"]) <= 2400
    a = file(
        "示例\n"
        + chr(96) * 3
        + "py\n"
        + "pass\n" * 450
        + "集合时间：不是日程\n"
        + "pass\n" * 450
        + chr(96) * 3
    )
    b = file("集合时间：19:30\n")
    assert not chat_files.evidence([a, b], "集合时间", [], vision=False).get("comparison")


def test_ambiguous_fields_and_partial_lines_do_not_become_single_claims():
    a = file("地址：一号入口\n地址：二号入口\nhttps://example.org\n11:20 到达\n天气：晴")
    b = file("地址：三号入口\nhttps://example.com\n11:50 到达\n天气：雨")
    data = chat_files.evidence([a, b], "比较", [], vision=False)
    assert [r["name"] for r in data["comparison"]] == ["天气"]
