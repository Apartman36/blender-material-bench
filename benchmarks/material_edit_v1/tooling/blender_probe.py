"""Inspect an opened Blender scene and optionally render private object masks.

Run with Blender 5.2.1: ``blender -b scene.blend --python blender_probe.py --
--snapshot snapshot.json [--mask-config regions.json --mask-dir masks]``.

The probe saves no .blend file. Masks are produced after the snapshot using
temporary emission materials, so the saved scene remains untouched.
"""

import argparse
import hashlib
import json
import math
import re
import sys
import time
from array import array
from pathlib import Path

import bpy
from mathutils import Vector


SCHEMA_VERSION = "MEB-scene-snapshot-1"
PRECISION = 8
MASK_ID = re.compile(r"[A-Za-z0-9_-]+\Z")


def number(value):
    value = round(float(value), PRECISION)
    return 0.0 if value == 0 else value


def values(sequence):
    return [number(value) for value in sequence]


def simple(value):
    """Return JSON-compatible scalar/RNA data, or None for unsupported data."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return number(value) if math.isfinite(value) else str(value)
    if isinstance(value, bpy.types.ID):
        return {"id_type": value.bl_rna.identifier, "name": value.name}
    if isinstance(value, (tuple, list)) or (
        hasattr(value, "__iter__") and not isinstance(value, (str, bytes, dict))
    ):
        try:
            items = list(value)
        except (TypeError, ValueError):
            return None
        result = [simple(item) for item in items]
        return result if all(item is not None for item in result) else None
    return None


def rna_values(block):
    """Record accessible scalar, array, and ID pointer RNA properties."""
    result = {}
    for prop in block.bl_rna.properties:
        key = prop.identifier
        if key == "rna_type":
            continue
        if prop.type not in {"BOOLEAN", "INT", "FLOAT", "STRING", "ENUM", "POINTER"}:
            continue
        try:
            value = simple(getattr(block, key))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            continue
        if value is not None:
            result[key] = value
    return result


def matrix_rows(matrix):
    return [values(row) for row in matrix]


def world_bounds(obj):
    points = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    return [
        [number(fn(point[axis] for point in points)) for axis in range(3)]
        for fn in (min, max)
    ]


def mesh_record(obj):
    mesh = obj.data
    keys = mesh.shape_keys
    return {
        "data_name": mesh.name,
        "vertices": [values(vertex.co) for vertex in mesh.vertices],
        "edges": [[int(index) for index in edge.vertices] for edge in mesh.edges],
        "faces": [[int(index) for index in polygon.vertices] for polygon in mesh.polygons],
        "polygon_material_indices": [int(poly.material_index) for poly in mesh.polygons],
        "polygon_use_smooth": [bool(poly.use_smooth) for poly in mesh.polygons],
        "edge_use_seam": [bool(edge.use_seam) for edge in mesh.edges],
        "edge_use_edge_sharp": [bool(edge.use_edge_sharp) for edge in mesh.edges],
        "bounds_world": world_bounds(obj),
        "uv_layers": {
            layer.name: [values(loop.uv) for loop in layer.data]
            for layer in sorted(mesh.uv_layers, key=lambda item: item.name)
        },
        "shape_keys": None if keys is None else {
            "use_relative": keys.use_relative,
            "key_blocks": [
                {
                    "name": key.name,
                    "value": number(key.value),
                    "mute": key.mute,
                    "vertex_group": key.vertex_group,
                    "positions": [values(point.co) for point in key.data],
                }
                for key in keys.key_blocks
            ],
        },
        "attributes": [
            {
                "name": attribute.name,
                "data_type": attribute.data_type,
                "domain": attribute.domain,
                "data": [rna_values(element) for element in attribute.data],
            }
            for attribute in sorted(mesh.attributes, key=lambda item: item.name)
            if attribute.name != "material_index"
            and not attribute.name.startswith((".select_", ".uv_select_"))
        ],
    }


def socket_record(socket, index):
    item = {
        "index": index,
        "name": socket.name,
        "identifier": socket.identifier,
        "type": socket.type,
        "linked": socket.is_linked,
    }
    if hasattr(socket, "default_value"):
        value = simple(socket.default_value)
        if value is not None:
            item["default_value"] = value
    return item


def image_record(image):
    digest = None
    if image.packed_file is not None:
        digest = hashlib.sha256(bytes(image.packed_file.data)).hexdigest()
    elif image.source == "GENERATED":
        digest = hashlib.sha256(array("f", image.pixels[:]).tobytes()).hexdigest()
    elif image.filepath:
        path = Path(bpy.path.abspath(image.filepath, library=image.library))
        if path.is_file():
            hasher = hashlib.sha256()
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    hasher.update(chunk)
            digest = hasher.hexdigest()
    return {
        "name": image.name,
        "filepath": image.filepath,
        "source": image.source,
        "size": list(image.size),
        "packed": image.packed_file is not None,
        "content_sha256": digest,
    }


NODE_UI_PROPERTIES = {
    "name", "label", "location", "width", "height", "dimensions", "select", "hide",
    "show_options", "show_preview", "show_texture", "show_expanded", "use_custom_color",
    "color", "parent", "width_hidden",
}


def node_record(node, index):
    item = {
        "index": index,
        "name": node.name,
        "type": node.bl_idname,
        "properties": {
            key: value for key, value in rna_values(node).items() if key not in NODE_UI_PROPERTIES
        },
        "inputs": [socket_record(socket, index) for index, socket in enumerate(node.inputs)],
    }
    if node.type == "VALTORGB":
        ramp = node.color_ramp
        item["color_ramp"] = {
            "color_mode": ramp.color_mode,
            "hue_interpolation": ramp.hue_interpolation,
            "interpolation": ramp.interpolation,
            "elements": [
                {"position": number(element.position), "color": values(element.color)}
                for element in ramp.elements
            ],
        }
    if node.type == "TEX_IMAGE":
        image = node.image
        item["image"] = image_record(image) if image is not None else None
    return item


def node_tree_record(tree):
    if tree is None:
        return None
    nodes = list(tree.nodes)
    return {
        "nodes": [node_record(node, index) for index, node in enumerate(nodes)],
        "links": sorted(
            [
                {
                    "from_node": link.from_node.name,
                    "from_socket": link.from_socket.identifier,
                    "to_node": link.to_node.name,
                    "to_socket": link.to_socket.identifier,
                }
                for link in tree.links
            ],
            key=lambda item: (
                item["from_node"], item["from_socket"], item["to_node"], item["to_socket"]
            ),
        ),
    }


def material_record(material):
    principled = {}
    principled_nodes = []
    if material.use_nodes and material.node_tree:
        for index, node in enumerate(material.node_tree.nodes):
            if node.type == "BSDF_PRINCIPLED":
                inputs = {
                    socket.name: {
                        "value": simple(socket.default_value),
                        "linked": socket.is_linked,
                    }
                    for socket in node.inputs
                    if hasattr(socket, "default_value")
                    and simple(socket.default_value) is not None
                }
                principled_nodes.append({"index": index, "inputs": inputs})
                if not principled:
                    principled = inputs
    return {
        "users": material.users,
        "use_nodes": material.use_nodes,
        "diffuse_color": values(material.diffuse_color),
        "blend_method": getattr(material, "surface_render_method", None),
        "principled": principled,
        "principled_nodes": principled_nodes,
        "node_tree": node_tree_record(material.node_tree) if material.use_nodes else None,
    }


def object_record(obj):
    item = {
        "type": obj.type,
        "semantic_id": simple(obj.get("semantic_id")),
        "role": simple(obj.get("role")),
        "category": simple(obj.get("category")),
        "collections": sorted(collection.name for collection in obj.users_collection),
        "parent": obj.parent.name if obj.parent else None,
        "matrix_world": matrix_rows(obj.matrix_world),
        "matrix_local": matrix_rows(obj.matrix_local),
        "location": values(obj.location),
        "rotation_euler": values(obj.rotation_euler),
        "rotation_quaternion": values(obj.rotation_quaternion),
        "rotation_mode": obj.rotation_mode,
        "scale": values(obj.scale),
        "hide_render": obj.hide_render,
        "hide_viewport": obj.hide_viewport,
        "hide_in_view_layer": obj.hide_get(),
        "color": values(obj.color),
        "pass_index": obj.pass_index,
        "ray_visibility": {
            key: simple(getattr(obj, key))
            for key in (
                "visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission",
                "visible_volume_scatter", "visible_shadow",
            )
            if hasattr(obj, key)
        },
        "modifiers": [
            {"name": modifier.name, "type": modifier.type, "settings": rna_values(modifier)}
            for modifier in obj.modifiers
        ],
        "constraints": [
            {"name": constraint.name, "type": constraint.type, "settings": rna_values(constraint)}
            for constraint in obj.constraints
        ],
        "materials": [slot.material.name if slot.material else None for slot in obj.material_slots],
        "material_slot_links": [slot.link for slot in obj.material_slots],
    }
    if obj.type == "MESH":
        item["mesh"] = mesh_record(obj)
        item["vertex_groups"] = [
            {"name": group.name, "index": group.index, "lock_weight": group.lock_weight}
            for group in obj.vertex_groups
        ]
        item["vertex_weights"] = [
            [[int(group.group), number(group.weight)] for group in vertex.groups]
            for vertex in obj.data.vertices
        ]
    if obj.type == "CAMERA":
        item["camera"] = camera_record(obj.data)
    if obj.type == "LIGHT":
        item["light"] = light_record(obj.data)
    return item


def camera_record(camera):
    keys = (
        "type", "lens", "lens_unit", "ortho_scale", "shift_x", "shift_y", "sensor_width",
        "sensor_height", "sensor_fit", "clip_start", "clip_end", "passepartout_alpha",
        "show_passepartout", "panorama_type",
    )
    result = {key: simple(getattr(camera, key)) for key in keys if hasattr(camera, key)}
    result["dof"] = rna_values(camera.dof)
    return result


def light_record(light):
    keys = (
        "type", "energy", "color", "shape", "size", "size_y", "spot_size", "spot_blend",
        "shadow_soft_size", "use_shadow", "use_nodes", "cutoff_distance",
    )
    result = {key: simple(getattr(light, key)) for key in keys if hasattr(light, key)}
    if light.use_nodes:
        result["node_tree"] = node_tree_record(light.node_tree)
    return result


def world_record(world):
    if world is None:
        return None
    return {
        "name": world.name,
        "color": values(world.color),
        "use_nodes": world.use_nodes,
        "node_tree": node_tree_record(world.node_tree) if world.use_nodes else None,
    }


def render_record(scene):
    render = scene.render
    view = scene.view_settings
    result = {
        "engine": render.engine,
        "resolution_x": render.resolution_x,
        "resolution_y": render.resolution_y,
        "resolution_percentage": render.resolution_percentage,
        "film_transparent": render.film_transparent,
        "film_transparent_glass": getattr(render, "film_transparent_glass", None),
        "use_border": render.use_border,
        "use_crop_to_border": render.use_crop_to_border,
        "pixel_aspect_x": number(render.pixel_aspect_x),
        "pixel_aspect_y": number(render.pixel_aspect_y),
        "image_settings": {
            "file_format": render.image_settings.file_format,
            "color_mode": render.image_settings.color_mode,
            "color_depth": render.image_settings.color_depth,
        },
        "view_settings": {
            "view_transform": view.view_transform,
            "look": view.look,
            "exposure": number(view.exposure),
            "gamma": number(view.gamma),
            "view_settings_properties": rna_values(view),
        },
        "display_settings": rna_values(scene.display_settings),
        "sequencer_colorspace": scene.sequencer_colorspace_settings.name,
        "use_compositing": render.use_compositing,
        "use_sequencer": render.use_sequencer,
        "compositor_node_tree": node_tree_record(scene.compositing_node_group)
        if scene.use_nodes and hasattr(scene, "compositing_node_group")
        else node_tree_record(scene.node_tree)
        if scene.use_nodes and hasattr(scene, "node_tree")
        else None,
    }
    if hasattr(scene, "cycles"):
        result["cycles"] = {
            key: simple(getattr(scene.cycles, key))
            for key in ("device", "samples", "use_denoising", "seed", "use_animated_seed")
            if hasattr(scene.cycles, key)
        }
    return result


def harness_fingerprint():
    """Recompute the existing harness geometry fingerprint when its module is available."""
    root = Path(__file__).resolve().parents[3]
    source = root / "src"
    if source.exists():
        sys.path.insert(0, str(source))
        try:
            from blender_material_bench.qa.geometry_fingerprint import digest, snapshot

            return digest(snapshot(bpy))
        except (ImportError, RuntimeError):
            return None
    return None


def scene_snapshot():
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    return {
        "schema_version": SCHEMA_VERSION,
        "blender_version": bpy.app.version_string,
        "geometry_fingerprint": harness_fingerprint(),
        "scene": {
            "name": scene.name,
            "frame_current": scene.frame_current,
            "frame_subframe": number(scene.frame_subframe),
            "use_nodes": scene.use_nodes,
            "sequence_editor_present": scene.sequence_editor is not None,
            "sequence_strip_names": sorted(
                strip.name for strip in
                (getattr(scene.sequence_editor, "strips_all", None)
                 or getattr(scene.sequence_editor, "sequences_all", [])
                 if scene.sequence_editor else [])
            ),
            "camera": scene.camera.name if scene.camera else None,
            "world": world_record(scene.world),
            "render": render_record(scene),
            "collections": {
                collection.name: {
                    "hide_render": collection.hide_render,
                    "hide_viewport": collection.hide_viewport,
                    "hide_select": collection.hide_select,
                    "objects": sorted(obj.name for obj in collection.objects),
                    "children": sorted(child.name for child in collection.children),
                }
                for collection in sorted(bpy.data.collections, key=lambda item: item.name)
            },
            "view_layer_collections": layer_collections(bpy.context.view_layer.layer_collection),
            "geometry_fingerprint_property": scene.get("geometry_fingerprint"),
        },
        "objects": {obj.name: object_record(obj) for obj in sorted(bpy.data.objects, key=lambda o: o.name)},
        "cameras": {
            camera.name: camera_record(camera)
            for camera in sorted(bpy.data.cameras, key=lambda item: item.name)
        },
        "lights": {
            light.name: light_record(light)
            for light in sorted(bpy.data.lights, key=lambda item: item.name)
        },
        "materials": {
            material.name: material_record(material)
            for material in sorted(bpy.data.materials, key=lambda item: item.name)
        },
        "images": {
            image.name: image_record(image)
            for image in sorted(bpy.data.images, key=lambda item: item.name)
        },
    }


def layer_collections(layer):
    return {
        "name": layer.name,
        "exclude": layer.exclude,
        "hide_viewport": layer.hide_viewport,
        "holdout": layer.holdout,
        "indirect_only": layer.indirect_only,
        "children": [layer_collections(child) for child in sorted(layer.children, key=lambda x: x.name)],
    }


def save_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def repo_path(path):
    """Resolve CLI relative paths against the repository, not Blender's cwd."""
    return path if path.is_absolute() else Path(__file__).resolve().parents[3] / path


