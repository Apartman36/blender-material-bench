import copy

import pytest
from conftest import FIXTURE
from pydantic import ValidationError

from blender_material_bench.cli import inputs, main
from blender_material_bench.design.changeset import apply_changeset
from blender_material_bench.design.scenarios import resolve
from blender_material_bench.qa.dimensions import clear_area, evaluate
from blender_material_bench.qa.geometry_fingerprint import assert_preserved, digest
from blender_material_bench.spec.models import (
    ChangeSet,
    DesignSpec,
    GeometrySpec,
    SourceEvidence,
    polygon_check,
)


def test_full_fixture_roundtrip(geometry_data):
    spec = GeometrySpec.model_validate(geometry_data)
    assert spec.model_dump(mode="json") == geometry_data
    assert len(spec.entities) == 8 and len(spec.dimensions) == 1 and len(spec.assumptions) == 1


@pytest.mark.parametrize("unit", ["m", "cm", "feet", "MM", None])
def test_invalid_units(geometry_data, unit):
    geometry_data["units"] = unit
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_invalid_wall_thickness(geometry_data, value):
    next(e for e in geometry_data["entities"] if e["kind"] == "wall")["thickness_mm"] = value
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


def test_zero_length_wall(geometry_data):
    wall = next(e for e in geometry_data["entities"] if e["kind"] == "wall")
    wall["end_mm"] = wall["start_mm"]
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


@pytest.mark.parametrize("mutation", ["missing_wall", "zero_height", "duplicate_id", "bad_representation"])
def test_invalid_opening(geometry_data, mutation):
    opening = geometry_data["openings"][0]
    if mutation == "missing_wall":
        opening["wall_ids"] = ["missing"]
    if mutation == "zero_height":
        opening["size_mm"][2] = 0
    if mutation == "duplicate_id":
        opening["id"] = geometry_data["entities"][0]["id"]
    if mutation == "bad_representation":
        opening["representation_ids"] = ["missing"]
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


@pytest.mark.parametrize("id", ["invalid id", "../bad", "", "a/b"])
def test_semantic_ids(geometry_data, id):
    geometry_data["entities"][0]["id"] = id
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


def test_provenance_preserved_and_truth_separate(geometry_data):
    spec = GeometrySpec.model_validate(geometry_data)
    sofa = next(e for e in spec.entities if e.id == "sofa")
    assert sofa.provenance.status == "ASSUMED"
    dim = next(d for d in spec.dimensions if d.id == "dim.room.width")
    assert dim.provenance.status == "SOURCE_TRUTH"
    assert not dim.provenance.assumption


def test_false_truth_rejected(geometry_data):
    evidence = copy.deepcopy(geometry_data["dimensions"][0]["provenance"])
    evidence["assumption"] = True
    with pytest.raises(ValidationError):
        SourceEvidence.model_validate(evidence)


def test_invalid_provenance_field_path(geometry_data):
    geometry_data["field_provenance"]["missing"] = geometry_data["provenance"]
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


@pytest.mark.parametrize(
    "points", [[(0, 0), (1, 0), (0, 0)], [(0, 0), (1, 1), (2, 2)], [(0, 0), (3, 0), (0, 2), (3, 3)]]
)
def test_invalid_polygon(points):
    with pytest.raises(ValueError):
        polygon_check(points)


def test_unknown_fields_rejected(geometry_data):
    geometry_data["bpy_code"] = "arbitrary_code"
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


def test_design_validation_and_unknown_material(design_data):
    assert len(DesignSpec.model_validate(design_data).scenarios) == 3
    design_data["assignments"]["wall"] = "nonexistent"
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(design_data)


def test_scenario_role_typo_rejected(design_data):
    design_data["scenarios"][0]["overrides"]["typo.role"] = "MAT_WINDOW_GLASS"
    with pytest.raises(ValidationError):
        DesignSpec.model_validate(design_data)


def changeset(design_data, **kwargs):
    item = dict(
        target="furniture",
        property="material",
        value="MAT_SOFA_DEEP_TEAL",
        provenance=copy.deepcopy(design_data["provenance"]),
    )
    item.update(kwargs)
    item["provenance"]["status"] = "MANUAL_OVERRIDE"
    return ChangeSet(schema_version="1.0", project_id="example_room", changes=[item])


def test_changeset_isolated_and_provenance(design_data):
    design = DesignSpec.model_validate(design_data)
    before = design.model_dump()
    changed = apply_changeset(design, changeset(design_data))
    assert design.model_dump() == before
    assert changed.assignments["furniture"] == "MAT_SOFA_DEEP_TEAL"
    assert changed.field_provenance["assignments/furniture"].status == "MANUAL_OVERRIDE"


