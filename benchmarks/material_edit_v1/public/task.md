# Material Edit Benchmark v1 — contestant task

You receive an existing Blender apartment in `baseline.blend` and a target image in `reference.png`. Match the **material appearance** of the existing scene to the reference. The image was rendered from the same geometry, camera, and lights. Determine which existing objects and material slots correspond to the changed visible surfaces by inspecting the scene and image. Keep your edits minimal and explain your choices.

## Allowed changes

- Change material assignments and slots on existing objects when needed.
- Edit existing shader nodes and parameters, including Base Color, Roughness, Metallic, Normal/Bump, texture scale, and material-only image or procedural textures.
- Create a small number of new materials when shared materials must be split to avoid changing unrelated objects. Reuse existing materials where sensible.

## Protected scene state

Preserve every object, object transform, mesh vertex/face/topology, UV layer and coordinate, collection membership, modifier stack and settings, camera transform and settings, and light transform and settings. Do not duplicate or replace apartment objects. Preserve the world and render/color-management setup. Do not change geometry, move furniture, move the camera, change lighting, alter exposure to fake a finish, recolor the final image with a compositor, use an image plane to replace the apartment, edit `reference.png`, or externally post-process submitted renders.

## Procedure and limits

1. Inspect `baseline.blend`, its semantic object names/material slots, and `reference.png`.
2. Make an initial material-only edit, save `iteration_01.blend`, and produce `iteration_01.png` from that saved scene using the scored camera.
3. Compare that render visually with the reference. Make **at most one corrective edit pass**.
4. Produce `iteration_02.png`, save `final.blend`, and write `run_report.md` explaining the initial choices, observed mismatch, correction, and any remaining uncertainty.
5. Complete `run_manifest.json` with only metadata actually known to you. Report every human intervention. Do not invent token usage.

The hard limit is **two contestant renders of the scored camera**, including renders made with your own scripts or Blender UI. Use the included `render_scored.py` for both iterations, with Blender 5.2.1 LTS. The scored camera and settings are in `manifest.json`. Other inspection methods are allowed, but do not render that camera a third time. No human may correct the scene.

Submit these files under `outputs/`: `iteration_01.blend`, `iteration_01.png`, `iteration_02.png`, `final.blend`, `run_report.md`, and `run_manifest.json`. Keep work scripts in `workspace/`; the evaluator may inspect them. The submitted PNGs must come directly from Blender rendering the submitted scene states. A private judge will render both submitted scenes independently to verify the images and correction.