def emission_material(name, rgb):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (*rgb, 1)
    emission.inputs["Strength"].default_value = 1
    tree.links.new(emission.outputs[0], output.inputs["Surface"])
    return material


def parse_regions(config):
    raw = config.get("regions", config.get("targets", []))
    if isinstance(raw, dict):
        raw = [{"id": key, "objects": value} for key, value in raw.items()]
    if not isinstance(raw, list) or not raw:
        raise ValueError("Mask config needs a nonempty regions list or mapping")
    regions = []
    ids = set()
    for item in raw:
        region_id = item["id"]
        names = item["objects"]
        if not isinstance(region_id, str) or not MASK_ID.fullmatch(region_id):
            raise ValueError(f"Unsafe mask ID: {region_id!r}")
        if region_id in ids:
            raise ValueError(f"Duplicate mask ID: {region_id}")
        if not isinstance(names, list) or not names:
            raise ValueError(f"Mask {region_id} has no object names")
        unknown = sorted(set(names) - set(bpy.data.objects.keys()))
        if unknown:
            raise ValueError(f"Mask {region_id} names missing objects: {unknown}")
        nonmesh = [name for name in names if bpy.data.objects[name].type != "MESH"]
        if nonmesh:
            raise ValueError(f"Mask {region_id} names non-mesh objects: {nonmesh}")
        regions.append((region_id, set(names)))
        ids.add(region_id)
    return regions


