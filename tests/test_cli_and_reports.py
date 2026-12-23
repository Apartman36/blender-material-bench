"""Deterministic non-Blender tests for CLI, models, QA, reports, and mocked Blender helpers."""

from __future__ import annotations

import copy
import json
import struct
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FIXTURE, ROOT
from PIL import Image
from pydantic import ValidationError

from blender_material_bench.cli import inputs, main
from blender_material_bench.qa.dimensions import evaluate
from blender_material_bench.qa.reports import comparison, review_pack
from blender_material_bench.spec.models import (
    DesignSpec,
    GeometrySpec,
    Light,
    SurfaceBand,
    polygon_check,
)
from blender_material_bench.spec.validation import export_schemas, load


def test_models_reject_negative_field_provenance_index(geometry_data):
    geometry_data["entities"][6]["field_provenance"]["size_mm/-1"] = copy.deepcopy(
        geometry_data["provenance"]
    )
    with pytest.raises(ValidationError):
        GeometrySpec.model_validate(geometry_data)


def test_light_rejects_zero_aiming_direction():
    with pytest.raises(ValidationError, match="nonzero aiming direction"):
        Light(
            id="LIGHT_BAD",
            position_mm=(1000, 1000, 2500),
            target_mm=(1000, 1000, 2500),
            power_w=100,
            size_mm=500,
        )


def test_design_rejects_duplicate_surface_band_id_and_role(design_data):
    band = SurfaceBand(
        id="band_1",
        role="wall",
        material_role="floor",
        min_mm=(0, 0, 800),
        max_mm=(1000, 100, 1400),
        provenance=design_data["provenance"],
    ).model_dump(mode="json")

    dup_id = copy.deepcopy(design_data)
    dup_id["surface_bands"] = [band, copy.deepcopy(band)]
    with pytest.raises(ValidationError, match="Duplicate surface band ID"):
        DesignSpec.model_validate(dup_id)

    dup_role = copy.deepcopy(design_data)
    second = copy.deepcopy(band)
    second["id"] = "band_2"
    dup_role["surface_bands"] = [band, second]
    with pytest.raises(ValidationError, match="Duplicate surface band host role"):
        DesignSpec.model_validate(dup_role)


def test_polygon_check_handles_lists_and_short_polygons():
    polygon_check([[0, 0], [100, 0], [100, 100], [0, 100]])
    with pytest.raises(ValueError, match="at least 3 vertices"):
        polygon_check([[0, 0], [100, 0]])


def test_validation_load_handles_bad_yaml_and_unknown_kind(tmp_path):
    bad = tmp_path / "broken.yaml"
    bad.write_text("a: [1, 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid YAML/JSON"):
        load(bad)
    assert main(["validate-spec", str(bad)]) == 1

    valid = ROOT / "examples/catalog_sample.json"
    with pytest.raises(ValueError, match="Unknown spec kind"):
        load(valid, kind="bogus")
    assert main(["validate-spec", str(valid)]) == 0
    assert main(["validate-spec", str(valid), "--kind", "catalog"]) == 0


def test_export_schemas_emits_all_five_schemas(tmp_path):
    assert main(["schemas", str(tmp_path)]) == 0
    expected = {
        "project-1.0.schema.json",
        "geometry-1.0.schema.json",
        "design-1.0.schema.json",
        "changeset-1.0.schema.json",
        "catalog-1.0.schema.json",
    }
    produced = {p.name for p in tmp_path.glob("*.json")}
    assert produced == expected
    for name in expected:
        schema = json.loads((tmp_path / name).read_text(encoding="utf-8"))
        assert "properties" in schema
    export_schemas(tmp_path / "again")
    assert len(list((tmp_path / "again").glob("*.json"))) == 5


