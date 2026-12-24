"""Deterministic unit tests for MEB-v1 evaluator, metrics, freeze, packaging, and results."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

TOOLING = Path(__file__).resolve().parents[1] / "benchmarks/material_edit_v1/tooling"
if str(TOOLING) not in sys.path:
    sys.path.insert(0, str(TOOLING))

import compare_results  # noqa: E402
import evaluate_run  # noqa: E402
import freeze_public  # noqa: E402
import metrics  # noqa: E402
import package_run  # noqa: E402


def _make_material(color, roughness, *, decoy_first=False, color_ramp=False):
    nodes = []
    links = []
    if decoy_first:
        nodes.append(
            {
                "name": "Decoy Principled",
                "type": "ShaderNodeBsdfPrincipled",
                "properties": {},
                "inputs": [
                    {"name": "Base Color", "identifier": "Base Color", "type": "RGBA",
                     "linked": False, "default_value": [0.99, 0.01, 0.01, 1.0]},
                    {"name": "Roughness", "identifier": "Roughness", "type": "VALUE",
                     "linked": False, "default_value": 0.99},
                    {"name": "Metallic", "identifier": "Metallic", "type": "VALUE",
                     "linked": False, "default_value": 1.0},
                ],
            }
        )
    if color_ramp:
        nodes.append(
            {
                "name": "Color Ramp",
                "type": "ShaderNodeValToRGB",
                "properties": {},
                "inputs": [],
                "color_ramp": {
                    "elements": [
                        {"position": 0.1, "color": color},
                        {"position": 0.9, "color": [c * 0.85 for c in color[:3]] + [1.0]},
                    ]
                },
            }
        )
        links.append(
            {
                "from_node": "Color Ramp",
                "from_socket": "Color",
                "to_node": "Principled BSDF",
                "to_socket": "Base Color",
            }
        )
    nodes.append(
        {
            "name": "Principled BSDF",
            "type": "ShaderNodeBsdfPrincipled",
            "properties": {},
            "inputs": [
                {"name": "Base Color", "identifier": "Base Color", "type": "RGBA",
                 "linked": color_ramp, "default_value": [0.0, 0.0, 0.0, 1.0] if color_ramp else color},
                {"name": "Roughness", "identifier": "Roughness", "type": "VALUE",
                 "linked": False, "default_value": roughness},
                {"name": "Metallic", "identifier": "Metallic", "type": "VALUE",
                 "linked": False, "default_value": 0.0},
            ],
        }
    )
    nodes.append(
        {
            "name": "Material Output",
            "type": "ShaderNodeOutputMaterial",
            "properties": {"is_active_output": True},
            "inputs": [],
        }
    )
    links.append(
        {
            "from_node": "Principled BSDF",
            "from_socket": "BSDF",
            "to_node": "Material Output",
            "to_socket": "Surface",
        }
    )
    return {
        "use_nodes": True,
        "blend_method": "DITHERED",
        "principled": {
            "Base Color": {"value": [0.99, 0.01, 0.01, 1.0] if decoy_first else color,
                           "linked": color_ramp},
            "Roughness": {"value": 0.99 if decoy_first else roughness, "linked": False},
            "Metallic": {"value": 1.0 if decoy_first else 0.0, "linked": False},
        },
        "node_tree": {"nodes": nodes, "links": links},
    }


def _scene_snapshot(mat_color=(0.6, 0.6, 0.6, 1.0), roughness=0.8):
    mesh = {
        "vertices": [[0.0, 0.0, 0.0]],
        "edges": [],
        "faces": [[0]],
        "uv_layers": {"UVMap": [[0.0, 0.0]]},
        "polygon_material_indices": [0],
        "bounds_world": [[0, 0, 0], [1, 1, 1]],
    }
    return {
        "schema_version": "MEB-scene-snapshot-1",
        "blender_version": "5.2.1 LTS",
        "geometry_fingerprint": "fp-deterministic-123",
        "objects": {
            "target": {
                "type": "MESH",
                "matrix_world": [[1.0, 0, 0, 0]],
                "matrix_local": [[1.0, 0, 0, 0]],
                "location": [0, 0, 0],
                "rotation_euler": [0, 0, 0],
                "rotation_quaternion": [1, 0, 0, 0],
                "rotation_mode": "XYZ",
                "scale": [1, 1, 1],
                "parent": None,
                "collections": ["ROOM"],
                "modifiers": [],
                "semantic_id": "target",
                "role": "target",
                "category": "furniture",
                "hide_render": False,
                "hide_viewport": False,
                "materials": ["shared"],
                "mesh": copy.deepcopy(mesh),
            }
        },
        "materials": {"shared": _make_material(list(mat_color), roughness)},
        "images": {},
        "cameras": {"CAM": {"lens": 35.0}},
        "lights": {"LIGHT": {"energy": 100}},
        "scene": {
            "camera": "CAM",
            "collections": {},
            "frame_current": 1,
            "frame_subframe": 0.0,
            "geometry_fingerprint_property": "fp-deterministic-123",
            "name": "Scene",
            "render": {"engine": "CYCLES", "exposure": -0.8},
            "sequence_editor_present": False,
            "sequence_strip_names": [],
            "use_nodes": False,
            "view_layer_collections": {},
            "world": {"strength": 1.0},
        },
    }


def test_material_content_tolerates_roundoff_jitter():
    baseline = _scene_snapshot([0.5, 0.5, 0.5, 1.0], 0.6)
    jittered = _scene_snapshot([0.5 + 1e-8, 0.5 - 1e-8, 0.5, 1.0], 0.6 + 1e-8)
    assert metrics.changed_material_slots(baseline, jittered, tolerance=1e-6) == set()

    edited = _scene_snapshot([0.51, 0.5, 0.5, 1.0], 0.6)
    assert metrics.changed_material_slots(baseline, edited, tolerance=1e-6) == {("target", 0)}


def test_parameter_metrics_ignores_disconnected_decoy_and_reads_color_ramp():
    cand = _scene_snapshot()
    cand["materials"]["shared"] = _make_material(
        [0.2, 0.3, 0.4, 1.0], 0.4, decoy_first=True, color_ramp=True
    )
    truth = {
        "targets": [
            {
                "id": "t1",
                "objects": ["target"],
                "slot": 0,
                "parameters": {"base_color_linear": [0.2, 0.3, 0.4], "roughness": 0.4, "metallic": 0.0},
            }
        ]
    }
    res = metrics.parameter_metrics(cand, truth)
    assert res["quality"] == pytest.approx(1.0, abs=1e-6)
    assert res["details"][0]["errors"]["color_source"] == "direct_color_ramp"


def test_parameter_metrics_rejects_bad_tolerance_and_negative_slot():
    cand = _scene_snapshot([0.2, 0.3, 0.4, 1.0], 0.4)
    bad_tol = {
        "targets": [
            {
                "id": "t1",
                "objects": ["target"],
                "slot": 0,
                "parameters": {"base_color_linear": [0.2, 0.3, 0.4]},
                "tolerance": {"delta_e_2000": 0},
            }
        ]
    }
    with pytest.raises(ValueError, match="Invalid delta_e_2000 tolerance"):
        metrics.parameter_metrics(cand, bad_tol)

    neg_slot = {
        "targets": [
            {
                "id": "t1",
                "objects": ["target"],
                "slot": -1,
                "parameters": {"base_color_linear": [0.2, 0.3, 0.4]},
            }
        ]
    }
    res = metrics.parameter_metrics(cand, neg_slot)
    assert res["details"][0]["status"] == "non_comparable"


def test_linear_rgb_to_lab_validation_and_tiny_mask_ssim(tmp_path):
    with pytest.raises(ValueError):
        metrics.linear_rgb_to_lab((0.5, 0.5))
    with pytest.raises(ValueError):
        metrics.linear_rgb_to_lab((float("nan"), 0.5, 0.5))

    ref = tmp_path / "ref.png"
    cand = tmp_path / "cand.png"
    tiny_mask = tmp_path / "tiny.png"
    empty_mask = tmp_path / "empty.png"
    Image.new("RGB", (8, 8), (80, 120, 160)).save(ref)
    Image.new("RGB", (8, 8), (80, 120, 160)).save(cand)
    mask = Image.new("L", (8, 8), 0)
    mask.putpixel((0, 0), 255)
    mask.putpixel((1, 0), 255)
    mask.save(tiny_mask)
    Image.new("L", (8, 8), 0).save(empty_mask)

    res = metrics.image_metrics(ref, cand, {"tiny": tiny_mask})
    assert res["regions"]["tiny"]["pixels"] == 2
    assert res["regions"]["tiny"]["mae"] == 0.0
    assert res["regions"]["tiny"]["ssim_8x8"] == pytest.approx(1.0)

    with pytest.raises(ValueError, match="no scored pixels"):
        metrics.image_metrics(ref, cand, {"empty": empty_mask})


def test_self_correction_and_incomplete_score_components():
    m_low = {"whole": {"mae": 0.15, "rmse": 0.15, "ssim_8x8": 0.6}}
    m_high = {"whole": {"mae": 0.001, "rmse": 0.001, "ssim_8x8": 0.999}}
    assert metrics.self_correction_metrics(m_low, m_high)["status"] == "improved"
    assert metrics.self_correction_metrics(m_high, m_low)["status"] == "worse"
    assert metrics.self_correction_metrics(m_high, m_high)["quality"] == 1.0
    assert metrics.self_correction_metrics(m_low, m_low)["quality"] == 0.5

    score = metrics.score_components(
        geometry={"hard_fail": False},
        targeting={"f1": 1.0},
        parameters={"quality": None},
        render=m_high,
        hygiene={"quality": 1.0},
        correction=None,
    )
    assert score["score_incomplete"] is True
    assert score["points_available"] == 65


def test_validate_run_manifest_rejects_booleans_and_nan():
    base = {
        "schema_version": "1.0",
        "benchmark_version": "MEB-v1.0.0",
        "run_id": "run-01",
        "render_count": 2,
        "human_interventions": 0,
        "model_name": "m",
        "model_provider": "p",
        "agent_environment": "env",
        "blender_invocation_count": 2,
        "scene_save_count": 2,
        "start_time": "2026-12-23T00:00:00Z",
        "end_time": "2026-12-23T00:01:00Z",
        "wall_clock_seconds": 60.0,
    }
    assert evaluate_run.validate_run_manifest(base, "run-01") == []

    for key, bad_val in (
        ("human_interventions", False),
        ("blender_invocation_count", True),
        ("scene_save_count", False),
        ("wall_clock_seconds", True),
        ("wall_clock_seconds", float("nan")),
        ("wall_clock_seconds", float("inf")),
        ("start_time", 12345),
    ):
        broken = {**base, key: bad_val}
        issues = evaluate_run.validate_run_manifest(broken, "run-01")
        assert issues, f"Expected rejection for {key}={bad_val!r}"


def _build_full_synthetic_benchmark(tmp_path):
    root = tmp_path / "meb"
    public = root / "public"
    private = root / "private"
    masks_dir = private / "masks"
    public.mkdir(parents=True)
    masks_dir.mkdir(parents=True)

    (public / "baseline.blend").write_bytes(b"synthetic baseline bytes")
    Image.new("RGB", (16, 16), (60, 90, 120)).save(public / "reference.png")
    (public / "task.md").write_text("Edit materials only.\n", encoding="utf-8")
    (public / "README.md").write_text("Contestant package.\n", encoding="utf-8")
    (public / "render_scored.py").write_text("# neutral helper\n", encoding="utf-8")
    (public / "manifest.json").write_text(
        (TOOLING.parent / "public/manifest.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    Image.new("RGB", (16, 16), (150, 150, 150)).save(private / "baseline_preview.png")
    Image.new("L", (16, 16), 255).save(masks_dir / "t1.png")

    baseline_snap = _scene_snapshot([0.6, 0.6, 0.6, 1.0], 0.8)
    target_snap = copy.deepcopy(baseline_snap)
    target_snap["materials"]["MEB_TARGET_t1"] = _make_material([0.2, 0.3, 0.4, 1.0], 0.4)
    target_snap["objects"]["target"]["materials"] = ["MEB_TARGET_t1"]
    (private / "baseline_snapshot.json").write_text(json.dumps(baseline_snap), encoding="utf-8")
    (private / "target_snapshot.json").write_text(json.dumps(target_snap), encoding="utf-8")

    truth = {
        "benchmark_version": "MEB-v1.0.0",
        "baseline_geometry_fingerprint": "fp-deterministic-123",
        "baseline_blend_sha256": package_run.sha256_file(public / "baseline.blend"),
        "reference_sha256": package_run.sha256_file(public / "reference.png"),
        "targets": [
            {
                "id": "t1",
                "objects": ["target"],
                "slot": 0,
                "base_color_srgb": "#4A6680",
                "parameters": {"base_color_linear": [0.2, 0.3, 0.4], "roughness": 0.4, "metallic": 0.0},
            }
        ],
    }
    (private / "ground_truth.json").write_text(json.dumps(truth), encoding="utf-8")
    return root, baseline_snap, target_snap


def test_freeze_public_lifecycle_and_leakage_rejection(tmp_path):
    root, _, _ = _build_full_synthetic_benchmark(tmp_path)
    frozen = freeze_public.freeze(root)
    assert frozen["audit"]["passed"] is True
    assert (root / "public/SHA256SUMS.txt").is_file()
    assert (root / "private/evaluator_config.json").is_file()

    # Re-freezing is forbidden.
    with pytest.raises(FileExistsError):
        freeze_public.freeze(root)

    # Leaking a hidden target color string (without '#') fails audit even under python -O.
    (root / "public/task.md").write_text("Hint: use 4a6680 color.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="hidden target color"):
        freeze_public.audit(root)


def test_evaluate_run_end_to_end_and_corrupt_image_contract_failure(monkeypatch, tmp_path):
    root, baseline_snap, target_snap = _build_full_synthetic_benchmark(tmp_path)
    freeze_public.freeze(root)
    run_dir = package_run.prepare_run(root, "run-good")
    outputs = run_dir / "outputs"
    (outputs / "iteration_01.blend").write_bytes(b"iter1")
    (outputs / "final.blend").write_bytes(b"final")
    Image.new("RGB", (16, 16), (150, 150, 150)).save(outputs / "iteration_01.png")
    Image.new("RGB", (16, 16), (60, 90, 120)).save(outputs / "iteration_02.png")
    (outputs / "run_report.md").write_text("# Report\n", encoding="utf-8")
    manifest = json.loads((outputs / "run_manifest.json").read_text(encoding="utf-8"))
    manifest.update(
        model_name="TestModel|v1",
        model_provider="Synthetic",
        agent_environment="pytest",
        human_interventions=0,
        render_count=2,
        blender_invocation_count=2,
        scene_save_count=2,
        start_time="2026-12-23T00:00:00Z",
        end_time="2026-12-23T00:00:05Z",
        wall_clock_seconds=5.0,
    )
    (outputs / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def fake_probe(_blender, scene_path, snapshot, log, render=None, manifest=None):
        is_first = scene_path.name == "iteration_01.blend"
        snap = copy.deepcopy(baseline_snap if is_first else target_snap)
        snap["_probe_seconds"] = 0.25
        snapshot.write_text(json.dumps(snap), encoding="utf-8")
        log.write_text("ok\n", encoding="utf-8")
        if render is not None:
            color = (150, 150, 150) if is_first else (60, 90, 120)
            Image.new("RGB", (16, 16), color).save(render)
        return snap

    monkeypatch.setattr(evaluate_run, "probe", fake_probe)
    result_path = evaluate_run.evaluate_run(root, "run-good", Path("/fake/blender"))
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["status"] == "EVALUATED"
    assert result["score"]["score_percent"] > 99.9
    assert (result_path.parent / "contact_sheet.png").is_file()
    assert (result_path.parent / "review.md").is_file()

    # Duplicate evaluation must refuse to overwrite.
    with pytest.raises(FileExistsError):
        evaluate_run.evaluate_run(root, "run-good", Path("/fake/blender"))

    # Wrong-dimension submitted PNG records FAILED_CONTRACT instead of crashing.
    run_bad = package_run.prepare_run(root, "run-bad-png")
    out_bad = run_bad / "outputs"
    (out_bad / "iteration_01.blend").write_bytes(b"iter1")
    (out_bad / "final.blend").write_bytes(b"final")
    Image.new("RGB", (8, 8), (150, 150, 150)).save(out_bad / "iteration_01.png")
    Image.new("RGB", (16, 16), (60, 90, 120)).save(out_bad / "iteration_02.png")
    (out_bad / "run_report.md").write_text("# Report\n", encoding="utf-8")
    bad_manifest = json.loads((out_bad / "run_manifest.json").read_text(encoding="utf-8"))
    bad_manifest.update({k: v for k, v in manifest.items() if k not in ("run_id", "input_sha256")})
    (out_bad / "run_manifest.json").write_text(json.dumps(bad_manifest), encoding="utf-8")

    bad_result_path = evaluate_run.evaluate_run(root, "run-bad-png", Path("/fake/blender"))
    bad_result = json.loads(bad_result_path.read_text(encoding="utf-8"))
    assert bad_result["status"] == "FAILED_CONTRACT"
    assert any("iteration_01.png failed integrity check" in msg for msg in bad_result["contract_issues"])

    # compare_results sorts EVALUATED first, escapes pipes, and uses ASCII dashes.
    summary_rows = compare_results.rows(root / "results")
    assert [r["run_id"] for r in summary_rows] == ["run-good", "run-bad-png"]
    md = compare_results.markdown(summary_rows)
    assert "TestModel\\|v1" in md
    assert "\u2014" not in md


def test_probe_isolates_blender_environment(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, capture_output, text, env, timeout):
        seen["cmd"] = cmd
        seen["env"] = dict(env)
        snap_path = Path(cmd[cmd.index("--snapshot") + 1])
        snap_path.parent.mkdir(parents=True, exist_ok=True)
        snap_path.write_text(json.dumps({"ok": True}), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="MEB_PROBE_OK\n", stderr="")

    monkeypatch.setattr(evaluate_run.subprocess, "run", fake_run)
    snap = evaluate_run.probe(
        Path("/fake/blender"),
        tmp_path / "scene.blend",
        tmp_path / "out/snap.json",
        tmp_path / "logs/probe.log",
    )
    assert snap["ok"] is True
    assert (tmp_path / "logs/probe.log").is_file()
    assert seen["env"]["PYTHONDONTWRITEBYTECODE"] == "1"
    assert "BLENDER_USER_CONFIG" in seen["env"]
    assert "BLENDER_USER_SCRIPTS" in seen["env"]
    assert "BLENDER_USER_DATAFILES" in seen["env"]


def test_package_run_windows_reserved_names_and_resolve_blender(tmp_path):
    for name in ("CON", "nul", "COM1", "LPT9"):
        with pytest.raises(ValueError, match="reserved Windows"):
            package_run.validate_run_id(name)

    with pytest.raises(FileNotFoundError):
        evaluate_run.resolve_blender_executable(tmp_path / "does_not_exist_blender")
