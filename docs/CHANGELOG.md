# Changelog

## 0.9.1 (2026-11-30)
- Packaging only, no code changes: the first PyPI release. `release.yml` now publishes each `v*` tag to TestPyPI, then to PyPI, and each step waits for a maintainer's approval.

## 0.9.0 (2026-11-30, TestPyPI only)
- First version. It was extracted from exposure-case-builder (`text_safety`, `disposition`, `export`, the generic parts of `scoring` and `fetch_tenable`) and from the ai-sec-buildkit component template (`caps`, `textsafe`).
- New in casekit:
  - pydantic v2 `schema` with the published `case-1.0.json`;
  - `evidence` (canonical hashing, stable IDs);
  - `narrative.validate_citations`;
  - hash-chained `decision_log`.
- Hardened before the first push, after an independent security review (2026-11-22):
  - `fetch`:
    - a total deadline and chunked reads;
    - a string allowlist is refused, and entries must be bare hostnames;
    - redirects compare the origin (scheme, host, port), refuse https→http, and keep only safe headers and no body across origins;
    - environment proxies are ignored, and URLs with whitespace or control characters are refused.
  - `decision_log`:
    - a writer lock;
    - caps on the record size and the file size (including the new line);
    - reads only the tail to find the last line;
    - `head()` anchor;
    - exact-byte line hashes, so CRs and blank lines are flagged;
    - no NaN.
  - `export`:
    - strict file names and casefold collision checks;
    - unique temp names;
    - `safe_stem` defaults to 16 hex characters;
    - the CSV header and non-string cells are defused;
    - no NaN.
  - `neutralize`: bounded work on huge input, and invisible fillers and variation selectors are stripped.
  - `text` (`md_text`, `md_cell`, `md_code`, `single_line`, `strip_invisible`):
    - bare URLs are defused after `_`, `*`, `~`, `(` and mid-word too (no word boundary; still linear time);
    - `md_text` backslash-escapes a leading heading, bullet, ordered-list, `~~~` fence, thematic break or table delimiter row, so it is safe as its own paragraph;
    - line breaks (LF, CR, VT, FF, NEL, LS, PS) and tabs become spaces instead of being deleted, so words are no longer glued together (also in `strip_invisible`);
    - the `md_*` helpers also drop invisible fillers and variation selectors (now including the Mongolian ones, also for `neutralize`). `strip_invisible` keeps them on purpose, so a caller that refuses changed values does not reject emoji (U+FE0F).
  - `schema`:
    - no control or bidi characters in text fields;
    - bounded weights and collections.
  - `narrative`:
    - an empty narrative fails;
    - an `is_backed` policy hook;
    - `min_coverage` is validated.
  - `rank` rejects NaN, and `fit_page` rejects `limit < 1`.
  - `stable_id` is 24 hex characters.
- Packaging: the sdist ships only the package, its tests, README, LICENSE and these docs.
