"""Segments into chunks small enough for the embedding model (256 word pieces)."""

from dataclasses import dataclass

from app.rag.extract import Segment

#: changing this or the splitting rules changes VERSION, which re-indexes every file
MAX_CHARS = 800
OVERLAP = 100
MAX_CHUNKS_PER_FILE = 1_000
VERSION = "2"


@dataclass(frozen=True)
class Chunk:
    kind: str
    locator: str
    text: str


def _split(text: str, limit: int) -> list[str]:
    parts = []
    while len(text) > limit:
        window = text[:limit]
        # after a sentence or line in the second half, else at a space, else mid-word
        cut = max(window.rfind(". "), window.rfind("\n"))
        if cut < limit // 2:
            cut = window.rfind(" ")
        cut = cut + 1 if cut > 0 else limit
        parts.append(text[:cut].strip())
        back = max(cut - OVERLAP, 1)
        space = text.find(" ", back, cut)
        text = text[space + 1 if space != -1 else cut :].strip()
    if text:
        parts.append(text)
    return parts


def _range(first: str, last: str) -> str:
    return first if first == last else f"{first} to {last}"


def chunk_segments(segments: list[Segment]) -> list[Chunk]:
    """Neighbouring blocks and rows are merged up to MAX_CHARS; a comment stays on its own.
    Every sheet chunk begins with the first row, which usually names the columns."""
    out: list[Chunk] = []
    pending: list[Segment] = []
    header = next((s.text for s in segments if s.kind == "sheet"), "")
    if len(header) > MAX_CHARS // 3:
        header = ""

    def prefix(first: Segment) -> str:
        return header + "\n" if first.kind == "sheet" and header and first.text != header else ""

    def flush() -> None:
        if pending:
            body = prefix(pending[0]) + "\n".join(s.text for s in pending)
            locator = _range(pending[0].locator, pending[-1].locator)
            out.append(Chunk(pending[0].kind, locator, body))
            pending.clear()

    for segment in segments:
        if pending:
            size = len(prefix(pending[0])) + sum(len(s.text) + 1 for s in pending)
            if segment.kind != pending[0].kind or size + len(segment.text) > MAX_CHARS:
                flush()
        room = MAX_CHARS - len(prefix(segment))
        if len(segment.text) > room:
            flush()
            out += [
                Chunk(segment.kind, segment.locator, prefix(segment) + part)
                for part in _split(segment.text, room)
            ]
        elif segment.kind == "comment":
            out.append(Chunk(segment.kind, segment.locator, segment.text))
        else:
            pending.append(segment)
    flush()
    return out


def limit(chunks: list[Chunk]) -> tuple[list[Chunk], bool]:
    """(the chunks that are indexed, whether any were left out)."""
    return chunks[:MAX_CHUNKS_PER_FILE], len(chunks) > MAX_CHUNKS_PER_FILE
