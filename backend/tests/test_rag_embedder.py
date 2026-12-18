"""The real embedding model. Skipped unless RAG_TEST_EMBED_DIR points at the fetched files
(they are not in the repository, so CI does not run these)."""

import math
import os

import pytest

from app.routers.rag import get_embedder

DIRECTORY = os.environ.get("RAG_TEST_EMBED_DIR", "")
needs_model = pytest.mark.skipif(not DIRECTORY, reason="RAG_TEST_EMBED_DIR is not set")


@pytest.fixture(scope="module")
def embedder():
    from app.rag.onnx_embedder import OnnxEmbedder

    return OnnxEmbedder(DIRECTORY)


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


@needs_model
def test_vectors_are_normalised_and_meaning_beats_shared_words(embedder) -> None:
    query, same, other = embedder.embed(
        [
            "How do I get my money back?",
            "Refunds are issued within ten days of a return.",
            "The money tree in the lobby needs water.",
        ]
    )
    assert len(query) == 384 and math.isclose(cosine(query, query), 1, abs_tol=1e-5)
    assert cosine(query, same) > cosine(query, other)


@needs_model
def test_a_batch_gives_the_same_vectors_as_one_at_a_time(embedder) -> None:
    texts = ["short", "a much longer sentence about the quarterly planning meeting " * 5]
    together = embedder.embed(texts)
    for text, vector in zip(texts, together, strict=True):
        assert cosine(embedder.embed([text])[0], vector) > 0.9999


@needs_model
def test_text_past_the_token_limit_is_cut_not_an_error(embedder) -> None:
    assert len(embedder.embed(["word " * 2000])[0]) == 384


def test_a_wrong_model_directory_turns_search_off(tmp_path, monkeypatch) -> None:
    from app.config import get_settings

    (tmp_path / "model.onnx").write_bytes(b"not the model")
    monkeypatch.setattr(get_settings(), "rag_embed_dir", str(tmp_path))
    assert get_embedder() is None
