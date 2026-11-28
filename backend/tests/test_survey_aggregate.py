"""Aggregation is plain code, so every number here is worked out by hand from the fixtures."""

import json

from app.council.survey import LABEL
from app.council.survey import aggregate as A
from app.council.survey import personas as P
from app.council.survey.runner import PAY_BANDS


def row(i, role="founder", sev=3, use=3, pay="nothing", concern="x y", must="a b", deal="c d"):
    return {
        "index": i,
        "attributes": {"role": role, "tech_comfort": "high"},
        "status": "valid",
        "reason": None,
        "answers": {
            "problem_severity": sev,
            "would_use": use,
            "would_pay_band": pay,
            "biggest_concern": concern,
            "must_have": must,
            "dealbreaker": deal,
        },
    }


def invalid(i, reason="not_json"):
    return {
        "index": i,
        "attributes": {"role": "founder", "tech_comfort": "low"},
        "status": "invalid",
        "reason": reason,
        "answers": None,
    }


# 6 founders who would use it, 6 students who would not, 2 invalid, 1 never answered
ROWS = (
    [
        row(i, "founder", 5, 5, "10_to_29", "Data privacy", "Email reminders", "Monthly price")
        for i in range(4)
    ]
    + [
        row(i, "founder", 4, 4, "under_10", "privacy of our data!", "reminder emails", "Too costly")
        for i in range(4, 6)
    ]
    + [
        row(i, "student", 1, 1, "nothing", "Too expensive", "Works offline", "Any subscription fee")
        for i in range(6, 12)
    ]
    + [invalid(12), invalid(13, "bad_score")]
)


def test_valid_invalid_and_unanswered_are_counted() -> None:
    stats, _ = A.aggregate(ROWS, requested=15)
    assert stats["respondents"] == {
        "requested": 15,
        "valid": 12,
        "invalid": 2,
        "unanswered": 1,
        "invalid_reasons": {"bad_score": 1, "not_json": 1},
        "distinct_answer_sets": 3,
    }


def test_overall_distributions_and_price_split() -> None:
    overall = A.aggregate(ROWS, requested=15)[0]["overall"]
    assert overall["n"] == 12
    assert overall["problem_severity"] == {
        "counts": {"1": 6, "2": 0, "3": 0, "4": 2, "5": 4},
        "mean": 2.83,
    }
    assert overall["would_use"]["counts"] == {"1": 6, "2": 0, "3": 0, "4": 2, "5": 4}
    assert overall["would_pay"] == dict(zip(PAY_BANDS, (6, 2, 4, 0, 0), strict=True))


def test_every_attribute_is_a_segment_with_its_own_distributions() -> None:
    segments = A.aggregate(ROWS, requested=15)[0]["segments"]
    assert set(segments) == {"role", "tech_comfort"}
    founder, student = segments["role"]["founder"], segments["role"]["student"]
    assert (founder["n"], founder["would_use"]["mean"]) == (6, 4.67)
    assert (student["n"], student["would_use"]["mean"]) == (6, 1.0)
    assert student["would_pay"]["nothing"] == 6
    assert segments["tech_comfort"]["high"]["n"] == 12  # invalid rows are in no segment


def test_short_texts_are_grouped_by_theme_with_examples() -> None:
    stats = A.aggregate(ROWS, requested=15)[0]
    concerns = {c["label"]: c for c in stats["concerns"]}
    assert concerns["privacy and security"]["count"] == 6
    assert concerns["price and cost"]["count"] == 6
    assert concerns["privacy and security"]["examples"] == ["Data privacy", "privacy of our data!"]
    assert [m["count"] for m in stats["must_haves"]] == [6, 6]
    assert stats["dealbreakers"][0]["label"] == "price and cost"
    assert stats["dealbreakers"][0]["count"] == 12  # price, costly and fee are one theme


def test_texts_without_a_theme_group_by_their_normalised_words() -> None:
    rows = [
        row(0, deal="Purple unicorn theme"),
        row(1, deal="the purple unicorns theme!"),
        row(2, deal="A purple unicorn"),
        row(3, deal="Green sloth animations"),
    ]
    deals = A.aggregate(rows, requested=4)[0]["dealbreakers"]
    assert [(d["count"], d["label"]) for d in deals] == [
        (3, "A purple unicorn"),
        (1, "Green sloth animations"),
    ]
    assert A.group_texts(["Slow sync"])[0]["label"] == "time and effort"  # first theme word wins


def test_normalise() -> None:
    assert A.normalise("The Reminders, and REMINDING!") == ("reminder", "remind")
    assert A.normalise("it is a the") == ()


def test_findings_have_stable_ids_and_the_label() -> None:
    _, findings = A.aggregate(ROWS, requested=15)
    assert findings["notice"] == LABEL
    ids = [f["id"] for f in findings["findings"]]
    assert len(ids) == len(set(ids))
    assert ids[:3] == ["S1", "S2", "P1"]
    assert {"C1", "C2", "M1", "D1"} <= set(ids)
    assert A.finding_ids(findings) == set(ids)
    first = {f["id"]: f for f in findings["findings"]}
    assert "2.83" in first["S1"]["summary"] and "n=12" in first["S1"]["summary"]
    assert "nothing 50%" in first["P1"]["summary"]


def test_segment_findings_need_a_real_gap_and_enough_people() -> None:
    texts = [f["summary"] for f in A.aggregate(ROWS, 15)[1]["findings"] if f["id"][0] == "G"]
    assert any("role = student (n=6)" in t for t in texts)
    assert not any("tech comfort" in t for t in texts)  # everyone: no gap
    small = [row(i, "founder", use=3) for i in range(20)] + [row(20, "student", use=1)]
    assert not [f for f in A.aggregate(small, 21)[1]["findings"] if f["id"][0] == "G"]


def test_row_order_does_not_change_the_result() -> None:
    assert A.aggregate(list(reversed(ROWS)), 15) == A.aggregate(ROWS, 15)


def test_findings_stay_compact_with_a_thousand_long_varied_answers() -> None:
    people = P.generate(1000, seed=3)
    rows = [
        {
            "index": p.index,
            "attributes": p.attributes,
            "status": "valid",
            "reason": None,
            "answers": {
                "problem_severity": p.index % 5 + 1,
                "would_use": (p.index // 7) % 5 + 1,
                "would_pay_band": PAY_BANDS[p.index % 5],
                "biggest_concern": f"zq{p.index} " + "wibble " * 27,
                "must_have": f"vk{p.index % 9} " + "wobble " * 27,
                "dealbreaker": f"jx{p.index % 40} " + "wubble " * 27,
            },
        }
        for p in people
    ]
    stats, findings = A.aggregate(rows, requested=1000)
    assert A.estimate_tokens(findings) <= A.MAX_FINDINGS_TOKENS == 3000
    assert len(json.dumps(findings)) < 13_000
    assert stats["respondents"]["valid"] == 1000
    assert all(len(stats[k]) <= A.MAX_GROUPS_IN_STATS for k in ("concerns", "must_haves"))


def test_no_valid_answers_gives_no_findings() -> None:
    stats, findings = A.aggregate([invalid(0), invalid(1)], requested=2)
    assert stats["respondents"]["valid"] == 0 and findings["findings"] == []
