"""Turn stored answers into statistics and a compact findings document. Plain code, no model.

Short texts are grouped in two steps. A text that contains a keyword of a THEME joins that theme
(the first such word in the text decides). Any other text is grouped with texts whose normalised
words overlap enough. This is deliberately crude: it can split one idea over two groups or put
two ideas in one, and the example phrases are there so a reader can see what a group holds.
"""

import json
import re
from collections import Counter
from collections.abc import Iterable, Sequence

from app.council.survey import LABEL
from app.council.survey.personas import DEFAULT_WEIGHTS
from app.council.survey.runner import PAY_BANDS, SCORE_FIELDS

MAX_FINDINGS_TOKENS = 3000
MAX_GROUPS_IN_STATS = 15
MIN_SEGMENT = 5  # people a segment needs before a gap is reported as a finding
MIN_GAP = 0.5  # points on the 1-5 scale
OVERLAP = 0.5  # Jaccard overlap of normalised words that puts two texts in one group
MIN_CITE_SHARE = 0.10  # share of valid respondents who must raise a finding for it to be cited
# The sampler SETS these and tells the model, so a difference between their groups is the
# model repeating them. Gaps over them stay in the stats but can never justify a plan change.
ASSIGNED_ATTRIBUTES = tuple(DEFAULT_WEIGHTS)
ECHO_ATTRIBUTES = ("budget_band", "pain_severity")  # given to the model, so it can repeat them
ECHO_GROUPS = 5  # dealbreaker columns of the echo table, before "other"
LOOP_MARK = "+loop_retry"
_TEXT_KINDS = (
    ("concerns", "biggest_concern", "C", "concern"),
    ("must_haves", "must_have", "M", "must_have"),
    ("dealbreakers", "dealbreaker", "D", "dealbreaker"),
)
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "could",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "my",
        "no",
        "not",
        "of",
        "on",
        "or",
        "our",
        "so",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "to",
        "too",
        "us",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "which",
        "who",
        "will",
        "with",
        "would",
        "you",
        "your",
    ]
)
# theme label -> words that put a text in it, written as they look after normalise()
THEMES: dict[str, str] = {
    "price and cost": "price pric cost costly expensive fee subscription afford cheap paid payment",
    "privacy and security": "privacy private security secure leak breach confidential gdpr",
    "integrations": "integration integrate sync calendar import export api compatible connect",
    "ease of use": "easy ease simple intuitive complex complicated confus learn onboard usability",
    "reliability and accuracy": "reliable reliability accurate accuracy bug crash error downtime",
    "mobile and offline": "mobile offline phone android ios app",
    "reminders and notifications": "reminder remind notification notify alert",
    "adoption by others": "adoption adopt switch switching team member buy",
    "time and effort": "time effort setup maintenance manual slow",
    "collaboration and sharing": "share sharing collaborate collaboration invite permission",
    "customisation": "custom customize customise customization flexible flexibility",
    "reporting": "report reporting analytic dashboard insight",
    "support": "support help documentation",
}  # fmt: skip


