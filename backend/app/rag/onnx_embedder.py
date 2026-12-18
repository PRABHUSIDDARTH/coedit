"""A local embedding model on the CPU with ONNX Runtime. The files are fetched, and their
hashes pinned, by scripts/rag/fetch_embedding_model.py."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime
from tokenizers import Tokenizer

THREADS = 4


@dataclass(frozen=True)
class ModelSpec:
    name: str
    revision: str
    sha256: Mapping[str, str]  # of model.onnx and tokenizer.json
    pooling: str  # "mean" over the tokens, or "cls" (the first token)
    max_tokens: int  # the model card's limit
    query_prefix: str  # put before a question, never before a passage
    #: a low floor: below this cosine similarity nothing retrieved is worth a model call.
    #: Above it the model decides. Chosen by rag_eval/PROTOCOL.md on calibration.txt
    min_similarity: float


MINILM = ModelSpec(
    name="all-MiniLM-L6-v2",
    revision="1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
    sha256={
        "model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
        "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    },
    pooling="mean",
    max_tokens=256,
    query_prefix="",
    min_similarity=0.19,
)
BGE_SMALL = ModelSpec(
    name="bge-small-en-v1.5",
    revision="5c38ec7c405ec4b44b94cc5a9bb96e735b38267a",
    sha256={
        "model.onnx": "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35",
        "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    },
    pooling="cls",
    max_tokens=512,
    query_prefix="Represent this sentence for searching relevant passages: ",
    min_similarity=0.52,
)
SPECS = {spec.name: spec for spec in (MINILM, BGE_SMALL)}
#: the app's model: it let fewer unanswerable calibration questions past its floor
#: (rag_eval/calibration_result.json). MiniLM stays only so that the comparison can be rerun
DEFAULT = BGE_SMALL


class ModelFilesError(Exception):
    """The model directory is missing a file or holds a different one."""


def embedder_id(spec: ModelSpec) -> str:
    return f"{spec.name}@{spec.revision[:8]}"


def pool(hidden: np.ndarray, mask: np.ndarray, pooling: str) -> np.ndarray:
    """One L2-normalised vector per row of token outputs."""
    if pooling == "cls":
        vectors = hidden[:, 0, :]
    else:
        weights = mask[..., None].astype(np.float32)
        vectors = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
    return vectors / np.clip(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12, None)


class OnnxEmbedder:
    def __init__(self, directory: str, spec: ModelSpec = DEFAULT) -> None:
        root = Path(directory).expanduser()
        for name, expected in spec.sha256.items():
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
        # a tokenizer file may ship with its own fixed length: set the model's limit instead
        self._tokenizer.enable_truncation(max_length=spec.max_tokens)
        self._tokenizer.enable_padding()
        self.spec = spec
        self.id = embedder_id(spec)
        self.min_similarity = spec.min_similarity

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Passages."""
        if not texts:
            return []
        encoded = self._tokenizer.encode_batch(texts)
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        hidden = self._session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        return pool(hidden, mask, self.spec.pooling).tolist()

    def embed_query(self, text: str) -> list[float]:
        """A question, with the model's instruction for questions if it has one."""
        (vector,) = self.embed([self.spec.query_prefix + text])
        return vector
