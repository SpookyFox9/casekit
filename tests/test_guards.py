"""Guard tests: the design rules of casekit, enforced in CI."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import casekit

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "casekit"
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
NETWORK_MODULES = {"urllib", "http", "socket", "ssl", "requests", "httpx", "aiohttp"}


def imported_roots(path: Path) -> set[str]:
    roots = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_no_mcp_dependency_anywhere() -> None:
    deps = PYPROJECT["project"]["dependencies"]
    assert not [d for d in deps if d.split("[")[0].split("<")[0].split(">")[0].strip() == "mcp"]
    for path in SRC.rglob("*.py"):
        assert "mcp" not in imported_roots(path), path


def test_only_runtime_dependency_is_pydantic() -> None:
    assert [d.split(">")[0] for d in PYPROJECT["project"]["dependencies"]] == ["pydantic"]


def test_only_fetch_touches_the_network() -> None:
    for path in SRC.rglob("*.py"):
        if path.name != "fetch.py":
            assert not imported_roots(path) & NETWORK_MODULES, path


def test_version_matches_pyproject() -> None:
    assert casekit.__version__ == PYPROJECT["project"]["version"]


def test_supports_the_declared_floor() -> None:
    assert PYPROJECT["project"]["requires-python"] == ">=3.11"
    assert PYPROJECT["tool"]["ruff"]["target-version"] == "py311"


SDIST_ALLOWED = {
    "src/casekit",
    "tests",
    "README.md",
    "LICENSE",
    "docs/CHANGELOG.md",
    "docs/COMPATIBILITY.md",
}


def test_sdist_is_an_allowlist_of_package_content() -> None:
    """Repo tooling (CLAUDE.md, .claude/, .githooks/, plans, CI) never reaches the index."""
    sdist = PYPROJECT["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert set(sdist) == {"only-include"}
    assert set(sdist["only-include"]) == SDIST_ALLOWED


def test_schema_file_ships_in_the_package() -> None:
    assert (SRC / "jsonschema" / f"case-{casekit.SCHEMA_VERSION}.json").is_file()
    assert (SRC / "py.typed").is_file()
