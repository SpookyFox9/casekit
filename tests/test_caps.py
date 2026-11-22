from __future__ import annotations

import pytest

from casekit import caps


def build(page: list[dict]) -> dict:
    return {"items": page}


ITEMS = [{"id": i, "pad": "x" * 100} for i in range(50)]


def test_fit_page_respects_budget_and_sets_cursor() -> None:
    page = caps.fit_page(ITEMS, 0, 50, build, max_chars=1000)
    assert caps.size(page) <= 1000
    assert page["truncated"] is True
    assert page["next_cursor"] == str(len(page["items"]))


def test_fit_page_last_page_has_no_cursor() -> None:
    page = caps.fit_page(ITEMS, 45, 10, build)
    assert page["truncated"] is False and page["next_cursor"] is None
    assert [i["id"] for i in page["items"]] == list(range(45, 50))


def test_paging_visits_every_item_exactly_once() -> None:
    seen, cursor = [], None
    while True:
        page = caps.fit_page(ITEMS, caps.parse_cursor(cursor, len(ITEMS)), 50, build, 700)
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == list(range(50))


def test_single_oversized_item_raises() -> None:
    with pytest.raises(caps.OverBudget):
        caps.fit_page([{"pad": "x" * 500}], 0, 1, build, max_chars=100)


def test_fit_page_does_not_mutate_the_built_response() -> None:
    built = {"items": []}
    page = caps.fit_page([], 0, 10, lambda _p: built)
    assert "truncated" not in built
    assert page["truncated"] is False


@pytest.mark.parametrize("bad", ["-1", "x", "1.5", "99", "²"])
def test_parse_cursor_rejects_bad_values(bad: str) -> None:
    with pytest.raises(ValueError, match="cursor"):
        caps.parse_cursor(bad, 10)


def test_parse_cursor_defaults_to_zero() -> None:
    assert caps.parse_cursor(None, 10) == 0
    assert caps.parse_cursor("", 10) == 0
    assert caps.parse_cursor("10", 10) == 10


def test_default_budget_is_house_rule() -> None:
    assert caps.DEFAULT_MAX_CHARS == 20_000


@pytest.mark.parametrize("limit", [0, -1])
def test_fit_page_refuses_a_limit_that_cannot_advance(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        caps.fit_page(ITEMS, 0, limit, build)
