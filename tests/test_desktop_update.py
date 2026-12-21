"""Release packaging, offline rollback and validation. No live user environment or network."""

import json
import os
from hashlib import sha256
from zipfile import ZipFile

import pytest

from macos import update


def bundle(tmp_path, version="0.19.0"):
    bundle = tmp_path / f"Jarvis-{version}-release.zip"
    with ZipFile(bundle, "w") as z:
        for file in update.asset_names(version):
            z.writestr(f"Jarvis-{version}/{file}", b"fixture")

    return bundle


def test_signed_feed_is_bound_to_release_and_key(tmp_path):
    pytest.importorskip("cryptography")
    from scripts import sign_update

    path = tmp_path / "secret" / "release.key"
    public = sign_update.initialize(path)
    assert path.stat().st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        sign_update.initialize(path)
    asset = bundle(tmp_path)
    manifest = sign_update.sign(asset, "0.19.0", "更新说明", path, public)
    message = manifest["payload"].encode()
    data = json.loads(message)
    assert data["sha256"] == sha256(asset.read_bytes()).hexdigest()
    assert data["version"] == "0.19.0" and data["size"] == asset.stat().st_size
    assert data["notes"] == "更新说明"
    from base64 import b64decode

    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    key = Ed25519PublicKey.from_public_bytes(b64decode(public))
    key.verify(b64decode(manifest["signature"]), message)
    with pytest.raises(InvalidSignature):
        key.verify(b64decode(manifest["signature"]), message + b" ")
    with pytest.raises(ValueError):
        sign_update.sign(
            asset, "0.19.0", "更新说明", path, sign_update.initialize(path.parent / "new.key")
        )
    with pytest.raises(ValueError):
        sign_update.sign(asset, "0.20.0", "更新说明", path, public)
    os.chmod(path, 0o644)
    with pytest.raises(ValueError):
        sign_update.sign(asset, "0.19.0", "更新说明", path, public)


def test_custom_cli_wrapper_is_not_replaced(tmp_path):
    from base64 import urlsafe_b64encode
    from importlib.metadata import PathDistribution

    entry = tmp_path / "bin/jarvis"
    entry.parent.mkdir()
    entry.write_bytes(b"original")
    digest = urlsafe_b64encode(sha256(entry.read_bytes()).digest()).decode().rstrip("=")
    metadata = tmp_path / "lib/jarvis_local_kb-0.18.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "RECORD").write_text(f"../bin/jarvis,sha256={digest},8\n")
    dist = PathDistribution(metadata)
    assert update.owns_entry(entry, dist)
    entry.write_bytes(b"modified")
    assert not update.owns_entry(entry, dist)
    (metadata / "RECORD").write_text("../bin/jarvis,,\n")
    assert not update.owns_entry(entry, dist)


def test_only_matching_bundle_is_staged(tmp_path):
    stage = tmp_path / "stage"
    stage.mkdir()
    asset = bundle(tmp_path)
    digest = sha256(asset.read_bytes()).hexdigest()
    for bad, version in [("0" * 64, "0.19.0"), (digest, "0.19.1"), (digest, "../0.19.0")]:
        with pytest.raises(ValueError):
            update.stage_bundle(asset, bad, version, stage)
    assert not list(stage.iterdir())
    app, wheel = update.stage_bundle(asset, digest, "0.19.0", stage)
    assert app.read_bytes() == wheel.read_bytes() == b"fixture"
    assert all(path.parent == stage for path in (app, wheel))


@pytest.mark.parametrize(
    "current,target",
    [("0.19.0", "0.19.0"), ("0.20.0", "0.19.0"), ("0.1.0", "0.19.0b1"), ("0.18.0", "00.19.0")],
)
def test_no_reinstall_or_downgrade(current, target):
    with pytest.raises(ValueError):
        update.check_versions(current, target)


def test_runtime_rollback_after_partial_install(tmp_path):
    packages = tmp_path / "lib"
    packages.mkdir()
    old = packages / "jarvis_local_kb-0.18.0.dist-info"
    new = packages / "jarvis_local_kb-0.19.0.dist-info"
    app = packages / "jarvis"
    entry = tmp_path / "bin/jarvis"
    entry.parent.mkdir()
    entry.write_bytes(b"old cli")
    for directory in (app, old):
        directory.mkdir()
        (directory / "sample").write_bytes(b"old data")
    with (
        pytest.raises(RuntimeError, match="simulated"),
        update.replace_runtime(entry, packages, "0.18.0", "0.19.0"),
    ):
        assert not old.exists() and not app.exists() and not entry.exists()
        entry.write_bytes(b"new cli")
        app.mkdir()
        new.mkdir()
        raise RuntimeError("simulated desktop update failure")
    assert entry.read_bytes() == b"old cli"
    assert not new.exists()
    assert all((directory / "sample").read_bytes() == b"old data" for directory in (app, old))
    new.mkdir()
    with pytest.raises(ValueError), update.replace_runtime(entry, packages, "0.18.0", "0.19.0"):
        pytest.fail("must not overwrite a conflicting distribution")
    assert new.is_dir() and old.is_dir()
