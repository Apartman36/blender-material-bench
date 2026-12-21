"""Materials, visibility and timestamps are excluded from the geometry lock."""

import hashlib
import json


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def bounds(obj):
    from mathutils import Vector

    points = [obj.matrix_world @ Vector(p) for p in obj.bound_box]
    return [[round(fn(p[i] for p in points) * 1000, 3) for i in range(3)] for fn in (min, max)]


def snapshot(bpy):
    bpy.context.view_layer.update()

    def r(values):
        return [round(float(v), 7) for v in values]

    return {
        o.name: {
            "matrix": [r(row) for row in o.matrix_world],
            "vertices": [r(v.co) for v in o.data.vertices],
            "faces": [list(p.vertices) for p in o.data.polygons],
            "bounds_mm": bounds(o),
            "modifiers": [(m.name, m.type) for m in o.modifiers],
            "semantic_id": o.get("semantic_id", o.name),
        }
        for o in sorted(bpy.data.objects, key=lambda o: o.name)
        if o.type == "MESH"
    }


def assert_preserved(before, after):
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    if changed:
        raise ValueError(f"Geometry changed: {changed}")
    return digest(after)
