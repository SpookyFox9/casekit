from __future__ import annotations

import pytest

from casekit import scoring

WEIGHTS = (("severity", 30), ("exploit", 25))


def test_score_with_breakdown_orders_by_weights() -> None:
    score = scoring.score_with_breakdown(
        WEIGHTS, {"exploit": (0.6, "public exploit"), "severity": (1.0, "critical")}
    )
    assert [c.name for c in score.components] == ["severity", "exploit"]
    assert score.total == pytest.approx(45.0)
    assert score.to_dict()["components"][1] == {
        "name": "exploit",
        "weight": 25,
        "raw": 0.6,
        "points": 15.0,
        "detail": "public exploit",
    }


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        ({"severity": (1.0, "")}, "missing"),
        ({"severity": (1.0, ""), "exploit": (0.0, ""), "x": (0.0, "")}, "unknown"),
    ],
)
def test_score_with_breakdown_requires_exact_components(parts: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        scoring.score_with_breakdown(WEIGHTS, parts)


def test_score_with_breakdown_rejects_out_of_range_raw() -> None:
    with pytest.raises(ValueError):
        scoring.score_with_breakdown(WEIGHTS, {"severity": (1.2, ""), "exploit": (0.0, "")})


def test_duplicate_weight_names_are_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        scoring.score_with_breakdown((("a", 1), ("a", 2)), {"a": (0.0, "")})


def test_rank_is_deterministic_with_ties() -> None:
    items = ["b", "a", "c"]
    scores = {"a": 10.0, "b": 10.0, "c": 20.0}
    ranked = scoring.rank(items, lambda i: scores[i], tie_key=lambda i: i)
    assert [(r.rank, r.item) for r in ranked] == [(1, "c"), (2, "a"), (3, "b")]


def test_rank_refuses_non_finite_scores() -> None:
    with pytest.raises(ValueError, match="finite"):
        scoring.rank(["a"], lambda _i: float("nan"), tie_key=lambda i: i)
