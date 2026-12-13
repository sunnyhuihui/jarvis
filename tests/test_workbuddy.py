"""Compatibility checks for WorkBuddy Lite's ACP service mode."""

import io
import json
import sys
import time
from types import SimpleNamespace

import pytest

from jarvis import clients


def _rpc(*frames, banner=b""):
    stdout = banner + b"".join(json.dumps(frame).encode() + b"\n" for frame in frames)
    return clients._RPC(SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(stdout)), "/tmp")


def test_workbuddy_uses_private_server_and_ignores_startup_banner(monkeypatch):
    monkeypatch.setattr(clients.Path, "is_file", lambda self: True)
    monkeypatch.setattr(clients.shutil, "which", lambda *args, **kwargs: "/bin/node")
    command = clients._command("workbuddy")
    assert "--serve" in command and "--acp" in command
    for option, value in (
        ("--host", "127.0.0.1"),
        ("--port", "0"),
        ("--auth", "password"),
        ("--acp-transport", "stdio"),
        ("--tools", ""),
    ):
        assert command[command.index(option) + 1] == value

    rpc = _rpc(
        {"id": 1, "result": {"protocolVersion": 1}},
        {"id": 2, "result": {"sessionId": "ok", "models": {"availableModels": []}}},
        banner=b"\n WorkBuddy HTTP Server\n Password secret\n\n",
    )
    clients._workbuddy_init(rpc)
    assert clients._discover(rpc, "workbuddy")[1]["sessionId"] == "ok"
    assert b"secret" not in rpc.process.stdin.getvalue()


@pytest.mark.parametrize(
    "method,host",
    [
        ("internal", "www.workbuddy.cn"),
        ("external", "www.codebuddy.ai"),
        ("iOA", "login.codebuddy.cn"),
        ("iOA", "copilot.tencent.com"),
    ],
)
def test_workbuddy_auth_link_progress_and_acknowledgment(method, host):
    url = f"https://{host}/auth?state=example"
    rpc = _rpc(
        {"method": "_codebuddy.ai/authUrl", "params": {"authUrl": url}},
        {"id": 1, "result": {"_meta": {"private": "hidden"}}},
    )
    statuses = []
    clients._workbuddy_login(rpc, method, lambda *args, **status: statuses.append(status))
    assert [s.get("url") for s in statuses] == [None, url, ""]
    assert "hidden" not in str(statuses)


@pytest.mark.parametrize(
    "url", ["http://workbuddy.cn/", "https://workbuddy.cn@attacker.test/", "https://codebuddy.cn.fake/"]
)
def test_workbuddy_never_offers_untrusted_auth_links(url):
    rpc = _rpc({"method": "_codebuddy.ai/authUrl", "params": {"authUrl": url}})
    statuses = []
    with pytest.raises(clients.ClientError, match="授权链接无效"):
        clients._workbuddy_login(rpc, "iOA", lambda *args, **status: statuses.append(status))
    assert url not in str(statuses)


def test_workbuddy_model_effort_is_set_for_only_this_session():
    session = {
        "sessionId": "session",
        "configOptions": [{"id": "thought_level", "currentValue": "low"}],
        "models": {
            "currentModelId": "example-model",
            "availableModels": [
                {
                    "modelId": "example-model",
                    "name": "Sample Model",
                    "_meta": {
                        "effortOptions": [{"value": "low"}, {"value": "high"}],
                    },
                },
                {"modelId": "other", "name": "Other"},
            ],
        },
    }
    options = clients._workbuddy_options(["example-model", "other"], session)
    assert options["efforts"] == {"example-model": ["low", "high"]}
    assert options["defaults"] == {"example-model": "low"}
    assert options["labels"]["example-model"] == "Sample Model"
    rpc = _rpc(
        {"id": 1, "result": {"configOptions": [{"id": "thought_level", "currentValue": "high"}]}},
        {"id": 2, "result": {"stopReason": "end_turn"}},
    )
    list(clients._workbuddy_answer(rpc, session, "example-model", "test", "high"))
    calls = [json.loads(line) for line in rpc.process.stdin.getvalue().splitlines()]
    assert calls[0]["method"] == "session/set_config_option"
    assert calls[0]["params"] == {"sessionId": "session", "configId": "thought_level", "value": "high"}
    assert calls[1]["method"] == "session/prompt"