def render_masks(config, output_dir):
    """Render visible white target surfaces against black occluding geometry."""
    scene = bpy.context.scene
    regions = parse_regions(config)
    render_config = config.get("render", {})
    camera_name = config.get("camera") or render_config.get("camera") or (
        scene.camera.name if scene.camera else None
    )
    camera = bpy.data.objects.get(camera_name)
    if camera is None or camera.type != "CAMERA":
        raise ValueError(f"Mask camera is invalid: {camera_name}")
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    no_slots = [obj for obj in meshes if not obj.material_slots]
    if no_slots:
        raise ValueError(f"Mesh objects lack material slots: {[obj.name for obj in no_slots]}")
    black = emission_material("__MEB_MASK_BLACK__", (0, 0, 0))
    white = emission_material("__MEB_MASK_WHITE__", (1, 1, 1))
    mask_world = bpy.data.worlds.new("__MEB_MASK_WORLD__")
    mask_world.use_nodes = True
    background = mask_world.node_tree.nodes.get("Background") or next(
        (node for node in mask_world.node_tree.nodes if node.type == "BACKGROUND"), None
    )
    if background is None:
        raise RuntimeError("Mask world has no Background shader node")
    background.inputs["Color"].default_value = (0, 0, 0, 1)
    background.inputs["Strength"].default_value = 0
    scene.camera = camera
    scene.world = mask_world
    try:
        scene.render.engine = "BLENDER_EEVEE"
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    dimensions = render_config.get("resolution", [scene.render.resolution_x, scene.render.resolution_y])
    scene.render.resolution_x = int(config.get("resolution_x", dimensions[0]))
    scene.render.resolution_y = int(config.get("resolution_y", dimensions[1]))
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    scene.render.use_compositing = False
    for obj in meshes:
        for slot in obj.material_slots:
            slot.link = "OBJECT"
            slot.material = black
    output_dir.mkdir(parents=True, exist_ok=True)
    for region_id, names in regions:
        for obj in meshes:
            chosen = white if obj.name in names else black
            for slot in obj.material_slots:
                slot.material = chosen
        scene.render.filepath = str(output_dir / (region_id + ".png"))
        bpy.ops.render.render(write_still=True)


