"""GLB export plus actual Blender reimport; procedural patterns are not baked."""

import json
import struct

import bpy

from blender_material_bench.qa.geometry_fingerprint import bounds


def export_glb(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            obj.hide_set(False)
            obj.hide_render = False
            obj.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        use_selection=True,
        export_cameras=False,
        export_lights=False,
        export_extras=True,
        export_yup=True,
    )
    data = path.read_bytes()
    if len(data) < 20:
        raise ValueError("Invalid GLB header: truncated file")
    magic, version, size = struct.unpack("<4sII", data[:12])
    if magic != b"glTF" or version != 2 or size != len(data):
        raise ValueError("Invalid GLB header")
    length, kind = struct.unpack("<II", data[12:20])
    if 20 + length > len(data):
        raise ValueError("Invalid GLB JSON chunk length")
    doc = json.loads(data[20 : 20 + length])
    if kind != 0x4E4F534A or not doc.get("meshes"):
        raise ValueError("GLB has no meshes")
    return dict(
        path=str(path),
        bytes=len(data),
        mesh_count=len(doc["meshes"]),
        format_version=version,
        warning="Procedural patterns/surface masks are not baked; GLB uses approximate PBR base values.",
    )


def verify_reimport(path, before):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(path))
    bpy.context.view_layer.update()
    after = {o.get("semantic_id", o.name): bounds(o) for o in bpy.data.objects if o.type == "MESH"}
    if set(after) != set(before):
        raise ValueError("GLB roundtrip semantic object set changed")
    delta = max(
        abs(x - y)
        for name in after
        for a, b in zip(before[name]["bounds_mm"], after[name])
        for x, y in zip(a, b)
    )
    if delta > 0.1:
        raise ValueError(f"GLB roundtrip changed bounds by {delta} mm")
    return dict(passed=True, mesh_count=len(after), max_bounds_delta_mm=delta)
