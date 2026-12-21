"""Fast synthetic checks for the private MEB-v1 evaluator; no Blender rendering."""

import copy
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

TOOLING = Path(__file__).resolve().parents[1] / "benchmarks/material_edit_v1/tooling"
sys.path.insert(0, str(TOOLING))

from evaluate_run import evaluate_case, validate_run_manifest  # noqa: E402
from metrics import (changed_material_slots, delta_e_2000, geometry_metrics, hygiene_metrics,  # noqa: E402
                     image_metrics, linear_rgb_to_lab, parameter_metrics, targeting_metrics)
from package_run import (prepare_run, sha256_file, validate_public_manifest, validate_run_id,  # noqa: E402
                         verify_public_package)


def material(color, roughness):
    sockets = {"Base Color": {"value": color, "linked": False},
               "Roughness": {"value": roughness, "linked": False},
               "Metallic": {"value": 0.0, "linked": False}}
    shader_inputs = [
        {"identifier": name, "type": "RGBA" if name == "Base Color" else "VALUE",
         "linked": False, "default_value": value["value"]}
        for name, value in sockets.items()
    ]
    return {"use_nodes": True, "principled": sockets, "blend_method": "DITHERED",
            "node_tree": {"nodes": [
                {"name": "Principled BSDF", "type": "ShaderNodeBsdfPrincipled",
                 "properties": {}, "inputs": shader_inputs},
                {"name": "Material Output", "type": "ShaderNodeOutputMaterial",
                 "properties": {"is_active_output": True}, "inputs": []}],
                "links": [{"from_node": "Principled BSDF", "from_socket": "BSDF",
                           "to_node": "Material Output", "to_socket": "Surface"}]}}


def scene():
    mesh = {"vertices": [[0.0, 0.0, 0.0]], "edges": [], "faces": [[0]],
            "uv_layers": {"UVMap": [[0.0, 0.0]]}, "polygon_material_indices": [0],
            "bounds_world": [[0, 0, 0], [1, 1, 1]]}
    def obj(name):
        return {"type": "MESH", "matrix_world": [[1.0, 0, 0, 0]],
                "matrix_local": [[1.0, 0, 0, 0]], "location": [0, 0, 0],
                "rotation_euler": [0, 0, 0], "rotation_quaternion": [1, 0, 0, 0],
                "rotation_mode": "XYZ", "scale": [1, 1, 1], "parent": None,
                "collections": ["ROOM"], "modifiers": [], "semantic_id": name,
                "role": name, "category": "furniture", "hide_render": False,
                "hide_viewport": False, "materials": ["shared"], "mesh": copy.deepcopy(mesh)}
    return {"schema_version": "MEB-scene-snapshot-1", "objects": {
        "target": obj("target"), "untouched": obj("untouched")},
        "materials": {"shared": material([0.6, 0.6, 0.6, 1.0], 0.8)},
        "cameras": {"CAM": {"lens": 35.0}}, "lights": {"LIGHT": {"energy": 100}},
        "scene": {"camera": "CAM", "world": {"strength": 1.0},
                  "render": {"engine": "CYCLES", "exposure": 0}}}


def target_scene(baseline):
    result = copy.deepcopy(baseline)
    result["materials"]["target_mat"] = material([0.2, 0.3, 0.4, 1.0], 0.4)
    result["objects"]["target"]["materials"] = ["target_mat"]
    return result


def truth():
    return {"targets": [{"id": "target", "objects": ["target"], "slot": 0,
                         "parameters": {"base_color_linear": [0.2, 0.3, 0.4],
                                        "roughness": 0.4, "metallic": 0.0},
                         "tolerance": {"delta_e_2000": 8.0, "roughness": 0.12}}]}


def images(tmp_path):
    reference = tmp_path / "reference.png"
    baseline = tmp_path / "baseline.png"
    mask = tmp_path / "mask.png"
    Image.new("RGB", (16, 16), (60, 90, 120)).save(reference)
    Image.new("RGB", (16, 16), (150, 150, 150)).save(baseline)
    Image.new("L", (16, 16), 255).save(mask)
    return reference, baseline, {"target": mask}


