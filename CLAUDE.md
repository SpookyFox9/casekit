# CLAUDE.md

casekit is a shared library for the AI-security portfolio, built with ai-sec-buildkit. It is a managed repo: `src/` changes need an approved `docs/plan.md`, and only the human runs `tasks.py approve plan`.

- Run `uv run python tools/tasks.py check` before any push. The order is commit, then check, then push.
- After any model change in `schema.py`, run `uv run python tools/tasks.py schema`. A changed schema file is an API decision (see `docs/COMPATIBILITY.md`), not a formality.
- Hard rules, guarded by `tests/test_guards.py`:
  - no `mcp`;
  - pydantic is the only runtime dependency;
  - only `fetch.py` touches the network;
  - the code runs on Python 3.11 (ruff targets py311, so no 3.12+ syntax).
- No literal invisible or bidi characters in source. Build them at runtime (`chr(0x202E)`).
- Keep data-source semantics out: if a function needs to know what Tenable calls a field, it belongs in the component.
