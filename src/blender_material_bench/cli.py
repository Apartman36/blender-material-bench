"""Host-side CLI. Blender runs as an isolated process with no shell interpolation."""

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .config import blender_executable
from .design.changeset import apply_changeset
from .design.scenarios import resolve
from .qa.geometry_fingerprint import digest
from .spec.models import GeometrySpec, ProjectSpec
from .spec.validation import export_schemas, load, write


def inputs(path):
    path = Path(path).resolve()
    model = load(path)
    design = None
    baseline = None
    if isinstance(model, ProjectSpec):
        project = model
        geometry = load(path.parent / project.geometry, "geometry")
        if project.project_id != geometry.project_id:
            raise ValueError("Project/geometry ID mismatch")
        if project.design:
            design = load(path.parent / project.design, "design")
        if project.baseline:
            baseline = json.loads((path.parent / project.baseline).read_text(encoding="utf-8-sig"))
            if not isinstance(baseline, dict) or "objects" not in baseline or "tolerance_mm" not in baseline:
                raise ValueError("Baseline must be a mapping containing 'objects' and 'tolerance_mm'")
        output = (path.parent / project.output_root).resolve() / project.project_id
    elif isinstance(model, GeometrySpec):
        geometry = model
        project = ProjectSpec(schema_version="1.0", project_id=model.project_id, geometry=str(path))
        output = Path.cwd() / "outputs" / model.project_id
    else:
        raise ValueError("Build operations require a ProjectSpec or GeometrySpec")
    if design:
        if design.project_id != geometry.project_id:
            raise ValueError("Design/geometry ID mismatch")
        missing = {e.role for e in geometry.entities} - design.assignments.keys()
        if missing:
            raise ValueError(f"Design has no assignments for roles: {sorted(missing)}")
        if project.default_scenario and project.default_scenario not in {s.id for s in design.scenarios}:
            raise ValueError(f"Unknown default_scenario: {project.default_scenario}")
    elif project.default_scenario:
        raise ValueError("ProjectSpec default_scenario requires DesignSpec")
    reserved = {c.id for c in project.cameras + project.lights}
    if reserved & {e.id for e in geometry.entities}:
        raise ValueError("Rig IDs collide with geometry IDs")
    return project, geometry, design, baseline, output


