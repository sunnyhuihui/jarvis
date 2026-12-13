"""Inspect client registrations without launching them. Writes require an explicit opt-in."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
from hashlib import sha256
from pathlib import Path

from .store import _atomic_write

_CLIENTS = {
    "codex": ("Codex", ".codex/config.toml"),
    "workbuddy": ("WorkBuddy", ".workbuddy/mcp.json"),
    "claude-code": ("Claude Code", ".claude.json"),
    "claude-desktop": (
        "Claude Desktop",
        "Library/Application Support/Claude/claude_desktop_config.json"
        if sys.platform == "darwin"
        else ".config/Claude/claude_desktop_config.json",
    ),
}
CLIENT_IDS = tuple(_CLIENTS)
_CLI = {
    "codex": ["codex", "mcp", "add"],
    "claude-code": ["claude", "mcp", "add", "--scope", "user", "--transport", "stdio"],
}
_LOCK = threading.Lock()


def _entry(client, vault, executable, access):
    if (
        not isinstance(client, str)
        or client not in _CLIENTS
        or access not in ("read", "suggest", "capture")
    ):
        raise ValueError("请选择有效的客户端和权限")
    agent = "claude" if client.startswith("claude-") else client
    return {
        "command": str(executable),
        "args": ["--vault", str(vault), "mcp", "--agent", agent, "--access", access],
    }


def _command(client, entry):
    return [*_CLI[client], "jarvis", "--", entry["command"], *entry["args"]]


def _snippet(client, entry):
    return (
        shlex.join(_command(client, entry))
        if client in _CLI
        else json.dumps({"mcpServers": {"jarvis": entry}}, ensure_ascii=False, indent=2)
    )


def registration(client, vault, access, embeddings=None):
    """Render a copyable command or JSON without reading or changing client settings."""
    executable = Path(sys.executable).with_name("jarvis")
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError("当前 Python 环境缺少 jarvis 可执行文件，请先安装 Jarvis 并激活对应环境")
    entry = _entry(client, vault, executable, access)
    if embeddings:
        entry["args"].extend(["--embeddings", str(embeddings.expanduser().resolve())])
    return _snippet(client, entry)


def _row(client, entry, config):
    return {
        "id": client,
        "name": _CLIENTS[client][0],
        "installed": False,
        "state": "missing",
        "access": "unknown",
        "config_path": str(config),
        "snippet": _snippet(client, entry),
        "detail": "示例配置，请替换为本机绝对路径",
    }


def examples(access="read"):
    """Demo and read-only servers have no reason to inspect config files or discover clients."""
    return [
        _row(
            client,
            _entry(client, "/absolute/path/to/vault", "/absolute/path/to/bin/jarvis", access),
            "~/" + path,
        )
        for client, (_, path) in _CLIENTS.items()
    ]


def _cli(client):
    # Do not search the launch directory, repository scripts or arbitrary PATH entries.
    home = Path.home()
    bins = [
        home / ".local/bin",
        home / ".npm-global/bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        Path("/usr/bin"),
    ]
    bins += sorted((home / ".nvm/versions/node").glob("*/bin"), reverse=True)
    path = shutil.which(_CLI[client][0], path=os.pathsep.join(map(str, bins)))
    if path:
        real = Path(path).resolve()
        if any(real.is_relative_to(folder.parent.resolve()) for folder in bins):
            return Path(path)
    return None


def _installed(client, config):
    if client in _CLI:
        return _cli(client) is not None
    bundle = "WorkBuddy.app" if client == "workbuddy" else "Claude.app"
    return config.parent.is_dir() or any(
        (folder / bundle).is_dir() for folder in (Path("/Applications"), Path.home() / "Applications")
    )


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("配置中存在重复键")
    return data


def _load(path, client):
    for part in (path, *path.parents[: len(Path(_CLIENTS[client][1]).parts) - 1]):
        if part.is_symlink():
            raise ValueError("不支持链接配置")
    if not path.exists():
        return None, {}, {}
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("不支持的配置文件")
    raw = path.read_text(encoding="utf-8")
    if client == "codex":
        data = tomllib.loads(raw)
        key = "mcp_servers"
    else:
        data = json.loads(raw, object_pairs_hook=_unique)
        key = "mcpServers"
    if not isinstance(data, dict) or not isinstance(data.get(key, {}), dict):
        raise TypeError("未知的客户端配置格式")
    return raw, data, data.get(key, {})


def _matches(old, entry):
    if not isinstance(old, dict) or old.get("type", "stdio") != "stdio" or "url" in old:
        return None
    if old.get("disabled") or not old.get("enabled", True):
        return None
    args = old.get("args")
    if not isinstance(args, list) or not all(isinstance(v, str) for v in args):
        return None
    if len(args) < 3 or args[0] != "--vault" or args[2] != "mcp" or len(args) % 2 != 1:
        return None
    flags = dict(zip(args[3::2], args[4::2], strict=True))
    if len(flags) * 2 != len(args) - 3 or flags.keys() - {"--agent", "--access", "--embeddings"}:
        return None
    if flags.get("--agent") != entry["args"][4]:
        return None
    access = flags.get("--access", "read")
    command = old.get("command")
    if access not in ("read", "suggest", "capture") or not isinstance(command, str):
        return None
    for current, target in ((command, entry["command"]), (args[1], entry["args"][1])):
        if not Path(current).is_absolute() or Path(current).resolve() != Path(target).resolve():
            return None
    return access


def connections(vault: Path, executable: Path, access="read"):
    """Return only Jarvis status and locally generated instructions, never other client settings."""
    result = []
    for client, (_, filename) in _CLIENTS.items():
        config = Path.home() / filename
        entry = _entry(client, vault, executable, access)
        row = _row(client, entry, config)
        try:
            row["installed"] = _installed(client, config)
            _, _, servers = _load(config, client)
            if "jarvis" not in servers:
                row["detail"] = "尚未登记 Jarvis" if row["installed"] else "未检测到本机应用或命令行工具"
            elif actual := _matches(servers["jarvis"], entry):
                row.update(
                    state="configured", access=actual, detail="已登记当前知识库，请在客户端确认工具可用"
                )
            else:
                row.update(state="different", detail="同名配置与当前服务不符或已停用，未覆盖")
        except (OSError, TypeError, ValueError, RuntimeError):
            row.update(state="invalid", detail="配置不可读、格式异常或使用了链接，请在客户端核对")
        result.append(row)
    return result


def _generate(client, entry):
    """Use the official CLI in a private HOME. It never receives the user's existing settings."""
    binary = _cli(client)
    if not binary:
        raise ValueError("未找到受支持的命令行工具")
    with tempfile.TemporaryDirectory(prefix="jarvis-register-") as temp:
        folder = Path(temp)
        (folder / ".codex").mkdir()
        env = {
            "HOME": temp,
            "CODEX_HOME": str(folder / ".codex"),
            "PATH": os.pathsep.join((str(binary.parent), "/usr/bin", "/bin")),
            "TMPDIR": temp,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "DISABLE_TELEMETRY": "1",
        }
        subprocess.run(
            [str(binary), *_command(client, entry)[1:]],
            cwd=temp,
            env=env,
            check=True,
            timeout=20,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        raw, data, servers = _load(folder / _CLIENTS[client][1], client)
        item = servers.get("jarvis")
        if not raw or item not in (
            entry,
            {"type": "stdio", **entry},
            {"type": "stdio", **entry, "env": {}},
        ):
            raise ValueError("未获得预期的登记项")
        if client == "codex" and data != {"mcp_servers": {"jarvis": entry}}:
            raise ValueError("未知的 Codex 格式")
        return raw, item


def connect(vault: Path, executable: Path, client: str, access: str):
    """Add exactly one user registration, aborting on a collision or a concurrent edit."""
    entry = _entry(client, vault, executable, access)
    if not (
        vault.is_absolute()
        and vault.is_dir()
        and executable.is_absolute()
        and executable.is_file()
        and os.access(executable, os.X_OK)
    ):
        raise ValueError("请先检查知识库和 Jarvis 可执行文件")
    path = Path.home() / _CLIENTS[client][1]
    with _LOCK:
        try:
            raw, data, servers = _load(path, client)
            if "jarvis" in servers:
                if _matches(servers["jarvis"], entry) != access:
                    raise ValueError("不能改写已有登记")
            else:
                if not _installed(client, path):
                    raise ValueError("缺少本机客户端")
                if client in _CLI:
                    generated, entry = _generate(client, entry)
                if client == "codex":
                    text = (raw or "") + "\n" + generated
                    data.setdefault("mcp_servers", {})["jarvis"] = entry
                    if tomllib.loads(text) != data:
                        raise ValueError("配置合并异常")
                else:
                    data.setdefault("mcpServers", {})["jarvis"] = entry
                    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
                if _load(path, client)[0] != raw:
                    raise ValueError("客户端配置已更改")
                digest = sha256(raw.encode()).hexdigest() if raw is not None else None
                _atomic_write(path, text.encode(), expected=digest)
        except (OSError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError):
            raise ValueError(
                "无法登记 Jarvis。请检查客户端安装、文件权限和已有同名配置，必要时手动合并。"
            ) from None
        row = next(x for x in connections(vault, executable, access) if x["id"] == client)
        if row["state"] != "configured" or row["access"] != access:
            raise ValueError("登记后未通过回读，请在客户端检查配置")
        return row
