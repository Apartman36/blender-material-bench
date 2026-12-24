"""Private MEB-v1 evaluator. Never place this script's output in a contestant workspace."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw

from metrics import (geometry_metrics, hygiene_metrics, image_metrics, parameter_metrics,
                     score_components, self_correction_metrics, targeting_metrics)
from package_run import sha256_file, verify_public_package, validate_run_id


ROOT = Path(__file__).resolve().parents[1]
PROBE = Path(__file__).with_name("blender_probe.py")
REQUIRED_OUTPUTS = ("iteration_01.blend", "iteration_01.png", "iteration_02.png",
                    "final.blend", "run_report.md", "run_manifest.json")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8")


def required_file(path: Path, parent: Path) -> Path:
    if path.is_symlink() or not path.is_file() or path.resolve() != parent.resolve() / path.name:
        raise ValueError(f"Missing or unsafe required file: {path}")
    return path


def resolve_blender_executable(value: Path | str | None = None) -> Path:
    raw = str(value) if value is not None else (
        os.environ.get("BLENDER_EXECUTABLE") or shutil.which("blender") or "blender"
    )
    found = shutil.which(raw)
    if found:
        return Path(found)
    candidate = Path(raw)
    if candidate.is_file():
        return candidate.resolve()
    raise FileNotFoundError(f"Blender executable not found: {raw}. Set BLENDER_EXECUTABLE.")


def validate_run_manifest(manifest: dict, run_id: str) -> list[str]:
    """Return contract violations; unknown token/usage fields remain nullable."""
    issues = []
    if manifest.get("schema_version") != "1.0":
        issues.append("run_manifest schema_version must be 1.0")
    if manifest.get("benchmark_version") != "MEB-v1.0.0":
        issues.append("run_manifest benchmark_version mismatch")
    if manifest.get("run_id") != run_id:
        issues.append("run_manifest run_id mismatch")
    render_count = manifest.get("render_count")
    if isinstance(render_count, bool) or render_count != 2:
        issues.append("render_count must report exactly two scored contestant renders")
    human_interventions = manifest.get("human_interventions")
    if isinstance(human_interventions, bool) or human_interventions not in (0, []):
        issues.append("human_interventions must be zero")
    for key in ("model_name", "model_provider", "agent_environment"):
        if not isinstance(manifest.get(key), str) or not manifest[key].strip():
            issues.append(f"{key} must be supplied")
    for key in ("blender_invocation_count", "scene_save_count"):
        value = manifest.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            issues.append(f"{key} must be a nonnegative integer or null")
    start, end = manifest.get("start_time"), manifest.get("end_time")
    if (not isinstance(start, str) or not start.strip()
            or not isinstance(end, str) or not end.strip()):
        issues.append("start_time and end_time are required")
    wall = manifest.get("wall_clock_seconds")
    if wall is not None and (isinstance(wall, bool) or not isinstance(wall, (int, float))
                             or not math.isfinite(wall) or wall < 0):
        issues.append("wall_clock_seconds must be nonnegative or null")
    return issues


def target_slots(ground_truth: dict) -> dict[str, list[int]]:
    slots: dict[str, list[int]] = {}
    for target in ground_truth["targets"]:
        for name in target["objects"]:
            slots.setdefault(name, []).append(target.get("slot", 0))
    return slots


def combine_geometry(first: dict, final: dict) -> dict:
    violations = ([{"phase": "iteration_01", **v} for v in first["violations"]]
                  + [{"phase": "final", **v} for v in final["violations"]])
    counts: dict[str, int] = {}
    for item in violations:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    return {"hard_fail": bool(violations), "violations": violations, "counts": counts,
            "iteration_01": first, "final": final}


def evaluate_case(baseline: dict, first: dict, final: dict, ground_truth: dict,
                  reference: Path, baseline_render: Path, first_render: Path,
                  final_render: Path, masks: dict[str, Path]) -> dict:
    """Evaluate synthetic or real snapshots/images; all answer data stays private."""
    geometry = combine_geometry(geometry_metrics(baseline, first),
                                geometry_metrics(baseline, final))
    targeting = targeting_metrics(baseline, final, target_slots(ground_truth))
    parameters = parameter_metrics(final, ground_truth)
    baseline_parameters = parameter_metrics(baseline, ground_truth)
    hygiene = hygiene_metrics(baseline, final)
    base_image = image_metrics(reference, baseline_render, masks)
    first_image = image_metrics(reference, first_render, masks)
    final_image = image_metrics(reference, final_render, masks)
    correction = self_correction_metrics(first_image, final_image)
    first_params = parameter_metrics(first, ground_truth)
    correction["parameter_quality_change"] = (
        parameters["quality"] - first_params["quality"]
        if parameters["quality"] is not None and first_params["quality"] is not None else None
    )
    correction["first_geometry_hard_fail"] = geometry["iteration_01"]["hard_fail"]
    correction["final_geometry_hard_fail"] = geometry["final"]["hard_fail"]
    score = score_components(geometry, targeting, parameters, final_image, hygiene, correction,
                             baseline_parameters=baseline_parameters, baseline_render=base_image)
    return {"benchmark_version": "MEB-v1.0.0", "geometry": geometry,
            "object_targeting": targeting, "material_parameters": parameters,
            "baseline_material_parameters": baseline_parameters,
            "scene_hygiene": hygiene, "render": {"baseline": base_image,
                                                "iteration_01": first_image,
                                                "final": final_image},
            "self_correction": correction, "score": score}


def probe(blender: Path, scene: Path, snapshot: Path, log: Path,
          render: Path | None = None, manifest: Path | None = None) -> dict:
    command = [str(blender), "-b", str(scene), "--factory-startup", "--python-exit-code", "1",
               "--python", str(PROBE), "--", "--snapshot", str(snapshot)]
    if render is not None:
        command += ["--render", str(render), "--manifest", str(manifest)]
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="meb-blender-env-") as temp_home:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        for key, sub in (("BLENDER_USER_CONFIG", "config"),
                         ("BLENDER_USER_SCRIPTS", "scripts"),
                         ("BLENDER_USER_DATAFILES", "data")):
            folder = Path(temp_home) / sub
            folder.mkdir(parents=True, exist_ok=True)
            env[key] = str(folder)
        completed = subprocess.run(command, capture_output=True, text=True, env=env, timeout=240)
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(completed.stdout + completed.stderr, encoding="utf-8")
    if completed.returncode != 0 or not snapshot.is_file() or (render and not render.is_file()):
        raise RuntimeError(f"Blender probe failed ({scene.name}); see {log}")
    result = read_json(snapshot)
    result["_probe_seconds"] = round(time.perf_counter() - started, 3)
    return result


def make_contact_sheet(reference: Path, first: Path, final: Path, destination: Path) -> None:
    size = (600, 450)
    canvas = Image.new("RGB", (size[0] * 3, size[1] + 34), "white")
    draw = ImageDraw.Draw(canvas)
    for index, (label, path) in enumerate((("Reference", reference),
                                           ("Iteration 1 (judge)", first),
                                           ("Final (judge)", final))):
        with Image.open(path) as image:
            canvas.paste(image.convert("RGB").resize(size, Image.Resampling.LANCZOS),
                         (index * size[0], 34))
        draw.text((index * size[0] + 10, 10), label, fill="black")
    canvas.save(destination)


def review_markdown(result: dict) -> str:
    geometry = result["geometry"]
    score = result["score"]
    targeting = result["object_targeting"]
    hygiene = result["scene_hygiene"]
    lines = ["# MEB-v1 human review", "", f"Run: `{result['run_id']}`",
             f"Status: **{result['status']}**", "",
             "Open `contact_sheet.png` at full size before judging material quality.", "",
             "## Machine findings", "",
             f"- Geometry hard fail: **{geometry['hard_fail']}**; "
             f"violations: {len(geometry['violations'])}.",
             f"- Intended edits: {len(targeting['intended_edited'])}; "
             f"missed: {len(targeting['intended_missed'])}; "
             f"unintended: {len(targeting['unintended_edited'])}.",
             f"- New materials: {hygiene['new_material_count']}; "
             f"new orphans: {len(hygiene['new_orphans'])}; "
             f"new exact duplicates: {len(hygiene['new_exact_duplicates'])}.",
             f"- Correction: {result['self_correction']['status']}.",
             f"- Score proposal: {score['points_earned']:.2f} / "
             f"{score['points_available']} available points; "
             f"geometry remains a hard gate.", "",
             "## Reviewer checks", "",
             "- [ ] Confirm visible surfaces and hidden/occluded targets are interpreted fairly.",
             "- [ ] Inspect reference, both judge renders, and per-region metrics.",
             "- [ ] Inspect run report and scripts for a genuine single corrective pass.",
             "- [ ] Confirm no post-processing, unlogged scored render, or human edit.",
             "- [ ] Record any uncertainty or renderer/device mismatch before cross-model comparison.", ""]
    if result["contract_issues"]:
        lines += ["## Contract/integrity issues", ""] + [f"- {item}" for item in result["contract_issues"]] + [""]
    return "\n".join(lines)


def evaluate_run(benchmark_root: Path, run_id: str, blender: Path) -> Path:
    validate_run_id(run_id)
    root = benchmark_root.resolve(strict=True)
    public, sums = verify_public_package(root)
    private = root / "private"
    truth = read_json(required_file(private / "ground_truth.json", private))
    config = read_json(required_file(private / "evaluator_config.json", private))
    if config.get("benchmark_version") != "MEB-v1.0.0":
        raise ValueError("Evaluator configuration version mismatch")
    if sha256_file(public / "baseline.blend") != truth["baseline_blend_sha256"]:
        raise ValueError("Baseline differs from private ground truth")
    if sha256_file(public / "reference.png") != truth["reference_sha256"]:
        raise ValueError("Reference differs from private ground truth")
    run = root / "runs" / run_id
    if run.is_symlink() or not run.is_dir() or run.resolve() != (root / "runs").resolve() / run_id:
        raise ValueError("Missing or unsafe run directory")
    input_dir, outputs = run / "input", run / "outputs"
    if any(p.is_symlink() or not p.is_dir() for p in (input_dir, outputs)):
        raise ValueError("Missing or unsafe run input/outputs")
    for name, expected in sums.items():
        if sha256_file(required_file(input_dir / name, input_dir)) != expected:
            raise ValueError(f"Run input package was modified: {name}")
    for name in REQUIRED_OUTPUTS:
        required_file(outputs / name, outputs)
    run_manifest = read_json(outputs / "run_manifest.json")
    issues = validate_run_manifest(run_manifest, run_id)
    if run_manifest.get("input_sha256") != dict(sorted(sums.items())):
        issues.append("run_manifest input hashes do not match the frozen package")
    result_dir = root / "results" / run_id
    if (result_dir / "result.json").exists():
        raise FileExistsError(f"Completed result already exists: {result_dir}")
    result_dir.mkdir(parents=True, exist_ok=True)
    try:
        baseline_path = required_file(private / "baseline_snapshot.json", private)
        if sha256_file(baseline_path) != config["baseline_snapshot_sha256"]:
            raise ValueError("Frozen baseline snapshot hash mismatch")
        baseline = read_json(baseline_path)
        if baseline.get("geometry_fingerprint") != truth["baseline_geometry_fingerprint"]:
            raise ValueError("Baseline snapshot geometry fingerprint mismatch")
        masks = {target["id"]: required_file(private / "masks" / (target["id"] + ".png"),
                                             private / "masks")
                 for target in truth["targets"]}
        if {name: sha256_file(path) for name, path in masks.items()} != config["masks_sha256"]:
            raise ValueError("Frozen target-region mask hash mismatch")
        first = probe(blender, outputs / "iteration_01.blend", result_dir / "first_snapshot.json",
                      result_dir / "first_blender.log", result_dir / "judge_iteration_01.png",
                      public / "manifest.json")
        final = probe(blender, outputs / "final.blend", result_dir / "final_snapshot.json",
                      result_dir / "final_blender.log", result_dir / "judge_final.png",
                      public / "manifest.json")
        reference = public / "reference.png"
        baseline_render = required_file(private / "baseline_preview.png", private)
        if sha256_file(baseline_render) != config["baseline_preview_sha256"]:
            raise ValueError("Frozen baseline render hash mismatch")
        result = evaluate_case(baseline, first, final, truth, reference, baseline_render,
                               result_dir / "judge_iteration_01.png",
                               result_dir / "judge_final.png", masks)
        measured_weights = {name: item["weight"] for name, item in
                            result["score"]["components"].items()}
        if measured_weights != config["component_weights"]:
            raise ValueError("Evaluator weights differ from frozen configuration")
        for name, judge, submitted in (("iteration_01", result_dir / "judge_iteration_01.png",
                                        outputs / "iteration_01.png"),
                                       ("iteration_02", result_dir / "judge_final.png",
                                        outputs / "iteration_02.png")):
            try:
                integrity = image_metrics(judge, submitted)
            except (ValueError, OSError) as exc:
                result.setdefault("submitted_image_integrity", {})[name] = {"error": str(exc)}
                issues.append(f"{name}.png failed integrity check: {exc}")
                continue
            result.setdefault("submitted_image_integrity", {})[name] = integrity["whole"]
            threshold = config["image_integrity"]
            if (integrity["whole"]["mae"] > threshold["max_mae"] or
                    integrity["whole"]["ssim_8x8"] < threshold["min_ssim_8x8"]):
                issues.append(f"{name}.png does not match independent Blender render")
        result["run_id"] = run_id
        result["run_manifest"] = run_manifest
        result["contract_issues"] = issues
        result["status"] = ("FAILED_GEOMETRY" if result["geometry"]["hard_fail"]
                            else "FAILED_CONTRACT" if issues else "EVALUATED")
        result["efficiency"] = {key: run_manifest.get(key) for key in
                                ("wall_clock_seconds", "blender_invocation_count", "render_count",
                                 "scene_save_count", "files_modified", "python_scripts_created",
                                 "usage_metadata")}
        result["efficiency"]["judge_blender_seconds"] = (first["_probe_seconds"]
                                                          + final["_probe_seconds"])
        write_json(result_dir / "result.json", result)
        make_contact_sheet(reference, result_dir / "judge_iteration_01.png",
                           result_dir / "judge_final.png", result_dir / "contact_sheet.png")
        (result_dir / "review.md").write_text(review_markdown(result), encoding="utf-8")
        return result_dir / "result.json"
    except Exception:
        # Preserve logs/snapshots for diagnosis, without publishing partial scores.
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--benchmark-root", type=Path, default=ROOT)
    parser.add_argument("--blender", type=Path, default=None)
    args = parser.parse_args()
    path = evaluate_run(args.benchmark_root, args.run_id, resolve_blender_executable(args.blender))
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