def _stem(word: str) -> str:
    for suffix in ("ing", "ed"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def normalise(text: str) -> tuple[str, ...]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return tuple(_stem(w) for w in words if w not in _STOPWORDS)


_THEME_OF = {_stem(word): label for label, words in THEMES.items() for word in words.split()}


def group_texts(texts: Iterable[str]) -> list[dict]:
    """[{label, count, examples, members}] ordered by count. `examples` are the commonest
    original texts; `members` all of them (with whitespace collapsed)."""
    themed: dict[str, Counter[str]] = {}
    loose: Counter[tuple[str, ...]] = Counter()
    originals: dict[tuple[str, ...], Counter[str]] = {}
    for text in (" ".join(t.split()) for t in texts):
        words = normalise(text)
        theme = next((_THEME_OF[w] for w in words if w in _THEME_OF), None)
        if theme:
            themed.setdefault(theme, Counter())[text] += 1
        else:
            key = tuple(sorted(set(words))) or (text.lower(),)
            loose[key] += 1
            originals.setdefault(key, Counter())[text] += 1

    clusters: list[tuple[set[str], Counter[str]]] = []
    for key, _ in sorted(loose.items(), key=lambda kv: (-kv[1], kv[0])):
        words = set(key)
        for seed, members in clusters:
            if len(words & seed) / len(words | seed) >= OVERLAP:
                members.update(originals[key])
                break
        else:
            clusters.append((words, Counter(originals[key])))

    def top(members: Counter[str], n: int) -> list[str]:
        return [t for t, _ in sorted(members.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]

    groups = [(label, members) for label, members in themed.items()]
    groups += [(top(members, 1)[0], members) for _, members in clusters]
    out = [
        {
            "label": label,
            "count": sum(members.values()),
            "examples": top(members, 3),
            "members": set(members),
        }
        for label, members in groups
    ]
    return sorted(out, key=lambda g: (-g["count"], g["label"]))


def _distribution(values: Sequence[int]) -> dict:
    counts = Counter(values)
    return {
        "counts": {str(s): counts[s] for s in range(1, 6)},
        "mean": round(sum(values) / len(values), 2) if values else None,
    }


def _group(rows: Sequence[dict]) -> dict:
    out: dict = {"n": len(rows)}
    for field in SCORE_FIELDS:
        out[field] = _distribution([r["answers"][field] for r in rows])
    pay = Counter(r["answers"]["would_pay_band"] for r in rows)
    out["would_pay"] = {band: pay[band] for band in PAY_BANDS}
    return out


def _shares(counts: dict, n: int) -> dict:
    return {k: round(v / n, 3) if n else 0.0 for k, v in counts.items()}


def _echo(valid: Sequence[dict], label_of: dict[str, str], columns: list[str]) -> dict:
    """Per budget band and pain band: would-use, price-band and dealbreaker shares. The
    dealbreaker groups are the ones made over EVERY answer, so rows can be compared."""
    out: dict = {}
    for attribute in ECHO_ATTRIBUTES:
        values = sorted({r["attributes"][attribute] for r in valid if attribute in r["attributes"]})
        out[attribute] = {}
        for value in values:
            rows = [r for r in valid if r["attributes"].get(attribute) == value]
            group = _group(rows)
            named = Counter(
                label_of.get(" ".join(r["answers"]["dealbreaker"].split()), "other") for r in rows
            )
            deals = {label: named[label] for label in columns}
            if len(set(label_of.values())) > len(columns):
                deals["other"] = len(rows) - sum(deals.values())
            out[attribute][value] = {
                "n": len(rows),
                "would_use": _shares(group["would_use"]["counts"], len(rows)),
                "would_pay": _shares(group["would_pay"], len(rows)),
                "dealbreakers": _shares(deals, len(rows)),
            }
    return out


def _percent(count: int, total: int) -> str:
    return f"{round(100 * count / total)}%"


def _score_summary(name: str, group: dict, field: str) -> str:
    counts, n = group[field]["counts"], group["n"]
    return (
        f"{name}: mean {group[field]['mean']} of 5 (n={n}); rated 4-5 by "
        f"{_percent(counts['4'] + counts['5'], n)}, 1-2 by {_percent(counts['1'] + counts['2'], n)}"
    )


def _segment_gaps(segments: dict, overall: dict) -> list[tuple[float, str]]:
    gaps = []
    for attribute, values in segments.items():
        for value, group in values.items():
            if group["n"] < MIN_SEGMENT or group["n"] == overall["n"]:
                continue
            for field in SCORE_FIELDS:
                gap = group[field]["mean"] - overall[field]["mean"]
                if abs(gap) >= MIN_GAP:
                    text = (
                        f"{attribute.replace('_', ' ')} = {value} (n={group['n']}): "
                        f"{field.replace('_', ' ')} mean {group[field]['mean']} vs "
                        f"{overall[field]['mean']} overall"
                    )
                    gaps.append((abs(gap), text, group["n"], attribute))
    return sorted(gaps, key=lambda g: (-g[0], g[1]))


def estimate_tokens(findings: dict) -> int:
    """About four characters per token, the estimate the council's budget uses."""
    return len(json.dumps(findings, ensure_ascii=False)) // 4 + 1


def finding_ids(findings: dict) -> set[str]:
    return {f["id"] for f in findings["findings"]}


def _findings(
    stats: dict, min_share: float, groups_shown: int, examples: int, chars: int
) -> tuple[dict, dict[str, dict]]:
    """(the findings document the council sees, {id: {reason, summary}} of what it may not
    cite). Segment gaps over assigned attributes and text groups raised by too few are left out
    of the document; they keep ids so that a patch citing one can be told why it failed."""
    overall = stats["overall"]
    items: list[dict] = []
    blocked: dict[str, dict] = {}

    def enough(count: int) -> bool:
        return count / overall["n"] >= min_share - 1e-9

    if overall["n"]:
        items += [
            {"id": "S1", "kind": "score",
             "summary": _score_summary("Problem severity", overall, "problem_severity")},
            {"id": "S2", "kind": "score",
             "summary": _score_summary("Would use", overall, "would_use")},
            {"id": "P1", "kind": "price",
             "summary": "Would pay per month (USD): " + ", ".join(
                 f"{band} {_percent(overall['would_pay'].get(band, 0), overall['n'])}"
                 for band in PAY_BANDS)},
        ]  # fmt: skip
        gaps = _segment_gaps(stats["segments"], overall)
        for number, (_, text, size, attribute) in enumerate(gaps, 1):
            reason = None if enough(size) else "below_threshold"
            if attribute in ASSIGNED_ATTRIBUTES:
                reason = "assigned_attribute"
            if reason:
                blocked[f"G{number}"] = {"reason": reason, "summary": text}
            else:
                items.append({"id": f"G{number}", "kind": "segment", "summary": text})
        for key, _, letter, kind in _TEXT_KINDS:
            shown = 0
            for i, group in enumerate(stats[key], 1):  # ordered by count
                summary = (
                    f"{group['label'][:chars]}: {group['count']} of {overall['n']} "
                    f"({_percent(group['count'], overall['n'])})"
                )
                if not enough(group["count"]):
                    blocked[f"{letter}{i}"] = {"reason": "below_threshold", "summary": summary}
                elif shown < groups_shown:
                    shown += 1
                    items.append(
                        {
                            "id": f"{letter}{i}",
                            "kind": kind,
                            "summary": summary,
                            "examples": [e[:chars] for e in group["examples"][:examples]],
                        }
                    )
    r = stats["respondents"]
    document = {
        "notice": LABEL,
        "respondents": {k: r[k] for k in ("requested", "valid", "invalid")},
        # text findings raised by fewer valid respondents than this are left out
        "min_share_to_cite": min_share,
        "findings": items,
    }
    return document, blocked


def findings_from_stats(stats: dict, min_share: float) -> tuple[dict, dict[str, dict]]:
    """The findings under the current rules, from stored statistics alone."""
    # shrink until the findings fit: (groups per kind, examples, characters)
    for shape in ((5, 2, 120), (5, 1, 100), (4, 1, 80), (3, 1, 60), (3, 0, 60)):
        findings, blocked = _findings(stats, min_share, *shape)
        if estimate_tokens(findings) <= MAX_FINDINGS_TOKENS:
            break
    return findings, blocked


def aggregate(
    rows: Sequence[dict], requested: int, min_cite_share: float = MIN_CITE_SHARE
) -> tuple[dict, dict]:
    """(stats, findings) from stored rows {index, attributes, status, answers, reason,
    attempts}."""
    rows = sorted(rows, key=lambda r: r["index"])
    valid = [r for r in rows if r["status"] == "valid"]
    invalid = [r for r in rows if r["status"] != "valid"]
    first_try = [r for r in valid if r.get("attempts", 1) == 1]
    recovered = [r for r in valid if r.get("attempts", 1) > 1]
    reasons = [(r["reason"] or "") for r in rows]

    def rate(count: int) -> float:
        return round(count / len(rows), 4) if rows else 0.0

    attributes = sorted({a for r in valid for a in r["attributes"]})
    segments = {
        attribute: {
            value: _group([r for r in valid if r["attributes"].get(attribute) == value])
            for value in sorted({r["attributes"][attribute] for r in valid})
        }
        for attribute in attributes
    }
    stats: dict = {
        "respondents": {
            "requested": requested,
            "valid": len(valid),
            "invalid": len(invalid),
            "unanswered": requested - len(rows),
            "invalid_reasons": dict(
                sorted(Counter(r["reason"].removesuffix(LOOP_MARK) for r in invalid).items())
            ),
            "distinct_answer_sets": len({json.dumps(r["answers"], sort_keys=True) for r in valid}),
            "first_attempt_invalid": len(invalid) + len(recovered),
            "first_attempt_invalid_rate": rate(len(invalid) + len(recovered)),
            "recovered": len(recovered),
            "drop_rate": rate(len(invalid)),
            "loop_retries": sum(reason.endswith(LOOP_MARK) for reason in reasons),
        },
        # set side by side so a bias left by the retry (or by dropping) can be seen
        "by_attempt": {"first_try": _group(first_try), "recovered": _group(recovered)},
        "overall": _group(valid),
        "segments": segments,
    }
    for key, field, _, _ in _TEXT_KINDS:
        every = group_texts(r["answers"][field] for r in valid)
        if field == "dealbreaker":
            label_of = {text: g["label"] for g in every for text in g["members"]}
            stats["echo"] = _echo(valid, label_of, [g["label"] for g in every[:ECHO_GROUPS]])
        groups = every[:MAX_GROUPS_IN_STATS]
        for group in every:
            del group["members"]
        for group in groups:
            group["share"] = round(group["count"] / len(valid), 3)
        stats[key] = groups
    stats["assigned_attributes"] = [a for a in attributes if a in ASSIGNED_ATTRIBUTES]
    findings, stats["not_citable"] = findings_from_stats(stats, min_cite_share)
    return stats, findings
