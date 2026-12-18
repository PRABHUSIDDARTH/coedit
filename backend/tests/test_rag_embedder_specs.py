"""What each embedding model needs, as fixed in rag_eval/PROTOCOL.md. No model files needed."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from app.rag import onnx_embedder
from app.rag.onnx_embedder import SPECS, OnnxEmbedder, pool
from tests.rag_helpers import FakeEmbedder
from tests.test_rag_answers import ask, model, team  # noqa: F401

_FETCH = Path(__file__).resolve().parents[2] / "scripts" / "rag" / "fetch_embedding_model.py"
_SPEC = importlib.util.spec_from_file_location("fetch_embedding_model", _FETCH)
fetch = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fetch)


def test_the_two_candidates_and_their_settings() -> None:
    mini, bge = SPECS["all-MiniLM-L6-v2"], SPECS["bge-small-en-v1.5"]
    assert (mini.pooling, mini.max_tokens, mini.query_prefix) == ("mean", 256, "")
    assert (bge.pooling, bge.max_tokens) == ("cls", 512)
    assert bge.query_prefix == "Represent this sentence for searching relevant passages: "
    assert mini.revision.startswith("1110a243") and bge.revision.startswith("5c38ec7c")


def test_the_fetch_script_pins_the_same_files() -> None:
    assert set(fetch.MODELS) == set(SPECS)
    for name, spec in SPECS.items():
        _, revision, files = fetch.MODELS[name]
        assert revision == spec.revision
        assert {local: sha for local, (_, sha) in files.items()} == spec.sha256


def test_cls_pooling_takes_the_first_token_and_mean_skips_padding() -> None:
    hidden = np.array([[[3.0, 0.0], [0.0, 4.0], [9.0, 9.0]]])
    mask = np.array([[1, 1, 0]])
    assert pool(hidden, mask, "cls").tolist() == [[1.0, 0.0]]
    assert pool(hidden, mask, "mean").tolist() == [pytest.approx([0.6, 0.8])]


@pytest.mark.parametrize("name", list(SPECS))
def test_the_instruction_goes_on_questions_only(monkeypatch, name: str) -> None:
    sent: list[list[str]] = []
    embedder = object.__new__(OnnxEmbedder)  # no model files: only the text matters here
    embedder.spec = SPECS[name]
    monkeypatch.setattr(embedder, "embed", lambda texts: sent.append(texts) or [[1.0]])
    assert embedder.embed_query("where is it?") == [1.0]
    assert sent == [[SPECS[name].query_prefix + "where is it?"]]


def test_each_model_has_its_own_id_so_vectors_are_never_mixed() -> None:
    ids = {onnx_embedder.embedder_id(spec) for spec in SPECS.values()}
    assert ids == {"all-MiniLM-L6-v2@1110a243", "bge-small-en-v1.5@5c38ec7c"}


async def test_the_route_embeds_the_question_as_a_question(team, model) -> None:  # noqa: F811
    from app.main import app
    from app.routers.rag import get_embedder

    asked: list[str] = []

    class Records(FakeEmbedder):
        def embed_query(self, text: str) -> list[float]:
            asked.append(text)
            return super().embed_query(text)

    app.dependency_overrides[get_embedder] = Records
    assert (await ask(team.owner, team.workspace_id, "Falcon launch date")).status_code == 200
    assert asked == ["Falcon launch date"]
