"""Opt-in Chinese-CLIP. Only the explicit installer opens a network connection."""

import hashlib
import os
import tempfile
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen

MODEL = "chinese-clip-vit-base-patch16"
REVISION = "f26904860903e70e050b8f48255e5f48401816e9"
BASE = f"https://huggingface.co/Xenova/{MODEL}/resolve/{REVISION}"
FILES = {
    "tokenizer.json": (439124, "7dfbf1966ebf99d471c3796e9b457329d2b2182b817e144f1e904b957745c839"),
    "onnx/model_quantized.onnx": (
        190842404,
        "a2c2849329eafb24100acec5a9421a39f8cb445296444c5c98855b69e5e7a751",
    ),
}


def directory():
    return Path(
        os.environ.get("JARVIS_IMAGE_MODEL") or Path.home() / ".local/share/jarvis/models" / MODEL
    ).expanduser()


def status(root):
    available = all(find_spec(name) is not None for name in ("onnxruntime", "numpy", "tokenizers"))
    try:
        installed = all(
            (root / f).is_file() and not (root / f).is_symlink() and (root / f).stat().st_size == size
            for f, (size, _) in FILES.items()
        )
    except OSError:
        installed = False
    return {"ready": installed and available, "installed": installed, "runtime": available}


def _verify(path, size, digest):
    if path.is_file() and not path.is_symlink() and path.stat().st_size == size:
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                return
    raise ValueError("Chinese-CLIP 文件校验未通过，未覆盖已有文件。请检查模型目录。")


def install():
    """Never replace a pre-existing file, even if two installers race."""
    root = directory()
    for name, (size, digest) in FILES.items():
        path = root / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(dir=path.parent) as tmp:
                with urlopen(f"{BASE}/{name}", timeout=90) as response:
                    while block := response.read(1024 * 1024):
                        if tmp.tell() + len(block) > size:
                            raise ValueError("Chinese-CLIP 文件超出预期大小，已停止下载")
                        tmp.write(block)
                tmp.flush()
                _verify(Path(tmp.name), size, digest)
                try:
                    os.link(tmp.name, path)
                except FileExistsError:
                    pass
        _verify(path, size, digest)
    return status(root)


class ChineseCLIP:
    """The two outputs of the pinned export share a normalized 512-D space."""

    def __init__(self, root):
        for name, spec in FILES.items():
            _verify(root / name, *spec)
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer

            self.np = np
            self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
            self.tokenizer.enable_truncation(max_length=52)
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            self.model = ort.InferenceSession(
                str(root / "onnx/model_quantized.onnx"),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            self.fetch = ort.RunOptions()
            self.fetch.only_execute_path_to_fetches = True
            self.blank = np.zeros((1, 3, 224, 224), dtype=np.float32)
        except Exception:  # noqa: BLE001 - Native runtimes may include private filesystem paths.
            raise ValueError("本机图像模型加载失败，请核对 semantic 扩展和模型文件") from None

    def _encode(self, output, text="", pixels=None):
        np = self.np
        try:
            tokens = self.tokenizer.encode(text)
            data = {
                "input_ids": np.asarray([tokens.ids], dtype=np.int64),
                "attention_mask": np.asarray([tokens.attention_mask], dtype=np.int64),
                "pixel_values": self.blank if pixels is None else pixels,
            }
            vector = self.model.run([output], data, self.fetch)[0][0]
            norm = np.linalg.norm(vector)
            if not np.isfinite(norm) or not norm or vector.shape != (512,):
                raise ValueError
            return vector / norm
        except Exception:  # noqa: BLE001 - Do not expose native exceptions containing user input.
            raise ValueError("本机图像模型无法生成向量") from None

    def text(self, query):
        return self._encode("text_embeds", text=query)

    def image(self, preview):
        # Only decode a freshly re-encoded, bounded JPEG from the isolated image worker.
        from PIL import Image

        with Image.open(BytesIO(preview), formats=["JPEG"]) as im:
            rgb = im.resize((224, 224), Image.Resampling.BICUBIC)
            values = self.np.asarray(rgb, dtype=self.np.float32) / 255
        pixels = (values - [0.48145466, 0.4578275, 0.40821073]) / [0.26862954, 0.26130258, 0.27577711]
        return self._encode(
            "image_embeds", pixels=pixels.transpose(2, 0, 1)[None].astype(self.np.float32)
        )
