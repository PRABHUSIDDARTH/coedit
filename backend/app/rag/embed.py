"""The embedder interface. The local model is in rag/onnx_embedder.py."""

from typing import Protocol


class Embedder(Protocol):
    #: identifies model and revision; vectors from different ids are never compared
    id: str
    #: below this cosine similarity the evidence counts as weak (specific to the model)
    min_similarity: float

    def embed(self, texts: list[str]) -> list[list[float]]:
        """One L2-normalised vector per text. CPU-bound and blocking: call it in a thread."""
        ...