def test_inputs_rejects_unknown_default_scenario(tmp_path, geometry_data, design_data):
    (tmp_path / "geometry.json").write_text(json.dumps(geometry_data), encoding="utf-8")
    (tmp_path / "design.json").write_text(json.dumps(design_data), encoding="utf-8")
    project = {
        "schema_version": "1.0",
        "project_id": "example_room",
        "geometry": "geometry.json",
        "design": "design.json",
        "default_scenario": "nonexistent_scenario",
    }
    project_path = tmp_path / "project.yaml"
    project_path.write_text(json.dumps(project), encoding="utf-8")
    with pytest.raises(ValueError, match="Unknown default_scenario"):
        inputs(project_path)
    assert main(["validate-spec", str(project_path)]) == 1


def test_cli_apply_changes_subcommand(tmp_path, design_data):
    cs = {
        "schema_version": "1.0",
        "project_id": "example_room",
        "changes": [
            {
                "target": "furniture",
                "property": "material",
                "value": "MAT_SOFA_DEEP_TEAL",
                "provenance": {
                    **design_data["provenance"],
                    "status": "MANUAL_OVERRIDE",
                    "assumption": False,
                },
            }
        ],
    }
    cs_path = tmp_path / "change.json"
    cs_path.write_text(json.dumps(cs), encoding="utf-8")
    out_path = tmp_path / "updated_design.json"
    rc = main(["apply-changes", str(FIXTURE / "design_spec.json"), str(cs_path), "--output", str(out_path)])
    assert rc == 0
    updated = DesignSpec.model_validate(json.loads(out_path.read_text(encoding="utf-8")))
    assert updated.assignments["furniture"] == "MAT_SOFA_DEEP_TEAL"


