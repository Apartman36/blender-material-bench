"""Small interchange contract. No database, retrieval service or asset downloader."""

from typing import Literal

from pydantic import Field, model_validator

from blender_material_bench.spec.models import ID, Material, Model, SourceEvidence


class CatalogEntry(Model):
    id: ID
    kind: Literal[
        "PaintColor",
        "Material",
        "KitchenFinish",
        "FurnitureProduct",
        "Vendor",
        "DesignCombination",
        "SourceEvidence",
    ]
    name: str
    code: str | None = None
    vendor: str | None = None
    evidence: list[SourceEvidence] = Field(min_length=1)
    appearance: Material | None = None
    related_ids: list[ID] = Field(default_factory=list)
    license: Literal["text_reference_only", "CC0", "licensed", "unknown"] = "text_reference_only"
    asset_uri: str | None = None
    notes: str = ""

    @model_validator(mode="after")
    def asset_license(self):
        if self.asset_uri and self.license in ("unknown", "text_reference_only"):
            raise ValueError("Asset binding requires explicit usable license metadata")
        return self


class CatalogExport(Model):
    schema_version: Literal["1.0"]
    source_system: str
    entries: list[CatalogEntry]

    @model_validator(mode="after")
    def links(self):
        ids = [e.id for e in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate catalog IDs")
        if any(k not in ids for e in self.entries for k in e.related_ids):
            raise ValueError("Unknown catalog relationship")
        return self