def public_fixture(tmp_path):
    root = tmp_path / "benchmark"
    public = root / "public"
    public.mkdir(parents=True)
    (root / "private").mkdir()
    (root / "private/ground_truth.json").write_text('{"answer": "secret"}', encoding="utf-8")
    (public / "baseline.blend").write_bytes(b"synthetic blend bytes")
    (public / "reference.png").write_bytes(b"synthetic png bytes")
    (public / "task.md").write_text("Edit materials only.\n", encoding="utf-8")
    (public / "manifest.json").write_text(
        (TOOLING.parent / "public/manifest.json").read_text(encoding="utf-8"),
        encoding="utf-8")
    sums = {p.name: sha256_file(p) for p in public.iterdir()}
    (public / "SHA256SUMS.txt").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in sorted(sums.items())), encoding="ascii")
    return root


def test_public_private_separation_hashes_and_manifest(tmp_path):
    root = public_fixture(tmp_path)
    public, sums = verify_public_package(root)
    assert "ground_truth.json" not in {p.name for p in public.iterdir()}
    assert set(sums) == {"baseline.blend", "reference.png", "task.md", "manifest.json"}
    run = prepare_run(root, "synthetic-a")
    assert (run / "input/baseline.blend").read_bytes() == b"synthetic blend bytes"
    assert not (run / "input/ground_truth.json").exists()
    manifest = json.loads((run / "outputs/run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["benchmark_version"] == "MEB-v1.0.0"
    assert manifest["input_sha256"]["reference.png"] == sums["reference.png"]
    manifest.update(model_name="Synthetic", model_provider="Fixture", agent_environment="pytest",
                    render_count=2, human_interventions=0, start_time="2026-01-01T00:00:00Z",
                    end_time="2026-01-01T00:00:02Z", wall_clock_seconds=2)
    assert validate_run_manifest(manifest, "synthetic-a") == []
    manifest["render_count"] = 3
    assert validate_run_manifest(manifest, "synthetic-a")
    (public / "task.md").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_public_package(root)


def test_public_manifest_contract_rejects_wrong_camera_or_render_limit():
    manifest = json.loads((TOOLING.parent / "public/manifest.json").read_text(encoding="utf-8"))
    validate_public_manifest(manifest)
    for key, value in (("scored_camera", "TOP_ORTHO"),
                       ("max_scored_contestant_renders", 3), ("resolution", [800, 600])):
        damaged = {**manifest, key: value}
        with pytest.raises(ValueError, match="contract mismatch"):
            validate_public_manifest(damaged)


def test_run_isolation(tmp_path):
    root = public_fixture(tmp_path)
    first = prepare_run(root, "synthetic-a")
    (first / "workspace/baseline.blend").write_bytes(b"changed in first run")
    second = prepare_run(root, "synthetic-b")
    assert (second / "workspace/baseline.blend").read_bytes() == b"synthetic blend bytes"
    with pytest.raises(FileExistsError):
        prepare_run(root, "synthetic-a")
    with pytest.raises(ValueError):
        validate_run_id("../escape")


@pytest.mark.parametrize("change,category", [
    (lambda s: s["objects"]["target"]["location"].__setitem__(0, 0.1), "transform"),
    (lambda s: s["objects"]["target"]["mesh"]["vertices"][0].__setitem__(0, 0.1), "mesh_or_uv"),
    (lambda s: s["objects"]["target"]["mesh"]["uv_layers"]["UVMap"][0].__setitem__(0, 0.1), "mesh_or_uv"),
    (lambda s: s["objects"]["target"]["modifiers"].append({"type": "BEVEL"}), "modifier"),
    (lambda s: s["cameras"]["CAM"].__setitem__("lens", 50.0), "camera"),
    (lambda s: s["lights"]["LIGHT"].__setitem__("energy", 200.0), "light"),
    (lambda s: s["scene"]["render"].__setitem__("use_sequencer", True), "scene"),
])
def test_geometry_hard_gate(change, category):
    baseline = scene()
    candidate = copy.deepcopy(baseline)
    change(candidate)
    result = geometry_metrics(baseline, candidate)
    assert result["hard_fail"] and category in result["counts"]


def test_material_targeting_shared_users_and_hygiene():
    baseline = scene()
    perfect = target_scene(baseline)
    assert not geometry_metrics(baseline, perfect)["hard_fail"]
    assert targeting_metrics(baseline, perfect, {"target": [0]})["f1"] == 1.0
    shared_edit = copy.deepcopy(baseline)
    shared_edit["materials"]["shared"] = material([0.2, 0.3, 0.4, 1.0], 0.4)
    edits = changed_material_slots(baseline, shared_edit)
    assert edits == {("target", 0), ("untouched", 0)}
    targeting = targeting_metrics(baseline, shared_edit, {"target": [0]})
    assert targeting["precision"] == 0.5 and targeting["recall"] == 1.0
    junk = copy.deepcopy(perfect)
    junk["materials"]["Junk.001"] = copy.deepcopy(junk["materials"]["target_mat"])
    hygiene = hygiene_metrics(baseline, junk)
    assert hygiene["new_orphans"] == ["Junk.001"]
    assert "Junk.001" in hygiene["new_exact_duplicates"]
    assert hygiene["quality"] < 1.0


def test_ciede2000_and_region_mask(tmp_path):
    assert delta_e_2000((50, 2.6772, -79.7751), (50, 0, -82.7485)) == pytest.approx(2.04246, abs=1e-4)
    assert linear_rgb_to_lab((1.0, 1.0, 1.0))[0] == pytest.approx(100.0, abs=1e-3)
    reference = tmp_path / "reference.png"
    candidate = tmp_path / "candidate.png"
    mask = tmp_path / "left.png"
    Image.new("RGB", (16, 16), (100, 100, 100)).save(reference)
    image = Image.new("RGB", (16, 16), (100, 100, 100))
    for y in range(16):
        for x in range(8, 16):
            image.putpixel((x, y), (0, 0, 0))
    image.save(candidate)
    coverage = Image.new("L", (16, 16), 0)
    for y in range(16):
        for x in range(8):
            coverage.putpixel((x, y), 255)
    coverage.save(mask)
    result = image_metrics(reference, candidate, {"left": mask})
    assert result["whole"]["mae"] > 0
    assert result["regions"]["left"]["mae"] == 0
    assert result["regions"]["left"]["ssim_8x8"] == pytest.approx(1.0)
    assert result == image_metrics(reference, candidate, {"left": mask})


def test_synthetic_perfect_baseline_hard_fail_junk_and_correction(tmp_path):
    baseline = scene()
    perfect_scene = target_scene(baseline)
    ground_truth = truth()
    reference, baseline_image, masks = images(tmp_path)
    args = (ground_truth, reference, baseline_image, baseline_image, reference, masks)
    perfect = evaluate_case(baseline, baseline, perfect_scene, *args)
    assert perfect["score"]["status"] == "PASS_GEOMETRY"
    assert perfect["score"]["score_percent"] > 99.99
    assert perfect["self_correction"]["status"] == "improved"
    assert parameter_metrics(perfect_scene, ground_truth)["quality"] > 0.999
    unchanged = evaluate_case(baseline, baseline, baseline, ground_truth, reference,
                              baseline_image, baseline_image, baseline_image, masks)
    assert unchanged["score"]["score_percent"] < 25
    assert unchanged["object_targeting"]["recall"] == 0
    moved = copy.deepcopy(perfect_scene)
    moved["objects"]["target"]["location"][0] += 0.1
    hard_fail = evaluate_case(baseline, baseline, moved, *args)
    assert hard_fail["score"]["status"] == "FAILED_GEOMETRY"
    junk = copy.deepcopy(perfect_scene)
    junk["materials"]["Junk.001"] = copy.deepcopy(junk["materials"]["target_mat"])
    junk_result = evaluate_case(baseline, baseline, junk, *args)
    assert junk_result["scene_hygiene"]["quality"] < perfect["scene_hygiene"]["quality"]
    assert perfect == evaluate_case(baseline, baseline, perfect_scene, *args)


def test_freeze_public_forbidden_path_markers():
    from freeze_public import FORBIDDEN_MARKERS

    for marker in (b"C:\\", b"/home/", b"/Users/"):
        assert marker in FORBIDDEN_MARKERS
