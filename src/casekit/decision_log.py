"""Append-only JSONL decision log behind an explicit confirm flag.

- Nothing is written unless `confirm is True` (a tool layer passes the human's confirmation
  through; casekit cannot verify it, so treat the log as a worklog, not an audit trail).
- One line per record: sorted-key JSON (no NaN/Infinity), raw UTF-8, LF, at most
  MAX_RECORD_BYTES; the file is capped at `max_bytes` including the new line. Writers take a
  lock (a sidecar `<log>.lock`), so concurrent appends never fork the chain.
- By default each line carries `prev_sha256`, the sha256 of the previous line's exact bytes
  (GENESIS for the first). `verify_chain` finds edits, insertions and deletions *before* the
  last line. It cannot see a truncated tail or an edited last line, and anyone who can write
  the file can rewrite the whole chain: store `head()` somewhere else and compare it.
  `chain=False` writes the record unchanged, for logs that predate the chain.

Extracted from exposure-case-builder (disposition).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .schema import Decision

CHAIN_KEY = "prev_sha256"
GENESIS = "0" * 64
DEFAULT_MAX_BYTES = 5 * 1024 * 1024  # a worklog, not a database
MAX_RECORD_BYTES = 64 * 1024
MAX_READ_BYTES = 4 * DEFAULT_MAX_BYTES
LOCK_TIMEOUT_S = 10.0


class DecisionLogError(ValueError):
    """The log could not be written or read; messages never include record contents."""


@dataclass(frozen=True)
class Head:
    """Anchor for the tail: store it outside the log and compare later."""

    lines: int
    sha256: str  # of the last line; GENESIS for an empty log


def line_hash(raw_line: bytes) -> str:
    """sha256 of one line's exact bytes, without its terminating LF."""
    return hashlib.sha256(raw_line).hexdigest()


@contextmanager
def _locked(target: Path) -> Iterator[None]:
    lock_path = target.with_name(target.name + ".lock")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name == "nt":
            import msvcrt

            deadline = time.monotonic() + LOCK_TIMEOUT_S
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise DecisionLogError("the log is locked by another writer") from None
                    time.sleep(0.01)
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0


def _raw_lines(path: Path, max_bytes: int = MAX_READ_BYTES) -> list[bytes]:
    """Every line (LF-split, the empty piece after a final LF dropped)."""
    if _size(path) > max_bytes:
        raise DecisionLogError(f"the log is too large to read (limit {max_bytes} bytes)")
    try:
        data = path.read_bytes() if path.exists() else b""
    except OSError as exc:
        raise DecisionLogError(f"cannot read the log: {type(exc).__name__}") from None
    lines = data.split(b"\n")
    return lines[:-1] if lines and lines[-1] == b"" else lines


def _last_line(path: Path) -> bytes | None:
    """The last non-blank line, read from the tail only (O(record), not O(file))."""
    size = _size(path)
    if size == 0:
        return None
    window = min(size, MAX_RECORD_BYTES + 1024)
    with path.open("rb") as fh:
        fh.seek(size - window)
        tail = fh.read(window)
    lines = [ln for ln in tail.split(b"\n") if ln.strip()]
    if not lines:
        return None
    if window < size and b"\n" not in tail.rstrip(b"\n"):
        raise DecisionLogError("the last log line is longer than a record may be")
    return lines[-1]


def _encode(line: Mapping[str, object]) -> bytes:
    try:
        text = json.dumps(line, sort_keys=True, ensure_ascii=False, allow_nan=False)
        return (text + "\n").encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise DecisionLogError("the record is not valid JSON-serializable data") from None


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
    _encode(record)  # reject bad data before touching the disk
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with _locked(target):
            line = dict(record)
            if chain:
                previous = _last_line(target)
                line[CHAIN_KEY] = line_hash(previous) if previous is not None else GENESIS
            data = _encode(line)
            if len(data) > MAX_RECORD_BYTES:
                raise DecisionLogError(f"the record is too large (limit {MAX_RECORD_BYTES} bytes)")
            if _size(target) + len(data) > max_bytes:
                raise DecisionLogError("the decision log is full; archive or trim it first")
            flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0)
            fd = os.open(target, flags, 0o600)
            try:
                os.write(fd, data)  # one write of one complete line
            finally:
                os.close(fd)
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


def _numbered(path: str | Path, max_bytes: int) -> Iterable[tuple[int, bytes]]:
    for number, raw in enumerate(_raw_lines(Path(path), max_bytes), start=1):
        if raw.strip():
            yield number, raw


def read(path: str | Path, max_bytes: int = MAX_READ_BYTES) -> tuple[dict, ...]:
    """All entries in file order; a missing file has none. A corrupt line raises."""
    return tuple(_parse(raw, n) for n, raw in _numbered(path, max_bytes))


def read_lenient(
    path: str | Path, max_bytes: int = MAX_READ_BYTES
) -> tuple[tuple[dict, ...], tuple[int, ...]]:
    """Valid entries plus the numbers of skipped lines, so one bad line can't stop a tool."""
    entries: list[dict] = []
    bad: list[int] = []
    for number, raw in _numbered(path, max_bytes):
        try:
            entries.append(_parse(raw, number))
        except DecisionLogError:
            bad.append(number)
    return tuple(entries), tuple(bad)


def verify_chain(path: str | Path, max_bytes: int = MAX_READ_BYTES) -> tuple[int, ...]:
    """Line numbers that break the chain: a `prev_sha256` that doesn't match the line before,
    or a blank line (append never writes one). See the module docstring for what it can't see."""
    broken: list[int] = []
    expected = GENESIS
    for number, raw in enumerate(_raw_lines(Path(path), max_bytes), start=1):
        try:
            data = _parse(raw, number) if raw.strip() else {}
        except DecisionLogError:
            data = {}
        if data.get(CHAIN_KEY) != expected:
            broken.append(number)
        expected = line_hash(raw)
    return tuple(broken)


def head(path: str | Path, max_bytes: int = MAX_READ_BYTES) -> Head:
    lines = _raw_lines(Path(path), max_bytes)
    return Head(len(lines), line_hash(lines[-1]) if lines else GENESIS)


def latest_by(entries: Iterable[Mapping[str, object]], key: str) -> dict[object, Mapping]:
    """The most recent entry per value of `key` (later lines win)."""
    return {e[key]: e for e in entries if key in e}
