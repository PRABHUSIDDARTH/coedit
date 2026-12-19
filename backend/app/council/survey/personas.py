"""Seeded persona sampler. Pure code: no model, no network, no database.

Each persona is drawn from its own generator seeded by (run seed, index), so the same seed and
weights give the same people, and person i does not change when N does. Attributes are sampled
independently of each other: the mix is whatever the weights say, not a model of a real market.
"""

import math
import random
import re
from dataclasses import dataclass

DEFAULT_N = 200
MAX_N = 1000
MAX_VALUES = 20
# values go into prompts, so they are short plain labels
_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _+&/.-]{0,39}")

DEFAULT_WEIGHTS: dict[str, dict[str, float]] = {
    "role": {
        "founder": 15, "product manager": 15, "software engineer": 20, "designer": 10,
        "operations lead": 15, "marketing lead": 10, "freelancer": 10, "student": 5,
    },
    "experience_level": {"junior": 30, "mid": 45, "senior": 25},
    "pain_severity": {"none": 15, "mild": 35, "moderate": 35, "severe": 15},
    "budget_band": {"no budget": 25, "low": 35, "medium": 28, "high": 12},
    "tech_comfort": {"low": 25, "medium": 45, "high": 30},
    "team_size": {"solo": 20, "2-10": 40, "11-50": 25, "51-500": 10, "500+": 5},
    "current_tool": {
        "spreadsheets": 30, "chat or email": 25, "general-purpose app": 20,
        "dedicated competitor": 10, "in-house script": 5, "nothing": 10,
    },
}  # fmt: skip

Config = dict[str, dict[str, float]]


@dataclass(frozen=True)
class Persona:
    index: int
    attributes: dict[str, str]


def resolve_config(overrides: Config | None) -> Config:
    """The defaults with whole attributes replaced by `overrides`. The result is stored with the
    run, so a later change of the defaults cannot change what a stored seed means."""
    config = {name: dict(weights) for name, weights in DEFAULT_WEIGHTS.items()}
    for name, weights in (overrides or {}).items():
        if name not in config:
            raise ValueError(f"unknown persona attribute; known: {', '.join(config)}")
        if not 1 <= len(weights) <= MAX_VALUES:
            raise ValueError(f"{name}: give 1 to {MAX_VALUES} values")
        if not all(_VALUE.fullmatch(value) for value in weights):
            raise ValueError(f"{name}: values must be short plain labels")
        if not all(math.isfinite(w) and 0 <= w <= 1_000_000 for w in weights.values()):
            raise ValueError(f"{name}: weights must be numbers from 0 to 1000000")
        if sum(weights.values()) <= 0:
            raise ValueError(f"{name}: at least one weight must be above 0")
        config[name] = dict(weights)
    return config


def generate(
    n: int = DEFAULT_N, *, seed: int, config: Config | None = None, limit: int = MAX_N
) -> list[Persona]:
    """`limit` is the most the caller may ask for (a survey on the user's own seat allows more)."""
    if not 1 <= n <= limit:
        raise ValueError(f"N must be from 1 to {limit}")
    config = config or resolve_config(None)
    people = []
    for index in range(n):
        rng = random.Random(f"{seed}:{index}")  # noqa: S311 - reproducible sampling
        # sorted: a config read back from JSONB may have its keys in another order
        attributes = {
            name: rng.choices(
                sorted(config[name]), [config[name][v] for v in sorted(config[name])]
            )[0]
            for name in sorted(config)
        }
        people.append(Persona(index, attributes))
    return people
