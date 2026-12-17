"""Tool-free chat through the local Codex app server and WorkBuddy's bundled ACP client."""

import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from base64 import b64encode
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__, connections

_NAMES = {"codex": "Codex", "workbuddy": "WorkBuddy"}
_INFO = {"name": "jarvis_local", "title": "Jarvis", "version": __version__}
_WB_CLI = "WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy"
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/+-]{0,159}")


class ClientError(ValueError):
    """Only fixed, non-sensitive messages may be shown in the UI."""


class _LoginRequired(ClientError):
    pass


_WB_LOGIN = "WorkBuddy 当前会话无法问答，请在模型设置中为 Jarvis 授权"


def _workbuddy_home():
    # WorkBuddy's CLI persists its own account below HOME, independently of
    # CODEBUDDY_CONFIG_DIR. Never copy or inspect the desktop account.
    return Path.home() / "Library/Application Support/Jarvis/workbuddy"


def _workbuddy_profile(login):
    home = _workbuddy_home()
    if not login and not (home / ".authorized").is_file():
        return None
    if home.resolve() != home or (home / ".authorized").is_symlink():
        raise ClientError("请检查 Jarvis 的 WorkBuddy 授权目录及其访问权限")
    if login:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if home.stat().st_mode & 0o077 or home.stat().st_uid != os.getuid():
        raise ClientError("请检查 Jarvis 的 WorkBuddy 授权目录及其访问权限")
    return home


def _workbuddy_retry(previous):
    return bool(previous and previous.get("independent") and previous.get("can_prompt") is False)


