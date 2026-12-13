"""End-to-end settings contracts with no access to real clients, credentials or network."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from jarvis import api, connections, digest, models
from jarvis.engine import Engine

KEY = "test-key-not-real"
CONFIG = {
    "cloud_enabled": True,
    "cloud_model": "deepseek-flash",
    "local_model": "",
    "local_port": 1234,
    "api_key": KEY,
}
CLIENT = {"client": "workbuddy", "access": "suggest"}


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "notes"
    root.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(models, "_MAC", False)
    monkeypatch.setattr(models, "HTTPSConnection", Mock(side_effect=AssertionError))
    monkeypatch.setattr(models, "_keychain", Mock(side_effect=AssertionError))
    return root


def local(vault, **kwargs):
    return TestClient(
        api.create_app(vault, **kwargs), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    )


@pytest.mark.parametrize("flags", [{"read_only": True}, {"demo": True}])
def test_preview_has_no_access_to_host_settings(vault, monkeypatch, flags):
    deny = Mock(side_effect=AssertionError)
    monkeypatch.setattr(models.Models, "_settings", deny)
    monkeypatch.setattr(connections, "connections", deny)
    monkeypatch.setattr(connections, "connect", deny)
    with local(vault, **flags) as client:
        assert not client.get("/api/workspace").json()["connectionsEnabled"]
        info = client.get("/api/connections?access=suggest")
        assert str(vault) not in info.text and len(info.json()["clients"]) == 4
        assert "daily_brief" in info.json()["dailyPrompt"]
        assert not client.get("/api/models").json()["cloud_enabled"]
        for endpoint, request in (
            ("connections", CLIENT),
            ("models", CONFIG),
            ("models/test", {"provider": "deepseek"}),
        ):
            assert client.post("/api/" + endpoint, json=request).status_code == 403
        assert (
            client.post("/api/ask", json={"query": "test", "allow_cloud": True}).json()["mode"]
            == "empty"
        )
        deny.assert_not_called()


def test_registration_is_scoped_to_server(vault, monkeypatch):
    binary = vault.parent / "jarvis"
    binary.touch(mode=0o700)
    monkeypatch.setattr(api.sys, "executable", str(vault.parent / "python"))
    monkeypatch.setattr(api, "find_spec", lambda name: object())
    monkeypatch.setattr(connections, "_installed", lambda *args: True)
    with local(vault) as client:
        assert client.get("/api/workspace").json()["connectionsEnabled"]
        assert client.get("/api/connections?access=secret").status_code == 422
        assert (
            client.post("/api/connections", json=CLIENT | {"command": "alternative"}).status_code == 422
        )
        assert (
            client.post(
                "/api/connections", json=CLIENT, headers={"origin": "https://example.com"}
            ).status_code
            == 403
        )
        assert not (vault.parent / ".workbuddy").exists()
        info = client.post("/api/connections", json=CLIENT).json()
        assert info["vault"] == str(vault.resolve())
        agent = next(c for c in info["clients"] if c["id"] == CLIENT["client"])
        assert agent["state"] == "configured" and agent["access"] == "suggest"
        assert str(binary) in agent["snippet"]
        assert client.post("/api/connections", json=CLIENT | {"access": "capture"}).status_code == 400


def test_config_and_questions_require_consent_and_never_echo_keys(vault, monkeypatch):
    remote = Mock(return_value="北厅 [1]")
    monkeypatch.setattr(models.Models, "_remote", remote)
    with local(vault) as client:
        for payload in (
            {"local_port": True},
            {"api_key": {"invalid": KEY}},
            {"cloud_enabled": 1},
            {"cloud_model": KEY},
            {"base_url": KEY},
        ):
            result = client.post("/api/models", json=CONFIG | payload)
            assert result.status_code in (400, 422) and KEY not in result.text
        assert client.post("/api/models", json=CONFIG | {"api_key": "a" * 9000}).status_code == 413
        assert client.post("/api/models", json=CONFIG, headers={"X-Jarvis": "0"}).status_code == 403
        assert client.post("/api/models/test", json={"provider": "new"}).status_code == 422
        status = client.post("/api/models", json=CONFIG)
        assert status.json()["has_key"] and KEY not in status.text
        assert KEY not in client.get("/api/models").text and KEY not in client.get("/api/workspace").text
        assert (
            client.post("/api/notes", json={"title": "借阅图书", "body": "图书在北厅借阅。"}).status_code
            == 200
        )
        query = {"query": "借阅图书"}
        assert client.post("/api/ask", json=query).json()["mode"] == "extract"
        assert client.post("/api/ask", json=query | {"allow_cloud": "yes"}).status_code == 422
        remote.assert_not_called()
        assert (
            client.post("/api/ask", json=query | {"allow_cloud": True}).json()["provider"] == "deepseek"
        )
        remote.assert_called_once()
        assert client.post("/api/models/test", json={"provider": "deepseek"}).json()["ok"]
        assert remote.call_args.args[1]["references"] == []
        clear = CONFIG | {"cloud_enabled": False, "clear_key": True, "api_key": ""}
        assert not client.post("/api/models", json=clear).json()["has_key"]


def test_daily_shows_pending_summary_outside_review_queue(vault):
    engine = Engine(vault)
    engine.capture(title="借阅图书", body="图书在北厅借阅。")
    current = digest.brief(engine)
    note = current["entries"][0]
    receipt = digest.save(
        engine,
        "claude",
        current["day"],
        note["scope"],
        "图书借阅在北厅办理。",
        [digest.Reference(id=note["id"], sha256=note["sha256"])],
    )
    with local(vault) as client:
        result = client.get("/api/daily").json()
        assert result["summaries"] == [receipt["id"]]
        assert result["queue"] == [note["id"]]
        assert receipt["id"] in client.get("/api/workspace").json()["waiting"]
