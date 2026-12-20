"""Isolated local audio worker. Never load a model by repository name or fetch files."""

import os
import sys
from io import BytesIO
from pathlib import Path

_FORMATS = {
    ".wav": "wav",
    ".mp3": "mp3",
    ".m4a": "mov",
    ".flac": "flac",
    ".ogg": "ogg",
    ".aac": "aac",
    ".webm": "matroska",
}
_RATE = 16000


def _samples(data, ext, limit=1800):
    import av
    import numpy as np

    # A byte stream and an explicit demuxer avoid following network playlists
    # or opening external file references supplied by an uploaded document.
    with av.open(
        BytesIO(data), format=_FORMATS[ext], options={"protocol_whitelist": "pipe", "enable_drefs": "0"}
    ) as source:
        stream = source.streams.audio[0]
        convert = av.AudioResampler(format="s16", layout="mono", rate=_RATE)
        audio = BytesIO()

        def append(frame):
            for part in convert.resample(frame):
                audio.write(part.to_ndarray().tobytes())
                if audio.tell() > _RATE * 2 * limit:
                    raise OverflowError

        for frame in source.decode(stream):
            append(frame)
        append(None)
        return np.frombuffer(audio.getbuffer(), dtype=np.int16).astype(np.float32) / 32768.0


def _clock(seconds):
    value = max(0, int(seconds))
    return f"{value // 60:02d}:{value % 60:02d}"


def transcribe(data, ext, path, dictation=False):
    audio = _samples(data, ext, 65 if dictation else 1800)
    if len(audio) < _RATE // 4 or max(abs(audio.min()), audio.max()) < 0.001:
        return ""
    from faster_whisper import WhisperModel

    model = WhisperModel(
        str(path), device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True
    )
    segments, _ = model.transcribe(
        audio,
        beam_size=3,
        condition_on_previous_text=False,
        vad_filter=True,
        language="zh" if dictation else None,
        initial_prompt="以下是简体中文的语音输入。" if dictation else None,
    )
    return "\n\n".join(
        f"[{_clock(s.start)}–{_clock(s.end)}] {s.text.strip()}" for s in segments if s.text.strip()
    )


if __name__ == "__main__":
    os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
    try:
        sys.stdout.buffer.write(
            transcribe(
                sys.stdin.buffer.read(20 * 1024 * 1024),
                sys.argv[1],
                Path(sys.argv[2]),
                "--dictate" in sys.argv[3:],
            ).encode()
        )
    except OverflowError:
        raise SystemExit(3) from None
