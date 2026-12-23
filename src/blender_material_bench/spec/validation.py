import json
from pathlib import Path

import yaml

from ..design.catalog import CatalogExport
from .models import ChangeSet, DesignSpec, GeometrySpec, ProjectSpec

MODELS = {
    "geometry": GeometrySpec,
    "design": DesignSpec,
    "project": ProjectSpec,
    "changeset": ChangeSet,
    "catalog": CatalogExport,
}


def load(path, kind=None):
    path = Path(path)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML/JSON syntax in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Spec must be a mapping")
    if kind is None:
        kind = (
            "geometry"
            if "entities" in data
            else "design"
            if "materials" in data
            else "changeset"
            if "changes" in data
            else "catalog"
            if "entries" in data
            else "project"
        )
    if kind not in MODELS:
        raise ValueError(f"Unknown spec kind: {kind}")
    return MODELS[kind].model_validate(data)


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            value.model_dump(mode="json") if hasattr(value, "model_dump") else value,
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )


def export_schemas(directory):
    for name, model in MODELS.items():
        write(Path(directory) / f"{name}-1.0.schema.json", model.model_json_schema())
