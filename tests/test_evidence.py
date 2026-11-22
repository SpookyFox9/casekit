from __future__ import annotations

from casekit import evidence


def test_canonical_json_is_order_independent_and_compact() -> None:
    assert evidence.canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'
    assert evidence.canonical_json({"a": 1, "b": 2}) == evidence.canonical_json({"b": 2, "a": 1})


def test_sha256_is_pinned() -> None:
    # Golden: changing canonicalization would silently change every stored hash.
    assert evidence.sha256_of({"a": 1}) == (
        "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"
    )


def test_stable_id_is_deterministic_and_prefixed() -> None:
    one = evidence.stable_id("case", "patch_family", "openssl")
    assert one == evidence.stable_id("case", "patch_family", "openssl")
    assert one.startswith("case-") and len(one) == len("case-") + 12
    assert one != evidence.stable_id("case", "patch_family", "openssh")
    # parts are delimited, so ("ab", "c") and ("a", "bc") differ
    assert evidence.stable_id("x", "ab", "c") != evidence.stable_id("x", "a", "bc")
