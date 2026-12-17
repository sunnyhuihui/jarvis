"""Exercise stdio boundaries using local clients with no network, account or profile access."""

import json
import sys
import time

import pytest

from jarvis import clients

_FAKE = """
import json
import sys
import time

provider, mode, logfile = sys.argv[1:4]
login = mode != "login"
def emit(**data):
    print(json.dumps(data), flush=True)

def notify(method, **params):
    emit(method=method, params=params)

for raw in sys.stdin:
    event = json.loads(raw)
    method = event["method"]
    params = event.get("params", {})
    result = {}
    if method == "initialize" and mode == "vision":
        result = {"agentCapabilities":{"promptCapabilities":{"image":True}}}
    with open(logfile, "a") as log:
        log.write(json.dumps(event) + "\\n")
    if method == "initialized":
        continue
    if method == "account/read":
        result = {"account": {"email":"hidden"} if login else None}
    if method == "account/login/start":
        login = True
        emit(id=event["id"], result={"userCode":"ABC-1234", "loginId":"pending",
                "verificationUrl":"https://auth.openai.com/codex/device"})
        time.sleep(0.4)
        notify("account/login/completed", loginId="pending", success=True)
        continue
    if method == "model/list":
        result = {"data":[{"model":"hidden", "hidden":True}, {"model":"test",
            "displayName":"Test Model","defaultReasoningEffort":"medium",
            "inputModalities":["text", "image"] if mode == "vision" else ["text"],
            "supportedReasoningEfforts":[{"reasoningEffort":"medium"},{"reasoningEffort":"ultra"}]}]}
    if method == "thread/start":
        result = {"thread":{"id":"uid"}, "model":"test"}
    if method == "mcpServerStatus/list":
        result = {"data":[{"tools":{"tool":{}} if mode == "tools" else {}}]}
    if method == "turn/start":
        emit(id=event["id"], result={"turn":{"status":"inProgress"}})
        notify("item/started", item={"type":"userMessage","content":params["input"]}, threadId="uid")
        for delta in ("回答","[1]"):
            notify("item/agentMessage/delta", delta=delta, threadId="uid")
        notify("turn/completed", threadId="uid", turn={"status":"completed"})
        continue
    if method == "authenticate":
        assert not login
        login = True
    if method == "session/new":
        if not login:
            emit(id=event["id"],error={"code":-32000,"data":{"category":"auth"},"message":"sensitive details"})
            continue
        result = {"sessionId":"uid","models":{"availableModels":[{"modelId":"test"}],
                                               "currentModelId":"test"}}
    if method == "session/prompt":
        if mode == "error":
            emit(id=event["id"],error={"code":-32011,"message":"sensitive details"})
            continue
        for kind, delta in (("agent_thought_chunk","private"),("agent_message_chunk","答"),
                            ("agent_message_chunk","[1]")):
            notify("session/update", sessionId="uid",
                   update={"sessionUpdate":kind,"content":{"type":"text","text":delta}})
        result = {"stopReason":"end_turn"}
    emit(id=event["id"], result=result)
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    script = tmp_path / "fake.py"
    script.write_text(_FAKE)
    log = tmp_path / "requests.log"
    monkeypatch.setattr(clients.Path, "home", lambda: tmp_path)

    def install(mode="normal"):
        def command(provider):
            return [sys.executable, str(script), provider, mode, str(log)]

        monkeypatch.setattr(clients, "_command", command)
        return clients.Clients(), log

    return install


def wait_for(client, provider, condition):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        row = client.status()[provider]
        if condition(row):
            return row
        time.sleep(0.01)
    pytest.fail("status did not change")


@pytest.mark.parametrize("provider", ["codex", "workbuddy"])
def test_real_pipes_status_and_chunks(fake, provider):
    client, log = fake()
    assert not client.status()[provider]["checked"]
    assert not log.exists()
    row = client.status(refresh=True, provider=provider)[provider]
    assert row["models"] == ["test"] and row["authorized"] and "hidden" not in str(row)
    assert list(client.stream(provider, "test", "只用摘录", {"question": "测试"})) == [
        "回答" if provider == "codex" else "答",
        "[1]",
    ]
    with pytest.raises(clients.ClientError):
        list(client.stream(provider, "--invalid", "system", {}))
    with pytest.raises(clients.ClientError):
        list(client.stream(provider, "not-listed", "system", {"question": "do-not-send"}))
    assert "do-not-send" not in log.read_text()
    client.login(provider)
    assert wait_for(client, provider, lambda row: not row["pending"])["authorized"]
    assert "account/login/start" not in log.read_text()
    assert "authenticate" not in log.read_text()


def test_device_code_cancel_and_clear(fake):
    client, _ = fake("login")
    client.login("codex")
    assert wait_for(client, "codex", lambda row: row["code"])["code"] == "ABC-1234"
    assert not client.cancel("codex")["url"]
    client.login("codex")
    row = wait_for(client, "codex", lambda row: not row["pending"])
    assert row["authorized"] and row["models"] == ["test"]
    assert not row["code"] and not row["url"]
    assert row["defaults"]["test"] == "medium"


def test_codex_advertised_reasoning_sent_to_turn_only(fake):
    client, log = fake()
    status = client.status(refresh=True, provider="codex")["codex"]
    assert status["labels"] == {"test": "Test Model"}
    assert status["efforts"] == {"test": ["medium", "ultra"]}
    assert status["defaults"] == {"test": "medium"}
    list(client.stream("codex", "test", "system", {"question": "hello"}, effort="ultra"))
    with pytest.raises(clients.ClientError, match="思考等级"):
        list(client.stream("codex", "test", "system", {"question": "private"}, effort="high"))
    assert "private" not in log.read_text()
    turns = [e for e in map(json.loads, log.read_text().splitlines()) if e["method"] == "turn/start"]
    assert len(turns) == 1 and turns[0]["params"]["effort"] == "ultra"


def test_workbuddy_login_only_if_required(fake):
    client, log = fake("login")
    client.login("workbuddy")
    assert wait_for(client, "workbuddy", lambda row: not row["pending"])["authorized"]
    events = [json.loads(line) for line in log.read_text().splitlines()]
    assert [e["params"] for e in events if e["method"] == "authenticate"] == [{"methodId": "internal"}]


def test_refuse_tools_and_hide_client_errors(fake):
    client, log = fake("tools")
    with pytest.raises(clients.ClientError, match="工具"):
        list(client.stream("codex", "test", "system", {}))
    assert "turn/start" not in log.read_text()
    client, _ = fake("error")
    with pytest.raises(clients.ClientError) as exc:
        list(client.stream("workbuddy", "test", "system", {}))
    assert "sensitive details" not in str(exc.value)


def test_disable_each_configured_mcp(tmp_path, monkeypatch):
    monkeypatch.setattr(clients.Path, "home", lambda: tmp_path)
    config = tmp_path / ".codex/config.toml"
    config.parent.mkdir()
    config.write_text(
        '[mcp_servers.foo]\n[mcp_servers.foo.env]\nVALUE="hidden"\n[mcp_servers."log-mcp"]'
    )
    assert clients._disable_mcp() == [
        "-c",
        "mcp_servers.foo.enabled=false",
        "-c",
        "mcp_servers.log-mcp.enabled=false",
    ]


@pytest.mark.parametrize("provider", ["codex", "workbuddy"])
def test_vision_requires_live_opt_in_and_uses_the_native_protocol(fake, provider):
    client, log = fake()
    assert not client.status(refresh=True, provider=provider)[provider]["vision"]
    with pytest.raises(clients.ClientError, match="图像"):
        list(client.stream(provider, "test", "policy", {"question": "not-sent"}, images=[b"123"]))
    assert "not-sent" not in log.read_text() and "MTIz" not in log.read_text()
    client, log = fake("vision")
    assert client.status(refresh=True, provider=provider)[provider]["vision"] == ["test"]
    list(client.stream(provider, "test", "policy", {"question": "test"}, images=[b"123"]))
    frames = [json.loads(line) for line in log.read_text().splitlines()]
    if provider == "codex":
        turn = next(e for e in frames if e["method"] == "turn/start")
        assert turn["params"]["input"][1] == {"type": "image", "url": "data:image/jpeg;base64,MTIz"}
    else:
        turn = next(e for e in frames if e["method"] == "session/prompt")
        assert turn["params"]["prompt"][1] == {"type": "image", "mimeType": "image/jpeg", "data": "MTIz"}


def test_codex_can_echo_large_picture_in_user_message(fake):
    client, _ = fake("vision")
    answer = client.stream("codex", "test", "policy", {"question": "test"}, images=[b"x" * 850_000])
    assert "".join(answer) == "回答[1]"
