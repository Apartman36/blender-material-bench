# Material Edit Benchmark v1 (MEB-v1.0.0)

MEB-v1 contains one controlled Blender material editing task. It tests whether an agent can interpret a reference render, find the corresponding existing apartment objects and material slots, change their appearance, inspect one preview, and make at most one useful correction while preserving the scene. It is an evaluation harness; authoring and evaluator dry runs are not contestant results.

## Scene and target

The source is a validated scene built from `projects/example_room/project.yaml` by the generic harness. Its canonical generated scene is `outputs/example_room/scene/apartment.blend`. The public starting scene is a sanitized copy of that scene. The scored view is `VIEW_04_REVERSE`, with the camera, lights, geometry, render settings, and color management held fixed. The reference is rendered in Blender 5.2.1 LTS with Cycles at 1200 × 900, 32 samples, denoising, and a fixed seed; `public/manifest.json` is the render contract.

The synthetic target changes six semantic appearance categories: lower kitchen facades, upper kitchen facades, floor, main walls, sofa upholstery, and countertop. The target is distinct from the repository's named design scenarios. Exact target values and object-slot lists live only in the private ground truth. The public task asks contestants to infer them from the reference and the scene.

## Directory boundary

```text
benchmarks/material_edit_v1/
  README.md                         author/operator guide
  public/                           only this package goes to contestants
    baseline.blend                  sanitized editable starting scene
    reference.png                   Blender target render
    task.md                         vendor-neutral task and mutation policy
    manifest.json                   version, camera, and render contract
    render_scored.py                neutral two-render helper
    README.md                       short contestant instructions
    SHA256SUMS.txt                  hashes of every other public file
  private/                          author and judge only; Git-ignored
    authoring_config.json           synthetic target values
    ground_truth.json               exact target objects, slots, parameters
    target.blend                     hidden perfect scene
    evaluator_config.json           frozen private hashes and judge thresholds
    masks/                          six private visible target-region masks
  tooling/                          author and judge code; never contestant input
    create_target.py
    package_run.py
    evaluate_run.py
    compare_results.py
  runs/<run_id>/                    isolated operator copy; Git-ignored
    input/                           verified public package copy
    workspace/                       fresh baseline and contestant scripts
    outputs/                         submitted renders, scene, report, manifest
  results/                          judge reports and review artifacts; Git-ignored
```

The repository ignores `private/`, `runs/*`, `results/*`, and generated Blender scene files outside the small frozen `public/baseline.blend` exception. The authoritative contestant package is the frozen contents of `public/`, not the repository root. A file being Git-ignored is not an access control boundary: the contestant process must receive a separate filesystem workspace with no path back to `private/`.

## Authoring and freezing the public package

Use these commands only in the authoring environment. They regenerate benchmark assets and must not be run after contestants begin without issuing a new benchmark version and hashes.

```powershell
$env:PYTHONPATH = (Resolve-Path .\src).Path
python -m blender_material_bench apply-scenario projects/example_room/project.yaml --scenario warm_neutral
blender -b outputs\example_room\scene\apartment.blend --python-exit-code 1 --python benchmarks\material_edit_v1\tooling\create_target.py -- --config benchmarks\material_edit_v1\private\authoring_config.json --root benchmarks\material_edit_v1
blender -b benchmarks\material_edit_v1\public\baseline.blend --python-exit-code 1 --python benchmarks\material_edit_v1\tooling\blender_probe.py -- --snapshot benchmarks\material_edit_v1\private\baseline_snapshot.json
blender -b benchmarks\material_edit_v1\private\target.blend --python-exit-code 1 --python benchmarks\material_edit_v1\tooling\blender_probe.py -- --snapshot benchmarks\material_edit_v1\private\target_snapshot.json --mask-config benchmarks\material_edit_v1\private\ground_truth.json --mask-dir benchmarks\material_edit_v1\private\masks
blender -b benchmarks\material_edit_v1\public\baseline.blend --python-exit-code 1 --python benchmarks\material_edit_v1\public\render_scored.py -- benchmarks\material_edit_v1\private\baseline_preview.png
python benchmarks\material_edit_v1\tooling\freeze_public.py --freeze
```

The authoring script removes unused alternate palette materials, Blender text blocks, and scenario metadata from the public baseline while retaining semantic object names. It saves the target separately, checks the geometry fingerprint, and renders `public/reference.png`. Before freezing, inspect the public `.blend` for unused target materials, target names or values, custom properties, text blocks, linked files, and scenario clues. Inspect every public text file for private paths or values. `SHA256SUMS.txt` must list **every** regular public file except itself; `package_run.py` refuses missing entries, altered bytes, unsafe links, or a version mismatch. Record the four required artifact hashes (`baseline.blend`, `reference.png`, `task.md`, and `manifest.json`) in the final benchmark report as well. Preserve `private/` separately in author-only storage if evaluation must be moved to another machine; it is deliberately absent from Git.

## Contestant contract

Read `public/task.md` for the full neutral instructions. Contestants may edit material assignments and shader appearance, including colors, roughness, metallic values, and material-only textures. They may split a shared material when necessary. They may not edit geometry, transforms, modifiers, UVs, collections, cameras, lights, world or render settings, use compositor recoloring, replace the apartment with an image plane, edit the reference, or post-process submitted renders externally.

The scored camera may be rendered **at most twice**: an initial `iteration_01.png`, then one corrective material edit pass and `iteration_02.png`. The final deliverables are `outputs/iteration_01.blend`, `iteration_01.png`, `iteration_02.png`, `final.blend`, `run_report.md`, and `run_manifest.json`. The first scene allows the judge to verify and measure the correction. No human may correct a contestant's scene.

## Prepare a public-only run

From the repository root, the operator creates a new ID. The package tool refuses an existing ID and copies only hash-verified public files.

