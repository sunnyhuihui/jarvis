"""Sign the GitHub Latest update feed with a publisher-only Ed25519 key."""

import argparse
import json
import os
import plistlib
import re
import tomllib
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
KEY = Path.home() / "Library/Application Support/Jarvis Release/ed25519.key"


def public_key(key):
    return b64encode(key.public_key().public_bytes_raw()).decode("ascii")


def initialize(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(key.private_bytes_raw())
    return public_key(key)


def sign(asset, version, notes, path, public):
    if not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("更新签名密钥须为只有本人可读的普通文件")
    key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    if public_key(key) != public:
        raise ValueError("签名密钥与应用中固定的公钥不一致")
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}", version):
        raise ValueError("只签署正式版本")
    if asset.name != f"Jarvis-{version}-release.zip" or not 0 < asset.stat().st_size <= 128 * 1024**2:
        raise ValueError("完整包名称或大小不符合预期")
    if not notes.strip() or len(notes.encode()) > 12000:
        raise ValueError("请提供简明的版本说明")
    with ZipFile(asset) as archive:
        for name in (
            f"Jarvis-{version}-macos-universal.zip",
            f"jarvis_local_kb-{version}-py3-none-any.whl",
        ):
            if archive.namelist().count(f"Jarvis-{version}/{name}") != 1:
                raise ValueError("完整包中的文件缺失或重复")
        if archive.testzip():
            raise ValueError("完整包损坏")
    payload = json.dumps(
        {
            "product": "local.jarvis.knowledge.desktop",
            "version": version,
            "size": asset.stat().st_size,
            "sha256": sha256(asset.read_bytes()).hexdigest(),
            "notes": notes,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return {"payload": payload, "signature": b64encode(key.sign(payload.encode())).decode("ascii")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", type=Path, default=KEY)
    parser.add_argument(
        "--init", action="store_true", help="Create a NEW publisher key and print its public key"
    )
    parser.add_argument("bundle", nargs="?", type=Path)
    args = parser.parse_args()
    if args.init:
        print(initialize(args.key))
        return
    if not args.bundle:
        parser.error("请指定 Jarvis 版本完整包")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    public = plistlib.loads((ROOT / "macos/Info.plist").read_bytes())["JarvisUpdatePublicKey"]
    first = (ROOT / "CHANGELOG.md").read_text().split("\n## ", 2)[1]
    title, _, notes = first.partition("\n")
    if not title.startswith(version + " · "):
        raise ValueError("CHANGELOG 第一节应为本次发布版本")
    feed = sign(args.bundle, version, notes.strip(), args.key, public)
    target = args.bundle.with_name("Jarvis-update.json")
    with target.open("x", encoding="utf-8") as f:
        json.dump(feed, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("已签署", target.name, version)


if __name__ == "__main__":
    main()
