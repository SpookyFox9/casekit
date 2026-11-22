"""Citation checks for model-written narratives.

A narrative passes when every cited ID exists in the evidence (no invented IDs) and at least
`min_coverage` of the evidence-backed claims cite one. The report says which IDs and claims
failed, so an eval can show why.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass

from .schema import Narrative

DEFAULT_MIN_COVERAGE = 0.9


@dataclass(frozen=True)
class CitationReport:
    citations: int
    valid_citations: int
    invented_ids: tuple[str, ...]
    backed_claims: int
    cited_backed_claims: int
    uncited_claims: tuple[int, ...]  # indexes into narrative.claims
    min_coverage: float

    @property
    def valid_ratio(self) -> float:
        return self.valid_citations / self.citations if self.citations else 1.0

    @property
    def coverage(self) -> float:
        return self.cited_backed_claims / self.backed_claims if self.backed_claims else 1.0

    @property
    def passed(self) -> bool:
        return not self.invented_ids and self.coverage >= self.min_coverage

    def to_dict(self) -> dict:
        return {
            **asdict(self),
            "valid_ratio": self.valid_ratio,
            "coverage": self.coverage,
            "passed": self.passed,
        }


def validate_citations(
    narrative: Narrative, evidence_ids: Iterable[str], min_coverage: float = DEFAULT_MIN_COVERAGE
) -> CitationReport:
    known = set(evidence_ids)
    cited = [i for claim in narrative.claims for i in claim.evidence_ids]
    backed = [(n, c) for n, c in enumerate(narrative.claims) if c.evidence_backed]
    uncited = tuple(n for n, c in backed if not c.evidence_ids)
    return CitationReport(
        citations=len(cited),
        valid_citations=sum(i in known for i in cited),
        invented_ids=tuple(sorted({i for i in cited if i not in known})),
        backed_claims=len(backed),
        cited_backed_claims=len(backed) - len(uncited),
        uncited_claims=uncited,
        min_coverage=min_coverage,
    )
