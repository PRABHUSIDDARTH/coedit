"""Checking a docLM reply for "Fix mistakes", and placing each change in the document.

Pure functions: nothing here calls a model, applies a change or logs any text.
"""

import json
import re
import unicodedata

from app.council.model_text import sanitise

#: characters of the document sent to the model. docLM was trained on paragraphs and may reply
#: with at most 512 tokens (doclm.MAX_TOKENS), so a long document would not be checked well.
MAX_CHARS = 4_000
MAX_BODY_CHARS = 200_000  # a request over this is refused outright
MAX_REPLY = 20_000
MAX_CHANGES = 50
MAX_ORIGINAL = 500
MAX_REPLACEMENT = 1_000
MAX_REASON = 500
RATE_LIMIT = 10  # requests per user ...
RATE_WINDOW_SECONDS = 60.0  # ... in this long; in memory, per API process

_FIELDS = {"location", "original", "replacement", "reason"}
_SENTENCE_END = re.compile(r"[.!?][\"')\]]*(?=\s)|(?=\n)")


class BadReply(Exception):
    """The reply is malformed, too big or unsafe. Carries no reply or document text."""


def truncate(text: str) -> tuple[str, bool]:
    """(the part to send, whether anything was left out). Cut after a sentence or a line if one
    ends in the second half of the limit, else at a space: a word cut in half would look like a
    mistake to correct."""
    if len(text) <= MAX_CHARS:
        return text, False
    window = text[: MAX_CHARS + 1]  # one more, to see what follows the last character
    ends = [m.end() for m in _SENTENCE_END.finditer(window) if m.end() <= MAX_CHARS]
    if ends and ends[-1] >= MAX_CHARS // 2:
        return text[: ends[-1]].rstrip(), True
    space = max(window.rfind(" "), window.rfind("\n"))
    return text[: space if space > 0 else MAX_CHARS].rstrip(), True


def _unique(pairs: list[tuple[str, object]]) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise BadReply("duplicate key")
    return dict(pairs)


