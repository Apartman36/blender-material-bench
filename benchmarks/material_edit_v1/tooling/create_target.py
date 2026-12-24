"""Blender-side MEB-v1 authoring. The answer lives only in a private JSON input.

Run with: blender -b SOURCE.blend --python create_target.py --
  --config private/authoring_config.json --root benchmarks/material_edit_v1
This script must never be copied into a contestant workspace.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import bpy

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
from blender_material_bench.blender.render import device_setup  # noqa: E402
from blender_material_bench.qa.geometry_fingerprint import digest, snapshot  # noqa: E402


def srgb_to_linear(color):
    def channel(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return tuple(channel(int(color[i : i + 2], 16)) for i in (0, 2, 4)) + (1.0,)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def configure_render(config):
    scene = bpy.context.scene
    scene.camera = bpy.data.objects[config["camera"]]
    scene.render.engine = "CYCLES"
    scene.render.resolution_x, scene.render.resolution_y = config["resolution"]
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.cycles.samples = config["samples"]
    scene.cycles.use_denoising = True
    scene.cycles.seed = config["seed"]
    scene.cycles.use_animated_seed = False
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = -0.8
    scene.view_settings.gamma = 1.0
    return scene


def sanitize_baseline():
    # Scenario metadata, render paths, and non-synthetic provenance disclose authoring context.
    scene = bpy.context.scene
    scene.render.filepath = ""
    for key in list(scene.keys()):
        if key != "geometry_fingerprint":
            del scene[key]
    for obj in bpy.data.objects:
        raw = obj.get("provenance_json")
        if raw is not None:
            try:
                prov = json.loads(raw) if isinstance(raw, str) else {}
                is_synthetic = prov.get("provenance", {}).get("file") == "synthetic_example"
            except (TypeError, ValueError, AttributeError):
                is_synthetic = False
            if not is_synthetic:
                del obj["provenance_json"]
    for block in list(bpy.data.texts):
        bpy.data.texts.remove(block)
    assigned = {slot.material.name for obj in bpy.data.objects if obj.type == "MESH"
                for slot in obj.material_slots if slot.material}
    for mat in list(bpy.data.materials):
        if mat.name not in assigned:
            bpy.data.materials.remove(mat)
    if any(m.users == 0 for m in bpy.data.materials):
        raise RuntimeError("Baseline retains orphan materials")
    if any("sapphire" in m.name.lower() or "marble" in m.name.lower()
           for m in bpy.data.materials):
        raise RuntimeError("Baseline retains an unused alternate material")


def change_material(target):
    names = target["objects"]
    if not names or len(names) != len(set(names)):
        raise ValueError(f"Invalid object list for {target['id']}")
    slot_index = target.get("slot", 0)
    objects = [bpy.data.objects[name] for name in names]
    if any(
        o.type != "MESH"
        or len(o.material_slots) <= slot_index
        or o.material_slots[slot_index].material is None
        for o in objects
    ):
        raise ValueError(f"Missing mesh/material slot for {target['id']}")
    sources = {o.material_slots[slot_index].material.name for o in objects}
    if len(sources) != 1:
        raise ValueError(f"Group uses multiple baseline materials: {target['id']} {sources}")
    mat = objects[0].material_slots[slot_index].material.copy()
    mat.name = "MEB_TARGET_" + target["id"]
    color = srgb_to_linear(target["base_color_srgb"])
    mat.diffuse_color = color
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        raise ValueError(f"No Principled shader: {target['id']}")
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = target["roughness"]
    bsdf.inputs["Metallic"].default_value = target["metallic"]
    ramps = [n for n in mat.node_tree.nodes if n.type == "VALTORGB"]
    for ramp in ramps:
        ramp.color_ramp.elements[0].color = color
        ramp.color_ramp.elements[1].color = tuple(c * target.get("pattern_secondary_factor", 0.85)
                                                   for c in color[:3]) + (1.0,)
    texture_scale = target.get("texture_scale")
    if texture_scale is not None:
        textures = [n for n in mat.node_tree.nodes if n.type in {"TEX_NOISE", "TEX_WAVE"}]
        if len(textures) != 1:
            raise ValueError(f"Expected one procedural texture: {target['id']}")
        textures[0].inputs["Scale"].default_value = texture_scale
    for obj in objects:
        obj.material_slots[slot_index].material = mat
    return {"material": mat.name, "baseline_material": next(iter(sources)), "objects": names,
            "slot": slot_index}


def main():
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    opts = parser.parse_args(args)
    root = opts.root.resolve()
    config_path = opts.config.resolve()
    if config_path.parent != root / "private":
        raise ValueError("Authoring config must be directly inside private/")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config["benchmark_version"] != "MEB-v1.0.0" or len(config["targets"]) not in (4, 5, 6):
        raise ValueError("Unsupported benchmark version or target count")
    public, private = root / "public", root / "private"
    public.mkdir(parents=True, exist_ok=True)
    private.mkdir(parents=True, exist_ok=True)
    if bpy.app.version_string != "5.2.1 LTS":
        raise RuntimeError(f"Expected Blender 5.2.1 LTS, got {bpy.app.version_string}")
    baseline_geometry = snapshot(bpy)
    baseline_fingerprint = digest(baseline_geometry)
    sanitize_baseline()
    scene = configure_render(config)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.context.preferences.filepaths.file_preview_type = "NONE"
    baseline_path = public / "baseline.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(baseline_path))
    seen = set()
    resolved = []
    for target in config["targets"]:
        if set(target["objects"]) & seen:
            raise ValueError("Targets overlap")
        seen.update(target["objects"])
        resolved.append(change_material(target))
    target_geometry = snapshot(bpy)
    if target_geometry != baseline_geometry:
        raise RuntimeError("Target authoring changed geometry")
    target_path = private / "target.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(target_path))
    device = device_setup(False)
    reference_path = public / "reference.png"
    scene.render.filepath = str(reference_path)
    start = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    duration = time.perf_counter() - start
    truth = {
        "benchmark_version": config["benchmark_version"],
        "baseline_geometry_fingerprint": baseline_fingerprint,
        "target_geometry_fingerprint": digest(target_geometry),
        "baseline_blend_sha256": sha(baseline_path),
        "target_blend_sha256": sha(target_path),
        "reference_sha256": sha(reference_path),
        "targets": [{**t, **r} for t, r in zip(config["targets"], resolved)],
        "render": {"blender_version": bpy.app.version_string, "engine": "CYCLES",
                   "device": device, "resolution": config["resolution"], "samples": config["samples"],
                   "seed": config["seed"], "denoising": True, "camera": config["camera"],
                   "view_transform": scene.view_settings.view_transform, "look": scene.view_settings.look,
                   "exposure": scene.view_settings.exposure, "duration_seconds": duration},
    }
    (private / "ground_truth.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
    print("MEB_AUTHOR_OK", baseline_fingerprint, duration, flush=True)


if __name__ == "__main__":
    main()
