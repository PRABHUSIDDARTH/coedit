"""The floor rule of rag_eval/PROTOCOL.md, on made-up scores."""

import hashlib
import json
from pathlib import Path

import pytest

from app.rag.onnx_embedder import DEFAULT
from rag_eval.rules import (
    Question,
    choose_floor,
    choose_model,
    counts,
    held_out_wrong,
    wilson,
)
from tests.test_rag_embedder_specs import fetch


def questions(answerable: list[float], unanswerable: list[float], workspace="w") -> list[Question]:
    return [Question(workspace, True, s) for s in answerable] + [
        Question(workspace, False, s) for s in unanswerable
    ]


def test_counts_refused_answerable_and_unanswerable_that_reach_the_model() -> None:
    data = questions([0.30, 0.50], [0.10, 0.30, 0.60])
    # a score equal to the floor is not below it
    assert counts(0.30, data) == (0, 2, 2, 3)
    assert counts(0.31, data) == (1, 1, 2, 3)


def test_the_highest_floor_that_refuses_at_most_5_percent_of_answerable() -> None:
    answerable = [0.20, 0.25] + [0.30 + i / 1000 for i in range(38)]  # 40: 5% is 2
    floor = choose_floor(questions(answerable, [0.1]))
    assert floor == 0.30
    assert counts(floor, questions(answerable, []))[0] == 2


def test_the_allowance_is_rounded_down() -> None:
    # 87 answerable: 5% is 4.35, so at most 4
    answerable = [0.10, 0.11, 0.12, 0.13, 0.14] + [0.80] * 82
    assert choose_floor(questions(answerable, [])) == 0.14
    assert counts(0.14, questions(answerable, []))[0] == 4


def test_fewer_than_20_answerable_allow_no_wrong_refusal() -> None:
    assert choose_floor(questions([0.405, 0.9], [])) == 0.40


def test_no_floor_fits_is_an_error() -> None:
    with pytest.raises(ValueError):
        choose_floor(questions([-0.5], []))


def test_held_out_applies_each_floor_to_the_workspace_left_out() -> None:
    data = questions([0.20] * 20, [], "low") + questions([0.80] * 20, [], "high")
    # leaving "low" out, the floor from "high" (0.80) refuses all 20 of "low"
    assert held_out_wrong(data) == (20, 40)


def test_wilson_interval() -> None:
    low, high = wilson(11, 46)
    assert 0.13 < low < 0.14 and 0.37 < high < 0.39
    assert wilson(0, 10)[0] == 0 and wilson(10, 10)[1] == 1


@pytest.mark.parametrize(
    ("reach", "winner"),
    [
        ({"current": 20, "other": 19}, "other"),
        ({"current": 20, "other": 20}, "current"),  # a tie keeps the current model
        ({"current": 20, "other": 31}, "current"),
    ],
)
def test_the_better_embedder_lets_fewer_unanswerable_reach_the_model(reach, winner) -> None:
    assert choose_model(reach, incumbent="current") == winner


def test_the_app_uses_the_model_and_floor_that_calibration_chose() -> None:
    root = Path(__file__).parents[1] / "rag_eval"
    result = json.loads((root / "calibration_result.json").read_text())
    calibration = hashlib.sha256((root / "calibration.txt").read_bytes()).hexdigest()
    assert result["calibration_sha256"] == calibration
    assert (DEFAULT.name, DEFAULT.min_similarity) == (
        result["chosen"]["model"],
        result["chosen"]["floor"],
    )
    assert fetch.DEFAULT == DEFAULT.name
