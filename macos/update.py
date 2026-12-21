"""Apply a verified release to an existing per-user Jarvis virtual environment.

The running app supplies the digest from its signed feed. Never execute scripts
from the downloaded release, start other services, or operate on a vault here.
"""

import fcntl
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import sysconfig
from base64 import urlsafe_b64encode
from contextlib import contextmanager
from importlib.metadata import distribution
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from zipfile import BadZipFile, ZipFile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import install as desktop
else:
    from . import install as desktop


def check_versions(current, target):
    for value in (current, target):
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}", value):
            raise ValueError("版本号无效")
    if tuple(map(int, current.split("."))) >= tuple(map(int, target.split("."))):
        raise ValueError("只允许升级到更新的正式版")


def asset_names(version):
    return f"Jarvis-{version}-macos-universal.zip", f"jarvis_local_kb-{version}-py3-none-any.whl"


def stage_bundle(package, digest, version, stage):
    """Read the hash-checked bytes, never paths supplied by ZIP entries."""
    if package.is_symlink() or package.name != f"Jarvis-{version}-release.zip":
        raise ValueError("更新文件名不符")
    if not package.is_file() or not 0 < package.stat().st_size <= 128 * 1024**2:
        raise ValueError("更新包大小不符")
    data = package.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("更新包校验失败")
    app, wheel = asset_names(version)
    with ZipFile(BytesIO(data)) as archive:
        for name in (app, wheel):
            key = f"Jarvis-{version}/{name}"
            if archive.namelist().count(key) != 1 or archive.getinfo(key).file_size > 128 * 1024**2:
                raise ValueError("更新包中的文件缺失或重复")
            (stage / name).write_bytes(archive.read(key))
    return stage / app, stage / wheel


@contextmanager
def replace_runtime(entry, packages, current, target):
    """Keep the exact old files on this volume until both installs succeed."""
    module = packages / "jarvis"
    old = packages / f"jarvis_local_kb-{current}.dist-info"
    new = packages / f"jarvis_local_kb-{target}.dist-info"
    if not entry.is_file() or not old.is_dir() or not module.is_dir() or os.path.lexists(new):
        raise ValueError("需要使用标准的 Jarvis 虚拟环境")
    if any(p.is_symlink() for p in (entry, old, module)):
        raise ValueError("无法自动更新软链接安装")
    backup = Path(mkdtemp(dir=packages, prefix=".jarvis-rollback-"))
    moved = []
    try:
        for n, path in enumerate((module, old, entry)):
            moved.append((path.rename(backup / str(n)), path))
        yield
    except BaseException:
        # On rollback failure, keep the backup for recovery.
        if len(moved) == 3 and os.path.lexists(new):
            new.rename(backup / "new-metadata")
        for n, (saved, path) in enumerate(reversed(moved)):
            if os.path.lexists(path):
                path.rename(backup / f"new-{n}")
            saved.rename(path)
        shutil.rmtree(backup, ignore_errors=True)
        raise
    else:
        shutil.rmtree(backup, ignore_errors=True)


def install_wheel(wheel, entry, target):
    # Never consult an index, change other dependencies, or run a source build.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ}
    env.update(PIP_CONFIG_FILE=os.devnull, UV_OFFLINE="1", UV_PYTHON_DOWNLOADS="never")

    def run(*args):
        return subprocess.run(
            args,
            env=env,
            cwd=wheel.parent,
            check=True,
            timeout=90,
            stdin=subprocess.DEVNULL,
            capture_output=True,
        ).stdout

    if (entry.parent / "pip").is_file():
        pip = [sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
        run(*pip, "install", "--no-index", "--no-deps", "--no-compile", wheel)
        run(*pip, "check")
    else:
        candidates = [
            Path.home() / ".local/bin/uv",
            Path("/opt/homebrew/bin/uv"),
            Path("/usr/local/bin/uv"),
        ]
        uv = next((p for p in candidates if p.is_file() and os.access(p, os.X_OK)), None)
        if not uv:
            raise ValueError("未找到 pip 或 uv")
        pip = [uv, "--no-config", "--offline", "pip"]
        run(*pip, "install", "--python", sys.executable, "--no-index", "--no-deps", wheel)
        run(*pip, "check", "--python", sys.executable)

    if run(entry, "--version").decode().strip() != target:
        raise ValueError("命令行工具版本不符")
    run(sys.executable, "-I", "-c", "from jarvis.api import STATIC; (STATIC/'index.html').read_bytes()")


def owns_entry(entry, installed):
    """Do not overwrite a user-supplied wrapper or an unrelated console script."""
    for record in installed.files or ():
        if record.name == "jarvis" and record.locate().resolve() == entry:
            if not record.hash or record.hash.mode != "sha256" or record.size != entry.stat().st_size:
                return False
            actual = urlsafe_b64encode(hashlib.sha256(entry.read_bytes()).digest()).decode("ascii")
            return record.hash.value == actual.rstrip("=")
    return False


def apply(package, digest, current, target, port):
    check_versions(current, target)
    home = Path.home().resolve()
    app = home / "Applications/Jarvis.app"
    root = Path(sys.prefix).resolve()
    packages = Path(sysconfig.get_path("purelib")).resolve()
    entry = root / "bin/jarvis"
    installed = distribution("jarvis-local-kb")
    if (
        sys.prefix == sys.base_prefix
        or not (root / "pyvenv.cfg").is_file()
        or not packages.is_relative_to(root)
        or entry.resolve() != entry
        or not (packages / f"jarvis_local_kb-{current}.dist-info/RECORD").is_file()
        or desktop.bundle_version(app) != current
        or installed.version != current
        or not owns_entry(entry, installed)
    ):
        raise ValueError("请在同版本的个人虚拟环境和桌面版中更新")
    desktop.verify(app)
    # Only a single writer may enter the replacement transaction.
    with (home / "Library/Application Support/Jarvis/update.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with TemporaryDirectory(prefix="jarvis-update-") as folder:
            mac, wheel = stage_bundle(package, digest, target, Path(folder))
            with ZipFile(wheel) as archive:
                allowed = {"jarvis", f"jarvis_local_kb-{target}.dist-info"}
                for item in archive.infolist():
                    path = Path(item.filename)
                    if not path.parts or path.parts[0] not in allowed or ".." in path.parts:
                        raise ValueError("Python 安装包内容不符")
                archive.getinfo("jarvis/static/index.html")
            with socket.socket() as sock:
                sock.settimeout(2)
                if sock.connect_ex(("127.0.0.1", int(port))) == 0:
                    raise ValueError("请先停止独立运行的服务")
            with replace_runtime(entry, packages, current, target):
                install_wheel(wheel, entry, target)
                desktop.install(mac, home)


if __name__ == "__main__":
    if sys.platform != "darwin" or len(sys.argv) != 6:
        sys.exit("请在 Jarvis 桌面版中执行更新")
    try:
        apply(Path(sys.argv[1]), *sys.argv[2:])
    except (OSError, ValueError, BadZipFile, ImportError, KeyError, subprocess.SubprocessError) as exc:
        # No paths, process output or configuration values in the UI.
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
