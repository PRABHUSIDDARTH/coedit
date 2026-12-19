"""Plain text out of the Yjs state the sync server stores in `doc_states`. Read-only: the API
never writes a state. Docs use XmlFragment "default" and Array "comments"; sheets Map "cells"; slides Array "order" and Map "slides"."""

import re
from dataclasses import dataclass

from pycrdt import Array, Doc, Map, XmlElement, XmlFragment, XmlText


class BadState(Exception):
    """The stored state cannot be decoded. Carries no document text."""


@dataclass(frozen=True)
class Segment:
    kind: str  # "doc" | "sheet" | "slides" | "comment"
    locator: str  # for people: "block 3", "row 12", "comment 1"
    text: str


_CELL = re.compile(r"^([A-Z]+)(\d+)$")


def _load(state: bytes) -> Doc:
    doc = Doc()
    try:
        doc.apply_update(state)
    except BaseException as exc:  # the Rust side can raise outside Exception
        if isinstance(exc, KeyboardInterrupt | SystemExit):
            raise
        raise BadState("undecodable state") from None
    return doc


def _inline(node: XmlText) -> str:
    # diff() gives the runs without turning marks into tags; embeds (non-strings) are skipped
    return "".join(run for run, _ in node.diff() if isinstance(run, str))


def _block_text(node: XmlElement | XmlText) -> str:
    if isinstance(node, XmlText):
        return _inline(node)
    if node.tag == "hardBreak":
        return "\n"
    children = list(node.children)
    if node.tag == "tableRow":
        return " | ".join(_block_text(c).replace("\n", " ") for c in children)
    # a node holding text (paragraph, heading) joins its runs; a container puts one per line
    inline = any(isinstance(c, XmlText) for c in children)
    return ("" if inline else "\n").join(_block_text(c) for c in children)


def _commented_words(nodes: list, found: dict[str, str]) -> None:
    for node in nodes:
        if isinstance(node, XmlText):
            for run, marks in node.diff():
                mark = (marks or {}).get("comment")
                if isinstance(mark, dict) and isinstance(run, str) and mark.get("id"):
                    found[str(mark["id"])] = found.get(str(mark["id"]), "") + run
        else:
            _commented_words(list(node.children), found)


def doc_segments(state: bytes) -> list[Segment]:
    doc = _load(state)
    try:
        blocks = list(doc.get("default", type=XmlFragment).children)
        out = []
        for number, block in enumerate(blocks, start=1):
            if text := _block_text(block).strip():
                out.append(Segment("doc", f"block {number}", text))
        words: dict[str, str] = {}
        _commented_words(blocks, words)
        comments = doc.get("comments", type=Array).to_py() or []
        for number, item in enumerate(comments, start=1):
            if not isinstance(item, dict):
                continue
            body = str(item.get("text") or "").strip()
            if not body:
                continue
            on = words.get(str(item.get("id")), "").strip()
            about = f' on "{on[:200]}"' if on else ""
            author = str(item.get("author") or "someone")[:100]
            out.append(
                Segment("comment", f"comment {number}", f"Comment by {author}{about}: {body}")
            )
    except Exception:  # noqa: BLE001  (any decoder failure means the same thing)
        raise BadState("unexpected document shape") from None
    return out


def sheet_segments(state: bytes) -> list[Segment]:
    """One segment per row. Formulas are indexed as typed: their results are computed only in
    the browser."""
    doc = _load(state)
    try:
        cells = doc.get("cells", type=Map).to_py() or {}
        rows: dict[int, list[tuple[int, str, str]]] = {}
        for key, raw in cells.items():
            match = _CELL.match(str(key))
            value = " ".join(str(raw).split())
            if match and value:
                column = 0
                for letter in match[1]:
                    column = column * 26 + ord(letter) - ord("A") + 1
                rows.setdefault(int(match[2]), []).append((column, str(key), value))
    except Exception:  # noqa: BLE001  (any decoder failure means the same thing)
        raise BadState("unexpected sheet shape") from None
    return [
        Segment("sheet", f"row {number}", " | ".join(f"{k}: {v}" for _, k, v in sorted(row)))
        for number, row in sorted(rows.items())
    ]


def slides_segments(state: bytes) -> list[Segment]:
    """One segment per slide: its text boxes from back to front, then its speaker notes."""
    doc = _load(state)
    try:
        order = doc.get("order", type=Array).to_py() or []
        slides = doc.get("slides", type=Map)
        out = []
        for number, slide_id in enumerate(order, start=1):
            slide = slides.get(str(slide_id))
            if slide is None:
                continue
            boxes = []
            for element in slide["elements"].values():
                text = " ".join(str(element["text"]).split()) if "text" in element else ""
                if element.get("type") == "text" and text:
                    boxes.append((element.get("z") or 0, text))
            parts = [text for _, text in sorted(boxes, key=lambda b: b[0])]
            notes = " ".join(str(slide["notes"]).split())
            if notes:
                parts.append(f"Speaker notes: {notes}")
            if parts:
                out.append(Segment("slides", f"slide {number}", "\n".join(parts)))
    except Exception:  # noqa: BLE001  (any decoder failure means the same thing)
        raise BadState("unexpected deck shape") from None
    return out
