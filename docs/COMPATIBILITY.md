# Compatibility

- **Python API:** SemVer. Before 1.0, a minor release may break the API; consumers pin `casekit>=0.9,<1`. From 1.0 on, consumers pin `casekit>=1.N,<2`.
- **Case JSON:** versioned separately by `casekit.SCHEMA_VERSION` (now `1.0`), published as `casekit/jsonschema/case-<version>.json`. Non-Python consumers validate against that file.
- **Breaking schema change:** bump the major version *and* `SCHEMA_VERSION`, ship the new schema file next to the old one, and ship `casekit.migrate` to convert old cases.
- **Deprecations:** warn (`DeprecationWarning`) for one minor release before removal.
- **Golden tests** pin serialized output (`tests/test_schema.py`, `tests/test_evidence.py`). If a golden changes, the release is breaking unless the change is a bug fix.
- **Python:** 3.11 and newer; CI runs the floor (3.11) and the house line (3.14) on Linux and Windows.
- **Dependencies:** `pydantic>=2.14,<3` only. Never `mcp`, never an HTTP client (`casekit.fetch` uses the stdlib, with an injectable transport).
