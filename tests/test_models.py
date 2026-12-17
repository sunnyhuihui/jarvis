"""No test should require a real model, a private vault, or access to macOS Keychain."""

import json
import subprocess
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest

from jarvis import models

KEY = "test-key-000123"
QUERY = "默认编辑器"
NOTE = {
    "id": "internal-id",
    "title": "资料标题",
    "body": "默认编辑器：Zed\n其他私有内容",
    "path": "private/editor.md",
    "status": "active",
    "type": "knowledge",
}
OPTIONS = {
    "cloud_model": "deepseek-flash",
    "cloud_enabled": True,
    "local_model": "local-qwen",
    "local_port": 1234,
    "api_key": KEY,
}


def response(content, **extra):
    return json.dumps({"choices": [{"message": {"content": content, **extra}}]}).encode()


@pytest.fixture
def router(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(models, "_MAC", False)
    root = tmp_path / "vault"
    root.mkdir()
    return models.Models(root)


@pytest.fixture(autouse=True)
def remote(monkeypatch):
    connection = Mock()
    reply = connection.return_value.getresponse.return_value
    reply.status = 200
    reply.read.return_value = response("云端 Zed [1]")
    monkeypatch.setattr(models, "HTTPSConnection", connection)
    return connection


@pytest.fixture(autouse=True)
def local(monkeypatch):
    chat = Mock(return_value="本机 Zed [1]")
    monkeypatch.setattr(models.assistant, "chat_json", chat)
    return chat


def test_default_extract_and_cli_local_model(router, remote, local):
    assert not router.status()["has_key"]
    assert not router.path.exists()
    assert router.ask([NOTE], QUERY)["mode"] == "extract"
    local.assert_not_called()
    legacy = models.Models(router.root, "qwen", 5678)
    result = legacy.ask([NOTE], QUERY)
    assert result["model"] == "qwen" and result["provider"] == "local"
    assert local.call_args.args[-2:] == ("qwen", 5678)
    remote.assert_not_called()


def test_remote_requires_saved_opt_in_per_request_consent_and_direct_evidence(router, remote, local):
    status = router.configure(**(OPTIONS | {"cloud_enabled": False}))
    assert status["has_key"] and not status["cloud_enabled"]
    assert router.ask([NOTE], QUERY)["provider"] == "local"
    router.configure(**(OPTIONS | {"api_key": ""}))
    assert router.ask([NOTE], QUERY, allow_cloud=False)["provider"] == "local"
    assert router.ask([], QUERY)["mode"] == "empty"
    remote.assert_not_called()
    assert local.call_count == 2

    result = router.ask([NOTE], QUERY, allow_cloud=True)
    assert result["mode"] == "model" and result["provider"] == "deepseek"
    assert result["model"] == "deepseek-flash" and result["answer"] == "云端 Zed [1]"
    assert KEY not in repr(result)
    remote.assert_called_once_with("api.deepseek.com", timeout=25)
    method, path, body, headers = remote.return_value.request.call_args.args
    assert (method, path) == ("POST", "/chat/completions")
    assert headers["Authorization"] == "Bearer " + KEY and KEY not in body
    payload = json.loads(body)
    assert payload["thinking"] == {"type": "disabled"}
    assert not payload["stream"] and "tools" not in payload
    assert json.loads(payload["messages"][-1]["content"]) == {
        "question": QUERY,
        "references": [{"number": 1, "excerpt": "默认编辑器：Zed"}],
    }
    remote.return_value.close.assert_called_once()


def test_only_non_secret_settings_persist_outside_vault(router):
    status = router.configure(**OPTIONS)
    assert status["key_storage"] == "session" and KEY not in repr(status)
    assert not list(router.root.iterdir())
    assert KEY not in router.path.read_text() and str(router.root) not in router.path.read_text()
    assert router.path.stat().st_mode & 0o077 == 0
    assert not models.Models(router.root / "other").status()["has_key"]
    restarted = models.Models(router.root)
    assert not restarted.status()["cloud_enabled"] and not restarted.status()["has_key"]
    fallback = restarted.ask([NOTE], QUERY)
    assert fallback["provider"] == "local" and "密钥" in fallback["warning"]
    cleared = router.configure(**(OPTIONS | {"cloud_enabled": False, "api_key": "", "clear_key": True}))
    assert not cleared["has_key"] and not router.test("deepseek")["ok"]


def test_connection_probes_never_send_notes_or_echo_service_content(router, remote, local):
    assert not router.test("deepseek")["ok"] and not router.test("local")["ok"]
    remote.assert_not_called()
    local.assert_not_called()
    router.configure(**OPTIONS)
    assert router.test("deepseek") == {"ok": True, "message": "模型连接成功"}
    payload = json.loads(remote.return_value.request.call_args.args[2])
    assert json.loads(payload["messages"][-1]["content"]) == {"question": "只回复 OK", "references": []}
    assert router.test("local")["ok"] and local.call_args.args[1] == {}


@pytest.mark.parametrize(
    ("status", "body", "warning"),
    [
        (301, KEY.encode(), "服务"),
        (401, KEY.encode(), "验证"),
        (402, KEY.encode(), "余额"),
        (429, KEY.encode(), "频繁"),
        (200, response("无依据"), "引用"),
        (200, response("错误 [2]"), "引用"),
        (200, response("伪造 [1]", tool_calls=["fake"]), "响应"),
        (200, response("内容 [1]" * 30000), "响应"),
        (200, response(KEY + " [1]"), "敏感"),
    ],
)
def test_cloud_failure_falls_back_without_redirects_or_secret_leaks(
    router, remote, status, body, warning
):
    router.configure(**OPTIONS)
    reply = remote.return_value.getresponse.return_value
    reply.status = status
    reply.read.return_value = body
    result = router.ask([NOTE], QUERY)
    assert result["provider"] == "local" and result["answer"] == "本机 Zed [1]"
    assert warning in result["warning"] and KEY not in repr(result)
    remote.return_value.request.assert_called_once()
    remote.return_value.close.assert_called_once()


def test_failed_models_fall_back_to_extract(router, remote, local):
    router.configure(**OPTIONS)
    remote.return_value.getresponse.side_effect = TimeoutError(KEY)
    local.side_effect = OSError(KEY)
    result = router.ask([NOTE], QUERY)
    assert result["mode"] == "extract" and result["answer"] == "[1] 默认编辑器：Zed"
    assert all(word in result["warning"] for word in ("DeepSeek", "超时", "本机", "原文"))
    assert KEY not in repr(result) and KEY not in repr(router.test("deepseek"))


def test_suspected_secret_in_evidence_is_not_sent_to_cloud(router, remote):
    router.configure(**OPTIONS)
    result = router.ask([NOTE | {"body": "默认编辑器：Zed 密钥=sample123"}], QUERY)
    assert result["provider"] == "local" and "跳过云端" in result["warning"]
    remote.assert_not_called()


@pytest.mark.parametrize(
    "bad",
    [
        {"api_key": ""},
        {"api_key": "not\na key"},
        {"api_key": 123},
        {"cloud_enabled": "yes"},
        {"cloud_model": "other"},
        {"clear_key": True},
        {"local_model": None},
        {"local_model": "x" + KEY},
        {"local_port": False},
        {"local_port": 0},
        {"local_port": 65536},
    ],
)
def test_invalid_configuration_never_saved_or_echoed(router, bad):
    with pytest.raises(ValueError) as exc:
        router.configure(**(OPTIONS | bad))
    assert KEY not in str(exc.value)
    assert not router.path.exists()


def test_malformed_or_misplaced_settings_fail_closed(router, remote):
    router.configure(**OPTIONS)
    router.path.write_text('{"cloud_enabled":true}')
    assert router.status()["warning"] and router.ask([NOTE], QUERY)["mode"] == "extract"
    home_vault = models.Models(Path.home())
    with pytest.raises(ValueError):
        home_vault.configure(**OPTIONS)
    remote.assert_not_called()


def test_keychain_uses_stdin_only_and_is_scoped_to_vault(router, monkeypatch):
    monkeypatch.setattr(models, "_MAC", True)
    item = b""

    def security(args, *, input, **kwargs):
        nonlocal item
        assert args[0] == "/usr/bin/security" and kwargs["stderr"] == subprocess.DEVNULL
        assert KEY not in repr(args) and KEY.encode().hex() not in repr(args)
        if args[1] == "-i":
            assert router.account in input.decode()
            item = bytes.fromhex(input.decode().split(" -X ")[-1])
        elif args[1] == "delete-generic-password":
            item = b""
        else:
            assert args[1] == "find-generic-password" and router.account in args
        return subprocess.CompletedProcess(args, 0, stdout=item + b"\n")

    monkeypatch.setattr(models.subprocess, "run", security)
    mac = models.Models(router.root)
    status = mac.configure(**OPTIONS)
    assert status["key_storage"] == "keychain" and KEY not in mac.path.read_text()
    restarted = models.Models(router.root)
    assert restarted.ask([NOTE], QUERY)["provider"] == "deepseek"
    restarted.configure(**(OPTIONS | {"cloud_enabled": False, "api_key": "", "clear_key": True}))
    assert not item and not restarted.status()["has_key"]


def chunk(content=None, *, finish=None, **extra):
    choice = {"delta": {"content": content, **extra}, "finish_reason": finish}
    return b"data: " + json.dumps({"choices": [choice]}, ensure_ascii=False).encode() + b"\r\n\r\n"


END = b"data: [DONE]\n\n"


def stream_reply(connection, body):
    reply = connection.return_value.getresponse.return_value
    reply.status = 200
    reply.readline.side_effect = BytesIO(body).readline
    return reply


def test_deepseek_streams_before_completion_and_keeps_history_local(router, remote):
    router.configure(**OPTIONS)
    reply = stream_reply(
        remote,
        b": keep-alive\n\n"
        + chunk(role="assistant", reasoning_content="private")
        + chunk("编辑器")
        + chunk(" Zed [1]")
        + chunk(finish="stop")
        + END,
    )
    stream = router.stream(
        [NOTE],
        QUERY,
        provider="deepseek",
        model="deepseek-v4-pro",
        allow_cloud=True,
        previous_question="private history",
    )
    sources = next(stream)
    assert sources["type"] == "sources" and sources["citations"][0]["id"] == NOTE["id"]
    remote.assert_not_called()
    assert next(stream) == {"type": "delta", "text": "编辑器"}
    before = reply.readline.call_count
    assert next(stream) == {"type": "delta", "text": " Zed [1]"}
    assert reply.readline.call_count > before
    (final,) = stream
    result = final["result"]
    assert final["type"] == "done" and result["mode"] == "model"
    assert result["answer"] == "编辑器 Zed [1]" and result["provider"] == "deepseek"
    assert result["model"] == "deepseek-v4-pro" and result["citations"] == sources["citations"]
    method, path, body, headers = remote.return_value.request.call_args.args
    assert (method, path) == ("POST", "/chat/completions")
    assert headers["Authorization"] == "Bearer " + KEY and KEY not in body
    payload = json.loads(body)
    assert payload["stream"] and payload["model"] == result["model"]
    assert payload["thinking"] == {"type": "disabled"}
    assert json.loads(payload["messages"][-1]["content"]) == {
        "question": QUERY,
        "references": [{"number": 1, "excerpt": "默认编辑器：Zed"}],
    }
    remote.return_value.close.assert_called_once()


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"allow_cloud": "yes"},
        {"allow_cloud": True, "model": "unknown"},
        {"allow_cloud": True, "defaults_only": True},
    ],
)
def test_stream_gate_before_network(router, remote, options):
    router.configure(**OPTIONS)
    result = list(router.stream([NOTE], QUERY, provider="deepseek", **options))[-1]["result"]
    assert result["mode"] == "extract" and result["warning"]
    remote.assert_not_called()


