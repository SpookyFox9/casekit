from __future__ import annotations

import json
import subprocess
import sys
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
    log.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))  # LF only: CRs are tampering too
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


# --- review hardening (security review 2026-11-22) -------------------------------------


def test_cap_counts_the_new_record_and_records_are_bounded(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    with pytest.raises(dl.DecisionLogError, match="full"):
        dl.append(log, {"pad": "x" * 2000}, confirm=True, max_bytes=1000)
    with pytest.raises(dl.DecisionLogError, match="record is too large"):
        dl.append(log, {"pad": "x" * (dl.MAX_RECORD_BYTES + 1)}, confirm=True)
    assert not log.exists() or log.stat().st_size == 0


@pytest.mark.parametrize("value", [float("nan"), float("inf"), chr(0xD800)])
def test_unencodable_or_non_json_values_raise_the_library_error(tmp_path: Path, value) -> None:
    with pytest.raises(dl.DecisionLogError, match="JSON"):
        dl.append(tmp_path / "log.jsonl", {"v": value}, confirm=True)


def test_head_anchors_the_tail(tmp_path: Path) -> None:
    """verify_chain alone can't see a truncated tail or an edited last line; head() can."""
    log = tmp_path / "log.jsonl"
    for n in range(3):
        dl.append(log, {"n": n}, confirm=True)
    anchor = dl.head(log)
    assert anchor.lines == 3
    lines = log.read_bytes().split(b"\n")
    log.write_bytes(b"\n".join(lines[:2]) + b"\n")  # drop the last line
    assert dl.verify_chain(log) == ()  # the chain itself still links
    assert dl.head(log) != anchor  # but the stored anchor no longer matches


def test_carriage_returns_and_blank_lines_are_flagged(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    for n in range(3):
        dl.append(log, {"n": n}, confirm=True)
    lines = log.read_bytes().split(b"\n")
    log.write_bytes(lines[0] + b"\r\n" + b"\n".join(lines[1:]))
    assert dl.verify_chain(log) == (2,)
    log.write_bytes(lines[0] + b"\n   \n" + b"\n".join(lines[1:]))
    assert 2 in dl.verify_chain(log)


def test_reads_refuse_oversized_files(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    log.write_bytes(b"{}\n" * 50)
    with pytest.raises(dl.DecisionLogError, match="too large to read"):
        dl.read(log, max_bytes=10)


def test_concurrent_writers_keep_one_chain(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    script = (
        "import sys; from casekit import decision_log as dl\n"
        "for i in range(25): dl.append(sys.argv[1], {'w': sys.argv[2], 'i': i}, confirm=True)\n"
    )
    procs = [subprocess.Popen([sys.executable, "-c", script, str(log), str(w)]) for w in range(4)]
    assert all(p.wait(timeout=120) == 0 for p in procs)
    assert len(dl.read(log)) == 100
    assert dl.verify_chain(log) == ()
