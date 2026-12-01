from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

import casekit
from casekit import schema

GOLDEN_SCHEMA = Path(__file__).resolve().parents[1] / "src" / "casekit" / "jsonschema"


def make_case(**overrides) -> schema.Case:
    fields = {
        "case_id": "case-1",
        "title": "OpenSSL",
        "score": schema.ScoreBreakdown(
            components=(schema.ScoreComponent(name="severity", weight=30, raw=1.0, detail="c"),)
        ),
        "evidence": (schema.Evidence(source="finding", record_id="f-1"),),
    }
    return schema.Case(**{**fields, **overrides})


def test_versions() -> None:
    assert casekit.SCHEMA_VERSION == "1.0"
    assert casekit.__version__ == "0.9.1"
    assert make_case().schema_version == "1.0"


def test_models_are_frozen_and_strict() -> None:
    case = make_case()
    with pytest.raises(ValidationError):
        case.title = "x"
    with pytest.raises(ValidationError, match="extra"):
        schema.Evidence(source="s", record_id="r", unexpected=1)


@pytest.mark.parametrize("bad", ["", "   "])
def test_evidence_needs_non_blank_fields(bad: str) -> None:
    with pytest.raises(ValidationError):
        schema.Evidence(source=bad, record_id="r")


def test_evidence_hash_must_be_sha256_hex() -> None:
    with pytest.raises(ValidationError):
        schema.Evidence(source="s", record_id="r", sha256="nothex")
    ok = schema.Evidence(source="s", record_id="r", sha256="a" * 64)
    assert ok.to_dict() == {"source": "s", "record_id": "r", "sha256": "a" * 64}


def test_evidence_to_dict_matches_the_extracted_engine_shape() -> None:
    assert schema.Evidence(source="finding", record_id="x").to_dict() == {
        "source": "finding",
        "record_id": "x",
    }


def test_score_component_bounds_and_rounding() -> None:
    with pytest.raises(ValidationError):
        schema.ScoreComponent(name="x", weight=5, raw=1.5, detail="")
    with pytest.raises(ValidationError):
        schema.ScoreComponent(name="x", weight=-1, raw=0.5, detail="")
    c = schema.ScoreComponent(name="age", weight=5, raw=1 / 3, detail="d")
    assert c.to_dict() == {"name": "age", "weight": 5, "raw": 0.3333, "points": 1.67, "detail": "d"}


def test_breakdown_total_and_unique_names() -> None:
    a = schema.ScoreComponent(name="a", weight=10, raw=0.5, detail="")
    b = schema.ScoreComponent(name="b", weight=20, raw=0.25, detail="")
    assert schema.ScoreBreakdown(components=(a, b)).to_dict()["total"] == 10.0
    with pytest.raises(ValidationError, match="unique"):
        schema.ScoreBreakdown(components=(a, a))


def test_case_needs_evidence() -> None:
    with pytest.raises(ValidationError):
        make_case(evidence=())


def test_decision_needs_aware_datetimes() -> None:
    with pytest.raises(ValidationError):
        schema.Decision(
            item_id="i",
            kind="case",
            decision="assigned",
            actor="a",
            recorded_at=datetime(2026, 1, 1),
        )
    d = schema.Decision(
        item_id="i", kind="case", decision="assigned", actor="a", recorded_at=datetime.now(UTC)
    )
    assert d.note == ""


def test_case_round_trips_through_json() -> None:
    case = make_case()
    assert schema.Case.model_validate_json(case.model_dump_json()) == case


def test_published_json_schema_matches_the_models() -> None:
    """Golden: the shipped schema must be regenerated (and versioned) when models change."""
    shipped = (GOLDEN_SCHEMA / "case-1.0.json").read_text(encoding="utf-8")
    assert shipped == schema.render_case_schema()
    assert json.loads(shipped)["title"] == "Case"
    assert schema.load_case_schema() == json.loads(shipped)


def test_weight_is_bounded() -> None:
    with pytest.raises(ValidationError):
        schema.ScoreComponent(name="x", weight=10**400, raw=0.5, detail="")


@pytest.mark.parametrize("bad", ["a\u202eb", "a\u200bb", "a\nb", "a\x00b"])
def test_text_fields_refuse_control_and_bidi_characters(bad: str) -> None:
    with pytest.raises(ValidationError, match="control"):
        make_case(title=bad)


def test_collections_are_bounded() -> None:
    ev = schema.Evidence(source="s", record_id="r")
    with pytest.raises(ValidationError):
        make_case(evidence=(ev,) * (schema.MAX_ITEMS + 1))
