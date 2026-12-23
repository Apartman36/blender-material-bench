"""Summarize completed MEB-v1 evaluations without hiding component metrics."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def rows(results_dir: Path) -> list[dict]:
    found = []
    for path in sorted(results_dir.glob("*/result.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("benchmark_version") != "MEB-v1.0.0":
            raise ValueError(f"Wrong benchmark version: {path}")
        score = result["score"]
        found.append({"run_id": result["run_id"], "status": result["status"],
                      "geometry_hard_fail": result["geometry"]["hard_fail"],
                      "score_percent": score["score_percent"],
                      "points_available": score["points_available"],
                      "components": {name: value["points"] for name, value
                                     in score["components"].items()},
                      "self_correction": (result.get("self_correction") or {}).get("status"),
                      "contract_issues": len(result["contract_issues"]),
                      "model_name": result.get("run_manifest", {}).get("model_name"),
                      "wall_clock_seconds": result.get("efficiency", {}).get("wall_clock_seconds")})
    return sorted(found, key=lambda item: (item["status"] != "EVALUATED",
                                           item["score_percent"] is None,
                                           -(item["score_percent"] or 0.0), item["run_id"]))


def markdown(items: list[dict]) -> str:
    columns = ["Run", "Model", "Status", "Geometry", "Targeting", "Parameters",
               "Render", "Hygiene", "Correction", "Total", "Time s"]
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"]
    for item in items:
        c = item["components"]
        score = "-" if item["score_percent"] is None else f"{item['score_percent']:.2f}%"
        row = [item["run_id"], item["model_name"] or "unknown", item["status"],
               "FAIL" if item["geometry_hard_fail"] else "PASS",
               *("-" if c[name] is None else f"{c[name]:.2f}" for name in
                 ("object_targeting", "material_parameters", "render_similarity",
                  "scene_hygiene", "self_correction")),
               score, ("-" if item["wall_clock_seconds"] is None
                       else str(item["wall_clock_seconds"]))]
        lines.append("| " + " | ".join(str(value).replace("|", "\\|") for value in row) + " |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path,
                        default=Path(__file__).resolve().parents[1] / "results")
    args = parser.parse_args()
    print(markdown(rows(args.results_dir)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
