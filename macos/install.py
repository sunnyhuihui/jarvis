"""Install a trusted Jarvis desktop ZIP in the current user's Applications folder."""

import filecmp
import os
import plistlib
import re
import stat
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

BUNDLE = "local.jarvis.knowledge.desktop"
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"


def bundle_version(app):
    info = app / "Contents/Info.plist"
    binary = app / "Contents/MacOS/Jarvis"
    if info.resolve() != info or binary.resolve() != binary or not os.access(binary, os.X_OK):
        return None
    try:
        data = plistlib.loads(info.read_bytes())
    except (OSError, plistlib.InvalidFileException):
        return None
    if not isinstance(data, dict) or data.get("CFBundleIdentifier") != BUNDLE:
        return None
    version = data.get("CFBundleShortVersionString")
    if (
        data.get("CFBundleExecutable") == "Jarvis"
        and isinstance(version, str)
        and re.fullmatch(VERSION, version)
    ):
        return version
    return None


def verify(app):
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", app], check=True)


def unpack(package, stage):
    with ZipFile(package) as archive:
        roots = set()
        for member in archive.infolist():
            path = Path(member.filename)
            if (
                not path.parts
                or path.is_absolute()
                or ".." in path.parts
                or stat.S_ISLNK(member.external_attr >> 16)
            ):
                raise ValueError("安装包包含不安全的路径")
            roots.add(path.parts[0])
        if roots != {"Jarvis.app"}:
            raise ValueError("请选择仅包含 Jarvis.app 的新版安装包")
    subprocess.run(["/usr/bin/ditto", "-x", "-k", package, stage], check=True)
    app = stage / "Jarvis.app"
    version = bundle_version(app)
    label = re.fullmatch(rf"Jarvis-({VERSION})-macos-universal\.zip", package.name)
    if not version or (label and label[1] != version):
        raise ValueError("应用标识或版本不符")
    verify(app)
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if info.get("CFBundleName") != "Jarvis" or info.get("CFBundleDisplayName") != "Jarvis":
        raise ValueError("请选择名称为 Jarvis 的新版桌面应用")
    return app, version


def install(package, home):
    apps = home.resolve() / "Applications"
    if apps.is_symlink():
        raise ValueError("应用目录是符号链接，请手动核对")
    apps.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=apps, prefix=".jarvis-install-") as temp:
        stage = Path(temp)
        incoming, version = unpack(package, stage)
        target = apps / incoming.name
        previous = []
        for old in [*apps.glob("Jarvis*.app"), *apps.glob("Jarvis-*/Jarvis.app")]:
            current = bundle_version(old)
            if not current:
                continue
            if old.parent == apps and old.name not in {"Jarvis.app", f"Jarvis {current}.app"}:
                continue
            if old.parent != apps and old.parent.name != f"Jarvis-{current}":
                continue
            if tuple(map(int, current.split("."))) > tuple(map(int, version.split("."))):
                raise ValueError(f"已安装更新的 Jarvis {current}，已取消降级")
            verify(old)
            if (
                old == target
                and current == version
                and all(
                    (old / path).is_file()
                    and (incoming / path).is_file()
                    and filecmp.cmp(old / path, incoming / path, shallow=False)
                    for path in ("Contents/MacOS/Jarvis", "Contents/_CodeSignature/CodeResources")
                )
            ):
                continue
            previous.append((old, current))
        if target.is_symlink() or (target.exists() and not bundle_version(target)):
            raise ValueError("安装位置已被其他文件占用，不会覆盖")

        # Back up every candidate before moving any app. Never move its enclosing folder.
        for old, current in previous:
            folder = home / "Library/Application Support/Jarvis/desktop-backups"
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            backup = folder / f"Jarvis-{current}-{uuid4().hex[:12]}.zip"
            subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", old, backup], check=True)
            with ZipFile(backup) as archive:
                if archive.testzip():
                    raise ValueError("旧版备份校验失败，已取消安装")
            print(f"已备份 {old} → {backup}")

        moved = []
        try:
            for i, (old, _) in enumerate(previous):
                moved.append((old.rename(stage / f"previous-{i}"), old))
            if not target.exists():
                incoming.rename(target)
        except OSError:
            for copy, old in reversed(moved):
                copy.rename(old)
            raise
        for _, old in moved:
            if old.parent != apps:
                with suppress(OSError):
                    old.parent.rmdir()  # Only empty legacy folders.
        return target


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.platform != "darwin":
        sys.exit("在 macOS 上运行 python3 macos/install.py <Jarvis 桌面 ZIP>")
    try:
        print("已安装", install(Path(sys.argv[1]), Path.home()))
    except (OSError, ValueError, BadZipFile, subprocess.CalledProcessError) as exc:
        sys.exit(f"安装失败，请检查版本、权限和安装包完整性。{exc}")