def test_cli_run_mocked_blender_isolation_and_error_handling(monkeypatch, tmp_path):
    captured = {}

    def fake_run(cmd, stdout, stderr, env, timeout):
        captured["cmd"] = cmd
        captured["env"] = env
        captured["timeout"] = timeout
        job_path = Path(cmd[-1])
        job = json.loads(job_path.read_text(encoding="utf-8"))
        Path(job["worker_report"]).write_text(
            json.dumps(
                {
                    "passed": True,
                    "mesh_count": 8,
                    "geometry_fingerprint": "abc123def456",
                    "qa": {"pass_count": 3, "fail_count": 0, "areas_m2": {"main": 20.0}},
                    "output_paths": {"scene": str(tmp_path / "scene/apartment.blend")},
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("blender_material_bench.cli.blender_executable", lambda _v=None: "/fake/blender")
    monkeypatch.setattr("blender_material_bench.cli.subprocess.run", fake_run)

    out_dir = tmp_path / "out"
    rc = main(["build", str(FIXTURE / "project.yaml"), "--output", str(out_dir), "--timeout", "120"])
    assert rc == 0
    assert captured["cmd"][0] == "/fake/blender"
    assert "--factory-startup" in captured["cmd"]
    assert "--python-exit-code" in captured["cmd"]
    assert captured["timeout"] == 120
    assert captured["env"]["PYTHONDONTWRITEBYTECODE"] == "1"
    for key in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_DATAFILES"):
        assert Path(captured["env"][key]).is_dir()

    # Non-positive timeout fails before invoking Blender.
    assert main(["build", str(FIXTURE / "project.yaml"), "--output", str(out_dir), "--timeout", "0"]) == 1

    # Malformed worker report fails cleanly and records error in manifest.
    def bad_worker(cmd, stdout, stderr, env, timeout):
        job = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
        Path(job["worker_report"]).write_text("{not-json", encoding="utf-8")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("blender_material_bench.cli.subprocess.run", bad_worker)
    assert main(["build", str(FIXTURE / "project.yaml"), "--output", str(out_dir)]) == 1

    # Subprocess timeout fails cleanly with exit code 1.
    def timeout_worker(cmd, stdout, stderr, env, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr("blender_material_bench.cli.subprocess.run", timeout_worker)
    assert main(["build", str(FIXTURE / "project.yaml"), "--output", str(out_dir)]) == 1


def test_cli_all_scenarios_rejects_empty_scenarios(tmp_path, geometry_data, design_data):
    design_data["scenarios"] = []
    (tmp_path / "geometry.json").write_text(json.dumps(geometry_data), encoding="utf-8")
    (tmp_path / "design.json").write_text(json.dumps(design_data), encoding="utf-8")
    project = {
        "schema_version": "1.0",
        "project_id": "example_room",
        "geometry": "geometry.json",
        "design": "design.json",
    }
    project_path = tmp_path / "project.yaml"
    project_path.write_text(json.dumps(project), encoding="utf-8")
    assert main(["render", str(project_path), "--all-scenarios", "--output", str(tmp_path / "out")]) == 1


def test_dimensions_wall_self_collision_and_optional_shell_bounds(geometry_data):
    geometry_data["entities"][0]["collision_check"] = True  # wall_south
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
    baseline = {"objects": copy.deepcopy(objects), "tolerance_mm": 0.5}
    qa = evaluate(geometry_data, objects, baseline=baseline)
    assert qa["passed"]
    assert qa["collisions"] == []


def test_reports_empty_baseline_degenerate_span_and_html_escaping(tmp_path):
    project, geometry, _design, _baseline, _output = inputs(FIXTURE / "project.yaml")

    # Empty baseline must not crash with IndexError/ValueError.
    rows, png = comparison(geometry, {"objects": {}, "tolerance_mm": 0.5}, {}, tmp_path / "empty_qa")
    assert rows == [] and png.is_file()

    # Zero-span baseline bounds must not crash with ZeroDivisionError.
    degenerate = {
        "objects": {"sofa": {"bounds_mm": [[100, 100, 0], [100, 100, 800]]}},
        "tolerance_mm": 0.5,
    }
    rows, png = comparison(geometry, degenerate, degenerate["objects"], tmp_path / "deg_qa")
    assert len(rows) == 1 and rows[0]["passed"] and png.is_file()

    # review_pack escapes HTML in geometry_fingerprint and action and works with --output.
    out_dir = tmp_path / "run_out"
    run_dir = out_dir / "reports" / "20261223T000000_deadbeef"
    run_dir.mkdir(parents=True)
    render_dir = out_dir / "renders" / "warm_neutral"
    render_dir.mkdir(parents=True)
    Image.new("RGB", (64, 48), (120, 140, 160)).save(render_dir / "CAM_INTERIOR.png")
    manifest = {
        "passed": True,
        "action": "<script>alert(1)</script>",
        "mesh_count": 8,
        "geometry_fingerprint": "<img src=x onerror=alert(1)>",
        "blender_duration_s": 1.25,
        "render_duration_s": 0.5,
        "warnings": ["<b>warn</b>"],
        "qa": {"pass_count": 2, "fail_count": 0, "areas_m2": {"main": 20.0}},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    html_path = review_pack(project, geometry, None, out_dir)
    content = html_path.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in content
    assert "<img src=x onerror=alert(1)>" not in content
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in content
    assert (out_dir / "reports/review_pack/scenario_comparison.png").is_file()

    assert main(["review-pack", str(FIXTURE / "project.yaml"), "--output", str(out_dir)]) == 0


def test_blender_materials_linear_and_band_mix_node_mock(monkeypatch):
    fake_bpy = types.ModuleType("bpy")
    monkeypatch.setitem(sys.modules, "bpy", fake_bpy)
    sys.modules.pop("blender_material_bench.blender.materials", None)
    from blender_material_bench.blender import materials as mat_mod

    assert mat_mod.linear("000000") == (0.0, 0.0, 0.0, 1)
    assert mat_mod.linear("FFFFFF") == pytest.approx((1.0, 1.0, 1.0, 1))
    # Low-end sRGB linear segment (channel <= 0.04045)
    assert mat_mod.linear("050505")[0] == pytest.approx((5 / 255) / 12.92)

    class FakeSocket:
        def __init__(self, name, stype="VALUE", default=None):
            self.name = name
            self.type = stype
            self.default_value = default
            self.is_linked = False
            self.links = []

    class FakeNode:
        def __init__(self, idname):
            self.idname = idname
            self.data_type = None
            self.operation = None
            if idname == "ShaderNodeMix":
                self.inputs = [
                    FakeSocket("Factor", "VALUE"),
                    FakeSocket("A", "VALUE"),
                    FakeSocket("B", "VALUE"),
                    FakeSocket("A", "RGBA"),
                    FakeSocket("B", "RGBA"),
                ]
                self.outputs = [FakeSocket("Result", "VALUE"), FakeSocket("Result", "RGBA")]
            elif idname == "ShaderNodeSeparateXYZ":
                self.inputs = [FakeSocket("Vector")]
                self.outputs = [FakeSocket("X"), FakeSocket("Y"), FakeSocket("Z")]
            elif idname == "ShaderNodeNewGeometry":
                self.inputs = []
                self.outputs = {"Position": FakeSocket("Position")}
            else:
                self.inputs = [FakeSocket("0"), FakeSocket("1"), FakeSocket("2")]
                self.outputs = [FakeSocket("Out")]

    class FakeNodes(list):
        def get(self, name):
            return next((n for n in self if getattr(n, "name", None) == name), None)

        def new(self, idname):
            node = FakeNode(idname)
            self.append(node)
            return node

    class FakeLinks:
        def __init__(self):
            self.pairs = []

        def new(self, a, b):
            self.pairs.append((a, b))

    bsdf = SimpleNamespace(
        name="Principled BSDF",
        inputs={"Base Color": FakeSocket("Base Color", "RGBA", (0.2, 0.3, 0.4, 1.0))},
    )
    nt = SimpleNamespace(nodes=FakeNodes([bsdf]), links=FakeLinks())
    base_mat = SimpleNamespace(diffuse_color=(0.8, 0.8, 0.8, 1.0))
    copied_mat = SimpleNamespace(name="", node_tree=nt, diffuse_color=None)
    finish_mat = SimpleNamespace(name="MAT_FINISH", copy=lambda: copied_mat)
    band = {"id": "band1", "min_mm": [0, 0, 800], "max_mm": [1000, 200, 1400]}

    out = mat_mod.band_material(base_mat, finish_mat, band)
    assert out.name == "band1_MAT_FINISH"
    mix_nodes = [n for n in nt.nodes if getattr(n, "idname", None) == "ShaderNodeMix"]
    assert len(mix_nodes) == 1 and mix_nodes[0].data_type == "RGBA"


def test_blender_export_glb_validates_container_bounds(monkeypatch, tmp_path):
    def fake_export_gltf(filepath, **_kwargs):
        pass

    fake_bpy = types.ModuleType("bpy")
    fake_bpy.ops = SimpleNamespace(
        object=SimpleNamespace(select_all=lambda **_kw: None),
        export_scene=SimpleNamespace(gltf=fake_export_gltf),
    )
    fake_bpy.data = SimpleNamespace(objects=[])
    monkeypatch.setitem(sys.modules, "bpy", fake_bpy)
    sys.modules.pop("blender_material_bench.blender.export", None)
    from blender_material_bench.blender import export as exp_mod

    short_glb = tmp_path / "short.glb"
    short_glb.write_bytes(b"glTF\x02\x00")
    with pytest.raises(ValueError, match="truncated"):
        exp_mod.export_glb(short_glb)

    bad_chunk = tmp_path / "bad_chunk.glb"
    header = struct.pack("<4sII", b"glTF", 2, 24)
    chunk = struct.pack("<II", 9999, 0x4E4F534A) + b"{}  "
    bad_chunk.write_bytes(header + chunk)
    with pytest.raises(ValueError, match="chunk length"):
        exp_mod.export_glb(bad_chunk)