def test_no_stream_without_direct_evidence_or_cloud_enabled(router, remote):
    router.configure(**(OPTIONS | {"cloud_enabled": False}))
    args = {"provider": "deepseek", "allow_cloud": True}
    assert list(router.stream([NOTE], QUERY, **args))[-1]["result"]["mode"] == "extract"
    router.configure(**OPTIONS)
    assert list(router.stream([], QUERY, **args))[-1]["result"]["mode"] == "empty"
    assert list(router.stream([NOTE], QUERY, provider="extract"))[-1]["result"]["mode"] == "extract"
    remote.assert_not_called()


@pytest.mark.parametrize(
    "body",
    [
        chunk("未引用") + END,
        chunk("错误 [2]") + END,
        chunk("中断 [1]"),
        chunk("截断 [1]", finish="length") + END,
        chunk("伪造 [1]", tool_calls=[{}]) + END,
        chunk(KEY[:5]) + chunk(KEY[5:] + " [1]") + END,
        chunk("超长" * 3000 + " [1]") + END,
        b'data: {"error":{"message":"sensitive"}}\n\n' + END,
    ],
)
def test_failed_stream_replaces_draft_with_extract(router, remote, body):
    router.configure(**OPTIONS)
    stream_reply(remote, body)
    events = list(router.stream([NOTE], QUERY, provider="deepseek", allow_cloud=True))
    result = events[-1]["result"]
    assert result["mode"] == "extract" and result["answer"] == "[1] 默认编辑器：Zed"
    assert result["warning"] and KEY[:5] not in str(events) and "sensitive" not in str(events)
    remote.return_value.close.assert_called_once()


