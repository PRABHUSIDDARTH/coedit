"""The similarity floor of PROTOCOL.md. Pure functions."""

import math
from dataclasses import dataclass
from fractions import Fraction

#: the share of answerable calibration questions the floor may wrongly refuse
MAX_WRONG = Fraction(5, 100)
_EPS = 1e-9


@dataclass(frozen=True)
class Question:
    workspace: str
    answerable: bool
    #: largest cosine similarity among the chunks that would be sent (-1 if there are none)
    score: float


def counts(floor: float, questions: list[Question]) -> tuple[int, int, int, int]:
    """(answerable wrongly refused, unanswerable that reach the model, answerable,
    unanswerable)"""
    wrong = reach = answerable = unanswerable = 0
    for question in questions:
        refused = question.score < floor - _EPS
        if question.answerable:
            answerable += 1
            wrong += refused
        else:
            unanswerable += 1
            reach += not refused
    return wrong, reach, answerable, unanswerable


def choose_floor(questions: list[Question]) -> float:
    """The highest floor, in steps of 0.01, within the allowance of wrong refusals."""
    answerable = sum(q.answerable for q in questions)
    allowed = math.floor(MAX_WRONG * answerable)
    for step in range(100, -1, -1):
        if counts(step / 100, questions)[0] <= allowed:
            return step / 100
    raise ValueError("even a floor of 0.00 refuses too many answerable questions")


def held_out_wrong(questions: list[Question]) -> tuple[int, int]:
    """(wrong refusals, answerable) when each workspace gets the floor chosen on the others."""
    wrong = answerable = 0
    for name in sorted({q.workspace for q in questions}):
        floor = choose_floor([q for q in questions if q.workspace != name])
        left_out = counts(floor, [q for q in questions if q.workspace == name])
        wrong, answerable = wrong + left_out[0], answerable + left_out[2]
    return wrong, answerable


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval of a proportion."""
    if total == 0:
        return (0.0, 1.0)
    p = successes / total
    centre = p + z * z / (2 * total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    low = (centre - spread) / (1 + z * z / total)
    high = (centre + spread) / (1 + z * z / total)
    return (0.0 if successes == 0 else low, 1.0 if successes == total else high)


def choose_model(reach: dict[str, int], incumbent: str) -> str:
    """The candidate that lets the fewest unanswerable questions reach the model, each at its
    own floor. A tie keeps the incumbent."""
    best = min(reach.values())
    return incumbent if reach[incumbent] == best else min(reach, key=reach.__getitem__)
