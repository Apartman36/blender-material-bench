"""Internal entry point: the host validates specs and writes a job before launch."""

import json
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import bpy

from blender_material_bench.blender import materials
from blender_material_bench.blender.export import export_glb, verify_reimport
from blender_material_bench.blender.render import render
from blender_material_bench.blender.scene import setup_rig
from blender_material_bench.design.scenarios import resolve
from blender_material_bench.geometry.builder import build
from blender_material_bench.qa.dimensions import evaluate
from blender_material_bench.qa.geometry_fingerprint import assert_preserved, digest, snapshot


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    if "--" not in sys.argv or sys.argv.index("--") + 1 >= len(sys.argv):
        raise ValueError("Expected job JSON path after '--'")
    job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    out = Path(job["output"])
    spec = job["geometry"]
    report_path = Path(job["worker_report"])
    result = dict(
        project_id=spec["project_id"],
        started_at=datetime.now(UTC).isoformat(),
        blender_version=bpy.app.version_string,
        build_duration_s=0,
        render_duration_s=0,
        object_count=0,
        assumptions_count=len(spec["assumptions"]),
        warnings=[],
        renders=[],
        output_paths={},
        passed=False,
    )
    try:
        start = time.perf_counter()
        if job.get("reopen"):
            bpy.ops.wm.open_mainfile(filepath=job["reopen"])
            if bpy.context.scene.get("spec_fingerprint") != digest(spec):
                raise ValueError("Saved scene does not match input GeometrySpec")
        else:
            build(spec)
        lock = snapshot(bpy)
        result["geometry_fingerprint"] = digest(lock)
        if job.get("reopen"):
            if bpy.context.scene.get("geometry_fingerprint") != digest(lock):
                raise ValueError("Saved scene geometry fingerprint mismatch")
        else:
            materials.diagnostics()
            setup_rig(job["project"], lock)
        result["build_duration_s"] = time.perf_counter() - start
        result["object_count"] = len(bpy.data.objects)
        result["mesh_count"] = len(lock)
        qa = evaluate(spec, lock, job.get("baseline"))
        result["qa"] = qa
        result["warnings"].extend(qa["warnings"])
        result["qa_pass_count"] = qa["pass_count"]
        result["qa_fail_count"] = qa["fail_count"]
        qa_path = out / "qa" / f"{job['run_id']}.json"
        write(qa_path, qa)
        result["output_paths"]["qa"] = str(qa_path)
        snapshot_path = out / "qa" / f"{job['run_id']}_geometry.json"
        write(snapshot_path, lock)
        result["output_paths"]["geometry_snapshot"] = str(snapshot_path)
        if not qa["passed"]:
            raise ValueError(f"Geometry QA failed: {qa['fail_count']} checks")
        designs = job.get("scenario_batches") or [[]]
        for batch in designs:
            label = "+".join(batch) or "diagnostic"
            if job.get("design"):
                assignments = resolve(job["design"], batch)
                materials.apply(job["design"], assignments)
                result.setdefault("scenario_checks", {})[label] = dict(
                    assignments=assignments, geometry_fingerprint=assert_preserved(lock, snapshot(bpy))
                )
            if job["action"] == "render":
                cameras = job["cameras"] or [bpy.context.scene.camera.name]
                for camera in cameras:
                    if Path(camera).name != camera or camera in {".", ".."}:
                        raise ValueError(f"Unsafe camera name: {camera}")
                    if camera not in bpy.data.objects or bpy.data.objects[camera].type != "CAMERA":
                        raise ValueError(f"Unknown camera: {camera}")
                    item = render(
                        camera, out / "renders" / label / (camera + ".png"), job["quality"], job["cpu"]
                    )
                    result["renders"].append(item)
                    result["render_duration_s"] += item["seconds"]
                    assert_preserved(lock, snapshot(bpy))
        sc = bpy.context.scene
        sc["geometry_fingerprint"] = digest(lock)
        sc["spec_fingerprint"] = digest(spec)
        sc["scenario_ids"] = json.dumps(designs[-1])
        bpy.context.preferences.filepaths.save_version = 0
        bpy.context.preferences.filepaths.file_preview_type = "NONE"
        scene_path = out / "scene" / "apartment.blend"
        scene_path.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(scene_path))
        result["output_paths"]["scene"] = str(scene_path)
        if job["action"] == "export-glb":
            path = out / "exports" / "apartment.glb"
            result["glb"] = export_glb(path)
            assert_preserved(lock, snapshot(bpy))
            result["glb"]["reimport"] = verify_reimport(path, lock)
            result["warnings"].append(result["glb"]["warning"])
            result["output_paths"]["glb"] = str(path)
        result["passed"] = True
    except Exception as exc:
        result["error"] = str(exc)
        result["traceback"] = traceback.format_exc()
    finally:
        write(report_path, result)
    if not result["passed"]:
        raise RuntimeError(result["error"])
    print("HARNESS_OK", result["geometry_fingerprint"], flush=True)


if __name__ == "__main__":
    main()
