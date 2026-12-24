import time

import bpy


def device_setup(cpu=False):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    if not cpu:
        for backend in ("OPTIX", "CUDA"):
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                gpu = [d for d in prefs.devices if d.type == backend]
                if gpu:
                    for d in prefs.devices:
                        d.use = d in gpu
                    bpy.context.scene.cycles.device = "GPU"
                    return dict(backend=backend, devices=[d.name for d in gpu])
            except (TypeError, RuntimeError):
                pass
    bpy.context.scene.cycles.device = "CPU"
    return dict(backend="CPU", devices=["CPU"])


def render(camera, path, quality="preview", cpu=False):
    sc = bpy.context.scene
    sc.camera = bpy.data.objects[camera]
    plan = bool(sc.camera.get("plan"))
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.hide_render = plan and o.get("hide_in_plan", False)
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.resolution_x = 600 if plan else (800 if quality == "preview" else 1200)
    sc.render.resolution_y = 800 if plan else (600 if quality == "preview" else 900)
    sc.view_settings.exposure = 0 if plan else -0.8
    if plan:
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.view_settings.view_transform = "Standard"
        sh = sc.display.shading
        sh.light = "FLAT"
        sh.color_type = "MATERIAL"
        sh.show_shadows = False
        sh.show_cavity = True
        sh.show_object_outline = True
        sh.background_type = "VIEWPORT"
        sh.background_color = (1, 1, 1)
        device = dict(backend="WORKBENCH", devices=[])
    else:
        if quality == "preview":
            try:
                sc.render.engine = "BLENDER_EEVEE"
            except TypeError:
                sc.render.engine = "BLENDER_EEVEE_NEXT"
        else:
            sc.render.engine = "CYCLES"
        sc.view_settings.view_transform = "AgX"
        sc.view_settings.look = "AgX - Medium High Contrast"
        sc.cycles.samples = 32
        sc.cycles.use_denoising = True
        sc.cycles.seed = 7422
        sc.cycles.use_animated_seed = False
        device = device_setup(cpu) if quality == "final" else dict(backend="EEVEE", devices=[])
    path.parent.mkdir(parents=True, exist_ok=True)
    sc.render.filepath = str(path)
    start = time.perf_counter()
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        for o in bpy.data.objects:
            if o.type == "MESH":
                o.hide_render = False
    return dict(
        path=str(path), seconds=time.perf_counter() - start, camera=camera, quality=quality, device=device
    )
