"""Validate the macOS binary with a disposable vault and hidden WebKit window."""

import json
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

APP = Path(sys.argv[1]).absolute()
BINARY = APP / "Contents/MacOS/Jarvis" if APP.is_dir() else APP
ROOT = Path(__file__).resolve().parents[1]


def can_connect(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def wait_for_port(port, target):
    for _ in range(100):
        if can_connect(port) == target:
            return
        time.sleep(0.1)
    raise AssertionError(f"Expected open={target} for port {port}")


def check(config_file, settings, *, should_pass=True):
    config_file.write_text(json.dumps(settings, ensure_ascii=False))
    result = subprocess.run(
        [BINARY, "--smoke", config_file], capture_output=True, timeout=100, text=True, check=False
    )
    if should_pass:
        assert result.returncode == 0 and "PASS:" in result.stdout, result
        print(result.stdout.strip(), flush=True)
    else:
        assert result.returncode == 1 and "FAIL:" in result.stderr, result
        print("PASS: incompatible service rejected", flush=True)


with TemporaryDirectory(prefix="jarvis-desktop-") as root:
    test = Path(root).resolve()
    vault = test / "测试 库"
    vault.mkdir()
    alias = test / "alias"
    alias.symlink_to(vault)
    other = test / "second" / vault.name
    other.mkdir(parents=True)
    config = test / "desktop.json"
    if len(sys.argv) > 2:
        cli = Path(sys.argv[2]).absolute()
    else:
        # Run from source without depending on a globally installed jarvis command.
        cli = test / "jarvis"
        cli.write_text(
            "#!/bin/sh\n"
            f"cd {shlex.quote(str(ROOT))} || exit 1\n"
            f'exec {shlex.quote(sys.executable)} -m jarvis.cli "$@"\n'
        )
        cli.chmod(0o700)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = {"executable": str(cli), "vault": str(alias), "port": port}
    check(config, settings)
    wait_for_port(port, False)
    print("PASS: owned service stopped", flush=True)
    with subprocess.Popen(
        [cli, "--vault", vault, "serve", "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as service:
        try:
            wait_for_port(port, True)
            check(config, {**settings, "vault": str(other)}, should_pass=False)
            check(config, {**settings, "executable": str(test / "missing")})
            assert service.poll() is None and can_connect(port)
            print("PASS: reused service left running", flush=True)
        finally:
            service.terminate()
    assert not any(vault.iterdir()) and not any(other.iterdir())
    print("PASS: vault contents unchanged")
