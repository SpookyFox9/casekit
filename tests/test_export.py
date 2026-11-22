from __future__ import annotations

import os
from pathlib import Path

import pytest

from casekit import export


def test_to_json_is_deterministic() -> None:
    assert export.to_json({"b": 1, "a": "é"}) == '{\n  "a": "é",\n  "b": 1\n}\n'


def test_to_csv_defuses_formulas_and_uses_lf() -> None:
    out = export.to_csv(["name", "n"], [["=cmd()", 1]])
    assert out == "name,n\n'=cmd(),1\n"


def test_safe_stem_is_bounded_and_collision_proof() -> None:
    a = export.safe_stem("Case: OpenSSL / 3.x", "case")
    assert a.startswith("case-openssl-3-x-") and len(a.rsplit("-", 1)[1]) == 8
    assert export.safe_stem("x" * 500, "case").count("x") == export.MAX_STEM_CHARS
    assert export.safe_stem("!!!", "case").startswith("case-")
    assert export.safe_stem("a b", "c") != export.safe_stem("a-b", "c")


def test_write_files_needs_confirm(tmp_path: Path) -> None:
    with pytest.raises(export.ExportError, match="confirm"):
        export.write_files({"a.md": "x"}, tmp_path, confirm=False)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["../x.md", "sub/x.md", "", "..", "."])
def test_write_files_refuses_paths_outside_the_directory(tmp_path: Path, name: str) -> None:
    with pytest.raises(export.ExportError, match=r"outside|name"):
        export.write_files({name: "x"}, tmp_path, confirm=True)


def test_write_files_writes_all_atomically_with_bom_for_csv(tmp_path: Path) -> None:
    out = export.write_files({"a.md": "# a\n", "a.csv": "x\n"}, tmp_path / "out", confirm=True)
    assert [p.name for p in out] == ["a.md", "a.csv"]
    assert (tmp_path / "out" / "a.md").read_bytes() == b"# a\n"
    assert (tmp_path / "out" / "a.csv").read_bytes() == b"\xef\xbb\xbfx\n"
    assert not [p for p in (tmp_path / "out").iterdir() if p.name.endswith(".tmp")]


def test_write_files_refuses_to_replace_a_directory(tmp_path: Path) -> None:
    (tmp_path / "a.md").mkdir()
    with pytest.raises(export.ExportError, match="directory"):
        export.write_files({"a.md": "x"}, tmp_path, confirm=True)


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_write_files_replaces_a_symlink_instead_of_following_it(tmp_path: Path) -> None:
    target = tmp_path / "secret.txt"
    target.write_text("keep", encoding="utf-8")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "a.md").symlink_to(target)
    export.write_files({"a.md": "new"}, tmp_path / "out", confirm=True)
    assert target.read_text(encoding="utf-8") == "keep"
    assert (tmp_path / "out" / "a.md").read_text(encoding="utf-8") == "new"


def test_atomic_write_leaves_no_temp_file(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "f.json"
    export.atomic_write(path, "{}\n")
    assert path.read_bytes() == b"{}\n"
    assert [p.name for p in path.parent.iterdir()] == ["f.json"]
