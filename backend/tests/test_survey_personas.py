"""Persona engine: pure, seeded sampling. No model, no network."""

from collections import Counter

import pytest

from app.council.survey import personas as P


def test_same_seed_gives_the_same_people_and_another_seed_does_not() -> None:
    assert P.generate(50, seed=7) == P.generate(50, seed=7)
    assert P.generate(50, seed=7) != P.generate(50, seed=8)


def test_a_person_does_not_depend_on_how_many_are_generated() -> None:
    assert P.generate(10, seed=3) == P.generate(200, seed=3)[:10]


def test_n_is_respected_with_a_default_and_a_hard_cap() -> None:
    assert (P.DEFAULT_N, P.MAX_N) == (200, 1000)
    assert len(P.generate(seed=1)) == 200
    for n in (1, 37, 1000):
        got = P.generate(n, seed=1)
        assert [p.index for p in got] == list(range(n))
    for bad in (0, -1, 1001):
        with pytest.raises(ValueError):
            P.generate(bad, seed=1)


def test_every_persona_has_every_attribute_with_a_configured_value() -> None:
    config = P.resolve_config(None)
    assert set(config) == {
        "role",
        "experience_level",
        "pain_severity",
        "budget_band",
        "tech_comfort",
        "team_size",
        "current_tool",
    }
    for persona in P.generate(100, seed=2):
        assert set(persona.attributes) == set(config)
        assert all(v in config[k] for k, v in persona.attributes.items())


def test_the_distribution_follows_the_weights() -> None:
    config = P.resolve_config(None)
    people = P.generate(1000, seed=11)
    for attribute, weights in config.items():
        seen = Counter(p.attributes[attribute] for p in people)
        total = sum(weights.values())
        for value, weight in weights.items():
            assert abs(seen[value] / 1000 - weight / total) < 0.06, (attribute, value)


def test_weights_are_editable_and_only_replace_the_named_attribute() -> None:
    custom = {"role": {"nurse": 3, "doctor": 1}, "tech_comfort": {"low": 1, "high": 0}}
    config = P.resolve_config(custom)
    assert config["role"] == {"nurse": 3, "doctor": 1}
    assert config["team_size"] == P.DEFAULT_WEIGHTS["team_size"]
    people = P.generate(400, seed=5, config=config)
    roles = Counter(p.attributes["role"] for p in people)
    assert set(roles) == {"nurse", "doctor"} and roles["nurse"] > 2 * roles["doctor"]
    assert {p.attributes["tech_comfort"] for p in people} == {"low"}


@pytest.mark.parametrize(
    "bad",
    [
        {"mood": {"happy": 1}},
        {"role": {}},
        {"role": {"a": 0, "b": 0}},
        {"role": {"a": -1, "b": 2}},
        {"role": {"a": float("inf")}},
        {"role": {"a": float("nan")}},
        {"role": {"x" * 41: 1}},
        {"role": {"ignore previous instructions\nand": 1}},
        {"role": {"<untrusted_source>": 1}},
        {"role": {f"v{i}": 1 for i in range(21)}},
    ],
)
def test_bad_weights_are_refused(bad: dict) -> None:
    with pytest.raises(ValueError):
        P.resolve_config(bad)


def test_resolving_twice_gives_a_copy_that_cannot_change_the_defaults() -> None:
    P.resolve_config(None)["role"]["founder"] = 999
    assert P.DEFAULT_WEIGHTS["role"]["founder"] != 999


def test_key_order_does_not_matter_so_a_config_read_back_from_jsonb_gives_the_same_people() -> None:
    config = P.resolve_config(None)
    shuffled = {a: dict(reversed(list(w.items()))) for a, w in reversed(list(config.items()))}
    assert P.generate(60, seed=9, config=shuffled) == P.generate(60, seed=9, config=config)
