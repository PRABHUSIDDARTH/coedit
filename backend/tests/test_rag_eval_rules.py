"""The rule selection of rag_eval/PROTOCOL.md, on made-up scores."""

import json
from pathlib import Path

from app.rag.onnx_embedder import OnnxEmbedder
from rag_eval.rules import Question, counts, decide, fit, select, wilson


def q(workspace: str, answerable: bool, s: float, r: float = 0.0, c: float = 0.0) -> Question:
    return Question(workspace, answerable, ((s, r, c),))


def test_each_family_decides_as_the_protocol_says() -> None:
    chunks = ((0.30, 0.9, 0.0), (0.20, 0.0, 1.0))
    assert not decide("A", {"t": 0.31}, chunks)
    assert decide("A", {"t": 0.30}, chunks)
    assert decide("B", {"w": 0.1, "t": 0.39}, chunks)  # 0.30 + 0.09
    assert not decide("B", {"w": 0.1, "t": 0.40}, chunks)
    # a blend is per chunk: one chunk's similarity is not added to another's coverage
    assert decide("C", {"w": 0.1, "t": 0.30}, chunks)
    assert not decide("C", {"w": 0.1, "t": 0.31}, chunks)
    assert decide("D", {"t": 0.9, "k": 1.0}, chunks)
    assert not decide("D", {"t": 0.9, "k": 1.0}, ((0.5, 0.0, 0.8),))


def test_fit_takes_the_fewest_wrong_refusals_that_still_refuse_85_percent() -> None:
    unanswerable = [q("w", False, x / 100) for x in range(10, 30)]  # 20 of them: 0.10 to 0.29
    answerable = [q("w", True, s) for s in (0.265, 0.28, 0.50, 0.60)]
    params = fit("A", unanswerable + answerable)
    wrong, refused, _, total = counts("A", params, unanswerable + answerable)
    # 0.27 is the lowest t that reaches 85% (17 of 20). 0.28 loses the same one answerable
    # question (0.265) and refuses one more, so it wins the tie.
    assert (params["t"], wrong, refused, total) == (0.28, 1, 18, 20)


def test_fit_breaks_ties_towards_more_refusals_then_the_higher_threshold() -> None:
    data = [q("w", False, 0.10), q("w", False, 0.20), q("w", True, 0.60)]
    assert fit("A", data) == {"t": 0.60}


def test_when_85_percent_is_out_of_reach_the_most_refusals_win() -> None:
    data = [q("w", False, 2.0), q("w", False, 0.1), q("w", True, 0.5)]
    assert counts("A", fit("A", data), data)[1] == 1


def workspaces(lexical_helps: bool) -> list[Question]:
    out = []
    for w in "abcdef":
        out += [q(w, False, 0.10 + i / 100, c=0.2) for i in range(10)]
        out += [q(w, True, 0.60, c=1.0 if lexical_helps else 0.2) for _ in range(5)]
        # answerable but with low similarity: only the words can save these
        out += [q(w, True, 0.12, c=1.0 if lexical_helps else 0.2) for _ in range(5)]
    return out


def test_full_text_is_chosen_only_when_strictly_better_held_out() -> None:
    assert select(workspaces(lexical_helps=False))["family"] == "A"
    helped = select(workspaces(lexical_helps=True))
    assert helped["family"] in ("C", "D")
    held_out = helped["held_out"]
    assert held_out[helped["family"]]["wrong_refusals"] < held_out["A"]["wrong_refusals"]


def test_wilson_interval() -> None:
    low, high = wilson(11, 46)
    assert 0.13 < low < 0.14 and 0.37 < high < 0.39
    assert wilson(0, 10)[0] == 0 and wilson(10, 10)[1] == 1


def test_the_app_uses_the_rule_that_calibration_chose() -> None:
    chosen = json.loads(
        (Path(__file__).parents[1] / "rag_eval" / "calibration_result.json").read_text()
    )["chosen"]
    # the app's gate is family A; another family would need code in rag/answer.py first
    assert chosen["family"] == "A"
    assert OnnxEmbedder.min_similarity == chosen["params"]["t"]
