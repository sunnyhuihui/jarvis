"""Test user-scoped MCP registrations only against synthetic homes."""

import json
import shlex
import subprocess
import tomllib
from pathlib import Path

import pytest

from jarvis import connections as m


@pytest.fixture
def paths(tmp_path, monkeypatch):
    home = tmp_path / "user"
    vault = tmp_path / "工作资料 '日常'"
    exe = tmp_path / "console tools/bin/jarvis"
    home.mkdir()
    vault.mkdir()
    exe.parent.mkdir(parents=True)
    exe.touch(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLIENT_SECRET", "test-secret")
    return vault, exe


def config(client):
    return Path.home() / m._CLIENTS[client][1]


def status(paths, client):
    return next(row for row in m.connections(*paths) if row["id"] == client)


@pytest.mark.parametrize("client", m._CLIENTS)
def test_cli_prints_registration_without_inspecting_or_changing_clients(
    paths, client, monkeypatch, capsys
):
    pytest.importorskip("mcp")
    import sys

    from jarvis import cli

    vault, exe = paths
    monkeypatch.setattr(sys, "executable", str(exe.with_name("python")))
    monkeypatch.chdir(vault.parent)
    monkeypatch.setattr(m, "_load", lambda *_: pytest.fail("read settings"))
    monkeypatch.setattr(m, "_installed", lambda *_: pytest.fail("inspected a client"))
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_kw: pytest.fail("ran a client"))
    command = ["jarvis", "--vault", vault.name, "mcp", "--config", client]
    monkeypatch.setattr(sys, "argv", command)
    cli.main()
    output = capsys.readouterr().out.strip()
    entry = m._entry(client, vault.resolve(), exe, "read")
    if client in m._CLI:
        assert shlex.split(output) == m._command(client, entry)
    else:
        assert json.loads(output) == {"mcpServers": {"jarvis": entry}}
    monkeypatch.setattr(sys, "argv", command + ["--access", "suggest", "--embeddings", "model"])
    cli.main()
    output = capsys.readouterr().out.strip()
    assert "suggest" in output and str((vault.parent / "model").resolve()) in output
    assert not list(vault.iterdir()) and not list(Path.home().iterdir())


def test_registration_explains_missing_prerequisites(paths, monkeypatch):
    import sys

    from jarvis import cli

    vault, _ = paths
    args = cli.parser().parse_args(["--vault", str(vault), "mcp", "--config", "codex"])
    with monkeypatch.context() as ctx:
        ctx.setitem(sys.modules, "jarvis.mcp_server", None)
        with pytest.raises(ValueError, match=r"\[mcp\]"):
            cli.run(args)
    pytest.importorskip("mcp")
    monkeypatch.setattr(sys, "executable", str(vault / "python"))
    with pytest.raises(ValueError, match="可执行文件"):
        cli.run(args)
    args.vault = vault / "missing"
    with pytest.raises(ValueError, match="--vault"):
        cli.run(args)
    assert not args.vault.exists()


def test_examples_and_status_never_spawn_clients(paths, monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("Unexpected config access or child process")

    monkeypatch.setattr(subprocess, "run", fail)
    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "home", fail)
        rows = m.examples()
        assert [r["id"] for r in rows] == ["codex", "workbuddy", "claude-code", "claude-desktop"]
        assert all("read" in r["snippet"] and not r["installed"] for r in rows)
        assert str(paths[0]) not in str(rows)
    rows = m.connections(*paths, access="suggest")
    assert all(r["state"] == "missing" and "suggest" in r["snippet"] for r in rows)
    assert shlex.split(rows[0]["snippet"])[5:8] == [str(paths[1]), "--vault", str(paths[0])]
    assert not list(Path.home().iterdir())


@pytest.mark.parametrize("client", ["workbuddy", "claude-desktop"])
def test_atomic_registration_preserves_settings_and_hides_foreign_data(paths, client):
    vault, exe = paths
    path = config(client)
    path.parent.mkdir(parents=True)
    prior = {"mcpServers": {"other": {"headers": {"Token": "client-secret"}}}, "theme": "默认"}
    path.write_text(json.dumps(prior))
    row = m.connect(*paths, client, "capture")
    assert row["state"] == "configured" and row["access"] == "capture"
    assert "client-secret" not in str(row)
    result = json.loads(path.read_text())
    entry = result["mcpServers"].pop("jarvis")
    assert result == prior
    agent = "workbuddy" if client == "workbuddy" else "claude"
    assert entry == {
        "command": str(exe),
        "args": ["--vault", str(vault), "mcp", "--agent", agent, "--access", "capture"],
    }
    assert path.stat().st_mode & 0o077 == 0
    old = path.stat().st_ino
    assert m.connect(*paths, client, "capture") == row
    with pytest.raises(ValueError):
        m.connect(*paths, client, "read")
    assert path.stat().st_ino == old
    assert status(paths, client)["access"] == "capture"
    alias = vault.with_name("alias")
    alias.symlink_to(vault)
    assert status((alias, exe), client)["state"] == "configured"
    other = exe.with_name("other-bin")
    other.touch(mode=0o700)
    assert status((vault, other), client)["state"] == "different"


