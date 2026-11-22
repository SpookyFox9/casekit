# Plan: casekit 0.9.0 (2026-11-22)

Source: buildkit spec §5.1/§5.8; HQ `components/ai-sec-buildkit/session-3-plan.md` (U2, U3, D6, D7, D8).

**Status at approval time:** the `src/casekit/` modules below were written *before* the plan gate armed (the gate turns on once `tools/tasks.py` exists, and it was created after them). Approving this plan covers that code as it stands, plus the open tasks. Review `src/` with it.

## Scope
A data-source-neutral library for evidence-backed security case tools. It has one runtime dependency (`pydantic>=2.14,<3`) and **no `mcp`**, and runs on Python 3.11+. It is private until the TestPyPI session (U3).

Out of scope: source clients (Tenable etc.), source field semantics, narrative prompts, `casekit.migrate` (no schema 2.0 yet).

## Modules (done unless marked)
| Module | Contents | Extracted from | Acceptance |
|---|---|---|---|
| `schema` | Frozen, extra-forbid pydantic models: Case, Evidence, ScoreComponent, ScoreBreakdown, Claim, Narrative, Decision; `render_case_schema`, `load_case_schema` | new (spec §5.1) | `tests/test_schema.py`; golden `jsonschema/case-1.0.json` equals the render |
| `evidence` | canonical JSON, sha256, `stable_id` | new | pinned sha256 golden |
| `scoring` | `score_with_breakdown`, `rank` | exposure-case `scoring` (generic part) | `to_dict` shape equals exposure-case's `Score.to_dict` |
| `narrative` | `validate_citations` → CitationReport | new (spec §3 G5) | invented IDs fail; coverage threshold 0.9 |
| `text` | strip_invisible, single_line, md_text/md_cell/md_code, csv_cell, neutralize, mark_untrusted | exposure-case `text_safety`, template `textsafe` | byte-identical behaviour to the originals |
| `caps` | `fit_page`, `parse_cursor`, `size`, OverBudget (no mutation of `build` output) | template `caps` | paging visits every item once |
| `decision_log` | confirm-gated append, size cap, hash chain, strict/lenient read, `verify_chain` | exposure-case `disposition` | `chain=False` writes byte-identical to the old format |
| `export` | to_json, to_csv, safe_stem, atomic_write, write_files (confined, confirm-gated) | exposure-case `export` | stems byte-identical to exposure-case's |
| `fetch` | allowlisted, size/time/redirect-bounded fetch; injectable transport; credentials dropped across hosts | exposure-case `scripts/fetch_tenable` (the generic part) | no test opens a socket |

## Open tasks
1. `fetch.py`: move the `# noqa: S310` (lint) onto the `Request(...)` line. The scheme and host are checked first.
2. CI: `.github/workflows/ci.yml` with Python 3.11 and 3.14 on ubuntu and windows, plus a full-history gitleaks and attribution job. Actions are SHA-pinned.
3. `docs/COMPATIBILITY.md` (versioning rules) and `docs/CHANGELOG.md`.
4. Private repo `SpookyFox9/casekit`. Push after `check` passes at HEAD (asks).
5. exposure-case-builder local branch `casekit-adoption`: its golden outputs stay byte-identical (U4). Any casekit change that this needs is a new plan revision.

## Guards (tests/test_guards.py)
- no `mcp` dependency or import;
- `pydantic` is the only runtime dependency;
- only `fetch.py` imports network modules;
- the `__version__` and requires-python floor agree with pyproject;
- the schema file and `py.typed` ship in the package.
