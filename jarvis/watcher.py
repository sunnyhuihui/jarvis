"""Explicit, session-scoped local inbox for a running Jarvis server."""

import os
import stat
from pathlib import Path
from threading import Event, Lock, Thread

from .engine import Engine
from .ingest import EXTENSIONS, MAX_BYTES

_BATCH = 8


def _signature(info):
    if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        return (info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size)
    return None


def _candidates(directory):
    current = {}
    with os.scandir(directory) as entries:
        for entry in entries:
            name = entry.name
            if name.startswith((".", "~$")) or Path(name).suffix.lower() not in EXTENSIONS:
                continue
            try:
                key = _signature(entry.stat(follow_symlinks=False))
            except FileNotFoundError:
                continue
            if key is not None:
                current[name] = key
    return current


def _read(directory, name, key):
    # The directory descriptor pins the selected folder, even if renamed during a scan.
    # O_NONBLOCK prevents a newly substituted pipe from freezing the worker.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        if _signature(os.fstat(fd)) != key:
            return None
        if not 0 < key[-1] <= MAX_BYTES:
            raise ValueError("文件为空或超过 20 MiB")
        data = stream.read(MAX_BYTES + 1)
        if len(data) != key[-1] or _signature(os.fstat(fd)) != key:
            return None
        latest = os.stat(name, dir_fd=directory, follow_symlinks=False)
        return data if _signature(latest) == key else None


class Inbox:
    def __init__(self, engine: Engine, folder: Path):
        path = Path(folder).expanduser()
        if path.is_symlink() or not path.is_dir():
            raise ValueError("收件目录必须是已存在的独立文件夹，不能是符号链接")
        self.folder = path.resolve()
        root = engine.store.root
        if self.folder.is_relative_to(root) or root.is_relative_to(self.folder):
            raise ValueError("收件目录与知识库目录必须相互独立")
        self._identity = self.folder.stat()
        self.engine = engine
        self._scan_lock = Lock()
        self._state_lock = Lock()
        self._stop = Event()
        self._thread = None
        self._previous = {}
        self._done = set()
        self._counts = {"imported": 0, "duplicates": 0}
        self._errors = {}

    def status(self) -> dict:
        with self._state_lock:
            errors = list(self._errors.values())[-10:]
            return {"folder": self.folder.name, **self._counts, "errors": errors}

    def scan(self) -> None:
        with self._scan_lock:
            try:
                directory = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    if not os.path.samestat(self._identity, os.fstat(directory)):
                        raise OSError("directory replaced")
                    self._process(directory)
                finally:
                    os.close(directory)
            except OSError:
                self._previous = {k: v for k, v in self._previous.items() if k in self._done}
                with self._state_lock:
                    self._errors[None] = "收件目录已更换或无法访问，请检查后重启服务"

    def _process(self, directory):
        current = _candidates(directory)
        stable = {name for name, key in current.items() if self._previous.get(name) == key}
        self._previous = current
        self._done.intersection_update(stable)
        with self._state_lock:
            self._errors = {name: error for name, error in self._errors.items() if name in self._done}
        for name in sorted(stable - self._done)[:_BATCH]:
            if self._stop.is_set():
                break
            try:
                data = _read(directory, name, current[name])
                if data is None or self._stop.is_set():
                    continue
                _, action = self.engine.ingest(name, data)
            except Exception as exc:  # noqa: BLE001 - isolate each parser failure in the background worker
                message = str(exc) if isinstance(exc, ValueError) else "读取或导入失败"
                with self._state_lock:
                    self._errors[name] = f"{name} · {message}".encode(errors="replace").decode()
            else:
                with self._state_lock:
                    self._counts["duplicates" if action == "duplicate" else "imported"] += 1
            self._done.add(name)

    def _run(self):
        while not self._stop.is_set():
            self.scan()
            self._stop.wait(10)

    def start(self) -> None:
        with self._state_lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = Thread(target=self._run, name="jarvis-inbox", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