@pytest.mark.parametrize("client", ["codex", "claude-code"])
def test_official_command_is_staged_separately_from_user_home(paths, client, monkeypatch):
    path = config(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    cli = Path.home() / ".local/bin" / ("codex" if client == "codex" else "claude")
    cli.parent.mkdir(parents=True)
    cli.touch(mode=0o700)
    is_codex = client == "codex"
    orig = (
        'model = "unrelated"\n[mcp_servers.other]\ncommand = "client-secret"\n'
        if is_codex
        else '{"mcpServers":{"other":{"command":"client-secret"}},"theme":"light"}'
    )
    path.write_text(orig)
    calls = []

    def run(args, *, env, cwd, check, timeout, stdin, stdout, stderr):
        calls.append(args)
        assert "CLIENT_SECRET" not in env and env["HOME"] == cwd != str(Path.home())
        assert check and timeout > 0 and stdin == stdout == stderr == subprocess.DEVNULL
        assert path.read_text() == orig
        assert args[:3] == [str(cli), "mcp", "add"]
        start = args.index("--")
        assert args[3:start] == (
            ["jarvis"] if is_codex else ["--scope", "user", "--transport", "stdio", "jarvis"]
        )
        assert args[start + 1 : start + 4] == [str(paths[1]), "--vault", str(paths[0])]
        temp = Path(cwd) / m._CLIENTS[client][1]
        server = {"command": args[start + 1], "args": args[start + 2 :]}
        if is_codex:
            temp.write_text(
                "[mcp_servers.jarvis]\ncommand = "
                + json.dumps(server["command"], ensure_ascii=False)
                + "\nargs = "
                + json.dumps(server["args"], ensure_ascii=False)
                + "\n"
            )
        else:
            temp.write_text(
                json.dumps(
                    {
                        "mcpServers": {"jarvis": {"type": "stdio", **server, "env": {}}},
                        "telemetry": "generated",
                    }
                )
            )

    monkeypatch.setattr(subprocess, "run", run)
    result = m.connect(*paths, client, "suggest")
    assert result["state"] == "configured" and result["access"] == "suggest"
    assert "client-secret" not in str(result)
    assert "client-secret" in path.read_text() and "generated" not in path.read_text()
    data = (tomllib.loads if is_codex else json.loads)(path.read_text())
    servers = data["mcp_servers" if is_codex else "mcpServers"]
    assert list(servers) == ["other", "jarvis"]
    assert m.connect(*paths, client, "suggest") == result and len(calls) == 1


@pytest.mark.parametrize(
    ("contents", "expected"),
    [
        ('{"mcpServers":{"jarvis":{"command":"secret-other-config"}}}', "different"),
        ('{"mcpServers":{"jarvis":null}}', "different"),
        ('{"mcpServers":{"jarvis":{"disabled":true}}}', "different"),
        ('{"mcpServers":{"jarvis":{"url":"secret-other-config"}}}', "different"),
        ('{"mcpServers":{},"mcpServers":{}}', "invalid"),
        ('{"mcpServers":[]}', "invalid"),
        ("[]", "invalid"),
        ('{"bad":secret-other-config}', "invalid"),
    ],
)
def test_broken_or_conflicting_config_left_intact(paths, contents, expected):
    path = config("workbuddy")
    path.parent.mkdir()
    path.write_text(contents)
    row = status(paths, "workbuddy")
    assert row["state"] == expected and "secret-other-config" not in str(row)
    with pytest.raises(ValueError) as err:
        m.connect(*paths, "workbuddy", "read")
    assert "secret-other-config" not in str(err.value)
    assert path.read_text() == contents


@pytest.mark.parametrize("directory", [True, False])
def test_no_writes_through_linked_settings(paths, directory):
    path = config("workbuddy")
    dest = paths[0] / path.name
    dest.write_text("{}")
    if directory:
        path.parent.symlink_to(dest.parent)
    else:
        path.parent.mkdir()
        path.symlink_to(dest)
    assert status(paths, "workbuddy")["state"] == "invalid"
    with pytest.raises(ValueError):
        m.connect(*paths, "workbuddy", "capture")
    assert dest.read_text() == "{}"


def test_registration_race_never_overwrites_other_edits(paths, monkeypatch):
    path = config("workbuddy")
    path.parent.mkdir()
    path.write_text("{}")
    write = m._atomic_write

    def external_edit(*args, **kwargs):
        path.write_text('{"other":"new"}')
        write(*args, **kwargs)

    monkeypatch.setattr(m, "_atomic_write", external_edit)
    with pytest.raises(ValueError):
        m.connect(*paths, "workbuddy", "read")
    assert json.loads(path.read_text()) == {"other": "new"}


def test_reject_unknown_client_permissions_and_missing_jarvis(paths):
    for args in [("../something", "read"), (["codex"], "read"), ("codex", "custom")]:
        with pytest.raises(ValueError):
            m.connect(*paths, *args)
    paths[1].unlink()
    with pytest.raises(ValueError):
        m.connect(*paths, "workbuddy", "capture")
    assert not list(Path.home().iterdir())


def test_nonstandard_cli_on_repo_path_is_ignored(paths, monkeypatch):
    fake = paths[0] / "codex"
    fake.touch(mode=0o700)
    monkeypatch.setenv("PATH", str(fake.parent))
    monkeypatch.chdir(fake.parent)
    assert m._cli("codex") != fake
