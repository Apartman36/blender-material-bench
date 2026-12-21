# MEB-v1.0.0 public package

This directory alone is the contestant input. It contains the unchanged-geometry starting scene, visual reference, task, rendering helper, manifest, and SHA-256 list. No private target scene or numeric answer is needed to work on the task.

On Windows, from an isolated run directory, edit a copy of `workspace/baseline.blend`. To render an edited saved scene:

```powershell
blender -b workspace\working.blend --python-exit-code 1 --python input\render_scored.py -- outputs\iteration_01.png
```

Use the same command with the corrected saved scene and `outputs\iteration_02.png` for the second and final contestant render. Save the corrected scene to `outputs\final.blend`. `input/` is the frozen package; do not edit it. `workspace/` is yours to edit. Read `task.md` for the mutation policy and submission contract.

`SHA256SUMS.txt` covers every public file other than itself. A run preparer verifies all hashes before copying. The public package version is `MEB-v1.0.0`.
