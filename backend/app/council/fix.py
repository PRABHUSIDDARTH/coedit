"""Checking a docLM reply for "Fix mistakes", and placing each change in the document.

Pure functions: nothing here calls a model, applies a change or logs any text.
"""

import json
import re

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
            }
        )
    return out


def _utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _position(full: str, sent: str, part: str) -> dict[str, int] | None:
    """Where `part` is, if it occurs exactly once in the WHOLE text (overlaps count) and lies
    inside the part that was sent. Offsets are UTF-16 units, as the browser counts them."""
    start = full.find(part)
    if start < 0 or full.find(part, start + 1) >= 0 or start + len(part) > len(sent):
        return None
    begin = _utf16_length(full[:start])
    return {"start": begin, "end": begin + _utf16_length(part)}


def place(full: str, sent: str, changes: list[dict[str, str]]) -> list[dict]:
    """Each change with an id, a position and a status. A change that spans lines is not
    placed: a line here is a separate block of the document. No-op changes are dropped."""
    out = []
    for change in changes:
        if change["original"] == change["replacement"]:
            continue
        one_line = "\n" not in change["original"] + change["replacement"]
        position = _position(full, sent, change["original"]) if one_line else None
        out.append(
            {"id": f"c{len(out) + 1}"}
            | change
            | {"position": position, "status": "ok" if position else "ambiguous"}
        )
    return out
