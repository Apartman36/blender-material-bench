"""Opt-in reliable smoke tests; no expensive render tests."""

import json
import os
import subprocess

import pytest
from conftest import FIXTURE

from blender_material_bench.cli import main
from blender_material_bench.config import blender_executable

pytestmark = [
    pytest.mark.blender,
    pytest.mark.skipif(os.environ.get("RUN_BLENDER_TESTS") != "1", reason="Set RUN_BLENDER_TESTS=1"),
]


def report(output):
    path = max((output / "reports").glob("*/manifest.json"), key=lambda p: p.stat().st_mtime_ns)
    return json.loads(path.read_text(encoding="utf-8"))


def test_blender_executable_smoke():
    result = subprocess.run(
        [
            blender_executable(),
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python-expr",
            'import bpy; print("BPY_OK", bpy.app.version_string)',
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0 and "BPY_OK" in result.stdout


def test_build_rebuild_reopen_and_glb(tmp_path):
    output = tmp_path / "example_room"
    cmd = ["build", str(FIXTURE / "project.yaml"), "--output", str(output)]
    assert main(cmd) == 0
    first = report(output)
    assert main(cmd) == 0
    second = report(output)
    assert first["geometry_fingerprint"] == second["geometry_fingerprint"]
    assert (
        main(
            [
                "qa",
                str(FIXTURE / "project.yaml"),
                "--output",
                str(output),
                "--reopen",
                str(output / "scene/apartment.blend"),
            ]
        )
        == 0
    )
    assert report(output)["geometry_fingerprint"] == first["geometry_fingerprint"]
    assert main(["export-glb", str(FIXTURE / "project.yaml"), "--output", str(output)]) == 0
    result = report(output)
    assert result["glb"]["reimport"]["passed"] and result["glb"]["reimport"]["mesh_count"] == 8


def test_synthetic_room_builds_real_opening_cutout(tmp_path, geometry_data):
    evidence = geometry_data["provenance"]
    spec = dict(
        schema_version="1.0",
        project_id="synthetic_room_smoke",
        units="mm",
        coordinates="X_RIGHT_Y_FORWARD_Z_UP",
        origin_description="Synthetic fixture",
        ceiling_height_mm=2800,
        provenance=evidence,
        entities=[
            dict(
                kind="wall",
                id="wall_north",
                category="wall",
                collection="WALLS",
                role="walls",
                start_mm=[0, 4000],
                end_mm=[5000, 4000],
                thickness_mm=200,
                height_mm=2800,
                provenance=evidence,
            ),
            dict(
                kind="prism",
                id="floor",
                category="floor",
                collection="FLOORS",
                role="floor",
                polygon_mm=[[0, 0], [5000, 0], [5000, 4000], [0, 4000]],
                bottom_mm=-100,
                top_mm=0,
                provenance=evidence,
            ),
        ],
        openings=[
            dict(
                id="opening",
                type="door",
                center_mm=[2500, 4000, 1050],
                size_mm=[900, 220, 2100],
                mode="cut_wall",
                wall_ids=["wall_north"],
                provenance=evidence,
            )
        ],
    )
    path = tmp_path / "geometry.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    assert main(["build", str(path), "--output", str(tmp_path / "out")]) == 0
    result = report(tmp_path / "out")
    assert result["mesh_count"] == 2 and result["passed"]
    snapshot_path = next((tmp_path / "out" / "qa").glob("*_geometry.json"))
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert len(snapshot["wall_north"]["vertices"]) > 8  # Real hole, not metadata alone.


def test_cutout_outside_host_fails(tmp_path, geometry_data):
    geometry_data["openings"][0]["mode"] = "cut_wall"
    geometry_data["openings"][0]["center_mm"] = [50000, 50000, 50000]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(geometry_data), encoding="utf-8")
    assert main(["build", str(path), "--output", str(tmp_path / "failed")]) == 1
    result = report(tmp_path / "failed")
    assert not result["passed"] and "does not remove volume" in result["error"]
