from __future__ import annotations

import re

import pytest

from casekit import text

BIDI = chr(0x202E)  # right-to-left override, built at runtime: no literal in source
ZW = chr(0x200B)  # zero-width space
LINE_SEP = chr(0x2028)


def test_strip_invisible_removes_controls_bidi_and_zero_width() -> None:
    assert text.strip_invisible(f"a{BIDI}b{ZW}c\x07d") == "abcd"
    assert text.strip_invisible("a\nb", keep_newline=True) == "a\nb"
    assert text.strip_invisible("a\tb") == "a b"


def test_single_line_collapses_whitespace() -> None:
    assert text.single_line(f"  a \n b{LINE_SEP}c  ") == "a b c"


def test_md_text_cannot_form_links_tags_or_images() -> None:
    out = text.md_text("see [x](http://evil.example) <img src=x> ![i](y)")
    assert "](" not in out.replace("\\]", "")
    assert not re.search(r"(?<!\\)[<\[]", out), out  # every < and [ is escaped
    assert "`http://evil.example`" in out.replace("\\", "")


def test_md_text_escapes_backslash_first() -> None:
    assert text.md_text("\\[") == "\\\\\\["


def test_md_cell_escapes_pipes() -> None:
    assert text.md_cell("a|b") == "a\\|b"


def test_md_code_cannot_be_closed_early() -> None:
    assert text.md_code("a`b") == "`a'b`"


@pytest.mark.parametrize("cell", ["=1+1", "+x", "-x", "@x", "  =x"])
def test_csv_cell_defuses_formulas(cell: str) -> None:
    assert text.csv_cell(cell).startswith("'")


def test_csv_cell_passes_numbers() -> None:
    assert text.csv_cell(3) == 3


def test_neutralize_normalizes_and_caps() -> None:
    fullwidth = "".join(chr(0xFF00 + ord(c) - 0x20) for c in "full")  # NFKC folds these
    out = text.neutralize(fullwidth + BIDI + "  x" * 10, max_chars=10)
    assert out.startswith("full")
    assert BIDI not in out
    assert len(out) == 10 and out.endswith("…")


def test_mark_untrusted_returns_new_dict() -> None:
    original = {"title": "t"}
    marked = text.mark_untrusted(original, ["title", "body"])
    assert marked == {"title": "t", "untrusted_fields": ["body", "title"]}
    assert original == {"title": "t"}


def test_neutralize_bounds_work_on_huge_expanding_input() -> None:
    import time

    started = time.monotonic()
    out = text.neutralize(chr(0xFDFA) * 1_000_000, max_chars=2000)
    assert len(out) <= 2000
    assert time.monotonic() - started < 2.0


def test_neutralize_strips_invisible_fillers_and_variation_selectors() -> None:
    fillers = "".join(
        chr(c) for c in (0xFE0F, 0xE0100, 0x3164, 0x2800, 0x115F, 0x1160, 0xFFA0, 0x034F, 0x17B4)
    )
    assert text.neutralize(f"a{fillers}b") == "ab"


# --- hardening (security review M8/M9) ---

LINE_BREAKS = ["\n", "\r", "\r\n", "\x0b", "\x0c", "\x85", chr(0x2028), chr(0x2029)]


def _no_link(out: str) -> bool:
    """True when every URL-ish run in ``out`` sits inside a code span."""
    without_code = re.sub(r"`[^`]*`", "", out)
    return not re.search(r"(?i)(https?://|ftp://|www\.)", without_code)


@pytest.mark.parametrize(
    "raw",
    [
        "_www.evil.com_",
        "x_https://evil.example",
        "*https://evil.example*",
        "~www.evil.com~",
        "(https://evil.example",
        "xhttps://evil.example",
    ],
)
def test_md_text_defuses_urls_after_punctuation(raw: str) -> None:
    assert _no_link(text.md_text(raw)), text.md_text(raw)


def test_md_text_url_matching_is_linear() -> None:
    import time

    for payload in ("www" * 200_000, "http://" * 100_000, "a" * 500_000 + "@", "_" * 500_000):
        started = time.monotonic()
        text.md_text(payload)
        assert time.monotonic() - started < 3.0


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("# heading", r"\# heading"),
        ("- item", r"\- item"),
        ("+ item", r"\+ item"),
        ("* item", r"\* item"),
        ("1. item", r"1\. item"),
        ("12) item", r"12\) item"),
        ("~~~", r"\~~~"),
        ("~~~python", r"\~~~python"),
        ("---", r"\---"),
        ("===", r"\==="),
        ("***", r"\***"),
        ("___", r"\___"),
        ("-", r"\-"),
        ("|---|---|", r"\|---|---|"),
        ("- ~~~", r"\- ~~~"),
    ],
)
def test_md_text_leading_construct_cannot_form_a_block(raw: str, expected: str) -> None:
    assert text.md_text(raw) == expected


@pytest.mark.parametrize("raw", ["1.5 million", "-1", "a - b", "2024-01-02", "~x", "x # y"])
def test_md_text_leaves_ordinary_text_alone(raw: str) -> None:
    assert text.md_text(raw) == raw


def test_md_text_indent_cannot_make_code_block() -> None:
    assert text.md_text("      code") == "code"


@pytest.mark.parametrize("sep", LINE_BREAKS)
def test_line_breaks_become_spaces(sep: str) -> None:
    assert text.md_text(f"foo{sep}bar") == "foo bar"
    assert text.md_cell(f"foo{sep}bar") == "foo bar"
    assert text.md_code(f"foo{sep}bar") == "`foo bar`"
    assert text.single_line(f"foo{sep}bar") == "foo bar"
    assert text.strip_invisible(f"foo{sep}bar") == "foo bar"


def test_strip_invisible_keep_newline_keeps_only_newline() -> None:
    assert text.strip_invisible("a\nb\r\nc\x0bd", keep_newline=True) == "a\nb\nc d"


def test_url_cannot_hide_behind_fillers() -> None:
    assert text.md_text("http://" + chr(0x3164) + "evil.example") == "`http://evil.example`"


FILLERS = [
    0x034F,
    0x115F,
    0x1160,
    0x17B4,
    0x17B5,
    0x180B,
    0x180D,
    0x2800,
    0x3164,
    0xFE0F,
    0xFFA0,
    0xE0100,
]


@pytest.mark.parametrize("code", FILLERS)
def test_md_helpers_drop_invisible_fillers(code: int) -> None:
    ch = chr(code)
    assert text.md_text(f"a{ch}b") == "ab"
    assert text.md_cell(f"a{ch}b") == "ab"
    assert text.md_code(f"a{ch}b") == "`ab`"


def test_neutralize_drops_mongolian_selectors() -> None:
    assert text.neutralize("a" + chr(0x180B) + "b") == "ab"


def test_strip_invisible_keeps_fillers_so_ingest_can_compare() -> None:
    # Deliberate: ECB ingest refuses values strip_invisible changes, and U+FE0F is common in emoji.
    assert text.strip_invisible("a" + chr(0xFE0F)) == "a" + chr(0xFE0F)