def test_local_stream_cancellation_closes_loopback_without_cloud_fallback(router, remote, monkeypatch):
    router.configure(**OPTIONS)
    connection = Mock()
    monkeypatch.setattr(models, "HTTPConnection", connection)
    stream_reply(connection, chunk("Zed") + chunk(" [1]") + END)
    stream = router.stream([NOTE], QUERY, provider="local", allow_cloud=True)
    assert next(stream)["type"] == "sources"
    assert next(stream)["text"] == "Zed"
    stream.close()
    connection.assert_called_once_with("127.0.0.1", 1234, timeout=25)
    _, path, body, headers = connection.return_value.request.call_args.args
    assert path == "/v1/chat/completions" and "Authorization" not in headers
    assert json.loads(body)["stream"] and json.loads(body)["model"] == "local-qwen"
    connection.return_value.close.assert_called_once()
    remote.assert_not_called()


def test_loopback_without_sse_returns_one_validated_completion(router, remote, monkeypatch):
    router.configure(**OPTIONS)
    connection = Mock()
    monkeypatch.setattr(models, "HTTPConnection", connection)
    reply = stream_reply(connection, b"")
    reply.getheader.return_value = "application/json; charset=utf-8"
    reply.read.return_value = response("Zed [1]")
    events = list(router.stream([NOTE], QUERY, provider="local"))
    assert events[1] == {"type": "delta", "text": "Zed [1]"}
    assert events[-1]["result"]["provider"] == "local" and len(events) == 3
    remote.assert_not_called()


