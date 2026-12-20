"""Optional on-device recognition. No documents are sent to external services."""

import json
import os
import re
import subprocess
import sys
import threading
from importlib.util import find_spec
from pathlib import Path

_BUSY = threading.Lock()


def _vision():
    if sys.platform != "darwin":
        return []
    helper = os.environ.get("JARVIS_VISION_HELPER", "")
    if helper:
        return (
            [helper]
            if Path(helper).is_absolute() and os.access(helper, os.X_OK) and Path(helper).is_file()
            else []
        )
    toolchain = Path("/Library/Developer/CommandLineTools/usr/bin/swift")
    if not toolchain.is_file():
        toolchain = Path(
            "/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/swift"
        )
    return (
        ["/usr/bin/swift", str(Path(__file__).with_name("Recognize.swift").resolve())]
        if toolchain.is_file()
        else []
    )


def _model():
    if find_spec("faster_whisper") is None:
        return None
    local = os.environ.get("JARVIS_WHISPER_MODEL")
    snapshots = Path.home() / ".cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots"
    choices = [Path(local).expanduser()] if local else sorted(snapshots.glob("*"))
    for path in choices:
        if path.is_absolute() and all(
            (path / name).is_file() for name in ("config.json", "tokenizer.json", "model.bin")
        ):
            return path.resolve()
    return None


def capabilities():
    return {"ocr": bool(_vision()), "voice": bool(_model())}


def _run(command, data, timeout):
    if not _BUSY.acquire(blocking=False):
        raise ValueError("本机正在识别另一份文件，请稍后重试。")
    try:
        result = subprocess.run(
            command,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("本机识别不可用或超时，请检查组件或拆分资料。") from None
    finally:
        _BUSY.release()
    if result.returncode == 3 and "--dictate" in command:
        raise ValueError("请将每次语音输入控制在一分钟以内。")
    if result.returncode == 3:
        raise ValueError("录音超过 30 分钟，请拆分后导入。")
    if result.returncode:
        raise ValueError("本机识别失败，请检查格式、文件和本地组件。")
    return result.stdout.decode()


def recognize(data, pages=()):
    command = _vision()
    if not command:
        raise ValueError("本机未找到 macOS 文字识别组件。可关闭识别后保留原件。")
    if len(pages) > 50:
        raise ValueError("单次最多识别 50 页扫描件，请先拆分 PDF。")
    try:
        texts = json.loads(_run(command + [str(n) for n in pages], data, 150))
        if isinstance(texts, dict) and all(isinstance(texts.get(str(n)), str) for n in pages or [1]):
            return texts
    except json.JSONDecodeError:
        pass
    raise ValueError("文字识别结果异常，请检查原件。")


def transcript(ext, data, *, dictation=False):
    path = _model()
    if not path:
        raise ValueError("语音转写需要 voice 扩展与本机 Whisper 模型，请先配置。")
    worker = Path(__file__).with_name("voice.py").resolve()
    command = [sys.executable, "-I", str(worker), ext, str(path)]
    if dictation:
        command.append("--dictate")
    result = _run(command, data, 60 if dictation else 360)
    if not result.strip():
        raise ValueError("未识别到清晰语音，请核对原录音。")
    return result


def dictate(data):
    """One short recording. No paths, imported files, persisted audio, or automatic submission."""
    if data.startswith(b"\x1aE\xdf\xa3"):
        ext = ".webm"
    elif data[4:8] == b"ftyp":
        ext = ".m4a"
    elif data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        ext = ".wav"
    else:
        raise ValueError("录音格式不支持，请用麦克风重新输入。")
    result = transcript(ext, data, dictation=True)
    text = re.sub(r"(?m)^\[\d\d:\d\d–\d\d:\d\d\]\s*", "", result)
    return " ".join(text.split())
