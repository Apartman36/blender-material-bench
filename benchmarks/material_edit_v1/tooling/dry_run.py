"""Exercise the evaluator on real author-only Blender controls, never model runs."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from evaluate_run import evaluate_case, probe, read_json, resolve_blender_executable, write_json


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_SCRIPT = Path(__file__).with_name("fixture_scene.py")


def create_fixture(blender: Path, source: Path, kind: str, output: Path) -> None:
    command = [str(blender), "-b", str(source), "--python-exit-code", "1", "--python",
               str(FIXTURE_SCRIPT), "--", "--kind", kind, "--output", str(output)]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if completed.returncode != 0:
        raise RuntimeError(f"Could not make {kind} fixture:\n{completed.stdout}\n{completed.stderr}")


def run(root: Path, blender: Path) -> dict:
    private = root / "private"
    fixtures = private / "fixtures"
    fixtures.mkdir(parents=True, exist_ok=True)
    ground_truth = read_json(private / "ground_truth.json")
    baseline = read_json(private / "baseline_snapshot.json")
    target = read_json(private / "target_snapshot.json")
    reference = root / "public/reference.png"
    baseline_render = private / "baseline_preview.png"
    masks = {item["id"]: private / "masks" / (item["id"] + ".png")
             for item in ground_truth["targets"]}
    for kind in ("moved", "junk"):
        scene = fixtures / (kind + ".blend")
        create_fixture(blender, private / "target.blend", kind, scene)
        probe(blender, scene, fixtures / (kind + "_snapshot.json"),
              fixtures / (kind + ".log"))
    moved = read_json(fixtures / "moved_snapshot.json")
    junk = read_json(fixtures / "junk_snapshot.json")
    cases = {
        "perfect": (target, target, reference, reference),
        "unchanged_baseline": (baseline, baseline, baseline_render, baseline_render),
        "geometry_violation": (target, moved, reference, reference),
        "scene_junk": (target, junk, reference, reference),
        "self_correction": (baseline, target, baseline_render, reference),
    }
    results = {}
    for name, (first, final, first_image, final_image) in cases.items():
        measured = evaluate_case(baseline, first, final, ground_truth, reference,
                                 baseline_render, first_image, final_image, masks)
        results[name] = {"status": measured["score"]["status"],
                         "geometry_hard_fail": measured["geometry"]["hard_fail"],
                         "geometry_violations": measured["geometry"]["violations"],
                         "score_percent": measured["score"]["score_percent"],
                         "hygiene_quality": measured["scene_hygiene"]["quality"],
                         "targeting_f1": measured["object_targeting"]["f1"],
                         "self_correction": measured["self_correction"]["status"],
                         "region_mean_mae": measured["render"]["final"]["region_mean"]["mae"]}
    if results["perfect"]["score_percent"] < 99 or results["perfect"]["geometry_hard_fail"]:
        raise RuntimeError(f"Perfect control failed: {results['perfect']}")
    if results["unchanged_baseline"]["score_percent"] >= 30:
        raise RuntimeError(f"Unchanged baseline scored too high: {results['unchanged_baseline']}")
    if not results["geometry_violation"]["geometry_hard_fail"]:
        raise RuntimeError(f"Geometry violation did not hard-fail: {results['geometry_violation']}")
    if results["scene_junk"]["hygiene_quality"] >= results["perfect"]["hygiene_quality"]:
        raise RuntimeError(f"Scene junk did not reduce hygiene quality: {results['scene_junk']}")
    if results["self_correction"]["self_correction"] != "improved":
        raise RuntimeError(f"Self-correction control failed: {results['self_correction']}")
    write_json(fixtures / "dry_run_report.json", results)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-root", type=Path, default=ROOT)
    parser.add_argument("--blender", type=Path, default=None)
    args = parser.parse_args()
    print(json.dumps(run(args.benchmark_root.resolve(), resolve_blender_executable(args.blender)), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
