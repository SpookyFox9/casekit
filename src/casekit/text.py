"""Neutralize untrusted upstream text (scanner plugin names, solutions, hostnames, links).

* Markdown is the supported rendering target: backslashes are escaped first, then ``< > [ ]``,
  so no tag, link or image can form; bare URLs and e-mail addresses become inert code spans.
* CSV: formula-looking cells get a leading apostrophe.
  The same pass defuses what a renderer would act on at the start of a line (heading, list
  marker, fence, thematic break, table delimiter row); there is never leading indentation.
* Invisible and bidirectional-override characters are removed everywhere. Line breaks
  (LF, CR, VT, FF, NEL, LS, PS) become spaces, so lines are never glued together. The ``md_*``
  helpers additionally drop invisible fillers and variation selectors; ``strip_invisible``
  keeps those, so callers that compare before and after (refuse a changed value) are not
  tripped by e.g. the emoji selector U+FE0F.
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
# No word boundary: GFM also links after ``_ * ~ (``. Each match consumes its whole run, so the
# scan stays linear.
_URL = re.compile(
    r"(?:(?:https?|ftp)://|www\.)[^\s<>\[\]()`]*"  # URLs, any letter case
    r"|(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+",  # e-mail addresses; anchored, so linear
    re.IGNORECASE,
)
UNTRUSTED_KEY = "untrusted_fields"
NEUTRALIZE_INPUT_FACTOR = 4
# Render as nothing but are letters/symbols/marks (not C*): CGJ, Hangul fillers, Khmer
# inherent vowels, braille blank. Variation selectors are ranges (see _invisible_filler).
INVISIBLE_FILLERS = frozenset({0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0})
_TO_SPACE = dict.fromkeys((9, 11, 12, 13, 133, 8232, 8233), " ")
_TO_SPACE_NO_NEWLINE = {**_TO_SPACE, 0x0A: " "}
# What would open a block at the start of a line: a bullet marker, heading mark, ~~~ fence,
# thematic break / setext underline, table delimiter row, or ordered-list marker.
_BLOCK_START = re.compile(r"[-+*](?= |$)|#|~{3}|[|:\- ]+$|([-*_=])\1*$|\d{1,9}[.)](?= |$)")
_ORDERED = re.compile(r"\d{1,9}(?=[.)](?: |$))")


def strip_invisible(value: object, keep_newline: bool = False) -> str:
    """Text without control, format (bidi / zero-width) or line-separator characters.

    Tabs and every line break (CR, VT, FF, NEL, LS, PS, and LF unless ``keep_newline``) become
    spaces rather than vanishing, so neighbouring words are not glued together; CRLF counts as
    one LF. Invisible fillers are kept (see the module docstring)."""
    table = _TO_SPACE if keep_newline else _TO_SPACE_NO_NEWLINE
    text = str(value).replace("\r\n", "\n").translate(table)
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
    return " ".join(strip_invisible(value).split())


def _render_clean(value: object) -> str:
    """``strip_invisible`` plus invisible fillers and variation selectors (render side only)."""
    cleaned = strip_invisible(value)
    return cleaned if cleaned.isascii() else "".join(c for c in cleaned if not _invisible_filler(c))


def _escape_plain(text: str) -> str:
    text = text.replace("\\", "\\\\")  # backslashes FIRST, or they can cancel our escapes
    for ch in _MARKDOWN_ESCAPES:
        text = text.replace(ch, "\\" + ch)
    return text.replace("`", "'")


def _defuse_block_start(line: str) -> str:
    """Backslash the first character (the ordered-list delimiter for ``1.``) if the line would
    otherwise open a Markdown block."""
    if not _BLOCK_START.match(line):
        return line
    ordered = _ORDERED.match(line)
    if ordered:
        return line[: ordered.end()] + "\\" + line[ordered.end() :]
    return "\\" + line


def md_text(value: object) -> str:
    """Single-line Markdown in which no tag, link or image can form, no URL is clickable and
    nothing at the start can open a heading, list, fence or rule."""
    cleaned = _render_clean(value)
    pieces: list[str] = []
    position = 0
    for match in _URL.finditer(cleaned):
        pieces.append(_escape_plain(cleaned[position : match.start()]))
        pieces.append("`" + match.group().replace("`", "'") + "`")
        position = match.end()
    pieces.append(_escape_plain(cleaned[position:]))
    return _defuse_block_start(" ".join("".join(pieces).split()))


def md_cell(value: object) -> str:
    """``md_text`` that is also safe inside a Markdown table cell."""
    return md_text(value).replace("|", "\\|")


def md_code(value: object) -> str:
    """A code span: literal text, never a link, and the text itself cannot close it early."""
    return "`" + " ".join(_render_clean(value).replace("`", "'").split()) + "`"


def csv_cell(value: object) -> object:
    """Numbers pass through; strings a spreadsheet would run as a formula get an apostrophe."""
    if not isinstance(value, str):
        return value
    text = strip_invisible(value, keep_newline=True)
    return f"'{text}" if text.lstrip().startswith(_FORMULA_START) else text


def _invisible_filler(c: str) -> bool:
    code = ord(c)
    return (
        code in INVISIBLE_FILLERS
        or 0x180B <= code <= 0x180D  # Mongolian free variation selectors
        or code == 0x180F
        or 0xFE00 <= code <= 0xFE0F
        or 0xE0100 <= code <= 0xE01EF
    )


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
