"""Test package_run -> Blender judge -> evaluator using author-only fixture scenes."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from evaluate_run import evaluate_run, read_json, write_json
from package_run import prepare_run


ROOT = Path(__file__).resolve().parents[1]


def run(root: Path, blender: Path) -> dict:
    source_private = root / "private"
    folder = source_private / "fixtures" / ("integration_" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S"))
    if folder.exists():
        raise FileExistsError(folder)
    folder.mkdir(parents=True)
    shutil.copytree(root / "public", folder / "public")
    destination_private = folder / "private"
    destination_private.mkdir()
    for name in ("ground_truth.json", "evaluator_config.json", "baseline_snapshot.json",
                 "baseline_preview.png"):
        shutil.copyfile(source_private / name, destination_private / name)
    shutil.copytree(source_private / "masks", destination_private / "masks")
    run_dir = prepare_run(folder, "synthetic-fixture")
    outputs = run_dir / "outputs"
    for source, destination in ((root / "public/baseline.blend", "iteration_01.blend"),
                                (source_private / "baseline_preview.png", "iteration_01.png"),
                                (source_private / "target.blend", "final.blend"),
                                (root / "public/reference.png", "iteration_02.png")):
        shutil.copyfile(source, outputs / destination)
    (outputs / "run_report.md").write_text(
        "# Synthetic evaluator integration fixture\n\nAuthor-built baseline to target; no model ran.\n",
        encoding="utf-8")
    manifest_path = outputs / "run_manifest.json"
    manifest = read_json(manifest_path)
    manifest.update({"model_name": "synthetic-fixture", "model_provider": "benchmark-author",
                     "agent_environment": "author-only integration test", "human_interventions": 0,
                     "render_count": 2, "blender_invocation_count": 2, "scene_save_count": 2,
                     "start_time": "2026-09-26T00:00:00Z", "end_time": "2026-09-26T00:00:01Z",
                     "wall_clock_seconds": 1.0})
    write_json(manifest_path, manifest)
    result_path = evaluate_run(folder, "synthetic-fixture", blender)
    result = read_json(result_path)
    summary = {"fixture_root": str(folder), "status": result["status"],
               "geometry_hard_fail": result["geometry"]["hard_fail"],
               "score_percent": result["score"]["score_percent"],
               "contract_issues": result["contract_issues"],
               "self_correction": result["self_correction"]["status"],
               "judge_result": str(result_path)}
    if summary["status"] != "EVALUATED" or summary["score_percent"] < 99:
        raise AssertionError(summary)
    write_json(source_private / "fixtures" / "integration_report.json", summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark-root", type=Path, default=ROOT)
    parser.add_argument("--blender", type=Path, default=Path(os.environ.get("BLENDER_EXECUTABLE") or shutil.which("blender") or "blender"))
    args = parser.parse_args()
    print(json.dumps(run(args.benchmark_root.resolve(), args.blender.resolve()), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
