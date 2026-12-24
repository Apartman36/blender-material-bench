# Changelog

## Unreleased

- **Harness Validation, Portability & Security (`src/blender_material_bench/`):**
  - Updated `blender/materials.py` `band_material()` to use Blender 4.x/5.x `ShaderNodeMix` (`data_type="RGBA"`) with legacy `ShaderNodeMixRGB` fallback, and added Blender 3.x/4.x/5.x `Transmission Weight` / `Transmission` socket fallback.
  - Added Blender 4.2-4.5 `BLENDER_EEVEE_NEXT` fallback alongside `BLENDER_EEVEE` in `blender/render.py` and wrapped `bpy.ops.render.render()` in `try/finally` so `hide_render` is always restored on failure.
  - Hardened `blender/export.py` with GLB container header/chunk length bounds validation before unpacking, and guarded `blender/worker.py` against missing `--` arguments and unsafe camera filenames.
  - Added `Light` nonzero aiming-direction validation, rejected negative array indices in `Sourced.field_provenance`, rejected duplicate `SurfaceBand` IDs and host roles in `DesignSpec`, and normalized list inputs in `polygon_check`.
  - Fixed `spec/validation.py` to convert `yaml.YAMLError` and unknown spec kinds into `ValueError`, added `catalog` support to `validate-spec` and `export_schemas` (regenerating all 5 JSON schemas).
  - Hardened `cli.py` to validate `default_scenario` at `validate-spec` time, reject `--all-scenarios` when no scenarios exist, add `--timeout` and `review-pack --output`, and guard malformed `worker.json` reads.
  - Fixed `qa/dimensions.py` wall self-collision when `collision_check=true` and optional `baseline.shell_bounds_mm` handling.
  - Fixed `qa/reports.py` empty-baseline `IndexError`, zero-span `ZeroDivisionError`, Pillow 10.0 `ImageFont.load_default` compatibility, and HTML escaping of fingerprints and action names in `review_pack()`.
- **MEB-v1 Evaluator & Tooling Hardening (`benchmarks/material_edit_v1/`):**
  - Fixed `_material_content()` float quantization in `metrics.py` so `tolerance=1e-6` tolerates save/reopen floating-point roundoff instead of producing false-positive material diffs.
  - Updated `_principled_inputs()`, `_ramp_base_color()`, and `_texture_scale()` to traverse nodes reachable from the active `ShaderNodeOutputMaterial`, preventing disconnected decoy nodes from shadowing rendered shaders.
  - Validated finite 3-channel RGB inputs in `linear_rgb_to_lab()`, positive tolerances and non-negative slot indices in `parameter_metrics()`, and small-mask SSIM fallback in `_masked_image_metrics()`.
  - Hardened `evaluate_run.py`: rejected booleans and non-finite floats in `validate_run_manifest()`, isolated `BLENDER_USER_*` environment directories in `probe()`, fixed `--blender` executable resolution across `evaluate_run.py`, `dry_run.py`, and `integration_dry_run.py`, and converted corrupted/mismatched contestant PNGs into `FAILED_CONTRACT` issues instead of crashing.
  - Replaced `assert` integrity checks in `freeze_public.py` and `dry_run.py` with explicit exceptions so checks hold under `python -O`, normalized `#`-prefixed color strings during leakage scanning, aligned `public/render_scored.py` with `manifest.json`, and fixed `compare_results.py` `None`-score sorting.
- **Test Coverage, Documentation & Supply-Chain Security (`.github/`, `tests/`, `docs/`):**
  - Expanded deterministic non-Blender unit test suites (`tests/test_cli_and_reports.py`, `tests/test_meb_tooling.py`) covering CLI subprocess isolation, HTML report escaping, Blender shader/GLB mocks, MEB-v1 evaluator end-to-end flows, `freeze_public`, `compare_results`, and `python -O` enforcement.
  - Pinned all GitHub Actions to full 40-char commit SHAs with minimal `permissions: contents: read`, added CodeQL Python SAST, OpenSSF Scorecard, Dependabot (`pip` + `github-actions`), and `.github/SECURITY.md`.
  - Removed broken internal migration links and legacy private-fixture references from `docs/architecture.md`, `docs/specs.md`, `docs/model_benchmark_protocol.md`, and `benchmarks/material_edit_v1/README.md`.

## 0.1.0 - 2026-12-21

- Initial open-source release of `blender-material-bench` (MIT license):
  - Declarative Pydantic v2 + JSON Schema specifications (`ProjectSpec`, `GeometrySpec`, `DesignSpec`, `ChangeSet`, `CatalogExport`) with provenance tracking.
  - Headless Blender builder, deterministic geometry fingerprinting, dimensional QA, scenario overrides, and glTF/GLB export with roundtrip verification.
  - Leakage-proof `MEB-v1` (Material Edit Benchmark v1) public package contract, isolated run packager, independent Blender probe, and 100-point automated evaluator.
