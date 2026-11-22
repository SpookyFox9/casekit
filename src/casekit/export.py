"""Deterministic JSON/CSV rendering and atomic, confined file exports.

- `write_files` needs confirm=True and writes only strictly safe plain names
  (`[A-Za-z0-9][A-Za-z0-9._-]{0,127}`, no Windows device names, no trailing dot) directly inside
  `out_dir`. Names that would alias on a case-insensitive file system are refused. Every name is
  checked before anything is written; each file is replaced atomically (unique temp file +
  os.replace, which replaces a symlink instead of following it). If the OS fails midway, earlier
  files may already be replaced: the error says so. CSV files get a UTF-8 BOM.
- Output never contains wall-clock time; the same input gives the same bytes. NaN/Infinity
  are refused (not valid JSON).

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
STEM_HASH_CHARS = 16  # 64 bits; exposure-case-builder passes 8 to keep its existing file names
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_DEVICE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.IGNORECASE)


class ExportError(ValueError):
    """An export could not be written."""


def to_json(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def _cell(value: object) -> object:
    """Numbers and bools pass through; everything else is text and is formula-defused."""
    if isinstance(value, (bool, int, float)):
        return value
    return csv_cell(value if isinstance(value, str) else str(value))


def to_csv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([_cell(h) for h in header])
    for row in rows:
        writer.writerow([_cell(v) for v in row])
    return out.getvalue()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def safe_stem(
    identifier: str,
    fallback: str,
    max_chars: int = MAX_STEM_CHARS,
    hash_chars: int = STEM_HASH_CHARS,
) -> str:
    """Readable, bounded file stem: slug plus a hash of the exact id (collisions are refused by
    write_files within one call, but across calls a short hash can collide: keep the default)."""
    slug = slugify(identifier)[:max_chars].strip("-") or fallback
    digest = hashlib.sha1(identifier.encode("utf-8", "replace"), usedforsecurity=False)
    return f"{slug}-{digest.hexdigest()[:hash_chars]}"


def _encoding(name: str) -> str:
    return "utf-8-sig" if name.lower().endswith(".csv") else "utf-8"


def atomic_write(path: str | Path, content: str, *, encoding: str = "utf-8") -> Path:
    """Write one file via a temp file in the same directory and os.replace. No confinement:
    the caller chooses the path."""
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp-", suffix=".part")
        try:
            with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
                handle.write(content)
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    except (OSError, ValueError) as exc:
        raise ExportError(f"cannot write {target.name}: {type(exc).__name__}") from None
    return target


def _validate_names(names: Iterable[str]) -> None:
    seen: dict[str, str] = {}
    for name in names:
        if not isinstance(name, str) or not _SAFE_NAME.match(name) or name.endswith("."):
            raise ExportError(f"unsafe export file name: {name!r}")
        if _DEVICE.match(name):
            raise ExportError(f"unsafe export file name (a Windows device name): {name!r}")
        key = name.casefold()
        if key in seen:
            raise ExportError(f"export file names collide: {seen[key]!r} and {name!r}")
        seen[key] = name


def write_files(
    files: Mapping[str, str], out_dir: str | Path, *, confirm: bool
) -> tuple[Path, ...]:
    """Write every file; returns the final paths in order."""
    if confirm is not True:
        raise ExportError("writing export files requires confirm=True")
    _validate_names(files)
    try:
        directory = Path(out_dir)
        directory.mkdir(parents=True, exist_ok=True)
        root = directory.resolve()
    except OSError as exc:
        raise ExportError(f"cannot use the export directory: {type(exc).__name__}") from None
    for name in files:
        if (root / name).is_dir():
            raise ExportError(f"a directory already exists at {name}")
    temps: list[tuple[str, Path]] = []
    done: list[Path] = []
    try:
        for name, content in files.items():
            fd, tmp = tempfile.mkstemp(dir=str(root), prefix=".tmp-", suffix=".part")
            temps.append((tmp, root / name))
            with os.fdopen(fd, "w", encoding=_encoding(name), newline="\n") as handle:
                handle.write(content)
        for tmp, final in temps:
            os.replace(tmp, final)
            done.append(final)
    except OSError as exc:
        partial = f"; {len(done)} of {len(files)} files were already replaced" if done else ""
        raise ExportError(f"export failed: {type(exc).__name__}{partial}") from None
    finally:
        for tmp, _ in temps:
            if os.path.exists(tmp):
                os.unlink(tmp)
    return tuple(done)