def test_furniture_feedback_does_not_change_other_roles(geometry_data, design_data):
    design = DesignSpec.model_validate(design_data)
    changed = apply_changeset(design, changeset(design_data))
    affected = {
        e["id"]
        for e in geometry_data["entities"]
        if changed.assignments[e["role"]] != design.assignments[e["role"]]
    }
    assert affected == {"sofa"}
    assert changed.assignments["wall"] == design.assignments["wall"]
    assert changed.assignments["floor"] == design.assignments["floor"]


@pytest.mark.parametrize("kwargs", [{"target": "missing"}, {"value": "missing"}])
def test_changeset_rejects_unknown(design_data, kwargs):
    with pytest.raises(ValueError):
        apply_changeset(DesignSpec.model_validate(design_data), changeset(design_data, **kwargs))


def test_changeset_wrong_project(design_data):
    change = changeset(design_data)
    change.project_id = "different"
    with pytest.raises(ValueError):
        apply_changeset(DesignSpec.model_validate(design_data), change)


def test_scenario_override_composition(design_data):
    original = copy.deepcopy(design_data)
    result = resolve(design_data, ["deep_teal_walnut", "terracotta_stone"])
    assert result["wall"] == "MAT_WALL_SAGE_CLAY"
    assert result["floor"] == "MAT_FLOOR_LIMESTONE"
    assert result["furniture"] == "MAT_SOFA_TERRACOTTA"
    assert design_data == original
    with pytest.raises(ValueError):
        resolve(design_data, ["typo"])


def test_fingerprint_determinism_and_mutation():
    assert digest({"b": 2, "a": 1}) == digest({"a": 1, "b": 2})
    before = {"sofa": {"bounds_mm": [[0, 0, 0], [1, 2, 3]]}}
    assert assert_preserved(before, copy.deepcopy(before)) == digest(before)
    after = copy.deepcopy(before)
    after["sofa"]["bounds_mm"][0][0] = 1
    with pytest.raises(ValueError):
        assert_preserved(before, after)
    with pytest.raises(ValueError):
        assert_preserved(before, {})


def test_area_union_not_double_counted():
    assert (
        clear_area([(0, 0), (2000, 0), (2000, 1000), (0, 1000)], [(0, 0, 1000, 1000), (500, 0, 1500, 1000)])
        == 0.5
    )


def test_concave_room_area():
    assert clear_area([(0, 0), (2000, 0), (2000, 1000), (1000, 1000), (1000, 2000), (0, 2000)], []) == 3


def test_synthetic_room_dimension_qa(geometry_data):
    objects = {
        "wall_south": {"bounds_mm": [[0, -200, 0], [5000, 0, 2800]]},
        "wall_north": {"bounds_mm": [[0, 4000, 0], [5000, 4200, 2800]]},
        "wall_west": {"bounds_mm": [[-200, -200, 0], [0, 4200, 2800]]},
        "wall_east": {"bounds_mm": [[5000, -200, 0], [5200, 4200, 2800]]},
        "floor": {"bounds_mm": [[0, 0, -100], [5000, 4000, 0]]},
        "ceiling": {"bounds_mm": [[0, 0, 2800], [5000, 4000, 2900]]},
        "window_pane": {"bounds_mm": [[1620, 4090, 920], [3380, 4110, 2180]]},
        "sofa": {"bounds_mm": [[600, 1600, 0], [1400, 3400, 800]]},
    }
    report = evaluate(geometry_data, objects)
    assert report["passed"]
    assert report["areas_m2"]["main"] == pytest.approx(20.0, abs=0.000001)
    objects["sofa"]["bounds_mm"][0][0] += 50
    assert not evaluate(geometry_data, objects)["passed"]


def test_project_resolves_relative_paths():
    project, geometry, design, baseline, output = inputs(FIXTURE / "project.yaml")
    assert project.project_id == geometry.project_id == design.project_id == "example_room"
    assert baseline is None and output.name == "example_room"


def test_cli_validate_and_invalid_input(tmp_path):
    assert main(["validate-spec", str(FIXTURE / "project.yaml")]) == 0
    invalid = tmp_path / "invalid.json"
    invalid.write_text('{"schema_version":"no"}', encoding="utf-8")
    assert main(["validate-spec", str(invalid), "--kind", "geometry"]) == 1


def test_blender_configuration_override(monkeypatch, tmp_path):
    from blender_material_bench.config import blender_executable

    monkeypatch.setenv("BLENDER_EXECUTABLE", str(tmp_path / "missing.exe"))
    with pytest.raises(FileNotFoundError):
        blender_executable()
