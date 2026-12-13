"""Round-trip streamed answers, source versions, and vault-private conversation controls."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jarvis.api import create_app
from jarvis.clients import Clients
from jarvis.engine import Engine
from jarvis.models import Models


def local(path, **options):
    return TestClient(
        create_app(path, **options), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    )


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    root = tmp_path / "vault"
    Engine(root).capture(title="Atlas 项目", body="Atlas 是搜索引擎。\n发布周期为两周。")
    return root


def ask(client, question="Atlas 是什么？", **fields):
    response = client.post("/api/ask/stream", json={"query": question, "save": True, **fields})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.iter_lines()]


def test_history_survives_restart_and_preserves_original_evidence(vault):
    with local(vault) as api:
        sources, done = ask(api)
        assert sources["type"] == "sources" and done["type"] == "done"
        uid = done["conversation"]
        note = sources["citations"][0]
        path = "/api/conversations/" + uid
        assert api.patch(path, json={"title": "  发布计划 "}).is_success

    with local(vault) as api:
        (row,) = api.get("/api/conversations").json()
        assert row["title"] == "发布计划" and row["count"] == 1
        _, follow = ask(api, "那它的发布周期呢？", conversation=uid, count=1)
        assert "两周" in follow["result"]["answer"]
        assert (
            api.post(
                "/api/ask/stream",
                json={"query": "并发追问", "conversation": uid, "save": True, "count": 1},
            ).status_code
            == 409
        )
        assert api.delete(path + "?count=1").status_code == 409
        ref = done["result"]["citations"][0]
        assert api.patch(
            "/api/notes/" + note["id"], json={"expected": ref["sha256"], "status": "archived"}
        ).is_success
        _, after = ask(api, conversation=uid, count=2)
        assert after["result"]["mode"] == "empty"
        turns = api.get(path).json()["turns"]
        assert len(turns) == 3 and turns[0]["result"] == done["result"]
        assert api.delete(path + "?count=3").is_success
        assert api.get(path).status_code == 404 and api.get("/api/conversations").json() == []


def test_history_limits_and_isolation(vault):
    with local(vault) as api:
        _, done = ask(api, "password=pretendsecret")
        assert "notice" in done and not api.get("/api/conversations").json()
        _, done = ask(api, save=False)
        assert "conversation" not in done
        uid = ask(api)[-1]["conversation"]
        assert api.patch("/api/conversations/" + uid, json={"title": " "}).status_code == 422
        assert (
            api.post("/api/ask/stream", json={"query": "Atlas", "provider": "codex"}).status_code == 403
        )
    with local(vault.parent / "other") as api:
        assert api.get("/api/conversations").json() == []
        assert api.get("/api/conversations/" + uid).status_code == 404


@pytest.mark.parametrize("mode", ["demo", "read_only"])
def test_temporary_mode_never_loads_private_clients_settings_or_history(vault, mode, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("private state")

    monkeypatch.setattr(Clients, "__init__", forbidden)
    monkeypatch.setattr(Models, "status", forbidden)
    with local(vault, **{mode: True}) as api:
        assert ask(api)[-1]["result"]["mode"] == "extract"
        assert api.get("/api/models/clients").json() == {}
        assert api.get("/api/conversations").json() == []
        assert (
            api.post("/api/models/clients", json={"action": "login", "provider": "codex"}).status_code
            == 403
        )
        assert (
            api.post(
                "/api/ask/stream", json={"query": "Atlas", "provider": "codex", "allow_cloud": True}
            ).status_code
            == 403
        )
    assert not list(vault.parent.rglob("*.sqlite3"))


def test_stream_persists_final_validated_answer_only(vault, monkeypatch):
    def mock_client(self, provider, model, system, data):
        assert provider == "codex" and model == "test"
        assert data["references"] and "title" not in data["references"][0]
        yield "虚构内容"
        yield "[9]"

    monkeypatch.setattr(Clients, "stream", mock_client)
    with local(vault) as api:
        records = ask(api, provider="codex", model="test", allow_cloud=True)
        assert [e["type"] for e in records] == ["sources", "delta", "delta", "done"]
        done = records[-1]
        assert done["result"]["mode"] == "extract" and "引用" in done["result"]["warning"]
        assert "虚构内容" not in api.get("/api/conversations/" + done["conversation"]).text


def test_vault_inventory_is_local_and_general_chat_reaches_selected_provider(vault, monkeypatch):
    calls = []

    def fake(self, provider, model, system, data, *, effort):
        calls.append((provider, model, effort, data))
        yield "5"

    monkeypatch.setattr(Clients, "stream", fake)
    opts = {
        "provider": "codex",
        "model": "test",
        "effort": "ultra",
        "allow_cloud": True,
        "allow_general": True,
    }
    with local(vault) as api:
        q = "我本地有多少条知识文档"
        direct = ask(api, q, **opts)[-1]["result"]
        assert direct["mode"] == "overview" and "1 条" in direct["answer"]
        assert api.post("/api/ask", json={"query": q}).json()["answer"] == direct["answer"]
        assert not calls
        done = ask(api, "2+3=?", **opts)[-1]
        assert calls == [("codex", "test", "ultra", {"question": "2+3=?", "references": []})]
        result = api.get("/api/conversations/" + done["conversation"]).json()["turns"][0]["result"]
        assert result["mode"] == "general" and result["effort"] == "ultra" and not result["citations"]
        invalid = api.post("/api/ask/stream", json={**opts, "query": "2+3=?", "effort": "not valid"})
        assert invalid.status_code == 422
