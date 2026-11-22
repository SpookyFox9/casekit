"""Task runner for casekit (stdlib only).

    uv run python tools/tasks.py check            # lint + format + tests w/ coverage + gitleaks
    uv run python tools/tasks.py check --no-sec   # CI matrix legs; secrets run in their own job
    uv run python tools/tasks.py lint
    uv run python tools/tasks.py test [pytest args...]
    uv run python tools/tasks.py sec
    uv run python tools/tasks.py schema           # regenerate jsonschema/case-<version>.json
    uv run python tools/tasks.py prepublic        # full-history secret scan before going public
    uv run python tools/tasks.py hooks            # install .githooks (gitleaks + attribution)
    uv run python tools/tasks.py approve plan     # HUMAN ONLY, at a terminal: unlocks src/

`check` / `prepublic` write .buildkit/state/{last_check,prepublic}.json; the buildkit
leave-machine hook requires them to match HEAD on a clean tree before a push.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".buildkit" / "state"
APPROVALS = ROOT / ".buildkit" / "approvals"
PLAN = ROOT / "docs" / "plan.md"


def _run(cmd: list[str]) -> int:
    print(f"$ {' '.join(cmd)}", flush=True)
    return subprocess.call(cmd, cwd=ROOT)


def _git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def lint() -> int:
    return _run(["ruff", "check", "."]) or _run(["ruff", "format", "--check", "."])


def test(extra: list[str]) -> int:
    if extra:
        return _run([sys.executable, "-m", "pytest", *extra])
    return _run([sys.executable, "-m", "coverage", "run", "-m", "pytest"]) or _run(
        [sys.executable, "-m", "coverage", "report"]
    )


def sec() -> int:
    if shutil.which("gitleaks") is None:
        print("gitleaks not found on PATH", file=sys.stderr)
        return 1
    if not _git("rev-parse", "--verify", "HEAD"):
        print("no commits yet; skipping history scan")
        return 0
    return _run(["gitleaks", "git", "--no-banner", "--redact", "."])


def attribution() -> int:
    return _run([sys.executable, str(ROOT / ".githooks" / "backstop.py"), "log"])


def schema() -> int:
    sys.path.insert(0, str(ROOT / "src"))
    from casekit import SCHEMA_VERSION
    from casekit.schema import render_case_schema

    target = ROOT / "src" / "casekit" / "jsonschema" / f"case-{SCHEMA_VERSION}.json"
    target.write_bytes(render_case_schema().encode("utf-8"))
    print(f"wrote {target.relative_to(ROOT)}")
    return 0


def hooks() -> int:
    if _run(["git", "config", "core.hooksPath", ".githooks"]) != 0:
        return 1
    print("git hooks installed: pre-commit (gitleaks --staged), commit-msg (attribution)")
    return 0


# --- approval (human only; same definition as the buildkit plan_gate hook) ------------------


def plan_hash(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def approve(what: str) -> int:
    if what != "plan":
        print(f"unknown approval: {what}", file=sys.stderr)
        return 2
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("approve needs a human at an interactive terminal; run it yourself.", file=sys.stderr)
        return 1
    try:
        digest = plan_hash(PLAN.read_bytes())
    except OSError:
        print("docs/plan.md does not exist", file=sys.stderr)
        return 1
    print(f"docs/plan.md sha256 {digest}")
    token = f"approve {digest[:8]}"
    if input(f"Reviewed the plan? Type '{token}' to approve: ").strip() != token:
        print("not approved")
        return 1
    APPROVALS.mkdir(parents=True, exist_ok=True)
    data = {"sha256": digest, "approved_at": time.time(), "plan": "docs/plan.md"}
    tmp = APPROVALS / f".plan.{os.getpid()}.tmp"
    tmp.write_bytes(json.dumps(data, indent=2).encode("utf-8"))
    os.replace(tmp, APPROVALS / "plan.json")
    print("plan approved: src/ edits are unlocked until docs/plan.md changes")
    return 0


def record(name: str, passed: bool) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    data = {
        "sha": _git("rev-parse", "HEAD"),
        "passed": passed,
        "dirty": bool(_git("status", "--porcelain")),
        "at": time.time(),
    }
    tmp = STATE / f".{name}.{os.getpid()}.tmp"
    tmp.write_bytes(json.dumps(data, indent=2).encode("utf-8"))
    os.replace(tmp, STATE / name)
    if passed and data["dirty"]:
        print("note: tree is dirty, so this result does not unlock the gate. Commit, re-run.")


def check(run_sec: bool = True) -> int:
    steps = [lint, lambda: test([]), attribution] + ([sec] if run_sec else [])
    for step in steps:
        if step() != 0:
            record("last_check.json", False)
            print("CHECK FAILED", file=sys.stderr)
            return 1
    if run_sec:  # only a full check (with the secret scan) may unlock a push
        record("last_check.json", True)
    print("CHECK PASSED" if run_sec else "CHECK PASSED (without secret scan; push not unlocked)")
    return 0


def prepublic() -> int:
    if not _git("rev-parse", "--verify", "HEAD"):
        print("no commits to scan", file=sys.stderr)
        return 1
    ok = sec() == 0
    record("prepublic.json", ok)
    print("PREPUBLIC PASSED" if ok else "PREPUBLIC FAILED: rewrite history before going public")
    return 0 if ok else 1


COMMANDS = {"lint": lint, "sec": sec, "schema": schema, "prepublic": prepublic, "hooks": hooks}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="tasks.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_check = sub.add_parser("check")
    p_check.add_argument("--no-sec", action="store_true", help="skip the gitleaks history scan")
    for name in COMMANDS:
        sub.add_parser(name)
    p_test = sub.add_parser("test")
    p_test.add_argument("pytest_args", nargs=argparse.REMAINDER)
    p_approve = sub.add_parser("approve", help="human only: approve docs/plan.md")
    p_approve.add_argument("what", choices=["plan"])
    args = parser.parse_args(argv)
    if args.cmd == "approve":
        return approve(args.what)
    if args.cmd == "check":
        return check(run_sec=not args.no_sec)
    if args.cmd == "test":
        return test(args.pytest_args)
    return COMMANDS[args.cmd]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
