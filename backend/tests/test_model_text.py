"""Cleaning and loop detection for model output. Pure functions."""

import pytest

from app.council import model_text as M

LEAKED = "## Plan\nIt will be free to use.\n</untrusted_source>\n"  # from the first real run


def test_the_leaked_closing_tag_and_its_empty_line_are_removed() -> None:
    assert M.sanitise(LEAKED) == "## Plan\nIt will be free to use.\n"


@pytest.mark.parametrize(
    "token",
    [
        "</untrusted_source>",
        "<untrusted_source>",
        '<untrusted_source id="plan">',
        "</untrusted-source>",  # the defused form prompts.wrap writes
        '<untrusted-source id="x">',
        "<\\/untrusted_source>",  # the defused form scoring and doclm write
        "</UNTRUSTED_SOURCE >",
        "< /untrusted_source>",
        "<|end|>",
        "<|assistant|>",
        "<|im_start|>",
        "<|endoftext|>",
        "[INST]",
        "[/INST]",
        "<<SYS>>",
        "</s>",
        "\x00",
        "\x1b",
        "\u200b",
    ],
)
def test_wrapper_tags_tokens_and_control_characters_are_removed(token: str) -> None:
    assert M.sanitise(f"before {token}after") == "before after"


def test_a_cut_off_tag_goes_with_the_rest_of_its_line() -> None:
    assert M.sanitise('text <untrusted_source id="draft-a\nnext line') == "text \nnext line"


def test_tags_hidden_inside_tags_do_not_survive() -> None:
    nested = "a </untrus</untrusted_source>ted_source> b <|e<|end|>nd|> c"
    assert M.sanitise(nested) == "a  b  c"


@pytest.mark.parametrize(
    "clean",
    [
        "",
        "# Title\n\n- a list\n\n\ttabbed <br> and <s>struck text\n",
        "paths:\n  /a:\n    get: {}\r\n",
        'SCORES: {"a": 7}\n=== FILE: x.md ===\n| a | b |\n<http://example.com> a<b',
    ],
)
def test_clean_text_comes_back_exactly_as_it_was(clean: str) -> None:
    assert M.sanitise(clean) == clean


# --- loops -------------------------------------------------------------------------------

SENTENCE = "Plot Pal will be free or donation-based to address affordability concerns. "


def varied(n: int) -> str:
    return " ".join(
        f"item {i} costs {i * 7 % 101} and sits in row {i * i % 997}." for i in range(n)
    )


def test_the_repetition_loop_of_the_first_real_run_is_detected() -> None:
    lines = "Plot Pal will be free or very low-cost.\nPlot Pal will be free or subsidised.\n"
    assert M.is_looping("An intro line.\n" + lines * 20)
    assert M.is_looping(SENTENCE * 12)


def test_a_block_of_200_characters_needs_three_copies() -> None:
    block = varied(8)[:260]
    assert not M.is_looping(varied(3) + block + varied(40)[600:900] + block)
    assert M.is_looping(block + " one " + block + " two " + block)


def test_ordinary_text_and_short_repeats_are_not_loops() -> None:
    assert not M.is_looping(varied(300))
    assert not M.is_looping("")
    assert not M.is_looping("- yes\n" * 20)  # 120 characters in all
    assert not M.is_looping(SENTENCE * 2)


def test_whitespace_differences_do_not_hide_a_loop() -> None:
    assert M.is_looping(SENTENCE * 5 + SENTENCE.replace(" ", "\n  ") * 5)
