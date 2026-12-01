"""The refuse/answer rules and how one is chosen, as written in PROTOCOL.md. Pure functions."""

import math
from dataclasses import dataclass
from fractions import Fraction

FAMILIES = ("A", "B", "C", "D")
MIN_REFUSED = Fraction(85, 100)
_EPS = 1e-9


@dataclass(frozen=True)
class Question:
    workspace: str
    answerable: bool
    #: (similarity, normalised rank, coverage) of each chunk that would be sent
    chunks: tuple[tuple[float, float, float], ...]


def decide(family: str, params: dict, chunks: tuple) -> bool:
    """True = answer."""
    if not chunks:
        return False
    t = params["t"] - _EPS
    if family == "A":
        return max(s for s, _, _ in chunks) >= t
    if family == "B":
        return max(s + params["w"] * r for s, r, _ in chunks) >= t
    if family == "C":
        return max(s + params["w"] * c for s, _, c in chunks) >= t
    if family == "D":
        return (
            max(s for s, _, _ in chunks) >= t or max(c for _, _, c in chunks) >= params["k"] - _EPS
        )
    raise ValueError(family)


def grid(family: str) -> list[dict]:
    if family == "A":
        return [{"t": t / 100} for t in range(101)]
    if family in ("B", "C"):
        return [{"w": w * 5 / 100, "t": t / 100} for w in range(1, 11) for t in range(151)]
    return [
        {"t": t / 100, "k": k} for t in range(101) for k in (0.34, 0.50, 0.67, 0.75, 0.80, 1.00)
    ]


def _full_text_weight(params: dict) -> float:
    return params.get("w", 0.0) - params.get("k", 0.0)  # smaller w, larger k


def counts(family: str, params: dict, questions: list[Question]) -> tuple[int, int, int, int]:
    """(answerable wrongly refused, unanswerable refused, answerable, unanswerable)"""
    wrong = refused = answerable = unanswerable = 0
    for question in questions:
        answered = decide(family, params, question.chunks)
        if question.answerable:
            answerable += 1
            wrong += not answered
        else:
            unanswerable += 1
            refused += not answered
    return wrong, refused, answerable, unanswerable


def _scores(questions: list[Question], family: str) -> list[tuple[int, int, float, float, dict]]:
    out = []
    for params in grid(family):
        wrong, refused, _, _ = counts(family, params, questions)
        out.append((wrong, refused, _full_text_weight(params), params["t"], params))
    return out


def fit(family: str, questions: list[Question], minimum: Fraction = MIN_REFUSED) -> dict:
    unanswerable = sum(not q.answerable for q in questions)
    scored = _scores(questions, family)
    enough = [x for x in scored if Fraction(x[1], max(unanswerable, 1)) >= minimum]
    if enough:  # fewest wrong; then more refused, less full text, higher t
        return min(enough, key=lambda x: (x[0], -x[1], x[2], -x[3]))[4]
    return min(scored, key=lambda x: (-x[1], x[0], x[2], -x[3]))[4]


def held_out(family: str, questions: list[Question]) -> dict:
    """Leave one workspace out: fit on the others, count on the one left out, pooled."""
    total = [0, 0, 0, 0]
    for name in sorted({q.workspace for q in questions}):
        params = fit(family, [q for q in questions if q.workspace != name])
        left_out = [q for q in questions if q.workspace == name]
        total = [a + b for a, b in zip(total, counts(family, params, left_out), strict=True)]
    wrong, refused, answerable, unanswerable = total
    return {
        "wrong_refusals": wrong,
        "answerable": answerable,
        "unanswerable_refused": refused,
        "unanswerable": unanswerable,
        "eligible": Fraction(refused, unanswerable) >= MIN_REFUSED,
    }


def select(questions: list[Question]) -> dict:
    results = {family: held_out(family, questions) for family in FAMILIES}
    eligible = [f for f in FAMILIES if results[f]["eligible"]]
    if eligible:
        key = {f: (results[f]["wrong_refusals"],) for f in eligible}
    else:
        key = {
            f: (-results[f]["unanswerable_refused"], results[f]["wrong_refusals"]) for f in FAMILIES
        }
    # min() keeps the first of equals, and FAMILIES begins with A: a tie goes to the simpler
    chosen = min(key, key=key.__getitem__)
    return {"family": chosen, "params": fit(chosen, questions), "held_out": results}


def tradeoff(family: str, questions: list[Question]) -> dict[str, list[int]]:
    """For each required share of unanswerable refusals: [fewest wrong refusals, refused],
    fitted and counted on all the questions given (so optimistic)."""
    out = {}
    for percent in (60, 70, 80, 85, 90, 95):
        params = fit(family, questions, Fraction(percent, 100))
        wrong, refused, _, unanswerable = counts(family, params, questions)
        reached = Fraction(refused, unanswerable) >= Fraction(percent, 100)
        out[str(percent)] = [wrong, refused] if reached else []
    return out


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
