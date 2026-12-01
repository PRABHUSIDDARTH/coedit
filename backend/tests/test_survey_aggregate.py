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
        "first_attempt_invalid": 2,
        "first_attempt_invalid_rate": 0.1429,
        "recovered": 0,
        "drop_rate": 0.1429,
        "loop_retries": 0,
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


def not_citable(stats: dict, prefix: str = "") -> dict:
    return {k: v for k, v in stats["not_citable"].items() if k.startswith(prefix)}


def test_every_attribute_the_sampler_sets_is_marked_assigned() -> None:
    assert set(A.ASSIGNED_ATTRIBUTES) == set(P.DEFAULT_WEIGHTS)
    stats = A.aggregate(ROWS, requested=15)[0]
    assert stats["assigned_attributes"] == ["role", "tech_comfort"]  # those in these rows


def test_segment_findings_over_assigned_attributes_are_kept_but_never_citable() -> None:
    stats, findings = A.aggregate(ROWS, requested=15)
    assert not [i for i in A.finding_ids(findings) if i.startswith("G")]
    gaps = not_citable(stats, "G")
    assert gaps and all(v["reason"] == "assigned_attribute" for v in gaps.values())
    assert any("role = student (n=6)" in v["summary"] for v in gaps.values())
    assert stats["segments"]["role"]["student"]["n"] == 6  # still in the stored stats
    assert "role = student" not in json.dumps(findings)  # the council is not told


def test_pain_and_budget_gaps_are_assigned_too() -> None:
    rows = [row(i, use=5) for i in range(10)] + [row(i, use=1) for i in range(10, 20)]
    for r in rows:
        high = r["answers"]["would_use"] == 5
        r["attributes"] = {"budget_band": "high" if high else "no budget",
                           "pain_severity": "severe" if high else "none"}  # fmt: skip
    stats, findings = A.aggregate(rows, 20)
    texts = " ".join(v["summary"] for v in not_citable(stats, "G").values())
    assert "budget band = high" in texts and "pain severity = severe" in texts
    assert [i for i in A.finding_ids(findings) if i[0] == "G"] == []


def test_findings_can_be_rebuilt_from_stored_stats_without_the_answers() -> None:
    stats, findings = A.aggregate(ROWS, requested=15)
    old = json.loads(json.dumps(stats))  # as read back from storage
    del old["not_citable"], old["assigned_attributes"]  # stats stored by the earlier version
    rebuilt, listed = A.findings_from_stats(old, A.MIN_CITE_SHARE)
    assert rebuilt == findings and listed == stats["not_citable"]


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


def attempted(i, attempts, reason=None, **kw):
    return row(i, **kw) | {"attempts": attempts, "reason": reason}


def test_first_try_and_recovered_answers_are_kept_apart_so_bias_shows() -> None:
    rows = [attempted(i, 1, pay="nothing", use=1) for i in range(6)]
    rows += [attempted(i, 2, "bad_pay_band", pay="under_10", use=4) for i in range(6, 8)]
    rows += [attempted(8, 2, "not_parsed+loop_retry", pay="under_10", use=4)]
    rows += [invalid(9, "not_parsed+loop_retry") | {"attempts": 2}]
    stats = A.aggregate(rows, requested=10)[0]
    r = stats["respondents"]
    assert (r["first_attempt_invalid"], r["recovered"], r["invalid"]) == (4, 3, 1)
    assert (r["first_attempt_invalid_rate"], r["drop_rate"], r["loop_retries"]) == (0.4, 0.1, 2)
    assert r["invalid_reasons"] == {"not_parsed": 1}
    first, again = stats["by_attempt"]["first_try"], stats["by_attempt"]["recovered"]
    assert (first["n"], again["n"]) == (6, 3)
    assert (first["would_pay"]["nothing"], again["would_pay"]["under_10"]) == (6, 3)
    assert (first["would_use"]["mean"], again["would_use"]["mean"]) == (1.0, 4.0)


def banded(i, budget, pain, use, pay, deal):
    r = row(i, use=use, pay=pay, deal=deal)
    return r | {"attributes": {"budget_band": budget, "pain_severity": pain}}


def test_the_echo_table_shows_shares_per_budget_band_and_pain_band() -> None:
    rows = [banded(i, "no budget", "none", 1, "nothing", "monthly fee") for i in range(4)]
    rows += [banded(4, "high", "severe", 5, "30_to_99", "data privacy")]
    rows += [banded(5, "high", "severe", 5, "30_to_99", "a monthly price")]
    echo = A.aggregate(rows, requested=6)[0]["echo"]
    assert set(echo) == {"budget_band", "pain_severity"}
    poor, rich = echo["budget_band"]["no budget"], echo["budget_band"]["high"]
    assert (poor["n"], rich["n"]) == (4, 2)
    assert poor["would_use"] == {"1": 1.0, "2": 0.0, "3": 0.0, "4": 0.0, "5": 0.0}
    assert poor["would_pay"]["nothing"] == 1.0 and rich["would_pay"]["30_to_99"] == 1.0
    # one grouping over everyone, so the columns mean the same in every row
    assert list(poor["dealbreakers"]) == list(rich["dealbreakers"])
    assert poor["dealbreakers"] == {"price and cost": 1.0, "privacy and security": 0.0}
    assert rich["dealbreakers"] == {"price and cost": 0.5, "privacy and security": 0.5}
    assert echo["pain_severity"]["severe"]["n"] == 2


def test_dealbreaker_columns_beyond_the_top_five_are_folded_into_other() -> None:
    words = ["zebra", "yak", "walrus", "vole", "urchin", "toad", "stoat"]
    rows = [banded(i, "low", "mild", 3, "nothing", words[i]) for i in range(7)]
    shares = A.aggregate(rows, 7)[0]["echo"]["budget_band"]["low"]["dealbreakers"]
    assert len(shares) == A.ECHO_GROUPS + 1 and list(shares)[-1] == "other"
    assert abs(sum(shares.values()) - 1) < 0.01


def test_the_echo_table_never_reaches_the_council() -> None:
    _, findings = A.aggregate(ROWS, requested=15)
    assert "echo" not in findings and "by_attempt" not in findings


def test_only_findings_raised_by_enough_respondents_can_be_cited() -> None:
    deals = ["monthly fee"] * 18 + ["purple unicorn", "purple unicorn", "green sloth"]
    rows = [row(i, deal=d, concern="monthly fee", must="reminders") for i, d in enumerate(deals)]
    stats, findings = A.aggregate(rows, requested=21)  # 2 of 21 is 9.5%
    assert [g["count"] for g in stats["dealbreakers"]] == [18, 2, 1]  # stats keep everything
    assert [f["id"] for f in findings["findings"] if f["id"][0] == "D"] == ["D1"]
    assert {k: v["reason"] for k, v in not_citable(stats, "D").items()} == {
        "D2": "below_threshold",
        "D3": "below_threshold",
    }
    assert findings["min_share_to_cite"] == A.MIN_CITE_SHARE == 0.10
    looser = A.aggregate(rows, 21, min_cite_share=0.09)[1]
    assert [f["id"] for f in looser["findings"] if f["id"][0] == "D"] == ["D1", "D2"]
    exact = A.aggregate(rows[:20], 20)[1]  # 2 of 20 is exactly 10%
    assert [f["id"] for f in exact["findings"] if f["id"][0] == "D"] == ["D1", "D2"]
