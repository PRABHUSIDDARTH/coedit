"""all-MiniLM-L6-v2 on the CPU with ONNX Runtime. The files are fetched, and their hashes
pinned, by scripts/rag/fetch_embedding_model.py."""

import hashlib
from pathlib import Path

import numpy as np
import onnxruntime
from tokenizers import Tokenizer

REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
SHA256 = {
    "model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}
MAX_TOKENS = 256  # the model card's limit
THREADS = 4


class ModelFilesError(Exception):
    """The model directory is missing a file or holds a different one."""


class OnnxEmbedder:
    id = f"all-MiniLM-L6-v2@{REVISION[:8]}"
    #: chosen on rag_eval/calibration.txt by rag_eval/PROTOCOL.md. No rule reached the
    #: protocol's 85% refusal target on held-out workspaces; see docs/RAG.md for the cost
    min_similarity = 0.43

    def __init__(self, directory: str) -> None:
        root = Path(directory).expanduser()
        for name, expected in SHA256.items():
            path = root / name
            if not path.is_file():
                raise ModelFilesError(f"{name} is missing")
            with path.open("rb") as handle:
                if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
                    raise ModelFilesError(f"{name} has an unexpected hash")
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = THREADS
        self._session = onnxruntime.InferenceSession(
            str(root / "model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        # the file ships with a fixed length of 128: set the model's own limit instead
        self._tokenizer.enable_truncation(max_length=MAX_TOKENS)
        self._tokenizer.enable_padding()

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        encoded = self._tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        weights = mask[..., None].astype(np.float32)
        mean = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
        norm = np.clip(np.linalg.norm(mean, axis=1, keepdims=True), 1e-12, None)
        return (mean / norm).tolist()
