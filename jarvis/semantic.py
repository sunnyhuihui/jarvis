"""Explicit, local BGE-small-zh-v1.5 retrieval. No model registry or persistent index."""

import math
import threading
from hashlib import sha256
from pathlib import Path

_WINDOW = 280
_STRIDE = 224
_MAX_WINDOWS = 24
_MIN_SCORE = 0.54


def _passages(body: str) -> list[str]:
    # Bound work even for large notes. For long files, include both ends and sample the interior.
    last = max(len(body) - _WINDOW, 0)
    count = min(math.ceil(last / _STRIDE) + 1, _MAX_WINDOWS)
    starts = [0] if count == 1 else [round(i * last / (count - 1)) for i in range(count)]
    return [part for i in starts if (part := body[i : i + _WINDOW].strip())]


class _Encoder:
    def __init__(self, directory: Path):
        tokenizer = directory / "tokenizer.json"
        model = directory / "model_optimized.onnx"
        if not model.is_file():
            model = directory / "model.onnx"
        if not (model.is_file() and tokenizer.is_file()):
            raise ValueError("本地语义模型目录需要 tokenizer.json 和 model_optimized.onnx 或 model.onnx")
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except (ImportError, OSError):
            raise ValueError("请先安装 Jarvis 的 semantic 扩展") from None

        self._np = np
        try:
            self._tokenizer = Tokenizer.from_file(str(tokenizer))
            self._tokenizer.enable_padding()
            self._tokenizer.enable_truncation(max_length=384)
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            self._session = ort.InferenceSession(
                str(model), sess_options=opts, providers=["CPUExecutionProvider"]
            )
            self._fields = {i.name for i in self._session.get_inputs()}
            if not {"input_ids", "attention_mask"} <= self._fields:
                raise ValueError
            if "last_hidden_state" not in {o.name for o in self._session.get_outputs()}:
                raise ValueError
        except Exception:  # noqa: BLE001 - Tokenizer raises plain Exception for malformed model files.
            raise ValueError("本地语义模型无法加载，请检查 ONNX 模型和分词器是否匹配") from None

    def encode(self, texts: list[str]):
        np = self._np
        vectors = []
        try:
            for i in range(0, len(texts), 8):
                batch = self._tokenizer.encode_batch(texts[i : i + 8])
                inputs = {
                    name: np.asarray([getattr(item, attr) for item in batch], dtype=np.int64)
                    for name, attr in (
                        ("input_ids", "ids"),
                        ("attention_mask", "attention_mask"),
                        ("token_type_ids", "type_ids"),
                    )
                    if name in self._fields
                }
                # Cache just the normalized CLS vector, never the full token tensor.
                cls = self._session.run(["last_hidden_state"], inputs)[0][:, 0, :]
                norms = np.linalg.norm(cls, axis=1, keepdims=True)
                if not np.isfinite(norms).all() or (norms == 0).any():
                    raise ValueError
                vectors.extend(cls / norms)
        except Exception:  # noqa: BLE001 - Native failures may include private inputs.
            raise ValueError("语义模型没有生成可用向量") from None
        return vectors


class SemanticIndex:
    """Serialize updates and use only the notes supplied to this search."""

    def __init__(self, model_dir: Path):
        self._encoder = _Encoder(Path(model_dir).expanduser())
        self._lock = threading.Lock()
        self._cache = {}
        self._summaries = {}

    def neighbors(self, groups: list[list[dict]], minimum=0.76):
        """Compare only within a scope, in blocks. Keep at most two neighbors per note."""
        import numpy as np

        with self._lock:
            texts = {}
            for group in groups:
                for n in group:
                    body = n["body"].strip()
                    texts[n["sha256"]] = body if len(body) <= 320 else body[:210] + "\n" + body[-109:]
            missing = [key for key in texts if key not in self._summaries]
            if missing:
                vectors = self._encoder.encode([texts[k] for k in missing])
                self._summaries.update(zip(missing, vectors, strict=True))
            self._summaries = {k: self._summaries[k] for k in texts}
            pairs = {}
            for group in groups:
                if len(group) < 2:
                    continue
                matrix = np.stack([self._summaries[n["sha256"]] for n in group])
                for start in range(0, len(group), 64):
                    block = matrix[start : start + 64] @ matrix.T
                    for i, scores in enumerate(block, start):
                        scores[i] = -1
                        for j in np.argsort(-scores, kind="stable")[:2]:
                            if scores[j] >= minimum:
                                pair = tuple(sorted((group[i]["id"], group[j]["id"])))
                                pairs[pair] = round(min(1.0, float(scores[j])), 4)
            return [(a, b, score) for (a, b), score in pairs.items()]

    def search(self, notes: list[dict], query: str, limit: int = 8) -> list[dict]:
        query = query.strip()
        if not query or limit <= 0:
            return []
        with self._lock:
            hits, cache = [], {}
            question = self._encoder.encode([query[:500]])[0]
            for note in notes:
                if note.get("status") != "active" or note.get("type") in {"source", "index"}:
                    continue
                body = note["body"]
                snippets = _passages(body)
                if not snippets:
                    continue
                title = note["title"]
                digest = note.get("sha256") or sha256(f"{title}\0{body}".encode()).hexdigest()
                key = (note["id"], digest)
                vectors = self._cache.get(key)
                if vectors is None:
                    vectors = self._encoder.encode([title[:80] + "\n" + part for part in snippets])
                cache[key] = vectors
                score, excerpt = max(
                    ((float(v @ question), part) for v, part in zip(vectors, snippets, strict=True)),
                    key=lambda item: item[0],
                )
                if score >= _MIN_SCORE:
                    hits.append(
                        {
                            "id": note["id"],
                            "title": title,
                            "path": note.get("path", ""),
                            "excerpt": excerpt,
                            "score": round(min(score, 1.0), 5),
                        }
                    )
            self._cache = cache
        if not hits:
            return []
        hits.sort(key=lambda item: (-item["score"], item["id"]))
        return [hit for hit in hits[:limit] if hit["score"] >= hits[0]["score"] - 0.06]