def _command(provider):
    if provider == "codex":
        cli = connections._cli("codex")
        if not cli:
            cli = Path(
                "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
            )
        if cli.is_file() and os.access(cli, os.X_OK):
            return [str(cli), "app-server"]
        return []
    if provider != "workbuddy":
        raise ClientError("未知的模型客户端")

    home = Path.home()
    # A standalone CodeBuddy installation can belong to a different account.
    bins = [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/usr/bin")]
    bins += sorted((home / ".nvm/versions/node").glob("*/bin"), reverse=True)
    bins += sorted((home / ".workbuddy/binaries/node/versions").glob("*/bin"), reverse=True)
    node = shutil.which("node", path=os.pathsep.join(map(str, bins)))
    for folder in (Path("/Applications"), home / "Applications"):
        codebuddy = folder / _WB_CLI
        if node and codebuddy.is_file():
            return [
                node,
                str(codebuddy),
                # WorkBuddy 5.13's Lite bundle starts the ACP stdio transport
                # only in server mode. Keep its companion listener temporary.
                "--serve",
                "--host",
                "127.0.0.1",
                "--port",
                "0",
                "--auth",
                "password",
                "--acp",
                "--acp-transport",
                "stdio",
                "--tools",
                "",
                "--strict-mcp-config",
                "--setting-sources",
                "",
                "--settings",
                '{"disableAllHooks":true}',
                "--no-session-persistence",
            ]
    return []


def _initial(provider):
    installed = bool(_command(provider))
    missing = "请安装 Codex CLI" if provider == "codex" else "请安装 WorkBuddy 桌面版和 Node.js"
    return {
        "installed": installed,
        "authorized": False,
        "checked": False,
        "pending": False,
        "url": "",
        "code": "",
        "models": [],
        "message": "等待检测授权" if installed else missing,
        **(
            {"can_prompt": None, "independent": (_workbuddy_home() / ".authorized").is_file()}
            if provider == "workbuddy"
            else {}
        ),
    }


def _disable_mcp():
    # Overrides are merged into user config. An empty table alone leaves servers enabled.
    # Read only TOML table names, never copy settings or credentials into command arguments.
    path = Path.home() / ".codex/config.toml"
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as config:
        names = {
            match[1]
            for line in config
            if (match := re.match(r"""\s*\[mcp_servers\.["']?([\w-]+)["']?[.\]]""", line))
        }
    return [arg for name in sorted(names) for arg in ("-c", f"mcp_servers.{name}.enabled=false")]


class _RPC:
    """One private stdio connection per operation. No tools or server requests are accepted."""

    def __init__(self, process, cwd):
        self.process = process
        self.cwd = cwd
        self.seq = 0
        self.frame_limit = 2**20

    def send(self, method, params=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            self.seq += 1
            message.update(id=self.seq, params=params)
        payload = json.dumps(message, ensure_ascii=False).encode() + b"\n"
        # A userMessage event can echo the entire image input before the first delta.
        if method in ("turn/start", "session/prompt"):
            self.frame_limit = 2**20 + len(payload)
        self.process.stdin.write(payload)
        self.process.stdin.flush()

    def receive(self):
        line = self.process.stdout.readline(self.frame_limit)
        if not line or not line.endswith(b"\n"):
            raise ClientError("客户端超时或已退出，请重新检测授权")
        message = json.loads(line)
        if "method" in message and "id" in message:
            raise ClientError("已拒绝客户端的工具或权限请求")
        if "error" in message:
            if (
                message["error"].get("code") == -32000
                and (message["error"].get("data") or {}).get("category") == "auth"
            ):
                raise _LoginRequired("请先完成客户端授权")
            raise ClientError("客户端请求失败，请检查授权、网络和模型权限")
        return message

    def call(self, method, params):
        self.send(method, params)
        while True:
            message = self.receive()
            if message.get("id") == self.seq:
                return message["result"]


def _workbuddy_init(rpc):
    rpc.send("initialize", {"protocolVersion": 1, "clientCapabilities": {}, "clientInfo": _INFO})
    # The CLI prints a human-readable startup banner (including its temporary
    # gateway password) before the first JSON frame. Never log or forward it.
    for _ in range(40):
        try:
            response = rpc.receive()
        except json.JSONDecodeError:
            continue
        if response.get("id") == rpc.seq and "result" in response:
            caps = response["result"].get("agentCapabilities", {})
            rpc.image_input = caps.get("promptCapabilities", {}).get("image") is True
            return
    raise ClientError("WorkBuddy 未完成握手，请检查桌面版和 Node.js 版本")


def _workbuddy_missing_access(rpc):
    # 5.13 session/new and account/status both accept a metadata-only desktop
    # session. Use only its own startup booleans in this disposable CLI log.
    # The ACP getUserInfo method would disclose credentials, so never call it.
    if not getattr(rpc, "probe", None):
        return False
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        for path in rpc.probe.glob("*/*.log"):
            if not path.name.startswith(Path(rpc.cwd).name + "__") or path.is_symlink():
                continue
            with path.open("rb") as log:
                marker = re.search(
                    rb"hasSession=true hasAccessToken=(true|false)\b", log.read(128 * 1024)
                )
            if marker:
                return marker[1] == b"false"
        time.sleep(0.15)
    return False


def _workbuddy_login(rpc, method, progress):
    progress(
        "workbuddy",
        rpc.process,
        message="请按 WorkBuddy 提示完成登录。如未打开授权页面，可取消后更换登录方式。",
    )
    rpc.send("authenticate", {"methodId": method})
    while True:
        try:
            message = rpc.receive()
        except _LoginRequired:
            raise ClientError("WorkBuddy 登录未完成，请检查所选账号类型后重试") from None
        if message.get("id") == rpc.seq:
            progress("workbuddy", rpc.process, url="", message="正在获取 WorkBuddy 模型…")
            return
        if message.get("method") != "_codebuddy.ai/authUrl":
            continue
        url = message["params"]["authUrl"]
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not re.fullmatch(
            r"(?:[a-z0-9-]+\.)*(?:codebuddy|workbuddy)\.(?:ai|cn)"
            r"|(?:tencent\.sso\.)?copilot\.tencent\.com|wb\.tencentbuddy\.com",
            parsed.netloc,
        ):
            raise ClientError("WorkBuddy 授权链接无效，请更新客户端或更换授权方式")
        progress("workbuddy", rpc.process, url=url, message="请在浏览器中完成 WorkBuddy 授权")


def _stop(process):
    # npm's Codex launcher forks a native child which owns the stdio pipes.
    if process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass


@contextmanager
def _connection(provider, *, system="", model="", timeout=40, on_start=None, workbuddy_login=False):
    args = _command(provider)
    if not args:
        raise ClientError(_initial(provider)["message"])
    with tempfile.TemporaryDirectory(prefix="jarvis-qa-") as cwd:
        env = {k: os.environ[k] for k in ("HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
        env["PATH"] = os.pathsep.join([str(Path(args[0]).parent), "/usr/bin", "/bin", "/usr/sbin"])
        if provider == "codex":
            args += [
                "-c",
                f"sqlite_home={json.dumps(cwd)}",
                *_disable_mcp(),
                "-c",
                'web_search="disabled"',
                "-c",
                "project_doc_max_bytes=0",
            ]
            for feature in (
                "apps",
                "plugins",
                "memories",
                "hooks",
                "multi_agent",
                "shell_tool",
                "image_generation",
                "unified_exec",
            ):
                args += ["-c", f"features.{feature}=false"]
        else:
            try:
                profile = _workbuddy_profile(workbuddy_login)
            except OSError:
                raise ClientError("无法访问 Jarvis 的 WorkBuddy 授权目录") from None
            if profile:
                env["HOME"] = str(profile)
            # Keep CLI logs, tools and project settings outside the user's
            # WorkBuddy configuration. Only its native login survives here.
            config = Path(cwd) / ".workbuddy"
            env.update(
                CODEBUDDY_FORCE_LITE_WB_BUNDLE="1",
                CODEBUDDY_CONFIG_DIR=str(config),
                WORKBUDDY_CONFIG_DIR=str(config),
                SERVER__HOST="127.0.0.1",
                CODEBUDDY_GATEWAY_PASSWORD=secrets.token_urlsafe(32),
                CODEBUDDY_DISABLE_IDE="1",
                CODEBUDDY_DISABLE_PLUGIN_INSTALLS="1",
                CODEBUDDY_DISABLE_AUTO_MEMORY="1",
                CODEBUDDY_DISABLE_BROWSER_MCP="1",
                CODEBUDDY_PLUGIN_BACKGROUND_MANAGEMENT="0",
                DISABLE_AUTOUPDATER="1",
            )
            if model:
                args += ["--model", model, "--system-prompt", system]
        try:
            with subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                start_new_session=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as process:
                timer = threading.Timer(timeout, _stop, args=(process,))
                timer.daemon = True
                timer.start()
                try:
                    if on_start:
                        on_start(process)
                    rpc = _RPC(process, cwd)
                    if provider == "codex":
                        rpc.call(
                            "initialize",
                            {"clientInfo": _INFO, "capabilities": {"experimentalApi": True}},
                        )
                        rpc.send("initialized")
                    else:
                        rpc.profile = profile
                        rpc.probe = config / "logs" if "--serve" in args else None
                        _workbuddy_init(rpc)
                    yield rpc
                finally:
                    timer.cancel()
                    _stop(process)
        except ClientError:
            raise
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
            raise ClientError(f"{_NAMES[provider]} 客户端异常，请检查安装和版本") from None


def _models(rows, key):
    return list(
        dict.fromkeys(
            item[key]
            for item in rows
            if not item.get("disabled")
            and not item.get("hidden")
            and _MODEL.fullmatch(item.get(key, ""))
        )
    )


def _discover(rpc, provider):
    if provider == "codex":
        account = rpc.call("account/read", {"refreshToken": False})
        if not account.get("account") and account.get("requiresOpenaiAuth", True):
            raise _LoginRequired("请通过 Codex 完成设备授权")
        rows = rpc.call("model/list", {"limit": 100})["data"]
        return _models(sorted(rows, key=lambda m: not m.get("isDefault")), "model"), rows
    session = rpc.call("session/new", {"cwd": rpc.cwd, "mcpServers": []})
    session["image_input"] = getattr(rpc, "image_input", False)
    return _models(session["models"]["availableModels"], "modelId"), session


def _model_options(provider, models, session):
    if provider == "workbuddy":
        return {
            **_workbuddy_options(models, session),
            "vision": models if session.get("image_input") else [],
        }
    labels, efforts, defaults = {}, {}, {}
    vision = []
    for row in session:
        model = row.get("model")
        if model not in models or row.get("hidden") or row.get("disabled"):
            continue
        labels[model] = (row.get("displayName") or model)[:160]
        if isinstance(row.get("inputModalities"), list) and "image" in row["inputModalities"]:
            vision.append(model)
        levels = [
            item["reasoningEffort"]
            for item in row.get("supportedReasoningEfforts") or []
            if re.fullmatch(r"[a-z0-9_-]{1,32}", item.get("reasoningEffort", ""))
        ]
        if levels:
            efforts[model] = levels
            if row.get("defaultReasoningEffort") in levels:
                defaults[model] = row["defaultReasoningEffort"]
    return {"labels": labels, "efforts": efforts, "defaults": defaults, "vision": vision}


def _codex_answer(rpc, model, system, text, effort="", images=()):
    thread = rpc.call(
        "thread/start",
        {
            "ephemeral": True,
            "cwd": rpc.cwd,
            "model": model,
            "sandbox": "read-only",
            "approvalPolicy": "never",
            "baseInstructions": system,
            "environments": [],
            "dynamicTools": [],
            "allowProviderModelFallback": False,
        },
    )
    if thread.get("model") != model:
        raise ClientError("Codex 未使用所选模型，请重新检测")
    uid = thread["thread"]["id"]
    inventory = rpc.call(
        "mcpServerStatus/list", {"threadId": uid, "limit": 100, "detail": "toolsAndAuthOnly"}
    )
    if inventory.get("nextCursor") or any(row["tools"] for row in inventory["data"]):
        raise ClientError("此 Codex 会话仍启用了工具，已停止发送")
    params = {"threadId": uid, "input": [{"type": "text", "text": text}]}
    for image in images:
        params["input"].append(
            {"type": "image", "url": "data:image/jpeg;base64," + b64encode(image).decode()}
        )
    if effort:
        params["effort"] = effort
    rpc.send("turn/start", params)
    while True:
        event = rpc.receive()
        method = event.get("method")
        data = event.get("params", {})
        if data.get("threadId") != uid:
            continue
        if method == "item/started" and data["item"]["type"] not in (
            "userMessage",
            "reasoning",
            "agentMessage",
        ):
            raise ClientError("Codex 返回了非文本操作")
        if method == "item/agentMessage/delta":
            yield data["delta"]
        if method == "turn/completed":
            if data["turn"]["status"] != "completed":
                raise ClientError("Codex 未完成回答，请检查模型权限和可用额度")
            return


def _thought_level(options):
    return next((option for option in options if option.get("id") == "thought_level"), {})


def _workbuddy_options(models, session):
    labels, efforts, defaults = {}, {}, {}
    active = session["models"].get("currentModelId")
    thinking = _thought_level(session.get("configOptions", []))
    for row in session["models"]["availableModels"]:
        model = row.get("modelId")
        if model not in models:
            continue
        label = row.get("name")
        if isinstance(label, str) and label.strip():
            labels[model] = label.strip()[:160]
        meta = row.get("_meta") or {}
        options = meta.get("effortOptions")
        if options is None and model == active and meta.get("supportsReasoning"):
            options = thinking.get("options")
        levels = [
            option["value"]
            for option in options or []
            if option.get("value") in ("minimal", "low", "medium", "high", "xhigh", "max")
        ]
        if levels:
            efforts[model] = levels
            if model == active and thinking.get("currentValue") in levels:
                defaults[model] = thinking["currentValue"]
    return {"labels": labels, "efforts": efforts, "defaults": defaults}


def _workbuddy_answer(rpc, session, model, text, effort="", images=()):
    if session["models"]["currentModelId"] != model:
        raise ClientError("WorkBuddy 未使用所选模型，请重新检测")
    uid = session["sessionId"]
    if effort:
        settings = rpc.call(
            "session/set_config_option", {"sessionId": uid, "configId": "thought_level", "value": effort}
        )
        if _thought_level(settings.get("configOptions", [])).get("currentValue") != effort:
            raise ClientError("WorkBuddy 未应用所选思考强度，请刷新模型")
    prompt = [{"type": "text", "text": text}]
    for image in images:
        prompt.append({"type": "image", "mimeType": "image/jpeg", "data": b64encode(image).decode()})
    rpc.send("session/prompt", {"sessionId": uid, "prompt": prompt})
    while True:
        event = rpc.receive()
        if event.get("id") == rpc.seq:
            if event["result"]["stopReason"] != "end_turn":
                raise ClientError("WorkBuddy 未完成回答，请检查模型权限和可用额度")
            return
        data = event.get("params", {})
        if event.get("method") != "session/update" or data.get("sessionId") != uid:
            continue
        update = data["update"]
        if update["sessionUpdate"] in ("tool_call", "tool_call_update"):
            raise ClientError("WorkBuddy 返回了非文本操作")
        if update["sessionUpdate"] == "agent_message_chunk" and update["content"]["type"] == "text":
            yield update["content"]["text"]


class Clients:
    def __init__(self):
        self._lock = threading.Lock()
        self._status = {}
        self._jobs = {}

    def status(self, refresh=False, provider=None):
        for name in _NAMES:
            if refresh and provider in (None, name):
                self._check(name)
        with self._lock:
            return {name: self._status.get(name) or _initial(name) for name in _NAMES}

    def _check(self, provider):
        with self._lock:
            if provider in self._jobs:
                return
            previous = self._status.get(provider)
        row = _initial(provider)
        if row["installed"]:
            try:
                with _connection(provider) as rpc:
                    models, session = _discover(rpc, provider)
                    # A directory refresh cannot disprove a previous prompt rejection.
                    if provider == "workbuddy" and (
                        (row["independent"] and _workbuddy_retry(previous))
                        or _workbuddy_missing_access(rpc)
                    ):
                        raise _LoginRequired(_WB_LOGIN)
                    row.update(_model_options(provider, models, session))
                row.update(
                    authorized=True, models=models, message="已授权" if models else "暂无可用模型"
                )
                if provider == "workbuddy" and models:
                    if (
                        previous
                        and previous["can_prompt"]
                        and previous["independent"] == row["independent"]
                    ):
                        row.update(can_prompt=True, message="已验证问答")
                    else:
                        row.update(message="已读取模型，问答权限待验证")
            except _LoginRequired as error:
                if provider == "workbuddy":
                    row.update(can_prompt=False, message=_WB_LOGIN)
                else:
                    row.update(message=str(error))
            except ClientError as error:
                row.update(message=str(error))
            row["checked"] = True
        with self._lock:
            if self._status.get(provider) is previous:
                self._status[provider] = row

    def login(self, provider, method="internal"):
        if method not in ("iOA", "internal", "external"):
            raise ClientError("不支持的授权方式")
        row = _initial(provider)
        if not row["installed"]:
            return row
        with self._lock:
            if provider in self._jobs:
                return self._status[provider]
            retry = _workbuddy_retry(self._status.get(provider))
            row.update(pending=True, message="正在检测授权")
            self._status[provider] = row
            job = threading.Thread(target=self._authorize, args=(provider, method, retry), daemon=True)
            self._jobs[provider] = job, None
            job.start()
            return row

    def _login(self, rpc, provider, method):
        # ACP reauthentication signs out the existing session. Never send it
        # to the desktop account, even if its model directory looks available.
        if provider == "workbuddy":
            if not rpc.profile:
                raise ClientError("请使用独立的 Jarvis 授权目录")
            _workbuddy_login(rpc, method, self._progress)
            return
        login = rpc.call("account/login/start", {"type": "chatgptDeviceCode"})
        url, code = login["verificationUrl"], login["userCode"]
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.netloc not in ("auth.openai.com", "chatgpt.com")
            or not re.fullmatch(r"[A-Za-z0-9-]{5,20}", code)
        ):
            raise ClientError("Codex 设备授权信息无效")
        self._progress(provider, rpc.process, url=url, code=code, message="请在浏览器中输入授权码")
        while True:
            event = rpc.receive()
            data = event.get("params", {})
            if (
                event.get("method") == "account/login/completed"
                and data.get("loginId") == login["loginId"]
            ):
                if not data["success"]:
                    raise ClientError("Codex 设备授权失败或已过期")
                return

    def _progress(self, provider, process, **changes):
        job = threading.current_thread()
        with self._lock:
            if self._jobs.get(provider, (None,))[0] is not job:
                raise ClientError("已取消授权")
            self._jobs[provider] = job, process
            self._status[provider] = {**self._status[provider], **changes}

    def _authorize(self, provider, method, retry=False):
        job = threading.current_thread()
        row = _initial(provider)
        row["checked"] = True
        try:
            with _connection(
                provider,
                timeout=240 if provider == "workbuddy" else 600,
                on_start=lambda process: self._progress(provider, process),
                workbuddy_login=provider == "workbuddy",
            ) as rpc:
                try:
                    models, session = _discover(rpc, provider)
                    if provider == "workbuddy" and (retry or _workbuddy_missing_access(rpc)):
                        raise _LoginRequired(_WB_LOGIN)
                except _LoginRequired:
                    self._login(rpc, provider, method)
                    models, session = _discover(rpc, provider)
                row.update(_model_options(provider, models, session))
                row.update(
                    authorized=True, models=models, message="已授权" if models else "暂无可用模型"
                )
                if provider == "workbuddy":
                    (rpc.profile / ".authorized").touch(mode=0o600)
                    row.update(independent=True, message="已为 Jarvis 授权，问答权限待验证")
        except ClientError as error:
            if provider == "workbuddy":
                row.update(authorized=False, can_prompt=False if retry else None, models=[])
            row["message"] = str(error)
        finally:
            with self._lock:
                if self._jobs.get(provider, (None,))[0] is job:
                    del self._jobs[provider]
                    self._status[provider] = row

    def cancel(self, provider):
        with self._lock:
            job = self._jobs.pop(provider, None)
            if job:
                if job[1]:
                    _stop(job[1])
                self._status[provider] = dict(_initial(provider), message="已取消授权")
            return self._status.get(provider) or _initial(provider)

    def _workbuddy_result(self, models=None, **options):
        with self._lock:
            if "workbuddy" in self._jobs:
                return
            if models:
                self._status["workbuddy"] = dict(
                    _initial("workbuddy"),
                    checked=True,
                    authorized=True,
                    can_prompt=True,
                    models=models,
                    message="已验证问答",
                    **options,
                )
            else:
                self._status["workbuddy"] = dict(
                    _initial("workbuddy"), checked=True, can_prompt=False, message=_WB_LOGIN
                )

    def stream(self, provider, model, system, data, *, effort="", images=()):
        if provider not in _NAMES or not isinstance(model, str) or not _MODEL.fullmatch(model):
            raise ClientError("请选择可用模型")
        with _connection(provider, system=system, model=model, timeout=120) as rpc:
            try:
                models, session = _discover(rpc, provider)
            except _LoginRequired:
                if provider == "workbuddy":
                    self._workbuddy_result()
                    raise _LoginRequired(_WB_LOGIN) from None
                raise
            if model not in models:
                raise ClientError("所选模型不可用，请重新检测")
            options = _model_options(provider, models, session)
            if images and model not in options["vision"]:
                raise ClientError("客户端没有声明图像输入能力，请关闭看图或重新检测模型")
            if effort and effort not in options.get("efforts", {}).get(model, []):
                raise ClientError("所选模型不支持此思考等级，请刷新模型")
            text = json.dumps(data, ensure_ascii=False)
            if provider == "codex":
                yield from _codex_answer(rpc, model, system, text, effort, images)
            else:
                try:
                    yield from _workbuddy_answer(rpc, session, model, text, effort, images)
                except _LoginRequired:
                    self._workbuddy_result()
                    raise _LoginRequired(_WB_LOGIN) from None
                self._workbuddy_result(models, **options)
