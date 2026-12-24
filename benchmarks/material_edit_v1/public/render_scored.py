"""Render the currently open scene with the public MEB-v1 scored camera contract.

Example: blender -b workspace.blend --python input/render_scored.py -- outputs/iteration_01.png
This script does not save or edit the .blend. Each invocation is one scored render.
"""

import json
import sys
import time
from pathlib import Path

import bpy


def configure():
    manifest = json.loads((Path(__file__).resolve().parent / "manifest.json").read_text(encoding="utf-8"))
    scene = bpy.context.scene
    camera = bpy.data.objects.get(manifest["scored_camera"])
    if camera is None or camera.type != "CAMERA":
        raise RuntimeError("Scored camera is missing")
    scene.camera = camera
    scene.render.engine = manifest["render_engine"]
    scene.render.resolution_x, scene.render.resolution_y = manifest["resolution"]
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.cycles.samples = int(manifest["samples"])
    scene.cycles.use_denoising = bool(manifest["denoising"])
    scene.cycles.seed = int(manifest["seed"])
    scene.cycles.use_animated_seed = False
    scene.view_settings.view_transform = manifest["view_transform"]
    scene.view_settings.look = manifest["look"]
    scene.view_settings.exposure = float(manifest["exposure"])
    scene.view_settings.gamma = 1.0
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            devices = [d for d in prefs.devices if d.type == backend]
            if devices:
                for device in prefs.devices:
                    device.use = device in devices
                scene.cycles.device = "GPU"
                return backend
        except (RuntimeError, TypeError):
            pass
    scene.cycles.device = "CPU"
    return "CPU"


def main():
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    if len(args) != 1:
        raise ValueError("Pass exactly one output PNG path after --")
    destination = Path(args[0]).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    backend = configure()
    bpy.context.scene.render.filepath = str(destination)
    start = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    print("MEB_RENDER", destination, backend, round(time.perf_counter() - start, 3), flush=True)


if __name__ == "__main__":
    main()
