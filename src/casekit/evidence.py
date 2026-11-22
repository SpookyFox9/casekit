"""Stable identifiers and content hashes for evidence.

Canonical JSON = sorted keys, no whitespace, raw UTF-8. Its definition is pinned by a golden
test: changing it would silently change every stored hash and ID.
"""

from __future__ import annotations

import hashlib
import json

ID_HASH_CHARS = 12


def canonical_json(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_of(obj: object) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def stable_id(prefix: str, *parts: str) -> str:
    """`<prefix>-<12 hex>` from the parts; parts are hashed as a JSON list, so they can't
    run together ("ab", "c" differs from "a", "bc")."""
    return f"{prefix}-{sha256_of(list(parts))[:ID_HASH_CHARS]}"