def run(args):
    project, geometry, design, baseline, output = inputs(args.spec)
    if args.output:
        output = Path(args.output).resolve()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "_" + uuid.uuid4().hex[:8]
    run_dir = output / "reports" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    names = args.scenario or ([project.default_scenario] if project.default_scenario else [])
    batches = [names]
    if args.all_scenarios:
        if not design:
            raise ValueError("Batch rendering requires DesignSpec")
        if not design.scenarios:
            raise ValueError("DesignSpec defines no scenarios")
        batches = [[s.id] for s in design.scenarios]
    if args.backsplash:
        batches = [batch + [args.backsplash] for batch in batches]
    if design:
        for batch in batches:
            resolve(design.model_dump(mode="json"), batch)
    elif any(batches):
        raise ValueError("Scenario selection requires DesignSpec in ProjectSpec")
    timeout = getattr(args, "timeout", 1800)
    if timeout <= 0:
        raise ValueError("Timeout must be a positive number of seconds")
    job = dict(
        action=args.command,
        run_id=run_id,
        output=str(output),
        geometry=geometry.model_dump(mode="json"),
        project=project.model_dump(mode="json"),
        design=design.model_dump(mode="json") if design else None,
        baseline=baseline,
        scenario_batches=batches,
        cameras=args.camera,
        quality=args.quality,
        cpu=args.cpu,
        reopen=str(Path(args.reopen).resolve()) if args.reopen else None,
        worker_report=str(run_dir / "worker.json"),
    )
    manifest = dict(
        project_id=geometry.project_id,
        run_id=run_id,
        action=args.command,
        started_at=datetime.now(UTC).isoformat(),
        input_fingerprint=digest(job["geometry"]),
        agent_metadata={k: os.environ[k] for k in ("CODEX_MODEL", "HARNESS_AGENT") if k in os.environ},
        output_paths={"log": str(run_dir / "blender.log")},
        passed=False,
    )
    manifest_path = run_dir / "manifest.json"
    write(manifest_path, manifest)
    write(run_dir / "job.json", job)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for key, sub in [
        ("BLENDER_USER_CONFIG", "config"),
        ("BLENDER_USER_SCRIPTS", "scripts"),
        ("BLENDER_USER_DATAFILES", "data"),
    ]:
        folder = output / "blender_user" / sub
        folder.mkdir(parents=True, exist_ok=True)
        env[key] = str(folder)
    command = [
        "-b",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        str(Path(__file__).parent / "blender/worker.py"),
        "--",
        str(run_dir / "job.json"),
    ]
    started = time.perf_counter()
    try:
        with (run_dir / "blender.log").open("w", encoding="utf-8") as log:
            process = subprocess.run(
                [blender_executable(project.blender_executable), *command],
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                timeout=timeout,
            )
        manifest["blender_duration_s"] = time.perf_counter() - started
        report = Path(job["worker_report"])
        if report.exists():
            try:
                worker_data = json.loads(report.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Malformed worker report {report}: {exc}") from exc
            if not isinstance(worker_data, dict):
                raise RuntimeError(f"Worker report {report} is not a JSON object")
            manifest.update(worker_data)
        if not isinstance(manifest.get("output_paths"), dict):
            manifest["output_paths"] = {}
        manifest["output_paths"]["log"] = str(run_dir / "blender.log")
        manifest["process_exit_code"] = process.returncode
        if process.returncode or not manifest.get("passed"):
            reason = manifest.get("error", "Blender process failed")
            raise RuntimeError(f"{reason}; see {run_dir / 'blender.log'}")
    except Exception as exc:
        manifest["passed"] = False
        manifest.setdefault("error", str(exc))
        raise
    finally:
        manifest["duration_s"] = time.perf_counter() - started
        write(manifest_path, manifest)
        print(f"Manifest: {manifest_path}")
    print(
        json.dumps(
            {
                k: manifest.get(k)
                for k in ("passed", "mesh_count", "geometry_fingerprint", "blender_duration_s")
            },
            indent=2,
        )
    )
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="blender-material-bench")
    sub = p.add_subparsers(dest="command", required=True)
    v = sub.add_parser("validate-spec")
    v.add_argument("spec")
    v.add_argument("--kind", choices=["project", "geometry", "design", "changeset", "catalog"])
    s = sub.add_parser("schemas")
    s.add_argument("output")
    c = sub.add_parser("apply-changes")
    c.add_argument("design")
    c.add_argument("changeset")
    c.add_argument("--output", required=True)
    r = sub.add_parser("review-pack")
    r.add_argument("spec")
    r.add_argument("--output")
    for name in ("build", "qa", "render", "apply-scenario", "export-glb"):
        cmd = sub.add_parser(name)
        cmd.add_argument("spec")
        cmd.add_argument("--output")
        cmd.add_argument("--scenario", action="append")
        cmd.add_argument("--backsplash")
        cmd.add_argument("--all-scenarios", action="store_true")
        cmd.add_argument("--camera", action="append", default=[])
        cmd.add_argument("--quality", choices=["preview", "final"], default="preview")
        cmd.add_argument("--cpu", action="store_true")
        cmd.add_argument("--reopen")
        cmd.add_argument("--timeout", type=int, default=1800)
    args = p.parse_args(argv)
    try:
        if args.command == "validate-spec":
            model = load(args.spec, args.kind)
            if isinstance(model, ProjectSpec):
                inputs(args.spec)
            print(f"VALID {type(model).__name__} schema {model.schema_version}")
            return 0
        if args.command == "schemas":
            export_schemas(args.output)
            return 0
        if args.command == "review-pack":
            from .qa.reports import review_pack

            project, geometry, design, baseline, output = inputs(args.spec)
            if args.output:
                output = Path(args.output).resolve()
            print(review_pack(project, geometry, baseline, output))
            return 0
        if args.command == "apply-changes":
            write(
                args.output, apply_changeset(load(args.design, "design"), load(args.changeset, "changeset"))
            )
            return 0
        return run(args)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
