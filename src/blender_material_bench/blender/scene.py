import bpy
from mathutils import Vector


def setup_rig(project, objects):
    scene = bpy.context.scene
    cameras = project.get("cameras", [])
    lo = [min(o["bounds_mm"][0][i] for o in objects.values()) for i in range(3)]
    hi = [max(o["bounds_mm"][1][i] for o in objects.values()) for i in range(3)]
    center = [(a + b) / 2 for a, b in zip(lo, hi)]
    span = max(hi[0] - lo[0], hi[1] - lo[1])
    if not cameras:
        cameras = [
            dict(
                id="TOP_ORTHO",
                position_mm=[center[0], center[1], hi[2] + span],
                target_mm=[center[0], center[1], 0],
                ortho_scale_mm=span * 1.25,
                lens_mm=32,
                shift_y=0,
                plan=True,
            )
        ]
    for name in ("CAMERAS", "LIGHTS"):
        if name not in bpy.data.collections:
            scene.collection.children.link(bpy.data.collections.new(name))
    for c in cameras:
        data = bpy.data.cameras.new(c["id"])
        obj = bpy.data.objects.new(c["id"], data)
        bpy.data.collections["CAMERAS"].objects.link(obj)
        obj.location = Vector(c["position_mm"]) / 1000
        obj.rotation_euler = (
            (Vector(c["target_mm"]) / 1000 - obj.location).to_track_quat("-Z", "Y").to_euler()
        )
        obj["plan"] = c["plan"]
        data.lens = c["lens_mm"]
        data.shift_y = c["shift_y"]
        data.clip_start = 0.02
        data.clip_end = 1000
        if c["ortho_scale_mm"]:
            data.type = "ORTHO"
            data.ortho_scale = c["ortho_scale_mm"] / 1000
    lights = project.get("lights", []) or [
        dict(
            id="AREA_DEFAULT",
            position_mm=[center[0], center[1], hi[2] - 100],
            target_mm=[center[0], center[1], 0],
            power_w=200,
            size_mm=span / 2,
            color=[1, 1, 1],
        )
    ]
    for item in lights:
        data = bpy.data.lights.new(item["id"], "AREA")
        obj = bpy.data.objects.new(item["id"], data)
        bpy.data.collections["LIGHTS"].objects.link(obj)
        data.energy = item["power_w"]
        data.shape = "DISK"
        data.size = item["size_mm"] / 1000
        data.color = item["color"]
        if item.get("size_y_mm"):
            data.shape = "RECTANGLE"
            data.size_y = item["size_y_mm"] / 1000
        obj.location = Vector(item["position_mm"]) / 1000
        obj.rotation_euler = (
            (Vector(item["target_mm"]) / 1000 - obj.location).to_track_quat("-Z", "Y").to_euler()
        )
    scene.world = bpy.data.worlds.new("WORLD")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.78, 0.85, 1, 1)
    scene.world.node_tree.nodes["Background"].inputs[1].default_value = 0.35
    scene.camera = bpy.data.objects[cameras[0]["id"]]
    return [c["id"] for c in cameras]
