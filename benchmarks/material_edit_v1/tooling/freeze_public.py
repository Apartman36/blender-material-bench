"""Audit and freeze the one MEB-v1 public package before contestant access."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from package_run import sha256_file, verify_public_package


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PUBLIC = {"baseline.blend", "reference.png", "task.md", "manifest.json",
                   "README.md", "render_scored.py"}
FORBIDDEN_MARKERS = (b"MEB_TARGET_", b"authoring_config", b"ground_truth.json",
                     b"MAT_CABINET_SAPPHIRE", b"MAT_BACKSPLASH_MARBLE", b"scenario_ids",
                     b"C:\\", b"/home/", b"/Users/")


def audit(root: Path) -> dict:
    private, public = root / "private", root / "public"
    truth = json.loads((private / "ground_truth.json").read_text(encoding="utf-8"))
    baseline = json.loads((private / "baseline_snapshot.json").read_text(encoding="utf-8"))
    target = json.loads((private / "target_snapshot.json").read_text(encoding="utf-8"))
    if truth.get("benchmark_version") != "MEB-v1.0.0":
        raise ValueError("Unsupported benchmark version in ground_truth.json")
    if baseline.get("geometry_fingerprint") != target.get("geometry_fingerprint"):
        raise ValueError("Baseline and target geometry fingerprints differ")
    if baseline.get("geometry_fingerprint") != truth.get("baseline_geometry_fingerprint"):
        raise ValueError("Baseline snapshot geometry fingerprint differs from ground_truth.json")
    if truth.get("baseline_blend_sha256") != sha256_file(public / "baseline.blend"):
        raise ValueError("Public baseline.blend hash differs from ground_truth.json")
    if truth.get("reference_sha256") != sha256_file(public / "reference.png"):
        raise ValueError("Public reference.png hash differs from ground_truth.json")
    if baseline["blender_version"] != "5.2.1 LTS":
        raise ValueError("Unexpected baseline Blender version")
    files = {path.name for path in public.iterdir() if path.is_file()}
    if files not in (EXPECTED_PUBLIC, EXPECTED_PUBLIC | {"SHA256SUMS.txt"}):
        raise ValueError(f"Unexpected public files: {sorted(files ^ EXPECTED_PUBLIC)}")
    used = {name for obj in baseline["objects"].values() for name in obj["materials"] if name}
    if used != set(baseline["materials"]):
        raise ValueError("Baseline has orphan or missing material datablocks")
    if baseline.get("images"):
        raise ValueError("Baseline contains image datablocks")
    if set(baseline["scene"]) != {"camera", "collections", "frame_current", "frame_subframe",
                                  "geometry_fingerprint_property", "name", "render",
                                  "sequence_editor_present", "sequence_strip_names", "use_nodes",
                                  "view_layer_collections", "world"}:
        raise ValueError("Unexpected scene snapshot schema")
    if any(name.startswith("MEB_TARGET_") for name in baseline["materials"]):
        raise ValueError("Target material in public baseline")
    target_colors = {item["base_color_srgb"].lstrip("#").lower().encode() for item in truth["targets"]}
    for path in public.iterdir():
        if path.name == "SHA256SUMS.txt":
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Non-regular public entry: {path.name}")
        data = path.read_bytes().lower()
        for marker in FORBIDDEN_MARKERS:
            if marker.lower() in data:
                raise ValueError(f"Public file contains forbidden marker: {path.name}")
        if any(color in data for color in target_colors):
            raise ValueError(f"Public file contains a hidden target color string: {path.name}")
    return {"passed": True, "public_files": sorted(files - {"SHA256SUMS.txt"}),
            "baseline_object_count": len(baseline["objects"]),
            "baseline_material_count": len(baseline["materials"]),
            "target_group_count": len(truth["targets"]),
            "geometry_fingerprint": baseline["geometry_fingerprint"]}


def freeze(root: Path) -> dict:
    public, private = root / "public", root / "private"
    if (public / "SHA256SUMS.txt").exists():
        raise FileExistsError("Public package is already frozen; issue a new version for changes")
    audit_result = audit(root)
    files = sorted(public.iterdir(), key=lambda path: path.name)
    sums = {path.name: sha256_file(path) for path in files}
    (public / "SHA256SUMS.txt").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in sums.items()), encoding="ascii")
    evaluator_config = {
        "benchmark_version": "MEB-v1.0.0",
        "snapshot_schema": "MEB-scene-snapshot-1",
        "baseline_snapshot_sha256": sha256_file(private / "baseline_snapshot.json"),
        "target_snapshot_sha256": sha256_file(private / "target_snapshot.json"),
        "baseline_preview_sha256": sha256_file(private / "baseline_preview.png"),
        "masks_sha256": {path.stem: sha256_file(path)
                         for path in sorted((private / "masks").glob("*.png"))},
        "image_integrity": {"max_mae": 0.005, "min_ssim_8x8": 0.995},
        "geometry_numeric_tolerance": 0.000001,
        "component_weights": {"object_targeting": 20, "material_parameters": 25,
                              "render_similarity": 35, "scene_hygiene": 10,
                              "self_correction": 10},
    }
    (private / "evaluator_config.json").write_text(json.dumps(evaluator_config, indent=2) + "\n",
                                                      encoding="utf-8")
    (private / "leakage_audit.json").write_text(json.dumps(audit_result, indent=2) + "\n",
                                                  encoding="utf-8")
    verify_public_package(root)
    return {"audit": audit_result, "sha256": sums}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-root", type=Path, default=ROOT)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--freeze", action="store_true")
    action.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    root = args.benchmark_root.resolve(strict=True)
    result = freeze(root) if args.freeze else {
        "audit": audit(root), "sha256": verify_public_package(root)[1]}
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
