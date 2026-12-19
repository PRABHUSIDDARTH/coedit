"""Text out of the sync server's Yjs state, and into chunks. The states in
fixtures/rag_yjs.json are made by the JS library (sync/scripts/rag-fixtures.ts)."""

import base64
import json
from pathlib import Path

import pytest
from pycrdt import Array, Map

from app.rag.chunk import MAX_CHARS, chunk_segments
from app.rag.extract import BadState, Segment, doc_segments, sheet_segments, slides_segments

_FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "rag_yjs.json").read_text())


def state(name: str) -> bytes:
    return base64.b64decode(_FIXTURES[name])


def test_doc_blocks_come_out_as_plain_text_without_mark_tags() -> None:
    texts = [s.text for s in doc_segments(state("doc")) if s.kind == "doc"]
    assert texts == [
        "Launch plan",
        "The launch is on 12 March. Ask legal first. A <b>literal</b> tag & emoji 🚀.",
        "Book the venue\nPrint badges",
        "Budget | 4200 euros",
        "Line one\nLine two",
    ]


def test_deleted_text_is_not_extracted() -> None:
    assert "deleted later" not in " ".join(s.text for s in doc_segments(state("doc")))


def test_comments_carry_author_and_the_commented_words() -> None:
    comments = [s for s in doc_segments(state("doc")) if s.kind == "comment"]
    assert [s.text for s in comments] == ['Comment by Priya on "Ask legal": Legal needs two weeks.']


def test_sheet_rows_are_in_numeric_order_with_cell_names_and_raw_formulas() -> None:
    rows = sheet_segments(state("sheet"))
    assert [(s.kind, s.locator, s.text) for s in rows] == [
        ("sheet", "row 1", "A1: Item | B1: Cost"),
        ("sheet", "row 2", "A2: Venue | B2: 900 | AA2: note"),
        ("sheet", "row 10", "A10: Catering | B10: =B2*2"),
    ]


def test_empty_states_give_nothing() -> None:
    assert doc_segments(state("empty")) == []
    assert sheet_segments(state("empty")) == []


def test_garbage_state_is_refused_without_echoing_it() -> None:
    with pytest.raises(BadState) as caught:
        doc_segments(b"\xff\xfe secret-bytes \x00\x01")
    assert "secret-bytes" not in str(caught.value)


def test_short_blocks_are_merged_and_the_locator_names_the_range() -> None:
    segments = [Segment("doc", f"block {i}", f"Sentence {i}.") for i in range(1, 4)]
    (chunk,) = chunk_segments(segments)
    assert chunk.text == "Sentence 1.\nSentence 2.\nSentence 3."
    assert chunk.locator == "block 1 to block 3"


def test_kinds_are_never_merged_and_each_comment_is_its_own_chunk() -> None:
    chunks = chunk_segments(
        [
            Segment("doc", "block 1", "Body."),
            Segment("comment", "comment 1", "First."),
            Segment("comment", "comment 2", "Second."),
        ]
    )
    assert [(c.kind, c.text) for c in chunks] == [
        ("doc", "Body."),
        ("comment", "First."),
        ("comment", "Second."),
    ]


def test_long_text_is_split_with_nothing_lost() -> None:
    words = [f"word{i}" for i in range(600)]
    chunks = chunk_segments([Segment("doc", "block 1", " ".join(words))])
    assert len(chunks) > 1
    assert all(len(c.text) <= MAX_CHARS for c in chunks)
    joined = " ".join(c.text for c in chunks).split()
    assert set(joined) == set(words)


def test_every_sheet_chunk_after_the_first_repeats_the_header_row() -> None:
    header = Segment("sheet", "row 1", "A1: Item | B1: Cost")
    rows = [Segment("sheet", f"row {i}", f"A{i}: thing {i} | B{i}: {i * 10}") for i in range(2, 80)]
    chunks = chunk_segments([header, *rows])
    assert len(chunks) > 1
    assert all(c.text.startswith("A1: Item | B1: Cost") for c in chunks)
    assert all(len(c.text) <= MAX_CHARS for c in chunks)


def _deck_state() -> bytes:
    from pycrdt import Doc, Text

    doc = Doc()
    doc["order"] = order = Array()
    doc["slides"] = slides = Map()
    for slide_id, texts, notes in (
        ("s1", [(1, "Roadmap"), (0, "Q1 goals")], "Mention the budget"),
        ("s2", [], ""),
        ("s3", [(0, "Thanks  everyone")], ""),
    ):
        order.append(slide_id)
        elements = {}
        for n, (z, text) in enumerate(texts):
            elements[f"e{n}"] = Map({"type": "text", "z": z, "text": Text(text)})
        elements["shape"] = Map({"type": "rect", "z": 5, "text": Text("")})
        slides[slide_id] = Map({"bg": "#fff", "notes": Text(notes), "elements": Map(elements)})
    return doc.get_update()


def test_slides_give_one_segment_per_slide_with_text_back_to_front_and_notes() -> None:
    assert [(s.kind, s.locator, s.text) for s in slides_segments(_deck_state())] == [
        ("slides", "slide 1", "Q1 goals\nRoadmap\nSpeaker notes: Mention the budget"),
        ("slides", "slide 3", "Thanks everyone"),
    ]
    assert slides_segments(state("empty")) == []
