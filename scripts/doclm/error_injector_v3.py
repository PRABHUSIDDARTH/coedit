"""Ten more error kinds for suggest_edits gold labels. No model is used.

error_injector_v2.py is imported, not changed. docs/doclm/V3_PLAN.md fixes which kinds train v3
(NEWLY_SEEN) and which appear only in eval3 (TRULY_UNSEEN); the split was a seeded draw. As in v2,
the finders lean to skipping: a site is used only where the changed text is wrong. Capitalisation
is not a kind here: the scorer ignores case, so such an error cannot be scored. Standard library.
"""

from __future__ import annotations

import random
import re
from collections.abc import Sequence

import error_injector_v2 as V2
from error_injector import Site

NEWLY_SEEN = ("verb_s", "modal_form", "missing_to", "extra_apostrophe", "adverb_form")
TRULY_UNSEEN = (
    "missing_article",
    "number_noun",
    "pronoun_case",
    "intro_comma",
    "relative_pronoun",
)
NEW_KINDS = (*NEWLY_SEEN, *TRULY_UNSEEN)

_VERBS = (  # noqa: SIM905
    "use return create provide set get read write make take run add remove show allow contain "
    "support specify include print send find call load save keep change start stop require cause"
).split()
_ES = {"cause": "causes", "include": "includes"}
_THIRD = {v: _ES.get(v, v + "s") for v in _VERBS}
_BASE_OF = {third: base for base, third in _THIRD.items()}


def _span(m: re.Match, wrong: str, kind: str, reason: str) -> Site:
    return Site(m.start(), m.end(), wrong, kind, reason)


def _sentence_before(text: str, pos: int) -> str:
    return re.split(r"[.!?]\s", text[:pos])[-1]


# ---------------------------------------------------------------- newly seen

# "It is important that it return" is correct English, so such sentences are skipped
_SUBJUNCTIVE = re.compile(
    r"\b(?:requires?|required|essential|important|insists?|suggests?|recommends?|demands?"
    r"|necessary|asks?)\b",
    re.IGNORECASE,
)
_VERB_S = re.compile(
    r"\b(?:[Ii]t|[Hh]e|[Ss]he|[Tt]his (?:option|command|function|method|module|class|program"
    r"|flag|setting|file|library|tool|package)) "
    rf"({'|'.join(_BASE_OF)})(?![\w'-])"
)


