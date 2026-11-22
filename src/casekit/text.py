"""Neutralize untrusted upstream text (scanner plugin names, solutions, hostnames, links).

* Markdown is the supported rendering target: backslashes are escaped first, then ``< > [ ]``,
  so no tag, link or image can form; bare URLs and e-mail addresses become inert code spans.
* CSV: formula-looking cells get a leading apostrophe.
* Invisible and bidirectional-override characters are removed everywhere.
* ``neutralize`` is for text headed to a model: NFKC, all control/format characters removed,
  length capped. It does NOT make instructions inside the text harmless; label the fields with
  ``mark_untrusted`` so the model treats them as data.

Extracted from exposure-case-builder (text_safety) and the buildkit template (textsafe).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping

# control, format (bidi, zero-width), line separator, paragraph separator
STRIPPED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})
_FORMULA_START = ("=", "+", "-", "@")
_MARKDOWN_ESCAPES = "<>[]"
# Bare URLs are auto-linked by GitHub-flavoured renderers, so they are shown as code spans.
_URL = re.compile(
    r"\b(?:(?:https?|ftp)://|www\.)[^\s<>\[\]()`]*"  # URLs, any letter case
    r"|(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+",  # e-mail addresses; anchored, so linear
    re.IGNORECASE,
)
UNTRUSTED_KEY = "untrusted_fields"
NEUTRALIZE_INPUT_FACTOR = 4
# Render as nothing but are letters/symbols/marks (not C*): CGJ, Hangul fillers, Khmer
# inherent vowels, braille blank. Variation selectors are ranges (see _invisible_filler).
INVISIBLE_FILLERS = frozenset({0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0})


def strip_invisible(value: object, keep_newline: bool = False) -> str:
    """Text without control, format (bidi / zero-width) or line-separator characters."""
    text = str(value).replace("\t", " ").replace("\r", "")
    # isprintable() is False for every stripped category (and "\n"): clean text skips the loop.
    if text.isprintable() or (keep_newline and text.replace("\n", "").isprintable()):
        return text
    return "".join(
        ch
        for ch in text
        if (keep_newline and ch == "\n") or unicodedata.category(ch) not in STRIPPED_CATEGORIES
    )


def single_line(value: object) -> str:
    """Invisible characters removed and all whitespace collapsed to single spaces."""
    return " ".join(strip_invisible(str(value).replace("\n", " ")).split())


def _escape_plain(text: str) -> str:
    text = text.replace("\\", "\\\\")  # backslashes FIRST, or they can cancel our escapes
    for ch in _MARKDOWN_ESCAPES:
        text = text.replace(ch, "\\" + ch)
    return text.replace("`", "'")


def md_text(value: object) -> str:
    """Single-line Markdown in which no tag, link or image can form and no URL is clickable."""
    cleaned = strip_invisible(value)
    pieces: list[str] = []
    position = 0
    for match in _URL.finditer(cleaned):
        pieces.append(_escape_plain(cleaned[position : match.start()]))
        pieces.append("`" + match.group().replace("`", "'") + "`")
        position = match.end()
    pieces.append(_escape_plain(cleaned[position:]))
    return " ".join("".join(pieces).split())


def md_cell(value: object) -> str:
    """``md_text`` that is also safe inside a Markdown table cell."""
    return md_text(value).replace("|", "\\|")


def md_code(value: object) -> str:
    """A code span: literal text, never a link, and the text itself cannot close it early."""
    return "`" + " ".join(strip_invisible(value).replace("`", "'").split()) + "`"


def csv_cell(value: object) -> object:
    """Numbers pass through; strings a spreadsheet would run as a formula get an apostrophe."""
    if not isinstance(value, str):
        return value
    text = strip_invisible(value, keep_newline=True)
    return f"'{text}" if text.lstrip().startswith(_FORMULA_START) else text


def _invisible_filler(c: str) -> bool:
    code = ord(c)
    return code in INVISIBLE_FILLERS or 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF


def neutralize(text: str, max_chars: int = 2000) -> str:
    """Model-bound text: NFKC, no control/format/invisible-filler characters (keeps \\n, \\t),
    capped. Work is bounded: the input is cut before normalizing (NFKC can expand a character
    up to 18x), so a huge field can't stall the caller."""
    text = unicodedata.normalize("NFKC", str(text)[: max_chars * NEUTRALIZE_INPUT_FACTOR])
    # Category C* = controls (Cc), format chars (Cf: zero-width, bidi overrides and isolates,
    # BOM), private use and unassigned; plus invisible letters/symbols and variation selectors.
    text = "".join(
        c
        for c in text
        if c in "\n\t" or (unicodedata.category(c)[0] != "C" and not _invisible_filler(c))
    )
    text = re.sub(r" {2,}", " ", text).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 1] + "…"
    return text


def mark_untrusted(response: Mapping[str, object], fields: Iterable[str]) -> dict[str, object]:
    """A new response dict that names its upstream-controlled fields, sorted."""
    return {**response, UNTRUSTED_KEY: sorted(set(fields))}
