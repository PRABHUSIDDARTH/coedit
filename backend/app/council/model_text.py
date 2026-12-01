"""Checks on raw model output: cleaning it before it is stored or compared, and spotting loops."""

import re

# the prompt wrapper in its written and defused forms, whole or cut off
_WRAPPER = r"<\s*\\?/?\s*untrusted[_-]source\b[^<>\n]*>?"
# chat-template tokens a model can echo
_TOKENS = r"<\|[A-Za-z0-9_]{1,40}\|>|\[/?INST\]|<</?SYS>>|</s>"
_TAGS = re.compile(f"{_WRAPPER}|{_TOKENS}", re.IGNORECASE)
# control and zero-width characters; tab, newline and carriage return stay
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u2028\u2029\ufeff]")

LOOP_CHUNK = 200
LOOP_COPIES = 3


def _strip(text: str) -> str:
    while True:  # removing one token can join the halves of another
        cleaned = _TAGS.sub("", _CONTROLS.sub("", text))
        if cleaned == text:
            return text
        text = cleaned


def sanitise(text: str) -> str:
    """`text` without wrapper tags, chat tokens and control characters. A line that held
    nothing else is dropped. Clean text is returned unchanged."""
    if not (_TAGS.search(text) or _CONTROLS.search(text)):
        return text
    kept = []
    for line in text.split("\n"):
        cleaned = _strip(line)
        if cleaned != line and not cleaned.strip():
            continue
        kept.append(cleaned)
    out = "\n".join(kept)
    if text.endswith("\n") and out and not out.endswith("\n"):
        out += "\n"
    return out


def is_looping(text: str) -> bool:
    """True when some stretch of LOOP_CHUNK characters appears LOOP_COPIES times without
    overlapping itself. Runs of whitespace count as one space."""
    flat = " ".join(text.split())
    if len(flat) < LOOP_CHUNK * LOOP_COPIES:
        return False
    seen: dict[str, tuple[int, int]] = {}  # chunk -> (start of last copy, copies)
    for start in range(len(flat) - LOOP_CHUNK + 1):
        chunk = flat[start : start + LOOP_CHUNK]
        last, copies = seen.get(chunk, (-LOOP_CHUNK, 0))
        if start - last >= LOOP_CHUNK:
            copies += 1
            if copies >= LOOP_COPIES:
                return True
            seen[chunk] = (start, copies)
    return False