def parse_reply(reply: str) -> list[dict[str, str]]:
    """The changes of a reply that is exactly {"changes": [...]} within the size limits."""
    if len(reply) > MAX_REPLY:
        raise BadReply("too long")
    try:
        data = json.loads(reply.strip(), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise BadReply("not JSON") from None
    if not (isinstance(data, dict) and set(data) == {"changes"}):
        raise BadReply("wrong shape")
    changes = data["changes"]
    if not isinstance(changes, list) or len(changes) > MAX_CHANGES:
        raise BadReply("wrong or too many changes")
    out = []
    limits = {"original": MAX_ORIGINAL, "replacement": MAX_REPLACEMENT, "reason": MAX_REASON}
    for item in changes:
        if not (
            isinstance(item, dict)
            and set(item) == _FIELDS
            and all(isinstance(v, str) for v in item.values())
            and item["original"].strip()
            and item["reason"].strip()
            and all(len(item[k]) <= limit for k, limit in limits.items())
        ):
            raise BadReply("wrong change")
        original, replacement = item["original"], item["replacement"]
        # chat tokens or control characters must not be written into a document by a model
        if sanitise(replacement) != replacement and sanitise(original) == original:
            raise BadReply("unsafe replacement")
        out.append(
            {
                "original": original,
                "replacement": replacement,
                "reason": sanitise(item["reason"]).strip(),
                "location": item["location"][:80],  # a hint for placing; never sent on
            }
        )
    return out


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


# --- placing a change ------------------------------------------------------------------------
# frontend/src/lib/fix-anchor.ts applies the same word rule; both are tested against
# tests/fixtures/match_cases.json.

_APOSTROPHES = "'\u2019"
#: how docLM's training data numbered sentences (scripts/doclm/error_injector._sentence_no)
_SENTENCE_BREAK = re.compile(r"[.!?][\"')]*\s+(?=[A-Z\"'])")
_SENTENCE_HINT = re.compile(r"\s*sentence\s+(\d{1,4})\s*", re.IGNORECASE)


def _is_word(char: str) -> bool:
    return char == "_" or char.isalnum() or unicodedata.category(char).startswith("M")


def _continues(text: str, at: int, step: int) -> bool:
    """Does the word go on at text[at], looking in the direction of `step`? An apostrophe
    between two letters ("it's") does not end a word."""
    if not 0 <= at < len(text):
        return False
    if _is_word(text[at]):
        return True
    beyond = at + step
    return text[at] in _APOSTROPHES and 0 <= beyond < len(text) and _is_word(text[beyond])


def word_matches(text: str, part: str, ignore_case: bool = False) -> list[int]:
    """Where `part` occurs as whole words (overlapping places count). Where `part` begins or
    ends with a letter or digit, the text may not go on with one there: "are" is not found
    in "spare"."""
    if not part:
        return []
    flags = re.IGNORECASE if ignore_case else 0
    found = []
    for match in re.finditer(f"(?=({re.escape(part)}))", text, flags):
        start, end = match.start(1), match.end(1)
        if _is_word(part[0]) and _continues(text, start - 1, -1):
            continue
        if _is_word(part[-1]) and _continues(text, end, 1):
            continue
        found.append(start)
    return found


def sentence_number(text: str, at: int) -> int:
    """The 1-based number of the sentence that holds position `at`."""
    return 1 + len(_SENTENCE_BREAK.findall(text[:at]))


def _same_case(model: str, document: str, replacement: str) -> str:
    """`replacement` with its first letter changed the way the document's differs from what
    the model quoted ("teh" -> "the" becomes "The" where the document says "Teh")."""
    if replacement[:1] and replacement[0].isupper() == model[0].isupper():
        first = replacement[0]
        first = first.upper() if document[0].isupper() else first.lower()
        return first + replacement[1:]
    return replacement


def _locate(full: str, sent: str, change: dict[str, str]) -> tuple[int, str, str] | None:
    """(start, the document's own text there, the replacement), or None when it is not clear
    which text is meant. The exact spelling is looked for first; only when there is none, one
    single match in other letter case is accepted. A hit inside a longer word never counts.
    Among several matches the model's "sentence N" may choose; it cannot overrule a single one.
    The chosen text must lie in the part that was sent."""
    original, replacement = change["original"], change["replacement"]
    starts = word_matches(full, original)
    if not starts:
        starts = word_matches(full, original, ignore_case=True)
        if len(starts) != 1:
            return None
        text = full[starts[0] : starts[0] + len(original)]
        replacement, original = _same_case(original, text, replacement), text
    if len(starts) > 1:
        hint = _SENTENCE_HINT.fullmatch(change.get("location", ""))
        if not hint:
            return None
        number = int(hint[1])
        starts = [
            s
            for s in starts
            if s + len(original) <= len(sent) and sentence_number(sent, s) == number
        ]
        if len(starts) != 1:
            return None
    if starts[0] + len(original) > len(sent):
        return None
    return starts[0], original, replacement


def place(full: str, sent: str, changes: list[dict[str, str]]) -> list[dict]:
    """Each change with an id, a position and a status: "ambiguous" means it cannot be placed
    and so cannot be accepted. A change that spans lines is not placed: a line here is a
    separate block of the document. Changes that change nothing are dropped. Positions are
    UTF-16 units, as the browser counts them."""
    out = []
    for change in changes:
        original, replacement, position = change["original"], change["replacement"], None
        if "\n" not in original + replacement and (found := _locate(full, sent, change)):
            start, original, replacement = found
            begin = _utf16_length(full[:start])
            position = {"start": begin, "end": begin + _utf16_length(original)}
        if original == replacement:
            continue
        out.append(
            {
                "id": f"c{len(out) + 1}",
                "original": original,
                "replacement": replacement,
                "reason": change["reason"],
                "position": position,
                "status": "ok" if position else "ambiguous",
            }
        )
    return out
