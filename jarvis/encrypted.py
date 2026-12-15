"""Authenticated, password-protected Jarvis backups. No change to the plaintext ZIP command."""

import os
import re
import shutil
import stat
import tempfile
import zlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .backup import _CONTENT, _ORIGINAL, _write
from .journal import PROGRESS
from .ledger import PATH as GOVERNANCE
from .store import ORIGINALS, Store

try:
    from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
except ImportError:
    Argon2id = None

# Version 1 fixes the KDF cost. The file cannot select CPU or memory parameters.
_MAGIC = b"JARVIS\x00\x01"
_HEADER = len(_MAGIC) + 16 + 12  # magic, per-backup salt, GCM nonce
_TAG = 16
_CHUNK = 1024 * 1024
_MAX_BYTES = 32 * 1024**3
_MAX_FILES = 100_000
_BAD_AUTH = "口令错误或加密备份已损坏"


def _cipher(header, password):
    if Argon2id is None:
        raise ValueError("请先安装 Jarvis 的 crypto 扩展")
    if not isinstance(password, str) or not password.strip():
        raise ValueError("备份口令不能为空")
    try:
        kdf = Argon2id(
            salt=header[len(_MAGIC) : -12], length=32, iterations=3, lanes=4, memory_cost=64 * 1024
        )
        key = kdf.derive(password.encode("utf-8"))
        return Cipher(algorithms.AES(key), modes.GCM(header[-12:]))
    except UnsupportedAlgorithm:
        raise ValueError("当前加密库不支持 Argon2id 或 AES-GCM，请检查 crypto 扩展") from None


class _EncryptedStream:
    """A non-seekable ZipFile sink. Only ciphertext reaches the temporary output file."""

    def __init__(self, output, password):
        header = _MAGIC + os.urandom(28)
        self.writer = _cipher(header, password).encryptor()
        self.writer.authenticate_additional_data(header)
        self.output = output
        output.write(header)

    def write(self, data):
        if self.output.tell() + len(data) > _HEADER + _MAX_BYTES:
            raise ValueError("备份压缩后超过大小限制")
        self.output.write(self.writer.update(data))
        return len(data)

    def flush(self):
        self.output.flush()

    def finish(self):
        self.output.write(self.writer.finalize())
        self.output.write(self.writer.tag)
        self.output.flush()
        os.fsync(self.output.fileno())


def _target(destination):
    path = Path(destination).expanduser()
    parent = path.parent.resolve(strict=True)
    target = parent / path.name
    if not path.name or not parent.is_dir() or os.path.lexists(target):
        raise ValueError("请在已有目录中指定尚不存在的目标")
    return target


def _manifest(archive):
    """Enforce the writer's file types and paths before extracting any members."""
    files = archive.infolist()
    total = sum(entry.file_size for entry in files)
    if not files or len(files) > _MAX_FILES or total > _MAX_BYTES:
        raise ValueError("备份为空或超过文件数量、大小限制")
    paths = set()
    originals = 0
    for entry in files:
        name = entry.orig_filename
        path = Path(name)
        if (
            not stat.S_ISREG(entry.external_attr >> 16)
            or entry.compress_type != ZIP_DEFLATED
            or entry.flag_bits & 1
            or path.is_absolute()
            or path.as_posix() != name
            or name != entry.filename
            or not path.parts
            or len(path.parts) > 128
            or re.search(r"[\\:\x00-\x1f]", name)
            or path in paths
        ):
            raise ValueError("备份中存在不安全或重复的文件")
        paths.add(path)
        if path in (PROGRESS, GOVERNANCE, Path("HOME.md")):
            continue
        if path.parts[0] not in _CONTENT or any(p.startswith((".", "~$")) for p in path.parts):
            raise ValueError("备份包含范围外的路径")
        if path.parent == ORIGINALS and _ORIGINAL.fullmatch(path.name):
            originals += 1
        elif "originals" in path.parts or not name.endswith(".md"):
            raise ValueError("备份中存在无法识别的附件或文件类型")
    return {"files": len(files), "bytes": total, "originals": originals, "skipped": 0}


def encrypt(store: Store, destination: Path, password: str) -> dict:
    """Apply the regular backup policy and publish an encrypted file without overwriting."""
    if not store.root.is_dir() or store.root.is_symlink():
        raise ValueError("知识库目录不存在或已更换")
    target = _target(destination)
    if Path(destination).expanduser().absolute().is_relative_to(store.root) or any(
        p.samefile(store.root) for p in target.parents
    ):
        raise ValueError("备份文件必须放在知识库外")
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".jarvis-encrypted-") as temporary:
        stream = _EncryptedStream(temporary, password)
        with store.transaction(), ZipFile(stream, "w") as archive:
            totals = _write(store, archive)
            _manifest(archive)
        stream.finish()
        os.link(temporary.name, target)
    return totals


def _decrypt(source, output, password):
    info = os.fstat(source.fileno())
    remaining = info.st_size - _HEADER - _TAG
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < remaining <= _MAX_BYTES:
        raise ValueError("无效或过大的加密备份文件")
    header = source.read(_HEADER)
    if len(header) != _HEADER or not header.startswith(_MAGIC):
        raise ValueError("无法识别加密备份格式或版本")
    reader = _cipher(header, password).decryptor()
    reader.authenticate_additional_data(header)
    while remaining:
        block = source.read(min(_CHUNK, remaining))
        if not block:
            raise ValueError(_BAD_AUTH)
        output.write(reader.update(block))
        remaining -= len(block)
    tag = source.read(_TAG + 1)
    if len(tag) != _TAG:
        raise ValueError(_BAD_AUTH)
    try:
        output.write(reader.finalize_with_tag(tag))
    except InvalidTag:
        raise ValueError(_BAD_AUTH) from None
    output.seek(0)


def _new_file(folder, path):
    """Create directories and files relative to held directories, never through symlinks."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(folder, flags)
    try:
        for part in path.parts[:-1]:
            try:
                os.mkdir(part, 0o700, dir_fd=directory)
            except FileExistsError:
                pass
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        create = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        return os.fdopen(os.open(path.name, create, 0o600, dir_fd=directory), "wb")
    finally:
        os.close(directory)


def _extract(archive, folder):
    for entry in archive.infolist():
        with archive.open(entry) as source, _new_file(folder, Path(entry.filename)) as output:
            shutil.copyfileobj(source, output, _CHUNK)
            if output.tell() != entry.file_size:
                raise ValueError("恢复的文件大小与备份不一致")
            output.flush()
            os.fsync(output.fileno())


def restore(archive: Path, destination: Path, password: str) -> dict:
    """Authenticate the entire encrypted stream, then extract to a new private directory."""
    target = _target(destination)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".jarvis-restore-") as staging:
        folder = Path(staging) / "vault"
        folder.mkdir(mode=0o700)
        # The unlinked temporary file is not parsed until GCM has verified the tag.
        with tempfile.TemporaryFile(dir=staging) as plain:
            fd = os.open(Path(archive).expanduser(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as source:
                _decrypt(source, plain, password)
            try:
                with ZipFile(plain) as package:
                    totals = _manifest(package)
                    _extract(package, folder)
            except (BadZipFile, zlib.error, EOFError, NotImplementedError) as exc:
                raise ValueError("加密备份中的 ZIP 数据不完整或无效") from exc
        # Reserve rather than replacing a pre-existing empty directory on POSIX.
        target.mkdir(mode=0o700)
        try:
            os.replace(folder, target)
        except BaseException:
            target.rmdir()
            raise
    return totals
