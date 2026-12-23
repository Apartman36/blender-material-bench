# blender-material-bench

[![CI](https://github.com/Apartman36/blender-material-bench/actions/workflows/ci.yml/badge.svg)](https://github.com/Apartman36/blender-material-bench/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Apartman36/blender-material-bench/badge)](https://scorecard.dev/viewer/?uri=github.com/Apartman36/blender-material-bench)
[![Release](https://img.shields.io/github/v/release/Apartman36/blender-material-bench)](https://github.com/Apartman36/blender-material-bench/releases/latest)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**Deterministic, provenance-first headless Blender scene harness and leakage-proof `MEB-v1` (Material Edit Benchmark v1) for evaluating multimodal AI agents on targeted 3D material editing.**

![MEB-v1 synthetic before/after Cycles OptiX demo](docs/assets/meb_before_after.png)

*100% synthetic `projects/example_room/` rendered with Blender 5.2.1 LTS Cycles OptiX (`warm_neutral` baseline vs. `deep_teal_walnut` material-edited target) under an identical geometry SHA-256 fingerprint, camera, and lighting rig.*

## Why This Exists

When multimodal agents edit 3D scenes in Blender, ad-hoc visual judging fails in two ways:

1. **Silent scene corruption:** agents nudge furniture, change camera exposure, tweak lighting, or leave orphan datablocks to approximate a reference image.
2. **Benchmark leakage:** private target `.blend` files, authoring configs, hidden color strings, or local paths accidentally ship inside contestant workspaces.

`blender-material-bench` solves both with two separated layers:

- **Deterministic Blender Harness (`src/blender_material_bench/`):** Pydantic v2 + JSON Schema specifications (`ProjectSpec`, `GeometrySpec`, `DesignSpec`, `ChangeSet`, `CatalogExport`) with explicit provenance (`SOURCE_TRUTH`, `INFERRED`, `ASSUMED`, `MANUAL_OVERRIDE`), SHA-256 geometry fingerprinting, dimensional QA, HTML review packs, and isolated headless Blender/GLB execution.
- **Material Edit Benchmark v1 (`benchmarks/material_edit_v1/`):** leakage-proof authoring, SHA-256 verified contestant isolation, independent Blender probing, and a transparent 100-point rubric.

## MEB-v1 Benchmark Contract

| Safeguard / Metric | Enforcement |
| :--- | :--- |
| **SHA-256 Package Contract** | `freeze_public.py` audits public packages against forbidden markers (target prefixes, authoring configs, hidden target colors, local paths `C:\`, `/home/`, `/Users/`) and freezes `SHA256SUMS.txt`. `package_run.py` verifies every hash and rejects symlinks or path traversal before staging an isolated run directory. |
| **7 Geometry & Scene Hard-Gates** | Independent Blender probing (`blender_probe.py` + `metrics.py`) hard-fails any submission that alters: (1) object set/hierarchy, (2) object transforms, (3) mesh vertex/face/UV topology, (4) modifier stacks, (5) camera transforms/lenses, (6) light transforms/powers, or (7) scene/world/color-management/compositor state. |
| **Render Integrity Check** | The evaluator independently re-renders `iteration_01.blend` and `final.blend` in an isolated Blender environment and verifies submitted PNGs against fresh renders (`MAE <= 0.005`, `8x8 SSIM >= 0.995`) to catch external image editing. |
| **100-Point Scoring Rubric** | Object Targeting F1 (**20 pts**) + Material Parameters: perceptual **CIEDE2000** color distance, roughness, metallic (**25 pts**) + Render Similarity: masked **8x8 SSIM** and **MAE** (**35 pts**) + Scene Hygiene (**10 pts**) + 1-Pass Self-Correction (**10 pts**). |
| **Strict Render Budget** | Contestants get **at most 2 scored renders** (`iteration_01.png` -> visual self-critique -> `iteration_02.png` + `final.blend`). |

## Architecture

Host validation runs strictly in standard Python with Pydantic v2 (`extra="forbid"`, `allow_inf_nan=False`). The CLI resolves relative spec paths, checks cross-spec IDs and scenario coverage, writes a normalized JSON job, and launches Blender as a subprocess with an explicit argument list (no shell interpolation), `--factory-startup`, and isolated `BLENDER_USER_*` directories.

The worker imports `bpy`, builds primitives in sorted semantic-ID order, verifies dimensional QA, locks the SHA-256 geometry fingerprint, applies procedural materials or shader surface bands, renders or exports GLB (with full Blender reimport verification), and writes a structured manifest.

## Quick Start

All schema validation, provenance, changeset, catalog, CLI, report, and MEB-v1 evaluator unit tests run on standard Python **without Blender installed**:

```bash
pip install -e ".[dev]"
ruff check .
pytest -v
```

Validate the included 100% synthetic room and catalog fixtures:

```bash
blender-material-bench validate-spec projects/example_room/project.yaml
blender-material-bench validate-spec examples/catalog_sample.json
```

### Optional: Running with Blender

Set `BLENDER_EXECUTABLE` (or ensure `blender` is on `PATH`):

```bash
# Build and run dimensional QA on the synthetic example room
blender-material-bench build projects/example_room/project.yaml

# Render a material scenario
blender-material-bench render projects/example_room/project.yaml --scenario deep_teal_walnut --quality preview

# Run opt-in headless Blender integration tests
RUN_BLENDER_TESTS=1 pytest -v tests/test_blender.py
```

## Repository Layout

```text
├── src/blender_material_bench/   # Core harness (spec, geometry, design, qa, blender, adapters, cli)
├── schemas/                      # Published JSON Schemas (project, geometry, design, changeset, catalog)
├── benchmarks/material_edit_v1/  # MEB-v1 public contract & private evaluator/authoring tooling
├── projects/example_room/        # 100% synthetic 5m x 4m room with geometry, materials & scenarios
├── examples/catalog_sample.json  # Synthetic CatalogExport JSON fixture
├── docs/                         # Architecture, specs, benchmark protocol, roadmap & demo assets
└── tests/                        # Unit, CLI, report, MEB-v1 evaluator & opt-in Blender smoke tests
```

## Documentation & Security

- [Architecture](docs/architecture.md)
- [Specification & Schema Reference](docs/specs.md)
- [MEB-v1 Model Benchmark Protocol](docs/model_benchmark_protocol.md)
- [MEB-v1 Tooling & Evaluation Guide](benchmarks/material_edit_v1/README.md)
- [Roadmap](docs/roadmap.md)
- [Changelog](CHANGELOG.md)
- [Security Policy](.github/SECURITY.md)

## License

MIT. See [LICENSE](LICENSE).
