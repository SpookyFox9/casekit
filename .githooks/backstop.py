"""Git-side backstops for buildkit rules (stdlib only; runs outside Claude).

    python .githooks/backstop.py pre-commit          # gitleaks on staged changes
    python .githooks/backstop.py commit-msg <file>   # no AI attribution trailer
    python .githooks/backstop.py log [<rev-range>]   # attribution scan of history (CI, check)

Installed by `uv run python tools/tasks.py hooks` (sets core.hooksPath=.githooks).
Claude-side hooks stop mistakes; these stop the same mistakes when Claude's hooks are absent,
time out, or are bypassed. CI re-runs `log` and full-history gitleaks on every push.
This file is identical in ai-sec-buildkit and in every rendered component (guard-tested).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys

# Keep in sync with pre_commit_guard.ATTRIBUTION (a buildkit test compares them).
ATTRIBUTION = re.compile(
    r"co-authored-by:\s*claude|generated with \[?claude code|noreply@anthropic\.com", re.I
)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def pre_commit() -> int:
    exe = shutil.which("gitleaks")
    if exe is None:
        print("backstop: gitleaks is not on PATH; refusing to commit unscanned.", file=sys.stderr)
        return 1
    proc = subprocess.run([exe, "git", "--staged", "--no-banner", "--redact", "."])
    if proc.returncode != 0:
        print("backstop: gitleaks flagged the staged changes; unstage the secret.", file=sys.stderr)
    return proc.returncode


def message_problems(text: str, strip_comments: bool = False) -> list[str]:
    """Attribution matches. Only the commit-msg editor flow strips `#` lines (git drops them
    there); `git commit -m --cleanup=whitespace` keeps them, so history scans never skip them."""
    lines = text.splitlines()
    if strip_comments:
        lines = [line for line in lines if not line.startswith("#")]
    return [m.group(0) for m in ATTRIBUTION.finditer("\n".join(lines))]


def _git_strips_comments() -> bool:
    cleanup = _git("config", "--get", "commit.cleanup").stdout.strip()
    return cleanup in ("", "default", "strip")


def commit_msg(path: str) -> int:
    with open(path, encoding="utf-8", errors="replace") as fh:
        problems = message_problems(fh.read(), strip_comments=_git_strips_comments())
    if problems:
        print(f"backstop: commit message has attribution lines: {problems}", file=sys.stderr)
        return 1
    return 0


def scan_log(rev_range: str | None) -> int:
    args = ["log", "--format=%H%x00%B%x1e"]
    args.append(rev_range or "--all")
    proc = _git(*args)
    if proc.returncode != 0:
        if "does not have any commits" in proc.stderr:
            return 0
        print(f"backstop: git log failed: {proc.stderr.strip()}", file=sys.stderr)
        return 1
    bad = []
    for record in proc.stdout.split("\x1e"):
        sha, _, body = record.strip().partition("\x00")
        if sha and message_problems(body):
            bad.append(sha[:12])
    if bad:
        print(f"backstop: commits with attribution lines: {', '.join(bad)}", file=sys.stderr)
        return 1
    print("backstop: no attribution lines in history")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    mode, rest = argv[0], argv[1:]
    if mode == "pre-commit":
        return pre_commit()
    if mode == "commit-msg" and rest:
        return commit_msg(rest[0])
    if mode == "log":
        return scan_log(rest[0] if rest else None)
    print(f"backstop: unknown mode {argv}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