def find_verb_s(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "The verb does not agree with its subject."
    return [
        V2._site(m, 1, _BASE_OF[m.group(1)], "verb_s", reason)
        for m in _VERB_S.finditer(clean)
        if not _SUBJUNCTIVE.search(_sentence_before(clean, m.start()))
    ]


# "may" is left out (the month); a determiner before "can", "will" or "must" makes it a noun
_MODAL = re.compile(
    r"(?<!\ba )(?<!\bthe )(?<!\bThe )(?<!\bA )"
    rf"\b(?:can|will|should|must|might|could|would|cannot) ({'|'.join(_VERBS)})(?![\w'-])"
)


def find_modal_form(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "The base form of the verb is needed after a modal."
    return [
        V2._site(m, 1, _THIRD[m.group(1)], "modal_form", reason) for m in _MODAL.finditer(clean)
    ]


# the determiner after the verb shows that it is a verb ("wants use of" would be a noun)
_MISSING_TO = re.compile(
    r"\b(able|unable|wants?|try|tries|tried|going|decided|allows you|allow you) to "
    rf"((?:{'|'.join(_VERBS)}) (?:the|a|an|this|its|their|your))\b"
)


def find_missing_to(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "The word 'to' is missing."
    return [
        _span(m, f"{m.group(1)} {m.group(2)}", "missing_to", reason)
        for m in _MISSING_TO.finditer(clean)
    ]


_PLURALS = (  # noqa: SIM905
    "file option command value user package function line name key server module argument "
    "message record field system program device process object method setting variable "
    "character change"
).split()
# only before these words can the apostrophe not be read as a possessive or as "is"
_EXTRA_APOSTROPHE = re.compile(
    r"\b(?:[Tt]he|[Tt]hese|[Tt]hose|[Aa]ll|[Ss]ome|[Mm]any) "
    rf"((?:{'|'.join(_PLURALS)})s)(?= (?:are|were|have|can|will|may|must|should|of)\b)"
)


def find_extra_apostrophe(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "A plural does not take an apostrophe."
    return [
        V2._site(m, 1, m.group(1)[:-1] + "'s", "extra_apostrophe", reason)
        for m in _EXTRA_APOSTROPHE.finditer(clean)
    ]


_ADVERBS = {
    "automatically": "automatic", "correctly": "correct", "properly": "proper",
    "directly": "direct", "explicitly": "explicit", "separately": "separate",
    "immediately": "immediate", "completely": "complete", "dynamically": "dynamic",
    "silently": "silent", "partially": "partial", "internally": "internal",
}  # fmt: skip
_ADVERB_PASSIVE = re.compile(
    rf"\b(?:is|are|was|were|be|been) ({'|'.join(_ADVERBS)})(?= [a-z]{{2,}}ed\b)"
)
_ADVERB_AFTER_VERB = re.compile(
    r"\b(?:works?|behaves?|runs?) (correctly|properly|automatically)(?=[.,;]| with\b)"
)


def find_adverb_form(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "An adverb is needed here."
    return [
        V2._site(m, 1, _ADVERBS[m.group(1)], "adverb_form", reason)
        for pattern in (_ADVERB_PASSIVE, _ADVERB_AFTER_VERB)
        for m in pattern.finditer(clean)
    ]


# ---------------------------------------------------------------- truly unseen

_COUNTABLE = (  # noqa: SIM905
    "list file function tool command method library module program value string warning message "
    "name way class object pointer directory process server version table line word character "
    "sequence"
).split()
# the noun must end its phrase, or it could be a modifier of a mass noun ("a key management")
_MISSING_ARTICLE = re.compile(
    r"\b(is|as|has|provides|returns|uses|creates|contains|requires|takes|specifies) (?:a|an) "
    r"(?=(?:(?:new|simple|small|single|special|different|separate|valid|specific|common|useful"
    rf"|convenient) )?(?:{'|'.join(_COUNTABLE)})"
    r"(?: (?:of|that|which|for|to|with|in|on|from)\b|[.,;]))"
)


def find_missing_article(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "An article is missing."
    return [
        _span(m, f"{m.group(1)} ", "missing_article", reason)
        for m in _MISSING_ARTICLE.finditer(clean)
    ]


_NUMBER_NOUN = re.compile(
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|several|many|multiple|various) "
    rf"((?:{'|'.join((*_PLURALS, *_COUNTABLE))})s)(?![\w'-])"
    r"(?=[.,;]| (?:are|were|can|will|have|of|in|that|which|for|from|to|and|with)\b)"
)


def find_number_noun(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "The noun must be plural after this quantity."
    out = []
    for m in _NUMBER_NOUN.finditer(clean):
        plural = m.group(1)
        singular = plural[:-2] if plural in ("classs", "classes", "processes") else plural[:-1]
        out.append(V2._site(m, 1, singular, "number_noun", reason))
    return out


_OBJECT_PRONOUN = re.compile(r"\b(?:allows?|lets?|tells?|gives?|enables?|helps?|for) (us|them)\b")
_SUBJECT_PRONOUN = re.compile(r"(?:^|(?<=[.!?] ))(We|They)(?= (?:are|can|will|have|were)\b)")
_CASE = {"us": "we", "them": "they", "We": "Us", "They": "Them"}


def find_pronoun_case(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "Wrong pronoun case."
    return [
        V2._site(m, 1, _CASE[m.group(1)], "pronoun_case", reason)
        for pattern in (_OBJECT_PRONOUN, _SUBJECT_PRONOUN)
        for m in pattern.finditer(clean)
    ]


# the word before the comma is part of the span: a fix that is only punctuation never matches
_INTRO = re.compile(
    r"(?:^|(?<=[.!?] ))(However|Therefore|Moreover|Furthermore|For example|For instance"
    r"|Consequently|Nevertheless|In addition|As a result),"
    r"(?= (?:the|this|these|it|they|we|you|a|an|if|some|there|in|when|each)\b)"
)


def find_intro_comma(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "A comma is missing after the introductory words."
    return [_span(m, m.group(1), "intro_comma", reason) for m in _INTRO.finditer(clean)]


_THINGS = (  # noqa: SIM905
    "file option command function value object method package program library module system "
    "tool list string server process directory class interface format message feature"
).split()
_RELATIVE = re.compile(
    rf"\b(?:{'|'.join(_THINGS)})s? (which|that)"
    r"(?= (?:is|are|can|will|has|have|does|may|was|were|contains|provides|allows)\b)"
)
RELATIVE_REASON = "Use 'which' or 'that' for a thing, not 'who'."


def find_relative_pronoun(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    return [
        V2._site(m, 1, "who", "relative_pronoun", RELATIVE_REASON)
        for m in _RELATIVE.finditer(clean)
    ]


NEW_FINDERS = {
    "verb_s": find_verb_s,
    "modal_form": find_modal_form,
    "missing_to": find_missing_to,
    "extra_apostrophe": find_extra_apostrophe,
    "adverb_form": find_adverb_form,
    "missing_article": find_missing_article,
    "number_noun": find_number_noun,
    "pronoun_case": find_pronoun_case,
    "intro_comma": find_intro_comma,
    "relative_pronoun": find_relative_pronoun,
}
FINDERS = V2.FINDERS | NEW_FINDERS


# ---------------------------------------------------------------- records


def _accepted(change: dict) -> str | list[str]:
    """The replacements the scorer accepts for one gold change."""
    right = change["replacement"]
    if V2.is_splice(change):
        return [right, V2.semicolon_fix(right, change["original"])]
    if change["reason"] == RELATIVE_REASON:
        # both pronouns are correct. The changed word is the one that was "who" in the original
        old, new = change["original"].split(" "), right.split(" ")
        for i, (a, b) in enumerate(zip(old, new, strict=True)):
            if a.startswith("who") and b != a:
                other = "that" if b.startswith("which") else "which"
                swapped = other + b[len("which" if other == "that" else "that") :]
                return [right, " ".join([*new[:i], swapped, *new[i + 1 :]])]
    return right


def to_record(rec_id: str, split: str, source: str, doc: V2.Doc) -> dict:
    rec = V2.to_record(rec_id, split, source, doc)
    accepted = [_accepted(c) for c in doc.changes]
    if any(isinstance(a, list) for a in accepted):
        rec["checks"] = {"must_include": accepted}
    return rec


# ---------------------------------------------------------------- one document from one group


def sites_of(text: str, kinds: Sequence[str], rng: random.Random, vocab: frozenset[str]) -> dict:
    """{kind: sites that build a valid document on their own}, empty kinds left out."""
    out = {}
    for kind in kinds:
        good = [s for s in FINDERS[kind](text, rng, vocab) if V2.build_one(text, [s])]
        if good:
            out[kind] = good
    return out


def draw_doc(
    text: str, found: dict, used: dict[str, int], n_errors: int, rng: random.Random
) -> V2.Doc:
    """A document with up to `n_errors` errors from `found`, least-used kinds first. `used` is
    updated. `found` must come from sites_of and must not be empty."""
    chosen: list[Site] = []
    doc = None
    for _ in range(n_errors):
        order = sorted(found, key=lambda k: (used.get(k, 0), rng.random()))
        for kind in order:
            if sum(s.kind == kind for s in chosen) >= V2.MAX_SAME_KIND:
                continue
            options = list(found[kind])
            rng.shuffle(options)
            built = next(
                (
                    (s, d)
                    for s in options
                    if s not in chosen and (d := V2.build_one(text, [*chosen, s]))
                ),
                None,
            )
            if built:
                chosen.append(built[0])
                doc = built[1]
                used[kind] = used.get(kind, 0) + 1
                break
        else:
            break
    if doc is None:
        raise ValueError("no site builds a valid document")
    return doc
