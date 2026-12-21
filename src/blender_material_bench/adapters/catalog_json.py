from pathlib import Path

from blender_material_bench.design.catalog import CatalogExport


def load_catalog(export_path):
    """Read a curated/exported JSON contract; never open source databases."""
    return CatalogExport.model_validate_json(Path(export_path).read_text(encoding="utf-8"))
