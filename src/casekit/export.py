"""Deterministic JSON/CSV rendering and atomic, confined file exports.

- `write_files` needs confirm=True, writes only plain names directly inside `out_dir`, and
  replaces each file atomically (temp file + os.replace, which replaces a symlink instead of
  following it). CSV files get a UTF-8 BOM so spreadsheets read them correctly.
- Output never contains wall-clock time; the same input gives the same bytes.

Extracted from exposure-case-builder (export).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from .text import csv_cell

MAX_STEM_CHARS = 60
STEM_HASH_CHARS = 8


class ExportError(ValueError):
    """An export could not be written."""


def to_json(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def to_csv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_cell(v) for v in row])
    return out.getvalue()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def safe_stem(identifier: str, fallback: str, max_chars: int = MAX_STEM_CHARS) -> str:
    """Readable, bounded, collision-proof file stem: slug plus a short hash of the exact id."""
    slug = slugify(identifier)[:max_chars].strip("-") or fallback
    digest = hashlib.sha1(identifier.encode("utf-8", "replace"), usedforsecurity=False)
    return f"{slug}-{digest.hexdigest()[:STEM_HASH_CHARS]}"


def _encoding(name: str) -> str:
    return "utf-8-sig" if name.endswith(".csv") else "utf-8"


def atomic_write(path: str | Path, content: str, *, encoding: str = "utf-8") -> Path:
    """Write one file via a temp file in the same directory and os.replace."""
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
                handle.write(content)
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    except OSError as exc:
        raise ExportError(f"cannot write {target.name}: {type(exc).__name__}") from None
    return target


def _plan(files: Mapping[str, str], root: Path) -> list[tuple[Path, Path, str, str]]:
    plan = []
    for name, content in files.items():
        if not name or name in (".", "..") or Path(name).name != name or "\\" in name:
            raise ExportError(f"refusing to write outside the export directory: {name!r}")
        final = root / name
        if final.is_dir():
            raise ExportError(f"a directory already exists at {name}")
        plan.append((root / f".{name}.tmp", final, content, _encoding(name)))
    return plan


def write_files(
    files: Mapping[str, str], out_dir: str | Path, *, confirm: bool
) -> tuple[Path, ...]:
    """Write every file or (as far as the OS allows) none; returns the final paths in order."""
    if confirm is not True:
        raise ExportError("writing export files requires confirm=True")
    try:
        directory = Path(out_dir)
        directory.mkdir(parents=True, exist_ok=True)
        root = directory.resolve()
    except OSError as exc:
        raise ExportError(f"cannot use the export directory: {type(exc).__name__}") from None
    plan = _plan(files, root)
    try:
        for tmp, _, content, encoding in plan:
            tmp.unlink(missing_ok=True)
            with open(tmp, "x", encoding=encoding, newline="\n") as handle:
                handle.write(content)
        for tmp, final, _, _ in plan:
            os.replace(tmp, final)
    except OSError as exc:
        raise ExportError(f"export failed: {type(exc).__name__}") from None
    finally:
        for tmp, *_ in plan:
            tmp.unlink(missing_ok=True)
    return tuple(final for _, final, _, _ in plan)
