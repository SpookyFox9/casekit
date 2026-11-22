"""Append-only JSONL decision log behind an explicit confirm flag.

- Nothing is written unless `confirm is True` (a tool layer passes the human's confirmation
  through; casekit cannot verify it, so treat the log as a worklog, not an audit trail).
- Lines are only ever appended, size-capped, sorted-key JSON, raw UTF-8, LF.
- By default each line carries `prev_sha256`: the sha256 of the previous line's bytes
  (GENESIS for the first), so `verify_chain` finds edited or deleted lines. `chain=False`
  writes the record unchanged, for logs that predate the chain.

Extracted from exposure-case-builder (disposition).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from .schema import Decision

CHAIN_KEY = "prev_sha256"
GENESIS = "0" * 64
DEFAULT_MAX_BYTES = 5 * 1024 * 1024  # a worklog, not a database


class DecisionLogError(ValueError):
    """The log could not be written or read; messages never include record contents."""


def line_hash(raw_line: bytes) -> str:
    return hashlib.sha256(raw_line.rstrip(b"\r\n")).hexdigest()


def _raw_lines(path: Path) -> list[bytes]:
    try:
        return path.read_bytes().split(b"\n") if path.exists() else []
    except OSError as exc:
        raise DecisionLogError(f"cannot read the log: {type(exc).__name__}") from None


def _last_line(path: Path) -> bytes | None:
    lines = [ln for ln in _raw_lines(path) if ln.strip()]
    return lines[-1] if lines else None


def append(
    path: str | Path,
    record: Mapping[str, object],
    *,
    confirm: bool,
    max_bytes: int = DEFAULT_MAX_BYTES,
    chain: bool = True,
) -> dict:
    """Validate, then append exactly one line; returns the dict that was written."""
    if confirm is not True:
        raise DecisionLogError("writing to the decision log requires confirm=True")
    if chain and CHAIN_KEY in record:
        raise DecisionLogError(f"{CHAIN_KEY!r} is reserved for the hash chain")
    target = Path(path)
    if target.exists() and target.stat().st_size >= max_bytes:
        raise DecisionLogError("the decision log is full; archive or trim it first")
    previous = _last_line(target) if chain else None
    line = dict(record)
    if chain:
        line[CHAIN_KEY] = line_hash(previous) if previous is not None else GENESIS
    try:
        text = json.dumps(line, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        raise DecisionLogError("the record is not JSON-serializable") from None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(text + "\n")
    except OSError as exc:
        raise DecisionLogError(f"cannot write the log: {type(exc).__name__}") from None
    return line


def record_decision(
    path: str | Path, decision: Decision, *, confirm: bool, max_bytes: int = DEFAULT_MAX_BYTES
) -> dict:
    """Append a schema-validated Decision (chained)."""
    return append(path, decision.model_dump(mode="json"), confirm=confirm, max_bytes=max_bytes)


def _parse(raw: bytes, number: int) -> dict:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise DecisionLogError(f"corrupt log entry at line {number}") from None
    if not isinstance(data, dict):
        raise DecisionLogError(f"corrupt log entry at line {number}")
    return data


def _numbered(path: str | Path) -> Iterable[tuple[int, bytes]]:
    for number, raw in enumerate(_raw_lines(Path(path)), start=1):
        if raw.strip():
            yield number, raw


def read(path: str | Path) -> tuple[dict, ...]:
    """All entries in file order; a missing file has none. A corrupt line raises."""
    return tuple(_parse(raw, n) for n, raw in _numbered(path))


def read_lenient(path: str | Path) -> tuple[tuple[dict, ...], tuple[int, ...]]:
    """Valid entries plus the numbers of skipped lines, so one bad line can't stop a tool."""
    entries: list[dict] = []
    bad: list[int] = []
    for number, raw in _numbered(path):
        try:
            entries.append(_parse(raw, number))
        except DecisionLogError:
            bad.append(number)
    return tuple(entries), tuple(bad)


def verify_chain(path: str | Path) -> tuple[int, ...]:
    """Line numbers whose `prev_sha256` does not match the line before them."""
    broken: list[int] = []
    expected = GENESIS
    for number, raw in _numbered(path):
        try:
            data = _parse(raw, number)
        except DecisionLogError:
            data = {}
        if data.get(CHAIN_KEY) != expected:
            broken.append(number)
        expected = line_hash(raw)
    return tuple(broken)


def latest_by(entries: Iterable[Mapping[str, object]], key: str) -> dict[object, Mapping]:
    """The most recent entry per value of `key` (later lines win)."""
    return {e[key]: e for e in entries if key in e}
