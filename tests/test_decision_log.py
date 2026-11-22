from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from casekit import decision_log as dl
from casekit.schema import Decision


def test_append_requires_confirm(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    with pytest.raises(dl.DecisionLogError, match="confirm"):
        dl.append(log, {"a": 1}, confirm=False)
    with pytest.raises(dl.DecisionLogError, match="confirm"):
        dl.append(log, {"a": 1}, confirm="yes")  # type: ignore[arg-type]
    assert not log.exists()


def test_chained_lines_link_to_the_previous_line(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    first = dl.append(log, {"n": 1}, confirm=True)
    second = dl.append(log, {"n": 2}, confirm=True)
    assert first["prev_sha256"] == dl.GENESIS
    raw_first = log.read_bytes().split(b"\n")[0]
    assert second["prev_sha256"] == dl.line_hash(raw_first)
    assert dl.verify_chain(log) == ()


def test_tampering_breaks_the_chain(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    for n in range(3):
        dl.append(log, {"n": n}, confirm=True)
    lines = log.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace('"n": 0', '"n": 9')
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert dl.verify_chain(log) == (2,)


def test_unchained_mode_writes_the_record_exactly(tmp_path: Path) -> None:
    """Byte-compatible with logs written before casekit: sorted keys, raw UTF-8, LF."""
    log = tmp_path / "log.jsonl"
    dl.append(log, {"b": "é", "a": 1}, confirm=True, chain=False)
    assert log.read_bytes() == '{"a": 1, "b": "é"}\n'.encode()


def test_reserved_key_and_bad_records_are_refused(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    with pytest.raises(dl.DecisionLogError, match="reserved"):
        dl.append(log, {"prev_sha256": "x"}, confirm=True)
    with pytest.raises(dl.DecisionLogError, match="JSON"):
        dl.append(log, {"a": object()}, confirm=True)
    assert not log.exists()


def test_full_log_is_refused(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    dl.append(log, {"pad": "x" * 100}, confirm=True)
    with pytest.raises(dl.DecisionLogError, match="full"):
        dl.append(log, {"n": 1}, confirm=True, max_bytes=50)


def test_read_strict_and_lenient(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    dl.append(log, {"id": "a", "v": 1}, confirm=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write("not json\n\n[1]\n")
    dl.append(log, {"id": "a", "v": 2}, confirm=True)
    with pytest.raises(dl.DecisionLogError, match="line 2"):
        dl.read(log)
    entries, bad = dl.read_lenient(log)
    assert [e["v"] for e in entries] == [1, 2]
    assert bad == (2, 4)
    assert dl.latest_by(entries, "id")["a"]["v"] == 2


def test_missing_log_reads_as_empty(tmp_path: Path) -> None:
    assert dl.read(tmp_path / "none.jsonl") == ()
    assert dl.verify_chain(tmp_path / "none.jsonl") == ()


def test_record_decision_uses_the_schema(tmp_path: Path) -> None:
    log = tmp_path / "decisions.jsonl"
    decision = Decision(
        item_id="case-1",
        kind="case",
        decision="risk-accepted",
        actor="analyst",
        note="until Q3",
        recorded_at=datetime(2026, 11, 22, tzinfo=UTC),
    )
    line = dl.record_decision(log, decision, confirm=True)
    assert line["recorded_at"] == "2026-11-22T00:00:00Z"
    assert Decision.model_validate({k: v for k, v in line.items() if k != "prev_sha256"})
    assert json.loads(log.read_text(encoding="utf-8"))["item_id"] == "case-1"