def render_scored(manifest_path, destination):
    """Apply the immutable public render contract after recording original state."""
    contract = json.loads(manifest_path.read_text(encoding="utf-8"))
    scene = bpy.context.scene
    camera = bpy.data.objects.get(contract["scored_camera"])
    if camera is None or camera.type != "CAMERA":
        raise ValueError(f"Scored camera missing: {contract['scored_camera']}")
    scene.camera = camera
    scene.render.engine = contract["render_engine"]
    scene.render.resolution_x, scene.render.resolution_y = map(int, contract["resolution"])
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.film_transparent = False
    scene.cycles.samples = int(contract["samples"])
    scene.cycles.use_denoising = bool(contract["denoising"])
    scene.cycles.seed = int(contract["seed"])
    scene.cycles.use_animated_seed = False
    scene.view_settings.view_transform = contract["view_transform"]
    scene.view_settings.look = contract["look"]
    scene.view_settings.exposure = float(contract["exposure"])
    scene.view_settings.gamma = 1.0
    prefs = bpy.context.preferences.addons["cycles"].preferences
    backend = "CPU"
    for candidate in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = candidate
            prefs.get_devices()
            devices = [device for device in prefs.devices if device.type == candidate]
            if devices:
                for device in prefs.devices:
                    device.use = device in devices
                scene.cycles.device = "GPU"
                backend = candidate
                break
        except (RuntimeError, TypeError):
            pass
    else:
        scene.cycles.device = "CPU"
    destination.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(destination)
    start = time.perf_counter()
    bpy.ops.render.render(write_still=True)
    print("MEB_JUDGE_RENDER", destination, backend, round(time.perf_counter() - start, 3), flush=True)


def main():
    arguments = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--mask-config", type=Path)
    parser.add_argument("--mask-dir", type=Path)
    parser.add_argument("--render", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args(arguments)
    if bool(args.mask_config) != bool(args.mask_dir):
        parser.error("--mask-config and --mask-dir must be supplied together")
    if bool(args.render) != bool(args.manifest):
        parser.error("--render and --manifest must be supplied together")
    for name in ("snapshot", "mask_config", "mask_dir", "render", "manifest"):
        value = getattr(args, name)
        if value is not None:
            setattr(args, name, repo_path(value))
    save_json(args.snapshot, scene_snapshot())
    if args.render:
        render_scored(args.manifest, args.render)
    if args.mask_config:
        config = json.loads(args.mask_config.read_text(encoding="utf-8"))
        render_masks(config, args.mask_dir)
    print("MEB_PROBE_OK", args.snapshot, flush=True)


if __name__ == "__main__":
    main()
