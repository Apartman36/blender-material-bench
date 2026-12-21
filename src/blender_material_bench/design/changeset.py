from copy import deepcopy

from blender_material_bench.spec.models import DesignSpec


def apply_changeset(design, changeset):
    if design.project_id != changeset.project_id:
        raise ValueError("ChangeSet project mismatch")
    result = deepcopy(design.model_dump(mode="json"))
    materials = {m.id for m in design.materials}
    for change in changeset.changes:
        if change.target not in design.assignments:
            raise ValueError(f"Unknown target: {change.target}")
        if change.value not in materials:
            raise ValueError(f"Unknown material: {change.value}")
        result["assignments"][change.target] = change.value
        # Record decision evidence at the changed design field, preserving all other provenance.
        result["field_provenance"]["assignments/" + change.target] = change.provenance.model_dump(mode="json")
        # Existing scenario overrides still intentionally take precedence when selected.
    return DesignSpec.model_validate(result)
