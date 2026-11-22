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
    assert a.startswith("case-openssl-3-x-") and len(a.rsplit("-", 1)[1]) == export.STEM_HASH_CHARS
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


# --- review hardening (security review 2026-11-22) -------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "a.md.",
        "a.md ",
        "a.md:stream",
        "CON",
        "nul.md",
        "com1.txt",
        "a\nb",
        "a\x00b",
        "a<b",
        ".hidden",
        "x" * 129,
    ],
)
def test_unsafe_file_names_are_refused_before_anything_is_written(
    tmp_path: Path, name: str
) -> None:
    with pytest.raises(export.ExportError, match="file name"):
        export.write_files({"ok.md": "x", name: "y"}, tmp_path, confirm=True)
    assert list(tmp_path.iterdir()) == []


def test_names_that_collide_case_insensitively_are_refused(tmp_path: Path) -> None:
    with pytest.raises(export.ExportError, match="collide"):
        export.write_files({"A.md": "x", "a.md": "y"}, tmp_path, confirm=True)
    assert list(tmp_path.iterdir()) == []


def test_safe_stem_defaults_to_a_longer_hash_but_can_match_old_stems() -> None:
    assert len(export.safe_stem("x", "c").rsplit("-", 1)[1]) == 16
    assert len(export.safe_stem("x", "c", hash_chars=8).rsplit("-", 1)[1]) == 8


def test_csv_header_and_non_string_values_are_defused() -> None:
    class Sneaky:
        def __str__(self) -> str:
            return "=HYPERLINK(1)"

    out = export.to_csv(["=bad", "ok"], [[Sneaky(), 3], [True, 1.5]])
    assert out == "'=bad,ok\n'=HYPERLINK(1),3\nTrue,1.5\n"


def test_upper_case_csv_gets_a_bom(tmp_path: Path) -> None:
    export.write_files({"A.CSV": "x\n"}, tmp_path, confirm=True)
    assert (tmp_path / "A.CSV").read_bytes().startswith(b"\xef\xbb\xbf")


def test_json_refuses_nan() -> None:
    with pytest.raises(ValueError):
        export.to_json({"v": float("nan")})