```powershell
$runId = 'candidate-001'
python benchmarks\material_edit_v1\tooling\package_run.py --run-id $runId
```

The resulting `runs/<run_id>/` directory is an operator staging area **inside** the author repository. Do not point the contestant agent at this directory if its filesystem permissions let it traverse to `private/`. Copy this run into a separate directory outside the repository and give the fresh contestant session access only to that directory and the approved Blender executable:

```powershell
$source = (Resolve-Path (Join-Path 'benchmarks\material_edit_v1\runs' $runId)).Path
$sandboxParent = '/tmp/meb-contestant-sandboxes'
New-Item -ItemType Directory -Path $sandboxParent -Force | Out-Null
$sandbox = Join-Path $sandboxParent $runId
if (Test-Path -LiteralPath $sandbox) { throw "Contestant sandbox already exists: $sandbox" }
Copy-Item -LiteralPath $source -Destination $sandbox -Recurse
```

Confirm that the sandbox contains only `input/`, `workspace/`, and `outputs/`; the `input/` hashes must still match `SHA256SUMS.txt`. Start a fresh agent session with `$sandbox` as its sole writable/readable task workspace. Supply the agent only `input/task.md`, the files under `input/`, the Blender executable path, and the run output convention. Apply the same internet and time policy to every model. After the session ends, copy its `workspace/` and `outputs/` back into the operator run directory for auditing and evaluation; keep its frozen `input/` unchanged. An agent's final chat response is not a substitute for submitted files.

The neutral renderer is in `input/render_scored.py`. For example, from the isolated run directory:

```powershell
blender -b workspace\working.blend --python-exit-code 1 --python input\render_scored.py -- outputs\iteration_01.png
```

Each invocation of this helper counts as one scored render. Contestants must also count any scored camera render made by other means. The existing project `blender-material-bench render --reopen` command is unsuitable for this task because it reapplies a DesignSpec scenario and can overwrite contestant edits.

## Evaluation

From the author repository, after a run's submitted files have been returned:

```powershell
python benchmarks\material_edit_v1\tooling\evaluate_run.py --run-id candidate-001
python benchmarks\material_edit_v1\tooling\compare_results.py --results-dir benchmarks\material_edit_v1\results
```

The judge compares Blender probe snapshots against the frozen baseline. Object identity and count, mesh coordinates/topology/bounds, transforms, semantic roles, collection membership, modifier stacks/settings, UVs, camera and light transforms/settings, visibility, scene/world settings, and the harness geometry fingerprint are protected. Any protected difference is a **geometry hard fail**. A high material or image score cannot turn such a run into a pass.

Component metrics remain visible even when a summary score is computed. The current proposal allocates 20 points to object/slot targeting, 25 to comparable hidden material parameters, 35 to render similarity, 10 to scene hygiene, and 10 to self-correction. Efficiency is reported separately because model token and tool telemetry may be unavailable or incomparable. Targeting reports intended hits, misses, unintended edits, precision, and recall. Parameter comparison uses perceptual color difference where directly comparable, alongside roughness, metallic, and texture measurements. Render comparison reports whole-image and equal-weight private target-region color error and local SSIM. Hygiene records new, orphan, duplicate, and numeric-suffix materials. Self-correction compares the first and second renders and labels improvement, neutrality, or regression. The judge retains individual metrics and review artifacts rather than relying on one number.

The private target-region masks and target parameters stay on the judge side. The evaluator produces scene-diff details, per-region metrics, independent judge renders for both iterations, a reference/iterations contact sheet, and a structured human-review report. The review is best done blind to model identity until observations are recorded.

## Fairness and limitations

All runs use the same public package hashes, task text, Blender version, scored camera and render limit, machine/GPU where practical, filesystem permissions, internet policy, time limit if imposed, and a fresh session. No run inherits another run's `.blend` or scripts. The operator records model/provider/reasoning level, agent environment, start/end times, human interventions, render and Blender invocation counts, and usage metadata only when actually available. See `docs/model_benchmark_protocol.md` for the comparison procedure.

This is one apartment and one camera view. Some intended object instances are occluded, and roughness or subtle texture values cannot be uniquely inferred from one image. A contestant can infer semantic families from scene names, but the per-object targeting and numeric parameter scores still need human review. Cycles pixels may vary slightly across devices. The target is synthetic, and performance on this one task does not establish general Blender competence. No contestant result is created during benchmark authoring.

## Verification record for v1.0.0

- The public Blender scene has 164 objects, 13 assigned materials, no orphan materials, no Blender text or image datablocks, and no scenario property. The target and baseline have the same harness geometry fingerprint. Six private object masks contain between 11,547 and 165,184 scored pixels. The public text and Blender data passed `freeze_public.py --verify` and every public file matches `SHA256SUMS.txt`.
- The reference was rendered in Blender 5.2.1 LTS, Cycles/OptiX on an NVIDIA GeForce RTX 5060 Ti, 1200 × 900, 32 samples, denoised, fixed seed 7422, AgX Medium High Contrast, exposure −0.8. A separate target re-render differed by at most 1/255 per channel.
- The real-scene evaluator dry run scored the perfect target 100.00, unchanged baseline 15.00, moved-floor fixture **FAILED_GEOMETRY**, and target plus orphan material junk 90.00 with hygiene quality zero. The baseline-to-target correction was marked `improved`. The end-to-end synthetic package/judge fixture returned `EVALUATED`, with no contract issues and score above 99.999. No model was run.
- `RUN_BLENDER_TESTS=1 python -m pytest -q`: **63 passed**. All non-Blender unit and evaluator tests pass without Blender installed.

Git commit and remote delivery status are reported in the authoring session. The private ground truth and masks are deliberately not in Git.
