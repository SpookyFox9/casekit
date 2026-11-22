"""Transparent, deterministic scoring: a weighted sum that always carries its breakdown.

The component logic (what "severity" or "exploit" means for a data source) stays in the
component; casekit checks the shape and does the arithmetic and the ranking.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from .schema import ScoreBreakdown, ScoreComponent

T = TypeVar("T")


def score_with_breakdown(
    weights: Sequence[tuple[str, int]], parts: Mapping[str, tuple[float, str]]
) -> ScoreBreakdown:
    """One component per weight, in weight order. `parts[name] = (raw 0..1, detail)`.

    Raises ValueError for duplicate weight names, a missing or unknown part, or a raw value
    outside 0..1 (pydantic's ValidationError is a ValueError).
    """
    names = [name for name, _ in weights]
    if len(names) != len(set(names)):
        raise ValueError("duplicate component name in weights")
    missing = [n for n in names if n not in parts]
    unknown = sorted(set(parts) - set(names))
    if missing:
        raise ValueError(f"missing score components: {', '.join(missing)}")
    if unknown:
        raise ValueError(f"unknown score components: {', '.join(unknown)}")
    return ScoreBreakdown(
        components=tuple(
            ScoreComponent(name=name, weight=weight, raw=parts[name][0], detail=parts[name][1])
            for name, weight in weights
        )
    )


@dataclass(frozen=True)
class Ranked(Generic[T]):
    rank: int
    item: T
    score: float


def rank(
    items: Iterable[T], score_of: Callable[[T], float], tie_key: Callable[[T], Hashable]
) -> tuple[Ranked[T], ...]:
    """Highest score first; equal scores ordered by `tie_key`, so output is deterministic.
    A non-finite score (NaN would make the order arbitrary) raises ValueError."""
    pairs = [(score_of(i), i) for i in items]
    if not all(math.isfinite(s) for s, _ in pairs):
        raise ValueError("scores must be finite numbers")
    scored = sorted(pairs, key=lambda p: (-p[0], tie_key(p[1])))
    return tuple(Ranked(n, item, s) for n, (s, item) in enumerate(scored, start=1))
