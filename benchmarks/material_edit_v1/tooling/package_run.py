"""Prepare an isolated contestant run from the frozen, public MEB-v1 package.

This module deliberately reads only ``public/``. It does not need access to the
target scene, ground truth, or evaluator configuration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path


BENCHMARK_VERSION = "MEB-v1.0.0"
REQUIRED_PUBLIC_FILES = frozenset({"baseline.blend", "reference.png", "task.md", "manifest.json"})
REQUIRED_OUTPUTS = ["iteration_01.blend", "iteration_01.png", "iteration_02.png",
                    "final.blend", "run_report.md", "run_manifest.json"]
SUMS_FILE = "SHA256SUMS.txt"
RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
SUM_LINE_PATTERN = re.compile(r"([0-9a-fA-F]{64})\s+\*?([A-Za-z0-9_.-]+)\Z")
WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_run_id(run_id: str) -> None:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError(
            "Run ID must be 1-64 ASCII letters, digits, underscores or hyphens, "
            "starting with a letter or digit"
        )
    if run_id.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
        raise ValueError(f"Run ID is a reserved Windows device name: {run_id}")


def _require_direct_child(path: Path, parent: Path, *, create: bool = False) -> None:
    """Reject symlinks and junctions, including a redirected parent directory."""
    if create:
        path.mkdir(parents=False, exist_ok=True)
    if not path.is_dir() or path.is_symlink() or path.resolve() != parent.resolve() / path.name:
        raise ValueError(f"Unsafe benchmark directory: {path}")


def read_sums(public: Path) -> dict[str, str]:
    sums_path = public / SUMS_FILE
    if not sums_path.is_file() or sums_path.is_symlink():
        raise ValueError(f"Missing or unsafe {SUMS_FILE}")
    sums: dict[str, str] = {}
    for line_number, raw_line in enumerate(sums_path.read_text(encoding="ascii").splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        match = SUM_LINE_PATTERN.fullmatch(line)
        if match is None:
            raise ValueError(f"Invalid {SUMS_FILE} entry on line {line_number}")
        digest, name = match.groups()
        if name == SUMS_FILE or name in sums:
            raise ValueError(f"Duplicate or self-referential {SUMS_FILE} entry: {name}")
        sums[name] = digest.lower()
    return sums


def validate_public_manifest(manifest: dict) -> None:
    """Validate the frozen single-task contract, including render and output limits."""
    expected = {
        "benchmark_id": "MEB-v1", "benchmark_version": BENCHMARK_VERSION,
        "task_count": 1, "baseline_scene": "baseline.blend",
        "reference_image": "reference.png", "scored_camera": "VIEW_04_REVERSE",
        "blender_version": "5.2.1 LTS", "render_engine": "CYCLES",
        "resolution": [1200, 900], "samples": 32, "seed": 7422,
        "denoising": True, "view_transform": "AgX",
        "look": "AgX - Medium High Contrast", "exposure": -0.8,
        "max_scored_contestant_renders": 2, "required_outputs": REQUIRED_OUTPUTS,
    }
    if not isinstance(manifest, dict) or manifest != expected:
        differing = sorted(key for key in expected.keys() | manifest.keys()
                           if expected.get(key) != manifest.get(key)) if isinstance(manifest, dict) else ["root"]
        raise ValueError(f"Public manifest contract mismatch: {differing}")


def verify_public_package(root: Path) -> tuple[Path, dict[str, str]]:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError(f"Benchmark root is not a directory: {root}")
    public = root / "public"
    _require_direct_child(public, root)

    public_files: set[str] = set()
    for item in public.iterdir():
        if item.is_symlink() or not item.is_file():
            raise ValueError(f"Public package contains a non-regular file: {item.name}")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", item.name):
            raise ValueError(f"Unsafe public filename: {item.name}")
        public_files.add(item.name)
    if not REQUIRED_PUBLIC_FILES <= public_files:
        missing = sorted(REQUIRED_PUBLIC_FILES - public_files)
        raise ValueError(f"Missing required public files: {missing}")
    if SUMS_FILE not in public_files:
        raise ValueError(f"Missing public {SUMS_FILE}")

    sums = read_sums(public)
    expected_names = public_files - {SUMS_FILE}
    if set(sums) != expected_names:
        missing = sorted(expected_names - set(sums))
        extra = sorted(set(sums) - expected_names)
        raise ValueError(f"Public hash list mismatch (missing={missing}, extra={extra})")
    for name, expected in sorted(sums.items()):
        actual = sha256_file(public / name)
        if actual != expected:
            raise ValueError(f"Public package hash mismatch: {name}")

    manifest = json.loads((public / "manifest.json").read_text(encoding="utf-8"))
    validate_public_manifest(manifest)
    return public, sums


def _run_manifest(run_id: str, sums: dict[str, str]) -> dict:
    return {
        "schema_version": "1.0",
        "benchmark_version": BENCHMARK_VERSION,
        "run_id": run_id,
        "model_name": None,
        "model_provider": None,
        "reasoning_level": None,
        "agent_environment": None,
        "start_time": None,
        "end_time": None,
        "wall_clock_seconds": None,
        "human_interventions": None,
        "blender_invocation_count": None,
        "render_count": None,
        "scene_save_count": None,
        "files_modified": [],
        "python_scripts_created": [],
        "usage_metadata": None,
        "notes": "",
        "input_sha256": dict(sorted(sums.items())),
    }


def prepare_run(benchmark_root: Path, run_id: str) -> Path:
    """Copy a verified public package into a new run; never overwrite a run."""
    validate_run_id(run_id)
    root = benchmark_root.resolve(strict=True)
    public, sums = verify_public_package(root)
    runs = root / "runs"
    _require_direct_child(runs, root, create=True)
    destination = runs / run_id
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Run already exists: {destination}")

    stage = Path(tempfile.mkdtemp(prefix=".package-", dir=runs))
    try:
        input_dir = stage / "input"
        workspace_dir = stage / "workspace"
        outputs_dir = stage / "outputs"
        for directory in (input_dir, workspace_dir, outputs_dir):
            directory.mkdir()
        for item in sorted(public.iterdir(), key=lambda path: path.name):
            if item.is_symlink() or not item.is_file():
                raise ValueError(f"Public package contains a non-regular file: {item.name}")
            copied = input_dir / item.name
            shutil.copyfile(item, copied)
            if item.name in sums and sha256_file(copied) != sums[item.name]:
                raise ValueError(f"Copied input hash mismatch: {item.name}")
        shutil.copyfile(input_dir / "baseline.blend", workspace_dir / "baseline.blend")
        if sha256_file(workspace_dir / "baseline.blend") != sums["baseline.blend"]:
            raise ValueError("Copied workspace baseline hash mismatch")
        manifest_path = outputs_dir / "run_manifest.json"
        manifest_path.write_text(
            json.dumps(_run_manifest(run_id, sums), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        # On Windows, renaming a directory onto an existing run fails. The
        # precheck plus this rename prevents accidental state inheritance.
        stage.rename(destination)
    finally:
        if stage.exists():
            # Only clean up the staging directory that this invocation created.
            if (
                stage.is_symlink()
                or stage.parent.resolve() != runs.resolve()
                or not stage.name.startswith(".package-")
            ):
                raise ValueError(f"Refusing unsafe staging cleanup: {stage}")
            shutil.rmtree(stage)
    return destination


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, help="Unique ID for this isolated run")
    parser.add_argument(
        "--benchmark-root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="MEB-v1 root containing public/ and runs/",
    )
    args = parser.parse_args(argv)
    try:
        destination = prepare_run(args.benchmark_root, args.run_id)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(1, f"package_run: {exc}\n")
    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
