"""The case data model (pydantic v2) and its published JSON Schema.

Every model is frozen and rejects unknown fields. `to_dict()` gives the compact, rounded
form that reports and tool responses use; `model_dump(mode="json")` is the full form that
the JSON Schema (`jsonschema/case-<SCHEMA_VERSION>.json`) describes.
"""

from __future__ import annotations

import json
import unicodedata
from importlib import resources
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from . import SCHEMA_VERSION

MAX_ITEMS = 10_000  # per collection (evidence, components, claims, decisions)
MAX_WEIGHT = 1_000
_HIDDEN = frozenset({"Cc", "Cf", "Zl", "Zp"})  # controls, bidi/zero-width format, separators


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


def _no_hidden(value: str) -> str:
    """Identifiers and titles reach reports and models: no control, bidi or line separators."""
    if any(unicodedata.category(c) in _HIDDEN for c in value):
        raise ValueError("must not contain control, format (bidi/zero-width) or separator chars")
    return value


def _no_hidden_but_lines(value: str) -> str:
    if any(c not in "\n\t" and unicodedata.category(c) in _HIDDEN for c in value):
        raise ValueError("must not contain control, format (bidi/zero-width) or separator chars")
    return value


Text = Annotated[
    str,
    StringConstraints(min_length=1, max_length=500),
    AfterValidator(_not_blank),
    AfterValidator(_no_hidden),
]
LongText = Annotated[str, StringConstraints(max_length=2000), AfterValidator(_no_hidden_but_lines)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Evidence(_Model):
    """A pointer to one source record that supports a case."""

    source: Text
    record_id: Text
    sha256: Sha256 | None = None

    def to_dict(self) -> dict[str, str]:
        data = {"source": self.source, "record_id": self.record_id}
        return {**data, "sha256": self.sha256} if self.sha256 else data


class ScoreComponent(_Model):
    """One scored factor: a 0..1 value times its weight."""

    name: Text
    weight: int = Field(ge=0, le=MAX_WEIGHT)
    raw: float = Field(ge=0.0, le=1.0)
    detail: LongText

    @property
    def points(self) -> float:
        return self.weight * self.raw

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "weight": self.weight,
            "raw": round(self.raw, 4),
            "points": round(self.points, 2),
            "detail": self.detail,
        }


class ScoreBreakdown(_Model):
    """A total that always travels with the components that produced it."""

    components: tuple[ScoreComponent, ...] = Field(max_length=MAX_ITEMS)

    @field_validator("components")
    @classmethod
    def _unique_names(cls, value: tuple[ScoreComponent, ...]) -> tuple[ScoreComponent, ...]:
        names = [c.name for c in value]
        if len(names) != len(set(names)):
            raise ValueError("component names must be unique")
        return value

    @property
    def total(self) -> float:
        return sum(c.points for c in self.components)

    def to_dict(self) -> dict:
        return {"total": round(self.total, 2), "components": [c.to_dict() for c in self.components]}


class Claim(_Model):
    """One statement in a narrative. Evidence-backed claims must cite evidence IDs."""

    text: Annotated[LongText, AfterValidator(_not_blank)]
    evidence_ids: tuple[Text, ...] = Field(default=(), max_length=MAX_ITEMS)
    evidence_backed: bool = True


class Narrative(_Model):
    claims: tuple[Claim, ...] = Field(max_length=MAX_ITEMS)


class Decision(_Model):
    """A human judgement about an item, as recorded in a decision log."""

    item_id: Text
    kind: Text
    decision: Text
    actor: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    note: LongText = ""
    recorded_at: AwareDatetime
    data_as_of: AwareDatetime | None = None


class Case(_Model):
    """A ranked, evidence-backed case."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        json_schema_extra={
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": f"urn:casekit:case:{SCHEMA_VERSION}",
        },
    )

    schema_version: Literal["1.0"] = "1.0"
    case_id: Text
    title: Text
    score: ScoreBreakdown
    evidence: tuple[Evidence, ...] = Field(min_length=1, max_length=MAX_ITEMS)
    narrative: Narrative | None = None
    decisions: tuple[Decision, ...] = Field(default=(), max_length=MAX_ITEMS)


def render_case_schema() -> str:
    """The JSON Schema text exactly as shipped (golden-tested against the package file)."""
    schema = Case.model_json_schema(mode="validation")
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def load_case_schema() -> dict:
    """The shipped schema, for consumers that validate without importing the models."""
    path = resources.files("casekit") / "jsonschema" / f"case-{SCHEMA_VERSION}.json"
    return json.loads(path.read_text(encoding="utf-8"))


__all__ = [
    "Case",
    "Claim",
    "Decision",
    "Evidence",
    "Narrative",
    "ScoreBreakdown",
    "ScoreComponent",
    "load_case_schema",
    "render_case_schema",
]
