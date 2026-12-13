import json
import sys
from subprocess import run

import pytest
from fastapi.testclient import TestClient

from jarvis.api import create_app


@pytest.mark.parametrize("occupied", [True, False])
def test_open_uses_only_the_server_that_just_started(tmp_path, monkeypatch, capsys, occupied):
    import webbrowser
    from threading import Event

    import uvicorn

    from jarvis import cli

    opened = Event()

    async def startup(server, sockets=None):
        if occupied:
            raise SystemExit(3)
        server.started = True

    async def main_loop(server):
        assert opened.wait(2)
        server.started = False  # No real sockets to shut down.

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(uvicorn.Server, "startup", startup)
    monkeypatch.setattr(uvicorn.Server, "main_loop", main_loop)
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.set())
    args = cli.parser().parse_args(["--vault", str(tmp_path), "serve", "--port", "9888", "--open"])
    if occupied:
        with pytest.raises(SystemExit):
            cli.run(args)
        out = capsys.readouterr()
        assert "--port" in out.err and not out.out and not opened.is_set()
    else:
        cli.run(args)
        assert "http://127.0.0.1:9888" in capsys.readouterr().out and opened.is_set()


def test_script_contract(tmp_path):
    command = [sys.executable, "-m", "jarvis.cli", "--vault", str(tmp_path / "space")]

    def invoke(*args):
        return json.loads(run([*command, *args], capture_output=True, check=True).stdout)

    first = invoke("remember", "偏好", "中文", "--fact")
    assert invoke("read", first["id"])["body"] == "中文"
    next_note = invoke("remember", "偏好", "English", "--fact", "--expected", first["sha256"])
    assert next_note["action"] == "corrected"
    assert not invoke("recall", "中文")
    assert invoke("recall", "English")[0]["id"] == first["id"]
    assert invoke("backup", str(tmp_path / "backup.zip"))["files"] == 2


def test_watcher_runtime(tmp_path):
    inbox = tmp_path / "receive"
    inbox.mkdir()
    vault = tmp_path / "vault"
    with pytest.raises(ValueError):
        create_app(vault, read_only=True, watch=inbox)
    with TestClient(
        create_app(vault, watch=inbox), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    ) as c:
        assert c.get("/api/workspace").json()["watch"]["folder"] == inbox.name
    assert not vault.exists()


def test_built_client_when_available(tmp_path):
    from jarvis.api import STATIC

    if not (STATIC / "index.html").exists():
        pytest.skip("Build the client to exercise the web entry point")
    assert (STATIC / "THIRD_PARTY.md").is_file()
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as c:
        html = c.get("/")
        assert html.status_code == 200
        assert 'src="/assets/' in html.text
        assert "frame-ancestors 'none'" in html.headers["content-security-policy"]
        for file in (STATIC / "assets").iterdir():
            assert c.get("/assets/" + file.name).status_code == 200


def test_timeline_api_cli_agree_and_show_revisions(tmp_path):
    from jarvis.capture import Memory, capture
    from jarvis.engine import Engine

    engine = Engine(tmp_path)
    n = capture(
        engine.store,
        "codex",
        Memory(title="会期", body="周五", source="首次录入", scope="studio", kind="decision"),
        confirmed=True,
    )
    engine.edit(n["id"], n["sha256"], {"body": "周六"})
    with TestClient(
        create_app(tmp_path, read_only=True), base_url="http://127.0.0.1", headers={"X-Jarvis": "1"}
    ) as client:
        report = client.get("/api/timeline").json()
    first = report["events"][0]
    assert first["before"]["agent"] == "codex" and first["agent"] == "jarvis"
    cmd = [
        sys.executable,
        "-m",
        "jarvis.cli",
        "--vault",
        str(tmp_path),
        "timeline",
        "--scope",
        "studio",
        "--decisions",
        "--limit",
        "1",
    ]
    assert json.loads(run(cmd, check=True, capture_output=True).stdout)["events"] == [first]


def test_password_confirmation_and_refusing_echo(monkeypatch):
    import getpass

    from jarvis.cli import _password

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    responses = iter([" temporary  ", " temporary  ", "first", "different", "  "])
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: next(responses))
    assert _password(confirm=True) == " temporary  "
    with pytest.raises(ValueError, match="不一致"):
        _password(confirm=True)
    with pytest.raises(ValueError, match="不能为空"):
        _password(confirm=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    with pytest.raises(ValueError, match="交互式"):
        _password(confirm=False)


def test_cli_never_writes_plaintext_as_encrypted(tmp_path):
    archive = tmp_path / "data.jarvis"
    result = run(
        [sys.executable, "-m", "jarvis.cli", "--vault", str(tmp_path / "a"), "backup", str(archive)],
        check=False,
        capture_output=True,
    )
    assert result.returncode and b"--encrypt" in result.stderr and not archive.exists()
