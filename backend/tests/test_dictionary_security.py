from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import description_matcher, main
from app.description_matcher import (
    DICTIONARY_PATH,
    LOCKED_SIZE_PATTERN,
    load_dictionary,
    normalize_for_grouping,
    normalize_for_search,
)
from app.description_templates import format_fincon_description
from tests.auth_helpers import make_authenticated_client


@pytest.fixture()
def isolated_overrides(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    overrides_path = tmp_path / "dictionary_overrides.json"
    monkeypatch.setattr(description_matcher, "DICTIONARY_OVERRIDES_PATH", overrides_path)
    monkeypatch.setattr(main, "DICTIONARY_OVERRIDES_PATH", overrides_path)
    return overrides_path


def test_base_dictionary_has_no_internal_sku_overrides() -> None:
    base = json.loads(DICTIONARY_PATH.read_text(encoding="utf-8"))
    assert base.get("neverGroup") == []
    assert base.get("alwaysGroup") == []


def test_base_vs_override_separation(isolated_overrides: Path) -> None:
    base_bytes_before = DICTIONARY_PATH.read_bytes()
    client = make_authenticated_client()

    res_never = client.post(
        "/api/grouping/never-group",
        json={"itemNo": "SKU-A", "otherItemNos": ["SKU-B"]},
    )
    assert res_never.status_code == 200

    res_always = client.post(
        "/api/grouping/always-group",
        json={"itemNos": ["SKU-C", "SKU-D"]},
    )
    assert res_always.status_code == 200

    res_put = client.put(
        "/api/dictionary",
        json={"synonyms": {"blk": "black"}},
    )
    assert res_put.status_code == 200

    assert isolated_overrides.exists()
    overrides_data = json.loads(isolated_overrides.read_text(encoding="utf-8"))
    assert ["SKU-A", "SKU-B"] in overrides_data["neverGroup"]
    assert ["SKU-C", "SKU-D"] in overrides_data["alwaysGroup"]
    assert overrides_data["synonyms"]["blk"] == "black"
    assert DICTIONARY_PATH.read_bytes() == base_bytes_before


def test_put_dictionary_schema_and_redos_validation(isolated_overrides: Path) -> None:
    client = make_authenticated_client()

    # Non-dict payload
    res_list = client.put("/api/dictionary", json=["not", "a", "dict"])
    assert res_list.status_code in (400, 422)

    # Unknown key
    res_unknown = client.put("/api/dictionary", json={"unknownKey": {"a": "b"}})
    assert res_unknown.status_code in (400, 422)

    # Oversized token value
    res_oversized = client.put(
        "/api/dictionary",
        json={"synonyms": {"k": "x" * 201}},
    )
    assert res_oversized.status_code in (400, 422)

    # Malicious / invalid sizePattern
    for bad_pattern in ("(a+)+$", "[unclosed"):
        res_regex = client.put("/api/dictionary", json={"sizePattern": bad_pattern})
        assert res_regex.status_code in (400, 422)

    # Locked sizePattern value is accepted
    res_ok = client.put("/api/dictionary", json={"sizePattern": LOCKED_SIZE_PATTERN})
    assert res_ok.status_code == 200
    assert res_ok.json()["sizePattern"] == LOCKED_SIZE_PATTERN

    # Even if an untrusted config dict has a broken sizePattern, normalize_for_grouping never fails
    cfg = load_dictionary()
    cfg["sizePattern"] = "[unclosed"
    sig = normalize_for_grouping("logitech 16gb flash drive", cfg)
    assert "16gb" in sig[0]


def test_replacement_backref_and_empty_sku_guards(isolated_overrides: Path) -> None:
    cfg = load_dictionary()
    cfg["phraseReplacements"] = {
        **cfg.get("phraseReplacements", {}),
        "weird phrase": r"\1 \g<0>",
    }
    normalized = normalize_for_search("WEIRD PHRASE ITEM", cfg)
    assert isinstance(normalized, str)

    cfg["descriptionAbbreviations"] = {
        **cfg.get("descriptionAbbreviations", {}),
        "WEIRD": r"\1\g<0>",
    }
    formatted = format_fincon_description("ACME WEIRD MOUSE", cat="MS", config=cfg)
    assert isinstance(formatted, str)

    client = make_authenticated_client()
    for empty_item in ("", "   "):
        res = client.post(
            "/api/grouping/never-group",
            json={"itemNo": empty_item, "otherItemNos": ["SKU-B"]},
        )
        assert res.status_code in (400, 422)


def test_concurrency_and_corrupt_overrides_recovery(isolated_overrides: Path) -> None:
    client = make_authenticated_client()

    # Corrupt JSON recovery
    isolated_overrides.write_text("{corrupt json", encoding="utf-8")
    res_get = client.get("/api/dictionary")
    assert res_get.status_code == 200
    assert res_get.json()["sizePattern"] == LOCKED_SIZE_PATTERN

    # Non-object JSON recovery
    isolated_overrides.write_text("[]", encoding="utf-8")
    res_get2 = client.get("/api/dictionary")
    assert res_get2.status_code == 200

    # Concurrent updates should preserve all pairs without truncation
    isolated_overrides.unlink(missing_ok=True)

    def post_pair(idx: int) -> int:
        r = client.post(
            "/api/grouping/never-group",
            json={"itemNo": f"CONC-{idx:02d}", "otherItemNos": [f"OTHER-{idx:02d}"]},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(post_pair, range(20)))

    assert all(s == 200 for s in statuses)
    saved = json.loads(isolated_overrides.read_text(encoding="utf-8"))
    pairs = {tuple(p) for p in saved["neverGroup"]}
    for idx in range(20):
        assert (f"CONC-{idx:02d}", f"OTHER-{idx:02d}") in pairs


def test_gitignore_ignores_sensitive_data_files() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    assert not (repo_root / "Products").exists()

    targets = [
        "Products",
        "sample.xml",
        "sample.csv",
        "STOCKLEVELINFO.TXT",
        "backend/data/dictionary_overrides.json",
        "backend/data/reorder.db",
    ]
    res = subprocess.run(
        ["git", "check-ignore", *targets],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    ignored = set(res.stdout.splitlines())
    assert set(targets).issubset(ignored)
