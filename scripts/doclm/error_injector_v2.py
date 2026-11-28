"""Error injection v2 for suggest_edits gold labels on human-written text. No model is used.

Reuses error_injector.py (unchanged) for the site type, the gold-edit builder, and the doubled-word
and agreement finders. Training kinds, with caps on their share of the injected errors per build:

  typo 25%, confusable 20%, agreement 15%, tense 10%, doubled 10%, punctuation 10%, article_prep 10%

Evaluation builds (`extra=True`) also use two kinds that training never sees: swap_words and
word_form. Every build keeps 30% of documents free of errors and puts 1-3 errors in the others.
The finders lean to skipping: a site is used only where the changed text is wrong.
Standard library only.
"""

from __future__ import annotations

import itertools
import json
import random
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import data_filters as F
import error_injector as E1
from clean_v1 import apply_gold, article_slips
from error_injector import Site
from schema import Example
from scoring import score_example

CAPS = {
    "typo": 0.25,
    "confusable": 0.20,
    "agreement": 0.15,
    "tense": 0.10,
    "doubled": 0.10,
    "punctuation": 0.10,
    "article_prep": 0.10,
}
TRAIN_KINDS = tuple(CAPS)
# The human-text pool has almost no sentences with a past-time marker, so the 10% tense share
# cannot be filled. The user's decision: in training builds it goes to typo and agreement only; an
# evaluation build leaves it to the unseen kinds and stays inside every cap.
TRAIN_CAPS_NO_TENSE = CAPS | {"typo": 0.30, "agreement": 0.20, "tense": 0.0}
EVAL_CAPS_NO_TENSE = CAPS | {"tense": 0.0}
UNSEEN_KINDS = ("swap_words", "word_form")
EXTRA_SHARE = 0.15  # of an evaluation build, for EACH unseen kind; the capped kinds shrink to fit
EMPTY_SHARE = 0.30
MAX_ERRORS = 3
MAX_SAME_KIND = 2  # in one document
# caps are whole numbers of errors at multiples of 20, so a training build can meet them exactly
STEP = 20
SPLICE_REASON = "Comma splice: two sentences are joined by only a comma."


def _site(m: re.Match, group: int, wrong: str, kind: str, reason: str) -> Site:
    return Site(m.start(group), m.end(group), wrong, kind, reason)


def _case_like(model: str, word: str) -> str:
    return word[0].upper() + word[1:] if model[0].isupper() else word


# ---------------------------------------------------------------- typo

_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def is_word(word: str, vocab: frozenset[str]) -> bool:
    """In the system word list or data_wordlist_extra.txt (plain plural -s included)."""
    return F._known(word, vocab) or word.lower() in F.extra_words()


def typo_of(word: str, vocab: frozenset[str], rng: random.Random) -> tuple[str, str] | None:
    """(non-word, operation). The first letter is kept."""
    for _ in range(12):
        op = rng.choice(("swap", "drop", "insert", "replace"))
        i = rng.randint(1, len(word) - 2)
        letter = rng.choice(E1._KEY_NEIGHBOURS.get(word[i]) or _LETTERS)
        if op == "swap":
            out = word[:i] + word[i + 1 : i + 2] + word[i] + word[i + 2 :]
        elif op == "drop":
            out = word[:i] + word[i + 1 :]
        elif op == "insert":
            out = word[:i] + letter + word[i:]
        else:
            out = word[:i] + letter + word[i + 1 :]
        if out != word and not is_word(out, vocab):
            return out, op
    return None


