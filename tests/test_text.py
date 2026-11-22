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
    assert text.single_line(f"  a \n b{LINE_SEP}c  ") == "a bc"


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
