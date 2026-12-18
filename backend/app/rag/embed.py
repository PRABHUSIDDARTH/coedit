"""The embedder interface. The local model is in rag/onnx_embedder.py."""

from typing import Protocol


class Embedder(Protocol):
    #: identifies model and revision; vectors from different ids are never compared
    id: str
    #: below this cosine similarity the evidence counts as weak (specific to the model)
    min_similarity: float

    def embed(self, texts: list[str]) -> list[list[float]]:
        """One L2-normalised vector per passage. CPU-bound and blocking: call it in a thread."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """The vector of a question: some models want it prefixed with an instruction."""
        ...
