import json
import math

import bpy

MM = 0.001


def cube(center_mm, size_mm, rotation_deg=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=[v * MM for v in center_mm])
    obj = bpy.context.object
    obj.dimensions = [v * MM for v in size_mm]
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.rotation_euler = [math.radians(v) for v in rotation_deg]
    return obj


def cut(obj, cutout):
    cutter = cube(cutout["center_mm"], cutout["size_mm"], cutout.get("rotation_deg", (0, 0, 0)))
    import bmesh

    def volume(target):
        mesh = bmesh.new()
        mesh.from_mesh(target.data)
        value = abs(mesh.calc_volume())
        mesh.free()
        return value

    before_volume = volume(obj)
    mod = obj.modifiers.new("opening_cut", "BOOLEAN")
    mod.operation = "DIFFERENCE"
    mod.solver = "EXACT"
    mod.object = cutter
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter, do_unlink=True)
    if before_volume - volume(obj) <= 1e-12:
        raise ValueError(f"Cutout does not remove volume from {obj.name}; check its position and size")


def primitive(e):
    kind = e["kind"]
    if kind == "box":
        obj = cube(e["center_mm"], e["size_mm"], e["rotation_deg"])
        obj.scale = e["scale"]
    elif kind == "wall":
        a, b = e["start_mm"], e["end_mm"]
        obj = cube(
            [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, e["base_mm"] + e["height_mm"] / 2],
            [math.dist(a, b), e["thickness_mm"], e["height_mm"]],
            [0, 0, math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))],
        )
    elif kind == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=e["segments"],
            radius=e["radius_mm"] * MM,
            depth=e["depth_mm"] * MM,
            location=[v * MM for v in e["center_mm"]],
        )
        obj = bpy.context.object
        obj.rotation_euler = [math.radians(v) for v in e["rotation_deg"]]
        obj.scale = e["scale"]
    elif kind == "prism":
        points = e["polygon_mm"]
        n = len(points)
        signed = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
        if signed < 0:
            points = list(reversed(points))
        vertices = [(x * MM, y * MM, z * MM) for z in (e["bottom_mm"], e["top_mm"]) for x, y in points]
        faces = [tuple(reversed(range(n))), tuple(range(n, 2 * n))] + [
            (i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n)
        ]
        mesh = bpy.data.meshes.new(e["id"] + "_mesh")
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(e["id"], mesh)
        bpy.context.scene.collection.objects.link(obj)
    else:
        raise ValueError(f"Unsupported primitive: {kind}")
    return obj


def build(spec):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.scale_length = 1
    sc.unit_settings.length_unit = "MILLIMETERS"
    for name in sorted({e["collection"] for e in spec["entities"]}):
        sc.collection.children.link(bpy.data.collections.new(name))
    for e in sorted(spec["entities"], key=lambda x: x["id"]):
        obj = primitive(e)
        obj.name = e["id"]
        for collection in list(obj.users_collection):
            collection.objects.unlink(obj)
        bpy.data.collections[e["collection"]].objects.link(obj)
        for key in ("id", "category", "role", "hide_in_plan", "collision_check"):
            obj["semantic_id" if key == "id" else key] = e[key]
        obj["provenance_json"] = json.dumps(
            {"provenance": e["provenance"], "field_provenance": e["field_provenance"]}, ensure_ascii=False
        )
        for cutout in e["cutouts"]:
            cut(obj, cutout)
    for opening in spec["openings"]:
        if opening["mode"] == "cut_wall":
            for wall_id in opening["wall_ids"]:
                cut(bpy.data.objects[wall_id], opening)
    bpy.context.view_layer.update()
    sc["project_id"] = spec["project_id"]
    sc["geometry_schema_version"] = spec["schema_version"]
    sc["geometry_spec_json"] = json.dumps(spec, ensure_ascii=False)
    return sc
