# Changelog

## 0.9.0 (unreleased)
- First version. It was extracted from exposure-case-builder (`text_safety`, `disposition`, `export`, the generic parts of `scoring` and `fetch_tenable`) and from the ai-sec-buildkit component template (`caps`, `textsafe`).
- New in casekit:
  - pydantic v2 `schema` with the published `case-1.0.json`;
  - `evidence` (canonical hashing, stable IDs);
  - `narrative.validate_citations`;
  - hash-chained `decision_log`.
