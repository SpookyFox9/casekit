"""Response budgets: every tool response fits in a character budget, paginating beyond it.

House rule: default 20,000 characters, with `truncated: true` + `next_cursor` when a page had
to be cut. Plain dicts in, plain dicts out, so this works under any MCP SDK (or none).
Extracted from the buildkit component template (caps.py).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence

DEFAULT_MAX_CHARS = 20_000


def size(obj: object) -> int:
    """Characters of the canonical JSON form, the measure every budget uses."""
    return len(json.dumps(obj, ensure_ascii=False, sort_keys=True))


class OverBudget(ValueError):
    """A single item does not fit the budget; the caller must summarize it instead."""


def fit_page(
    items: Sequence[dict],
    start: int,
    limit: int,
    build: Callable[[list[dict]], dict],
    max_chars: int = DEFAULT_MAX_CHARS,
) -> dict:
    """Largest page of items[start:start+limit] whose built response fits the budget.

    Invariants: the page is non-empty when items remain (the cursor always advances), and
    `truncated` is True exactly when `next_cursor` is set (more items exist). `build`'s
    result is never modified; a new dict is returned.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1, or the cursor can never advance")
    page = list(items[start : start + limit])
    while True:
        nxt = start + len(page)
        more = nxt < len(items)
        response = {**build(page), "truncated": more, "next_cursor": str(nxt) if more else None}
        used = size(response)
        if used <= max_chars:
            return response
        if len(page) <= 1:
            raise OverBudget(f"one item needs {used} characters; the budget is {max_chars}")
        page = page[: max(1, min(len(page) - 1, len(page) * max_chars // used))]


def parse_cursor(cursor: str | None, total: int) -> int:
    """Offset for a cursor from `fit_page`; None/"" is the start. Anything else is rejected."""
    if cursor in (None, ""):
        return 0
    text = str(cursor)
    if not (text.isascii() and text.isdecimal()) or int(text) > total:
        raise ValueError(f"invalid cursor: {cursor!r}")
    return int(text)
