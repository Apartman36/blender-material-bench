import json

import pytest
from conftest import ROOT
from pydantic import ValidationError

from blender_material_bench.adapters.catalog_json import load_catalog
from blender_material_bench.design.catalog import CatalogExport


def test_curated_catalog_contract():
    catalog = load_catalog(ROOT / "examples/catalog_sample.json")
    assert catalog.source_system == "synthetic_catalog"
    assert len(catalog.entries) >= 4
    assert all(e.evidence for e in catalog.entries)
    assert all(e.appearance is None or e.appearance.appearance == "approximate" for e in catalog.entries)


def test_catalog_rejects_broken_link():
    data = json.loads((ROOT / "examples/catalog_sample.json").read_text(encoding="utf-8"))
    data["entries"][0]["related_ids"] = ["missing"]
    with pytest.raises(ValidationError):
        CatalogExport.model_validate(data)


def test_unlicensed_asset_not_bound():
    data = json.loads((ROOT / "examples/catalog_sample.json").read_text(encoding="utf-8"))
    data["entries"][0]["asset_uri"] = "https://example.com/unlicensed.glb"
    with pytest.raises(ValidationError):
        CatalogExport.model_validate(data)
