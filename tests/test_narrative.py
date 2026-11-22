from __future__ import annotations

import pytest

from casekit import narrative
from casekit.schema import Claim, Narrative

EVIDENCE = {"f-1", "f-2"}


def report(*claims: Claim, min_coverage: float = 0.9):
    return narrative.validate_citations(Narrative(claims=claims), EVIDENCE, min_coverage)


def test_all_valid_and_covered_passes() -> None:
    r = report(Claim(text="a", evidence_ids=("f-1",)), Claim(text="b", evidence_ids=("f-2",)))
    assert r.passed and r.valid_ratio == 1.0 and r.coverage == 1.0
    assert r.invented_ids == ()


def test_invented_id_fails_even_with_full_coverage() -> None:
    r = report(Claim(text="a", evidence_ids=("f-1", "f-999")))
    assert not r.passed
    assert r.invented_ids == ("f-999",)
    assert r.valid_ratio == 0.5


def test_uncited_evidence_backed_claim_lowers_coverage() -> None:
    claims = [Claim(text=str(i), evidence_ids=("f-1",)) for i in range(9)]
    r = report(*claims, Claim(text="uncited"))
    assert r.coverage == 0.9 and r.passed  # exactly at threshold
    assert r.uncited_claims == (9,)
    r = report(Claim(text="a", evidence_ids=("f-1",)), Claim(text="uncited"))
    assert not r.passed


def test_claims_not_backed_by_evidence_do_not_count() -> None:
    r = report(Claim(text="framing", evidence_backed=False))
    assert r.passed and r.coverage == 1.0 and r.valid_ratio == 1.0


def test_report_is_serializable() -> None:
    r = report(Claim(text="a", evidence_ids=("f-1",)))
    assert r.to_dict()["passed"] is True


def test_empty_narrative_fails() -> None:
    assert not report().passed


def test_producer_flag_can_be_overridden_by_policy() -> None:
    claims = [Claim(text="a", evidence_backed=False), Claim(text="b", evidence_backed=False)]
    assert report(*claims).passed  # trusting the model's own flag
    r = narrative.validate_citations(
        Narrative(claims=tuple(claims)), EVIDENCE, is_backed=lambda c: True
    )
    assert not r.passed and r.coverage == 0.0


@pytest.mark.parametrize("bad", [-0.1, 1.1])
def test_min_coverage_is_validated(bad: float) -> None:
    with pytest.raises(ValueError, match="min_coverage"):
        report(Claim(text="a", evidence_ids=("f-1",)), min_coverage=bad)
