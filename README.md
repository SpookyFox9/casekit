# casekit

Building blocks for evidence-backed security case tools: the parts of a "rank these findings
into cases, explain why, let an analyst decide" tool that don't depend on the data source.

| Module | What it gives you |
|---|---|
| `casekit.schema` | Pydantic v2 models: `Case`, `Evidence`, `ScoreComponent`, `ScoreBreakdown`, `Claim`, `Narrative`, `Decision`. The published JSON Schema is `casekit/jsonschema/case-1.0.json`. |
| `casekit.evidence` | Canonical JSON, sha256 of it, stable prefixed IDs. |
| `casekit.scoring` | `score_with_breakdown(weights, parts)`: a transparent total that always carries its per-component breakdown. `rank()` with deterministic ties. |
| `casekit.narrative` | `validate_citations(narrative, evidence_ids)`: invented IDs and uncited claims, as a report. |
| `casekit.text` | Neutralize untrusted upstream text: invisible/bidi stripping, Markdown that can't form links or tags, CSV formula defusing, `neutralize()` for model-bound text. |
| `casekit.caps` | Response budgets: `fit_page()` returns the largest page under the budget, with `truncated` + `next_cursor`. |
| `casekit.decision_log` | Append-only JSONL behind `confirm=True`. It is size-capped, record-capped and locked for concurrent writers, and its lines are hash-chained. `verify_chain` finds edits before the last line. Store `head()` elsewhere to detect a truncated tail. It is a worklog, not tamper-proof against someone who can write the file. |
| `casekit.export` | Atomic multi-file exports confined to one directory, with strictly safe file names (no Windows device names, no case-insensitive collisions). JSON and CSV output is deterministic, and the CSV header and every cell are formula-defused. |
| `casekit.fetch` | Bounded HTTP: scheme + host allowlist, size cap, per-operation and total timeouts, environment proxies ignored. Redirects are off unless asked; when on, every hop is allowlisted, https→http is refused, and on any origin change only safe headers are sent and no body. Stdlib transport, injectable. |

Design rules (enforced by `tests/test_guards.py`):
- One runtime dependency, `pydantic>=2.14,<3`. **No `mcp` dependency**, ever: casekit must outlive MCP SDK majors. Tool layers return its plain dicts and strings.
- Only `casekit.fetch` touches the network.
- Python 3.11+.

## Versioning
- SemVer for the Python API; `SCHEMA_VERSION` (currently `1.0`) for the case JSON, separately.
- Consumers pin `casekit>=0.9,<1` now and `casekit>=1.N,<2` after 1.0.
- A breaking schema change bumps the major version and `SCHEMA_VERSION`, and ships a `casekit.migrate` function. Deprecations warn for one minor release first.
- The published schema is pinned by a golden test: change the models, and the test tells you to regenerate and version it.

## Development
```powershell
uv sync
uv run python tools/tasks.py hooks    # once per clone: gitleaks + attribution git hooks
uv run python tools/tasks.py check    # lint + format + tests with coverage + gitleaks history
uv run python tools/tasks.py schema   # regenerate jsonschema/case-<version>.json after a model change
```