def find_typo(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    out = []
    for m in re.finditer(r"(?<![\w'-])[a-z]{5,12}(?![\w'-])", clean):
        word = m.group(0)
        if word in vocab and (made := typo_of(word, vocab, rng)):
            out.append(_site(m, 0, made[0], "typo", f"Misspelled word; should be '{word}'."))
    return out


# ---------------------------------------------------------------- confusables

_NOT_ING_ED = r"(?![a-z]+(?:ing|ed)\b)"
# (pattern whose group 1 is the correct word, the wrong word). Context makes the swap wrong.
_CONFUSABLES = (
    (r"\b(there)(?= (?:is|are|was|were|will|may|can|has|have)\b)", "their"),
    (r"\b(their)(?= [a-z]{3,}\b)", "there"),
    (r"\b(they're)\b", "their"),
    (rf"\b(its)\b(?= (?!(?:not|been|being|a|an|the)\b){_NOT_ING_ED}[a-z]{{2,}})", "it's"),
    (r"\b(it's)(?= (?:a|an|the|not|also|possible|easy|important)\b)", "its"),
    (rf"\b(your)(?= {_NOT_ING_ED}[a-z]{{3,}})", "you're"),
    (r"\b(you're)\b", "your"),
    (r"(?:, |\band )(then)\b", "than"),
    (r"\b(?:more|less|rather|other|better|larger|smaller|longer|faster|greater|fewer) (than)\b",
     "then"),
    (r"\b(?:to|will|can|may|might|could|would|should|not) (affect)\b", "effect"),
    (r"\b(?:an|the|no|any|in|into|take|takes) (effect)\b", "affect"),
    (r"\b(?:to|will|you|may|might|can|could|would|not) (lose)\b", "loose"),
    (r"\b(?:a|very) (loose)\b", "lose"),
    (r"\b(to)(?= (?:be|the|a|an|your|their|this|make|use|get|see|do|find|have)\b)", "too"),
    (r"\b(too)(?= (?:much|many|long|large|big|small|slow|late|short|high|low|old)\b)", "to"),
    (r"\b(whose)(?= [a-z])", "who's"),
    (r"\b(who's)(?= (?:a|an|the|not|been|going)\b)", "whose"),
)  # fmt: skip


def find_confusable(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    out = []
    for pattern, wrong in _CONFUSABLES:
        for m in re.finditer(pattern, clean, re.IGNORECASE):
            right = m.group(1)
            reason = f"Wrong word: '{right.lower()}' is needed here."
            out.append(_site(m, 1, _case_like(right, wrong), "confusable", reason))
    return out


# ---------------------------------------------------------------- agreement, tense, doubled

_NOT_A_HEAD_NOUN = {"them", "that", "what", "which", "who", "those", "these", "one"}


def find_agreement(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    """v1's finder, minus "each of them has" shapes where the changed verb can pass as correct."""
    out = []
    for s in E1.find_agreement(clean, rng, vocab):
        before = clean[: s.start].split()[-2:]
        if "of" in before or (before and before[-1].lower() in _NOT_A_HEAD_NOUN):
            continue
        out.append(s)
    return out


# the past marker must OPEN the sentence: in "the version released in 2009 was the first" the
# main verb is not tied to the marker, and "is the first" would be correct English
_PAST_MARKER = re.compile(
    r"\s*(?:(?:But|And|Then|Back|Also|Only)\s+)?(?:[Yy]esterday|[Ll]ast\s+(?:week|weekend|month"
    r"|year|summer|winter|spring|autumn|night)|(?:[Ii]n|[Dd]uring)\s+(?:(?:January|February|March"
    r"|April|May|June|July|August|September|October|November|December)\s+)?(?:19\d\d|20[012]\d)"
    r"|(?:\d+|[A-Z][a-z]+)\s+(?:days?|weeks?|months?|years?)\s+ago)\b"
)
_PAST_BASE = E1._PAST_BASE | {
    "added": "add", "changed": "change", "removed": "remove", "released": "release",
    "created": "create", "designed": "design", "developed": "develop", "wrote": "write",
    "became": "become", "merged": "merge", "replaced": "replace", "renamed": "rename",
    "proposed": "propose", "adopted": "adopt", "published": "publish", "switched": "switch",
    "dropped": "drop", "gained": "gain", "included": "include", "implemented": "implement",
    "rewrote": "rewrite", "found": "find", "sent": "send",
}  # fmt: skip
_BLOCKED_BEFORE = E1._BLOCKED_BEFORE


def find_tense(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    out = []
    for sm in re.finditer(r"(?:[^.!?]|[.](?=\w))+[.!?]?", clean):
        sentence = sm.group(0)
        marker = _PAST_MARKER.match(sentence)
        if not marker or E1._NOT_PAST_CONTEXT.search(sentence):
            continue
        for wm in re.finditer(r"\b[a-z]+\b", sentence):
            if wm.start() < marker.end():
                continue
            word = wm.group(0)
            earlier = sentence[: wm.start()].split()
            prev = earlier[-1].lower().strip(",;:\"'") if earlier else ""
            if word in ("was", "were"):
                wrong = "is" if word == "was" else "are"
            elif word in _PAST_BASE and prev not in _BLOCKED_BEFORE:
                wrong = f"will {_PAST_BASE[word]}"
            else:
                continue
            a = sm.start() + wm.start()
            reason = "Tense does not match the past time reference."
            out.append(Site(a, a + len(word), wrong, "tense", reason))
            break  # one site per sentence
    return out


def find_doubled(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    return E1.find_doubled(clean, rng, vocab)


# ---------------------------------------------------------------- punctuation

_CONTRACTION = re.compile(
    r"\b(?:[Dd]on't|[Dd]oesn't|[Dd]idn't|[Ii]sn't|[Aa]ren't|[Ww]asn't|[Ww]eren't|[Hh]aven't"
    r"|[Hh]asn't|[Hh]adn't|[Cc]an't|[Ww]on't|[Cc]ouldn't|[Ss]houldn't|[Ww]ouldn't|[Yy]ou've"
    r"|[Ww]e've|[Tt]hey've|I've|[Yy]ou'll|[Tt]hey'll|[Tt]hat's|[Tt]here's)\b"
)
# only after these determiners is a bare "users" clearly a missing apostrophe
_POSSESSIVE = re.compile(r"\b(?:[Aa]|[Aa]n|[Ee]ach|[Ee]very|[Tt]his) ([a-z]{3,}'s) (?=[a-z])")
_NOT_AN_OWNER = {"here's", "there's", "what's", "let's", "one's", "that's"}
_SPLICE = re.compile(
    r"\b([a-z]{3,})(\. (It|This|They|These|We|He|She|You|There))"
    r"(?= (?:is|are|was|were|can|will|has|have|does|do|may|must|should|would|also)\b)"
)
_ABBREVIATIONS = {"etc", "inc", "misc", "resp", "esp", "approx", "ltd"}


def find_punctuation(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    apostrophe = "An apostrophe is missing."
    out = [
        _site(m, 0, m.group(0).replace("'", ""), "punctuation", apostrophe)
        for m in _CONTRACTION.finditer(clean)
    ]
    out += [
        _site(m, 1, m.group(1).replace("'", ""), "punctuation", apostrophe)
        for m in _POSSESSIVE.finditer(clean)
        if m.group(1) not in _NOT_AN_OWNER
    ]
    # the word before the comma belongs to the span: the scorer joins context words with spaces,
    # so a fix that starts with punctuation would never match
    out += [
        _site(m, 0, f"{m.group(1)}, {m.group(3).lower()}", "punctuation", SPLICE_REASON)
        for m in _SPLICE.finditer(clean)
        if m.group(1) not in _ABBREVIATIONS
    ]
    return out


def is_splice(change: dict) -> bool:
    return change["reason"] == SPLICE_REASON


def semicolon_fix(replacement: str, original: str) -> str:
    """The other accepted fix for a comma splice: a semicolon instead of a new sentence."""
    pairs = zip(original, replacement, strict=False)
    i = next(i for i, (a, b) in enumerate(pairs) if a != b)
    return f"{replacement[:i]}; {replacement[i + 2].lower()}{replacement[i + 3 :]}"


# ---------------------------------------------------------------- article / preposition

# (correct phrase, wrong phrase): fixed collocations only
_PREPOSITIONS = (
    ("depends on", "depends of"), ("depend on", "depend of"),
    ("depending on", "depending of"), ("interested in", "interested on"),
    ("consists of", "consists from"), ("consist of", "consist from"),
    ("responsible for", "responsible of"), ("based on", "based of"),
    ("capable of", "capable to"), ("independent of", "independent on"),
    ("similar to", "similar with"), ("according to", "according with"),
    ("different from", "different of"), ("instead of", "instead from"),
    ("aware of", "aware from"), ("belongs to", "belongs of"),
    ("on the other hand", "in the other hand"), ("in order to", "in order for to"),
    ("a number of", "a number from"), ("by default", "on default"),
)  # fmt: skip


def find_article_prep(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    out = []
    for m in re.finditer(r"\b([Aa]n?) (?=([a-z]+)\b)", clean):
        article, word = m.group(1), m.group(2)
        wrong = article + "n" if len(article) == 1 else article[0]
        if not article_slips(f"{article} {word}") and article_slips(f"{wrong} {word}"):
            out.append(_site(m, 1, wrong, "article_prep", "Wrong article."))
    for right, wrong in _PREPOSITIONS:
        for m in re.finditer(rf"\b{right}\b", clean, re.IGNORECASE):
            made = _case_like(m.group(0), wrong)
            out.append(_site(m, 0, made, "article_prep", "Wrong preposition."))
    return out


# ---------------------------------------------------------------- unseen (evaluation only)

_SWAPS = (
    re.compile(r"\b([Tt]he|[Aa]n?|[Ee]ach) ([a-z]{4,})(?![\w'-])"),
    re.compile(r"\b([Ww]ill|[Cc]an|[Mm]ay|[Mm]ust|[Ss]hould|[Ww]ould|[Tt]o) (be)\b"),
    re.compile(r"\b([Ii]s|[Aa]re|[Ww]as) (used|called|made|written|needed)\b"),
)


def find_swap_words(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    out = []
    for pattern in _SWAPS:
        for m in pattern.finditer(clean):
            first, second = m.group(1), m.group(2)
            if second not in vocab:
                continue
            swapped = f"{second} {first.lower()}"
            if first[0].isupper():
                swapped = swapped[0].upper() + swapped[1:]
            out.append(_site(m, 0, swapped, "swap_words", "Two words are in the wrong order."))
    return out


_MASS_NOUN = re.compile(
    r"(?<![\w-])(information|software|hardware|advice|feedback|equipment|documentation"
    r"|knowledge|evidence)(?![\w'-])"
)
_COMPARATIVE = re.compile(
    r"\b(?:is|are|be|much|even|a|far) (better|easier|faster|simpler|smaller|larger|safer"
    r"|cheaper|slower|stronger)(?![\w-])"
)
_PARTICIPLES = {
    "written": "writed", "built": "builded", "sent": "sended", "given": "gived",
    "taken": "taked", "known": "knowed", "made": "maked", "chosen": "choosed",
    "kept": "keeped", "shown": "showed", "held": "holded",
}  # fmt: skip
_PARTICIPLE = re.compile(
    r"\b(?:is|are|was|were|be|been|being|has|have|had) "
    rf"({'|'.join(w for w in _PARTICIPLES if w != 'shown')})(?![\w-])"
)


def find_word_form(clean: str, rng: random.Random, vocab: frozenset[str]) -> list[Site]:
    reason = "Wrong word form."
    out = [_site(m, 1, m.group(1) + "s", "word_form", reason) for m in _MASS_NOUN.finditer(clean)]
    out += [
        _site(m, 1, f"more {m.group(1)}", "word_form", reason) for m in _COMPARATIVE.finditer(clean)
    ]
    out += [
        _site(m, 1, _PARTICIPLES[m.group(1)], "word_form", reason)
        for m in _PARTICIPLE.finditer(clean)
    ]
    return out


FINDERS = {
    "typo": find_typo,
    "confusable": find_confusable,
    "agreement": find_agreement,
    "tense": find_tense,
    "doubled": find_doubled,
    "punctuation": find_punctuation,
    "article_prep": find_article_prep,
    "swap_words": find_swap_words,
    "word_form": find_word_form,
}


# ---------------------------------------------------------------- one document


@dataclass(frozen=True)
class Doc:
    document: str
    changes: list[dict[str, str]]
    kinds: list[str]  # one per change, in the same order


def seen_kinds_only(kinds: Sequence[str]) -> bool:
    """True when no unseen kind is present; also true for a document with no errors."""
    return not set(kinds) & set(UNSEEN_KINDS)


def to_record(rec_id: str, split: str, source: str, doc: Doc) -> dict:
    rec = {
        "id": rec_id,
        "task": "suggest_edits",
        "split": split,
        "source": source,
        "input": {"document": doc.document},
        "reference": {"changes": doc.changes},
    }
    if any(map(is_splice, doc.changes)):
        # scorer: must_include[i] lists the accepted replacements for change i
        rec["checks"] = {
            "must_include": [
                [c["replacement"], semicolon_fix(c["replacement"], c["original"])]
                if is_splice(c)
                else c["replacement"]
                for c in doc.changes
            ]
        }
    return rec


def build_one(clean: str, sites: Sequence[Site]) -> Doc | None:
    """Corrupt `clean` at `sites`. None unless every gold original is unique, the gold edits give
    the clean text back, and the real scorer gives the gold 1.0 and the empty answer 0."""
    if not sites:
        doc = Doc(clean, [], [])
    else:
        ordered = sorted(sites, key=lambda s: s.start)
        if any(a.end + E1.MIN_GAP > b.start for a, b in itertools.pairwise(ordered)):
            return None
        built = E1.build_edit(clean, ordered)
        if built is None:
            return None
        doc = Doc(built.document, built.changes, built.kinds)
    if any(doc.document.count(c["original"]) != 1 for c in doc.changes):
        return None
    try:
        if apply_gold(doc.document, doc.changes) != clean:
            return None
    except ValueError:
        return None
    ex = Example.from_dict(to_record("check", "train", "check", doc))
    if score_example(ex, json.dumps({"changes": doc.changes})).total != 1.0:
        return None
    if score_example(ex, '{"changes": []}').total != (0.0 if doc.changes else 1.0):
        return None
    return doc


# ---------------------------------------------------------------- a whole build


def _quotas(total: int, extra: bool, caps: Mapping[str, float]) -> dict[str, int]:
    # with unseen kinds in, the capped kinds share what is left, in proportion to their caps
    scale = (1 - EXTRA_SHARE * len(UNSEEN_KINDS)) / sum(caps.values()) if extra else 1.0
    if scale > 1:
        raise ValueError("the caps are too low to fill a build")
    out = {k: int(total * cap * scale + 1e-9) for k, cap in caps.items()}
    if extra:
        rest = total - sum(out.values())
        for i, k in enumerate(UNSEEN_KINDS):
            out[k] = (rest + len(UNSEEN_KINDS) - 1 - i) // len(UNSEEN_KINDS)
    return out


def _assign(
    texts: Sequence[str],
    found: list[dict[str, list[Site]]],
    errored: list[int],
    want: dict[int, int],
    quota: dict[str, int],
    rng: random.Random,
) -> dict[int, tuple[list[Site], Doc]] | None:
    """Fill every kind's quota exactly, with at least one error in every errored document."""
    left = dict(quota)
    supply = {k: sum(bool(found[i].get(k)) for i in errored) for k in left}
    chosen: dict[int, tuple[list[Site], Doc]] = {}

    def add(i: int, kind: str) -> bool:
        have = chosen[i][0] if i in chosen else []
        if sum(s.kind == kind for s in have) >= MAX_SAME_KIND:
            return False
        sites = list(found[i].get(kind, ()))
        rng.shuffle(sites)
        for s in sites[:6]:
            if doc := build_one(texts[i], [*have, s]):
                chosen[i] = ([*have, s], doc)
                left[kind] -= 1
                return True
        return False

    def scarcity(kind: str) -> float:
        return left[kind] / max(1, supply[kind])

    # 1. one error each, the documents with the fewest options first
    order = list(errored)
    rng.shuffle(order)
    order.sort(key=lambda i: sum(bool(v) for v in found[i].values()))
    for i in order:
        options = [k for k in left if left[k] > 0 and found[i].get(k)]
        # mostly the scarcest kind still open, with some noise so documents do not look alike
        options.sort(key=lambda k: scarcity(k) * rng.uniform(0.5, 1.5), reverse=True)
        if not any(add(i, k) for k in options):
            return None
    # 2. fill what is left, scarcest kind first; first up to each document's own target
    for limit_of in (want.__getitem__, lambda _i: MAX_ERRORS):
        for kind in sorted(left, key=scarcity, reverse=True):
            docs = [i for i in errored if found[i].get(kind)]
            rng.shuffle(docs)
            for _ in range(MAX_SAME_KIND):
                for i in docs:
                    if left[kind] <= 0:
                        break
                    if len(chosen[i][0]) < limit_of(i):
                        add(i, kind)
    return chosen if not any(left.values()) else None


def build_docs(
    texts: Sequence[str],
    *,
    extra: bool,
    seed: int,
    vocab: frozenset[str],
    caps: Mapping[str, float] = CAPS,
) -> tuple[list[Doc], dict]:
    """One Doc per text, in order. 30% have no errors. The number of injected errors is lowered
    until every kind's cap can be met exactly; the stats say how far it had to come down."""
    rng = random.Random(seed)  # noqa: S311 - reproducible data build
    kinds = (*TRAIN_KINDS, *UNSEEN_KINDS) if extra else TRAIN_KINDS
    found = [{k: FINDERS[k](t, rng, vocab) for k in kinds} for t in texts]
    usable = [
        i for i, f in enumerate(found)
        if any(build_one(texts[i], [s]) for sites in f.values() for s in sites[:3])
    ]  # fmt: skip
    n_errored = len(texts) - round(EMPTY_SHARE * len(texts))
    if len(usable) < n_errored:
        raise ValueError(f"only {len(usable)} documents can take an error; {n_errored} needed")
    errored = sorted(rng.sample(usable, n_errored))
    drawn = {i: rng.randint(1, MAX_ERRORS) for i in errored}
    first_total = sum(drawn.values())
    supply = {k: sum(bool(found[i][k]) for i in errored) for k in kinds}
    total = first_total - first_total % STEP
    # a kind cannot supply more than MAX_SAME_KIND per document that has a site for it
    while total >= n_errored:
        quota = _quotas(total, extra, caps)
        if all(quota[k] <= MAX_SAME_KIND * supply[k] for k in kinds):
            want = dict(drawn)
            while sum(want.values()) > total:
                want[rng.choice([i for i in errored if want[i] > 1])] -= 1
            chosen = _assign(texts, found, errored, want, quota, rng)
            if chosen is not None:
                break
        total -= STEP
    else:
        raise ValueError(
            f"the caps cannot be met with at least one error in {n_errored} documents; "
            f"documents with a site, per kind: {supply}"
        )
    docs = [chosen[i][1] if i in chosen else Doc(t, [], []) for i, t in enumerate(texts)]
    counts = Counter(k for d in docs for k in d.kinds)
    stats = {
        "docs": len(docs),
        "empty_docs": len(docs) - len(chosen),
        "empty_share": round((len(docs) - len(chosen)) / len(docs), 4),
        "errors": total,
        "errors_first_drawn": first_total,
        "docs_by_error_count": dict(sorted(Counter(len(d.changes) for d in docs).items())),
        "kind_counts": {k: counts[k] for k in kinds},
        "kind_share": {k: round(counts[k] / total, 4) for k in kinds},
        "docs_with_a_site": supply,
    }
    return docs, stats