# A desktop session with model metadata but no access is the state seen in
# WorkBuddy Lite 5.13. The mock persists only whether a fake login completed.
_FAKE = r"""
import json, os, pathlib, sys
home = pathlib.Path.home()
root = pathlib.Path(sys.argv[1])
profile = pathlib.Path(os.environ["CODEBUDDY_CONFIG_DIR"])
assert profile == pathlib.Path(os.environ["WORKBUDDY_CONFIG_DIR"])
assert profile.parent.resolve() == pathlib.Path.cwd()
assert os.environ["CODEBUDDY_GATEWAY_PASSWORD"]
logged = home == root or (home / "fake-login").exists()
allowed = home != root and not (root / "expired").exists()
if logged:
    log = profile / "logs" / "today" / (pathlib.Path.cwd().name + "__mock.log")
    log.parent.mkdir(parents=True)
    log.write_text("hasSession=true hasAccessToken=" + str(allowed).lower())
for line in sys.stdin:
    event = json.loads(line)
    method = event["method"]
    result = {}
    if method == "authenticate":
        assert home == root / "Library/Application Support/Jarvis/workbuddy"
        with (root / "calls").open("a") as out:
            print(event["params"]["methodId"], file=out)
        (home / "fake-login").touch()
        (root / "expired").unlink(missing_ok=True)
        logged = True
    if (method == "session/new" and not logged) or (
            method == "session/prompt" and (root / "rejected").exists()):
        print(json.dumps({"id":event["id"],"error":{"code":-32000,"data":{"category":"auth"}}}),flush=True)
        continue
    if method == "session/new":
        result = {"sessionId":"s","models":{"currentModelId":"m","availableModels":[{"modelId":"m"}]}}
    if method == "session/prompt":
        print(json.dumps({"method":"session/update","params":{"sessionId":"s","update":{
            "sessionUpdate":"agent_message_chunk","content":{"type":"text","text":"ok"}}}}),flush=True)
        result = {"stopReason":"end_turn"}
    print(json.dumps({"id":event["id"],"result":result}), flush=True)
"""


def _finish(client):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        row = client.status()["workbuddy"]
        if not row["pending"]:
            return row
        time.sleep(0.01)
    pytest.fail("WorkBuddy login stuck")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    script = tmp_path / "mock.py"
    script.write_text(_FAKE)
    monkeypatch.setattr(
        clients, "_command", lambda _: [sys.executable, str(script), str(tmp_path), "--serve"]
    )
    return clients.Clients()


def test_metadata_is_not_authorization_and_explicit_login_is_isolated(app, tmp_path):
    profile = clients._workbuddy_home()
    row = app.status(True, "workbuddy")["workbuddy"]
    assert row["checked"] and row["can_prompt"] is False
    assert not row["authorized"] and not row["independent"] and not row["models"]
    assert not profile.exists()
    assert not (tmp_path / "calls").exists()
    app.login("workbuddy", "iOA")
    row = _finish(app)
    assert row["independent"] and row["authorized"] and row["can_prompt"] is None
    assert profile.stat().st_mode & 0o777 == 0o700
    restarted = clients.Clients()
    assert restarted.status(True, "workbuddy")["workbuddy"]["models"] == ["m"]
    assert list(restarted.stream("workbuddy", "m", "system", {})) == ["ok"]
    assert restarted.status()["workbuddy"]["can_prompt"] is True
    (tmp_path / "expired").touch()
    assert not restarted.status(True, "workbuddy")["workbuddy"]["authorized"]
    restarted.login("workbuddy", "internal")
    assert _finish(restarted)["authorized"]
    assert (tmp_path / "calls").read_text().splitlines() == ["iOA", "internal"]


def test_rejected_prompt_clears_catalog_and_retry_requires_click(app, tmp_path):
    app.login("workbuddy", "internal")
    assert _finish(app)["authorized"]
    (tmp_path / "rejected").touch()
    with pytest.raises(clients.ClientError, match="为 Jarvis 授权"):
        list(app.stream("workbuddy", "m", "system", {}))
    row = app.status()["workbuddy"]
    assert not row["authorized"] and not row["models"] and row["can_prompt"] is False
    assert not app.status(True, "workbuddy")["workbuddy"]["authorized"]
    assert (tmp_path / "calls").read_text().splitlines() == ["internal"]
    app.login("workbuddy", "external")
    assert _finish(app)["authorized"]
    assert (tmp_path / "calls").read_text().splitlines() == ["internal", "external"]


def test_refuses_redirected_profile(app, tmp_path):
    home = clients._workbuddy_home()
    home.parent.mkdir(parents=True)
    home.symlink_to(tmp_path)
    app.login("workbuddy")
    assert not _finish(app)["authorized"]
    assert not (tmp_path / "calls").exists()