def test_attachment_pixels_use_loopback_only_with_opt_in_and_remote_is_text(router, remote, monkeypatch):
    from jarvis.chat_files import Attachment, evidence

    router.configure(**OPTIONS)
    local = Mock()
    monkeypatch.setattr(models, "HTTPConnection", local)
    file = Attachment(
        "id",
        "private.jpg",
        b"original",
        {"body": "海报摘要", "mime": "image/jpeg", "recognition": "ocr"},
        b"abc",
    )

    def reply(connection, provider, vision):
        stream_reply(connection, chunk("回答 [1]") + END)
        result = list(
            router.stream(
                [],
                QUERY,
                provider=provider,
                allow_cloud=True,
                attachments=evidence([file], QUERY, [], vision=vision),
                images=[file.preview] if vision else (),
            )
        )
        assert result[-1]["result"]["mode"] == "model"
        body = json.loads(connection.return_value.request.call_args.args[2])
        return body["messages"][1]["content"]

    text, image = reply(local, "local", True)
    assert json.loads(text["text"])["image_references"] == [1]
    assert image == {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,YWJj"}}
    assert isinstance(reply(local, "local", False), str)
    remote.assert_not_called()
    prompt = reply(remote, "deepseek", False)
    assert isinstance(prompt, str) and "海报摘要" in prompt
    assert not any(word in prompt for word in ("private.jpg", "image_url", "original", "YWJj"))


@pytest.mark.parametrize("provider", ["codex", "workbuddy"])
def test_cli_stream_explicit_consent_bounded_prompt_and_sensitive_data_filter(router, provider):
    clients = Mock()
    clients.stream.return_value = iter(["Zed", " [1]"])
    args = {"provider": provider, "model": "example", "clients": clients}
    list(router.stream([NOTE], QUERY, **args))
    list(router.stream([NOTE], QUERY, **args, allow_cloud=True, defaults_only=True))
    secret = NOTE | {"body": "默认编辑器：Zed 密钥=sample123"}
    list(router.stream([secret], QUERY, **args, allow_cloud=True))
    clients.stream.assert_not_called()
    events = list(router.stream([NOTE], QUERY, **args, allow_cloud=True))
    assert events[-1]["result"]["provider"] == provider
    clients.stream.assert_called_once_with(
        provider,
        "example",
        models.assistant._SYSTEM,
        {
            "question": QUERY,
            "references": [{"number": 1, "excerpt": "默认编辑器：Zed"}],
        },
    )
    clients.stream.side_effect = models.ClientError("请先授权")
    result = list(router.stream([NOTE], QUERY, **args, allow_cloud=True))[-1]["result"]
    assert result["mode"] == "extract" and "请先授权" in result["warning"]


@pytest.mark.parametrize("effort", ["low", "high", "max"])
def test_deepseek_thinking_uses_effort_and_never_returns_private_deltas(router, remote, effort):
    router.configure(**OPTIONS)
    stream_reply(remote, chunk(reasoning_content="do not render") + chunk("Zed [1]") + END)
    events = list(router.stream([NOTE], QUERY, provider="deepseek", effort=effort, allow_cloud=True))
    assert "do not render" not in str(events)
    assert events[-1]["result"]["effort"] == effort
    body = json.loads(remote.return_value.request.call_args.args[2])
    assert body["thinking"] == {"type": "enabled"} and body["reasoning_effort"] == effort
    assert body["max_tokens"] > 512


def test_general_replies_and_invalid_citations_have_no_active_notes(router, remote):
    router.configure(**OPTIONS)
    kwargs = {"provider": "deepseek", "allow_cloud": True, "allow_general": True}
    stream_reply(remote, chunk("5") + END)
    result = list(router.stream([NOTE], "2+3=?", **kwargs))[-1]["result"]
    assert result["mode"] == "general" and result["answer"] == "5" and not result["citations"]
    payload = json.loads(remote.return_value.request.call_args.args[2])
    assert json.loads(payload["messages"][-1]["content"]) == {"question": "2+3=?", "references": []}
    stream_reply(remote, chunk("5 [1]") + END)
    result = list(router.stream([NOTE], "2+3=?", **kwargs))[-1]["result"]
    assert result["mode"] == "empty" and "引用" in result["warning"] and "5 [1]" not in result["answer"]


def test_related_uses_selected_client_only_with_general_enabled(router):
    index = Mock()
    index.search.return_value = [{"id": NOTE["id"], "title": NOTE["title"], "excerpt": NOTE["body"][:9]}]
    client = Mock()
    q = "帮我分析编辑器在复杂调试环境内的整体表现"
    options = {
        "provider": "codex",
        "model": "fake",
        "clients": client,
        "allow_cloud": True,
        "effort": "ultra",
    }
    strict = list(router.stream([NOTE], q, index, **options))[-1]["result"]
    assert strict["mode"] == "related"
    client.stream.assert_not_called()
    client.stream.return_value = iter(["选用 Zed [1]"])
    result = list(router.stream([NOTE], q, index, allow_general=True, **options))[-1]["result"]
    assert result["mode"] == "model" and result["effort"] == "ultra"
    assert client.stream.call_args.kwargs == {"effort": "ultra"}
    assert client.stream.call_args.args[3]["references"] == [{"number": 1, "excerpt": NOTE["body"][:9]}]
    client.stream.return_value = iter(["不足以说明调试表现"])
    result = list(router.stream([NOTE], q, index, allow_general=True, **options))[-1]["result"]
    assert result["mode"] == "general" and not result["citations"]
    client.stream.return_value = iter(["5"])
    list(router.stream([NOTE], "2+3=?", index, allow_general=True, **options))
    assert client.stream.call_args.args[3]["references"] == []


def test_new_model_paths_still_gate_sensitive_questions_and_cloud(router, remote):
    router.configure(**OPTIONS)
    args = {"provider": "deepseek", "allow_general": True}
    list(router.stream([], "2+3", **args))
    list(router.stream([], "密钥=sample123", allow_cloud=True, **args))
    list(router.stream([], "2+3", effort="ultra", allow_cloud=True, **args))
    remote.assert_not_called()


def test_current_chat_model_avoids_unrelated_deployment_notes(router):
    client = Mock()
    client.stream.return_value = iter(["本轮模型为 test。"])
    note = NOTE | {"title": "本地 AI 模型部署", "body": "模型配置：私有笔记。"}
    answer = list(
        router.stream(
            [note],
            "你是什么模型？",
            provider="codex",
            model="test",
            allow_general=True,
            allow_cloud=True,
            clients=client,
        )
    )[-1]["result"]
    assert answer["mode"] == "general"
    payload = client.stream.call_args.args[3]
    assert payload["references"] == [] and payload["current_model"] == "test"
