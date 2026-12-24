"""Deterministic, host-side metrics for Material Edit Benchmark v1.

This module has no Blender dependency and contains no private target values. Blender
snapshots are produced by ``blender_probe.py``. All image comparisons use the
original pixel grid; a dimension mismatch is an error, never silently resized.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Mapping

from PIL import Image


def _same(a, b, tolerance=1e-6):
    """Compare JSON values, allowing only bounded floating point roundoff."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isfinite(a) and math.isfinite(b) and abs(a - b) <= tolerance
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k], tolerance) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y, tolerance) for x, y in zip(a, b))
    return a == b


def geometry_metrics(baseline: Mapping, candidate: Mapping, tolerance=1e-6):
    """Hard-gate protected scene state in two Blender probe snapshots.

    Materials, material slots, polygon material indices, and material node graphs
    are deliberately excluded. Every object name/type, transform, mesh shape and
    UV, modifier stack, collection membership, camera, light, world, and scene
    render/view setting is protected. ``violations`` contains one item per changed
    protected category/object; no material quality can override ``hard_fail``.
    """
    before = baseline.get("objects", {})
    after = candidate.get("objects", {})
    violations = []
    for name in sorted(before.keys() - after.keys()):
        violations.append({"category": "object_deleted", "object": name})
    for name in sorted(after.keys() - before.keys()):
        violations.append({"category": "object_added", "object": name})
    for name in sorted(before.keys() & after.keys()):
        left, right = before[name], after[name]
        for field, category in (
            ("type", "object_type"),
            ("matrix_world", "transform"),
            ("matrix_local", "transform"),
            ("location", "transform"),
            ("rotation_euler", "transform"),
            ("rotation_quaternion", "transform"),
            ("rotation_mode", "transform"),
            ("scale", "transform"),
            ("parent", "transform"),
            ("collections", "collection_membership"),
            ("modifiers", "modifier"),
            ("semantic_id", "semantic_id"),
            ("role", "role"),
            ("category", "category"),
            ("hide_render", "visibility"),
            ("hide_viewport", "visibility"),
            ("hide_in_view_layer", "visibility"),
            ("constraints", "constraint"),
        ):
            if not _same(left.get(field), right.get(field), tolerance):
                violations.append({"category": category, "object": name, "field": field})
        # Face material indices and slot assignments are an allowed appearance edit.
        left_mesh = {k: v for k, v in (left.get("mesh") or {}).items()
                     if k not in {"polygon_material_indices", "material_indices", "materials"}}
        right_mesh = {k: v for k, v in (right.get("mesh") or {}).items()
                      if k not in {"polygon_material_indices", "material_indices", "materials"}}
        if not _same(left_mesh, right_mesh, tolerance):
            violations.append({"category": "mesh_or_uv", "object": name})
        # Catch additional protected fields added to later probe versions.
        known = {"type", "matrix_world", "matrix_local", "location", "rotation_euler",
                 "rotation_quaternion", "rotation_mode", "scale", "parent", "collections",
                 "modifiers", "semantic_id", "role", "category", "hide_render",
                 "hide_viewport", "hide_in_view_layer", "constraints", "mesh", "materials",
                 "material_slot_links"}
        other_left = {k: v for k, v in left.items() if k not in known}
        other_right = {k: v for k, v in right.items() if k not in known}
        if not _same(other_left, other_right, tolerance):
            violations.append({"category": "other_object_state", "object": name})
    for field, category in (("cameras", "camera"), ("lights", "light"), ("scene", "scene")):
        if not _same(baseline.get(field, {}), candidate.get(field, {}), tolerance):
            violations.append({"category": category, "object": None})
    if ("geometry_fingerprint" in baseline and "geometry_fingerprint" in candidate
            and baseline["geometry_fingerprint"] != candidate["geometry_fingerprint"]):
        violations.append({"category": "geometry_fingerprint", "object": None})
    counts = {}
    for item in violations:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    return {"hard_fail": bool(violations), "violations": violations, "counts": counts,
            "baseline_object_count": len(before), "candidate_object_count": len(after)}


def _slot_names(obj):
    slots = obj.get("materials", [])
    if isinstance(slots, dict):
        slots = slots.get("slots", [])
    result = []
    for slot in slots:
        result.append(slot.get("material") or slot.get("name") if isinstance(slot, dict) else slot)
    return result


def _quantize(value, decimals):
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return str(value)
        rounded = round(float(value), decimals)
        return 0.0 if rounded == 0 else rounded
    if isinstance(value, dict):
        return {k: _quantize(v, decimals) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_quantize(v, decimals) for v in value]
    return value


def _reachable_nodes(tree):
    raw_nodes = {node.get("name"): node for node in tree.get("nodes", [])}
    links = tree.get("links", [])
    outputs = {name for name, node in raw_nodes.items()
               if node.get("type") == "ShaderNodeOutputMaterial"
               and node.get("properties", {}).get("is_active_output", True)}
    if not outputs:
        outputs = {name for name, node in raw_nodes.items()
                   if node.get("type") == "ShaderNodeOutputMaterial"}
    reachable = set(outputs)
    if reachable:
        frontier = list(reachable)
        while frontier:
            target = frontier.pop()
            for link in links:
                source = link.get("from_node")
                if link.get("to_node") == target and source in raw_nodes and source not in reachable:
                    reachable.add(source)
                    frontier.append(source)
    else:
        reachable = set(raw_nodes)
    return raw_nodes, reachable


def _material_content(snapshot, name, tolerance=1e-6):
    if name is None:
        return None
    material = snapshot.get("materials", {}).get(name)
    if material is None:
        return {"missing_material": name}
    decimals = max(0, -math.floor(math.log10(tolerance))) if tolerance and tolerance > 0 else None
    if not material.get("use_nodes"):
        diffuse = material.get("diffuse_color")
        if decimals is not None:
            diffuse = _quantize(diffuse, decimals)
        return {"use_nodes": False, "diffuse_color": diffuse,
                "blend_method": material.get("blend_method")}
    tree = material.get("node_tree") or {}
    links = tree.get("links", [])
    # Ignore inert nodes disconnected from the active shader output.
    raw_nodes, reachable = _reachable_nodes(tree)
    ui_properties = {
        "name", "label", "width", "height", "hide", "select", "show_options",
        "show_preview", "show_texture", "use_custom_color", "color_tag",
        "warning_propagation",
    }
    def content(node):
        item = {"type": node.get("type"),
                "properties": {k: v for k, v in node.get("properties", {}).items()
                               if k not in ui_properties and not k.startswith("bl_")},
                "inputs": [{"identifier": socket.get("identifier"),
                            "type": socket.get("type"),
                            "default_value": socket.get("default_value")
                            if not socket.get("linked") else None}
                           for socket in node.get("inputs", [])]}
        if "color_ramp" in node:
            item["color_ramp"] = node["color_ramp"]
        if "image" in node:
            image = node["image"]
            item["image"] = ({k: v for k, v in image.items() if k != "name"}
                             if isinstance(image, dict) else image)
        return _quantize(item, decimals) if decimals is not None else item
    node_hash = {name: _canonical_hash(content(raw_nodes[name])) for name in reachable}
    shader_links = sorted(
        [node_hash[link["from_node"]], link.get("from_socket"),
         node_hash[link["to_node"]], link.get("to_socket")]
        for link in links
        if link.get("from_node") in reachable and link.get("to_node") in reachable
    )
    return {"use_nodes": True, "blend_method": material.get("blend_method"),
            "nodes": sorted(node_hash.values()), "links": shader_links}


def _polygon_indices(obj):
    mesh = obj.get("mesh") or {}
    return mesh.get("polygon_material_indices", mesh.get("material_indices", []))


def changed_material_slots(baseline: Mapping, candidate: Mapping, tolerance=1e-6):
    """Return effective changed ``(object_name, slot_index)`` pairs.

    The assigned material's content is compared per user object. Editing a shared
    material therefore changes every object that uses it, even if no slot name
    changes. Renaming/copying an identical material is not an appearance change.
    """
    changed = set()
    old_objects = baseline.get("objects", {})
    new_objects = candidate.get("objects", {})
    for name in old_objects.keys() & new_objects.keys():
        old_slots = _slot_names(old_objects[name])
        new_slots = _slot_names(new_objects[name])
        for index in range(max(len(old_slots), len(new_slots))):
            old_name = old_slots[index] if index < len(old_slots) else None
            new_name = new_slots[index] if index < len(new_slots) else None
            if not _same(_material_content(baseline, old_name, tolerance),
                         _material_content(candidate, new_name, tolerance), tolerance):
                changed.add((name, index))
        old_indices = _polygon_indices(old_objects[name])
        new_indices = _polygon_indices(new_objects[name])
        if not _same(old_indices, new_indices, tolerance):
            changed.update((name, index) for index in set(old_indices) | set(new_indices))
    return changed


def targeting_metrics(baseline: Mapping, candidate: Mapping, target_slots: Mapping[str, list[int]]):
    """Measure intended, missed, and unintended effective material edits.

    ``target_slots`` maps exact baseline object names to allowed slot indexes.
    The map is derived privately from ground truth, not the public package.
    """
    expected = {(name, int(index)) for name, indices in target_slots.items() for index in indices}
    actual = changed_material_slots(baseline, candidate)
    hit = actual & expected
    missed = expected - actual
    extra = actual - expected
    precision = len(hit) / len(actual) if actual else 0.0
    recall = len(hit) / len(expected) if expected else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    def encode(values):
        return [{"object": name, "slot": index} for name, index in sorted(values)]
    return {"intended_edited": encode(hit), "intended_missed": encode(missed),
            "unintended_edited": encode(extra), "all_edited": encode(actual),
            "precision": precision, "recall": recall, "f1": f1}


def _canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def hygiene_metrics(baseline: Mapping, candidate: Mapping, creation_soft_limit=10):
    """Measure new/orphan/duplicate material datablocks without inspecting names for answers.

    Existing baseline orphan materials are not charged to the contestant. A new
    duplicate is a new material whose appearance content equals another material.
    The soft limit is intentionally generous because splitting a shared material
    into a few object-specific materials may be the correct edit.
    """
    old = baseline.get("materials", {})
    new = candidate.get("materials", {})
    added = sorted(new.keys() - old.keys())
    used = {name for obj in candidate.get("objects", {}).values() for name in _slot_names(obj) if name}
    orphans = sorted(set(added) - used)
    hashes = {name: _canonical_hash(_material_content(candidate, name)) for name in new}
    duplicates = sorted(name for name in added if any(
        other != name and hashes[name] == content_hash for other, content_hash in hashes.items()))
    suffixes = sorted(name for name in added if re.search(r"\.\d{3}$", name))
    excess = max(0, len(added) - creation_soft_limit)
    penalty = 0.12 * len(orphans) + 0.06 * len(duplicates) + 0.03 * len(suffixes) + 0.04 * excess
    return {"new_materials": added, "new_orphans": orphans,
            "new_exact_duplicates": duplicates, "new_numeric_suffixes": suffixes,
            "deleted_materials": sorted(old.keys() - new.keys()),
            "new_material_count": len(added), "quality": max(0.0, 1.0 - penalty)}


def linear_rgb_to_lab(color):
    """Convert Blender linear Rec.709/D65 RGB to CIELAB; alpha is ignored."""
    if len(color) < 3:
        raise ValueError("Expected RGB color with at least 3 channels")
    r, g, b = (float(value) for value in color[:3])
    if not all(math.isfinite(channel) for channel in (r, g, b)):
        raise ValueError("RGB channels must be finite numbers")
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883
    delta = 6 / 29
    def f(value):
        return value ** (1 / 3) if value > delta ** 3 else value / (3 * delta ** 2) + 4 / 29
    fx, fy, fz = f(x), f(y), f(z)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def delta_e_2000(lab1, lab2):
    """CIEDE2000 color difference with kL=kC=kH=1 (no external dependency)."""
    l1, a1, b1 = map(float, lab1)
    l2, a2, b2 = map(float, lab2)
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    cbar = (c1 + c2) / 2
    g = 0.5 * (1 - math.sqrt(cbar ** 7 / (cbar ** 7 + 25 ** 7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360 if c1p else 0
    h2p = math.degrees(math.atan2(b2, a2p)) % 360 if c2p else 0
    dl = l2 - l1
    dc = c2p - c1p
    if c1p * c2p == 0:
        dh = 0
        hbar = h1p + h2p
    else:
        dh = h2p - h1p
        if dh > 180:
            dh -= 360
        elif dh < -180:
            dh += 360
        if abs(h1p - h2p) <= 180:
            hbar = (h1p + h2p) / 2
        elif h1p + h2p < 360:
            hbar = (h1p + h2p + 360) / 2
        else:
            hbar = (h1p + h2p - 360) / 2
    dhp = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh / 2))
    lbar = (l1 + l2) / 2
    cpbar = (c1p + c2p) / 2
    t = (1 - 0.17 * math.cos(math.radians(hbar - 30))
         + 0.24 * math.cos(math.radians(2 * hbar))
         + 0.32 * math.cos(math.radians(3 * hbar + 6))
         - 0.20 * math.cos(math.radians(4 * hbar - 63)))
    dtheta = 30 * math.exp(-((hbar - 275) / 25) ** 2)
    rc = 2 * math.sqrt(cpbar ** 7 / (cpbar ** 7 + 25 ** 7))
    sl = 1 + 0.015 * (lbar - 50) ** 2 / math.sqrt(20 + (lbar - 50) ** 2)
    sc = 1 + 0.045 * cpbar
    sh = 1 + 0.015 * cpbar * t
    rt = -math.sin(math.radians(2 * dtheta)) * rc
    vl, vc, vh = dl / sl, dc / sc, dhp / sh
    return math.sqrt(max(0.0, vl * vl + vc * vc + vh * vh + rt * vc * vh))


def _socket_value(principled, name):
    raw = principled.get(name, principled.get(name.lower().replace(" ", "_")))
    if isinstance(raw, dict):
        return None if raw.get("linked") else raw.get("value", raw.get("default_value"))
    return raw


def _linear_from_srgb_hex(value):
    digits = value.removeprefix("#")
    if len(digits) != 6:
        raise ValueError("Expected a six-digit sRGB color")
    def convert(pair):
        channel = int(pair, 16) / 255.0
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
    return [convert(digits[index:index + 2]) for index in (0, 2, 4)]


def _principled_inputs(material):
    """Read reachable Principled BSDF inputs, falling back to legacy probe fields."""
    tree = material.get("node_tree") or {}
    if tree.get("nodes"):
        _, reachable = _reachable_nodes(tree)
        for node in tree.get("nodes", []):
            if node.get("name") in reachable and node.get("type") == "ShaderNodeBsdfPrincipled":
                extracted = {}
                for socket in node.get("inputs", []):
                    key = socket.get("name") or socket.get("identifier")
                    if key and "default_value" in socket:
                        extracted[key] = {
                            "value": socket.get("default_value"),
                            "linked": bool(socket.get("linked", False)),
                        }
                if extracted:
                    return extracted
    nodes = material.get("principled", [])
    if isinstance(nodes, dict):
        return nodes
    if not nodes:
        return {}
    first = nodes[0]
    result = dict(first.get("inputs", {}))
    name = first.get("node")
    for node in tree.get("nodes", []):
        if node.get("name") == name:
            for socket in node.get("inputs", []):
                if socket.get("name") in result:
                    result[socket["name"]] = {"value": result[socket["name"]],
                                               "linked": socket.get("linked", False)}
            break
    return result


def _texture_scale(material):
    """Return a directly comparable Noise/Wave Scale, if exactly one is present."""
    tree = material.get("node_tree") or {}
    _, reachable = _reachable_nodes(tree)
    values = []
    for node in tree.get("nodes", []):
        if node.get("name") in reachable and node.get("type") in {"ShaderNodeTexNoise", "ShaderNodeTexWave"}:
            for socket in node.get("inputs", []):
                key = socket.get("name") or socket.get("identifier")
                if key == "Scale" and not socket.get("linked"):
                    values.append(socket.get("default_value"))
    return values[0] if len(values) == 1 and isinstance(values[0], (int, float)) else None


def _ramp_base_color(material):
    """Read the first ramp color only when it directly drives Principled Base Color.

    The authoring shaders use this simple procedural pattern. Arbitrary image
    textures and more complex graphs intentionally remain non-comparable.
    """
    tree = material.get("node_tree") or {}
    nodes, reachable = _reachable_nodes(tree)
    principled_names = {name for name in reachable
                        if nodes[name].get("type") == "ShaderNodeBsdfPrincipled"}
    for link in tree.get("links", []):
        if (link.get("to_node") in principled_names
                and link.get("to_socket") == "Base Color"
                and link.get("from_node") in reachable):
            ramp = nodes.get(link.get("from_node"), {})
            if ramp.get("type") != "ShaderNodeValToRGB":
                return None
            elements = (ramp.get("color_ramp") or {}).get("elements", [])
            return elements[0].get("color") if elements else None
    return None


def parameter_metrics(candidate: Mapping, target_specs: list[Mapping] | Mapping):
    """Compare only directly readable Principled parameters in private target specs.

    Accepts the private ground-truth mapping or its ``targets`` list. A target
    has ``id``, ``objects``, ``slot``, ``base_color_srgb``, ``roughness``,
    ``metallic``, and optional ``texture_scale``/``tolerance``. Linked or
    procedural inputs are non-comparable rather than assigned fictitious values;
    regional render metrics evaluate their visible result. Texture-scale errors
    are diagnostic only: another node network can produce the same appearance.
    Scores average targets, not object counts.
    """
    if isinstance(target_specs, Mapping):
        target_specs = target_specs.get("targets", [])
    rows = []
    target_qualities = []
    for spec in target_specs:
        params = dict(spec.get("parameters", {}))
        for key in ("base_color_srgb", "roughness", "metallic", "texture_scale"):
            if key in spec:
                params[key] = spec[key]
        if "base_color_srgb" in params and "base_color_linear" not in params:
            params["base_color_linear"] = _linear_from_srgb_hex(params["base_color_srgb"])
        tolerance = spec.get("tolerance", {})
        target_errors = []
        for name in spec.get("objects", []):
            obj = candidate.get("objects", {}).get(name)
            if obj is None:
                rows.append({"target": spec["id"], "object": name, "status": "missing_object"})
                continue
            for index in spec.get("slots", [spec.get("slot", 0)]):
                slots = _slot_names(obj)
                mat_name = slots[index] if 0 <= index < len(slots) else None
                material = candidate.get("materials", {}).get(mat_name, {})
                principled = _principled_inputs(material)
                errors = {}
                quality = []
                if "base_color_linear" in params:
                    value = _socket_value(principled, "Base Color")
                    color_source = "principled_socket"
                    if value is None:
                        value = _ramp_base_color(material)
                        color_source = "direct_color_ramp" if value is not None else None
                    if value is not None:
                        de_tol = tolerance.get("delta_e_2000", 8.0)
                        if not isinstance(de_tol, (int, float)) or isinstance(de_tol, bool) or de_tol <= 0:
                            raise ValueError(f"Invalid delta_e_2000 tolerance: {de_tol}")
                        de = delta_e_2000(linear_rgb_to_lab(value),
                                          linear_rgb_to_lab(params["base_color_linear"]))
                        errors["delta_e_2000"] = de
                        errors["color_source"] = color_source
                        quality.append(max(0.0, 1.0 - de / (2.5 * de_tol)))
                for key, scale in (("roughness", 0.5), ("metallic", 0.5)):
                    if key in params:
                        value = _socket_value(principled, key.capitalize())
                        if value is not None:
                            error = abs(float(value) - float(params[key]))
                            errors[key + "_absolute_error"] = error
                            threshold = tolerance.get(key)
                            if threshold is not None:
                                if (not isinstance(threshold, (int, float))
                                        or isinstance(threshold, bool) or threshold <= 0):
                                    raise ValueError(f"Invalid {key} tolerance: {threshold}")
                                denom = 2.5 * threshold
                            else:
                                denom = scale
                            quality.append(max(0.0, 1.0 - error / denom))
                if "texture_scale" in params:
                    actual_scale = _texture_scale(material)
                    if actual_scale is not None:
                        errors["texture_scale_absolute_error"] = abs(actual_scale - params["texture_scale"])
                row = {"target": spec["id"], "object": name, "slot": index,
                       "material": mat_name, "errors": errors,
                       "status": "comparable" if quality else "non_comparable"}
                if quality:
                    row["quality"] = sum(quality) / len(quality)
                    target_errors.append(row["quality"])
                rows.append(row)
        if target_errors:
            target_qualities.append(sum(target_errors) / len(target_errors))
    return {"details": rows, "comparable_target_count": len(target_qualities),
            "target_count": len(target_specs),
            "quality": sum(target_qualities) / len(target_qualities) if target_qualities else None}


def _luma(rgb):
    return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0


def _image_pixels(image):
    """Use Pillow's current flat-data API with compatibility for Pillow 10/11."""
    flattened = getattr(image, "get_flattened_data", None)
    return list(flattened() if flattened is not None else image.getdata())


def _masked_image_metrics(reference_pixels, candidate_pixels, width, height, mask=None, block=8):
    chosen = [i for i in range(width * height) if mask is None or mask[i] >= 128]
    if not chosen:
        raise ValueError("Target-region mask contains no scored pixels")
    absolute = squared = 0.0
    for index in chosen:
        first, second = reference_pixels[index], candidate_pixels[index]
        for a, b in zip(first, second):
            delta = (a - b) / 255.0
            absolute += abs(delta)
            squared += delta * delta
    count = len(chosen)
    mae = absolute / (3 * count)
    rmse = math.sqrt(squared / (3 * count))
    scores = []
    weights = []
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    for top in range(0, height, block):
        for left in range(0, width, block):
            indices = [y * width + x for y in range(top, min(top + block, height))
                       for x in range(left, min(left + block, width))
                       if mask is None or mask[y * width + x] >= 128]
            if len(indices) < 4:
                continue
            xs = [_luma(reference_pixels[i]) for i in indices]
            ys = [_luma(candidate_pixels[i]) for i in indices]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            vx = sum((x - mx) ** 2 for x in xs) / len(xs)
            vy = sum((y - my) ** 2 for y in ys) / len(ys)
            cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / len(xs)
            score = ((2 * mx * my + c1) * (2 * cov + c2)
                     / ((mx * mx + my * my + c1) * (vx + vy + c2)))
            scores.append(score)
            weights.append(len(indices))
    if not weights:
        xs = [_luma(reference_pixels[i]) for i in chosen]
        ys = [_luma(candidate_pixels[i]) for i in chosen]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        vx = sum((x - mx) ** 2 for x in xs) / len(xs)
        vy = sum((y - my) ** 2 for y in ys) / len(ys)
        cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / len(xs)
        ssim = ((2 * mx * my + c1) * (2 * cov + c2)
                / ((mx * mx + my * my + c1) * (vx + vy + c2)))
    else:
        ssim = sum(s * w for s, w in zip(scores, weights)) / sum(weights)
    return {"pixels": count, "mae": mae, "rmse": rmse, "ssim_8x8": ssim}


def image_metrics(reference_path, candidate_path, masks: Mapping[str, str | Path] | None = None):
    """Return whole-image and equal-weight per-region RGB MAE/RMSE/local SSIM.

    Images and masks must have exactly equal dimensions. SSIM uses non-overlapping
    8x8 luminance blocks with population statistics and constants 0.01²/0.03²;
    it is a small transparent structural metric, not a learned perceptual model.
    Masks use >=128 grayscale coverage; empty masks fail evaluation.
    """
    with Image.open(reference_path) as ref_image, Image.open(candidate_path) as cand_image:
        if ref_image.size != cand_image.size:
            raise ValueError(f"Image dimension mismatch: {ref_image.size} vs {cand_image.size}")
        width, height = ref_image.size
        reference_pixels = _image_pixels(ref_image.convert("RGB"))
        candidate_pixels = _image_pixels(cand_image.convert("RGB"))
    whole = _masked_image_metrics(reference_pixels, candidate_pixels, width, height)
    regions = {}
    for name, path in sorted((masks or {}).items()):
        with Image.open(path) as image:
            if image.size != (width, height):
                raise ValueError(f"Mask dimension mismatch for {name}: {image.size}")
            coverage = _image_pixels(image.convert("L"))
        regions[name] = _masked_image_metrics(reference_pixels, candidate_pixels,
                                               width, height, coverage)
    region_mean = ({key: sum(item[key] for item in regions.values()) / len(regions)
                    for key in ("mae", "rmse", "ssim_8x8")} if regions else None)
    return {"width": width, "height": height, "whole": whole,
            "regions": regions, "region_mean": region_mean}


def image_quality(metrics):
    """Map raw image metrics to [0,1] using a fixed, documented heuristic."""
    measured = metrics.get("region_mean") or metrics["whole"]
    color = max(0.0, 1.0 - measured["mae"] / 0.20)
    structure = max(0.0, min(1.0, measured["ssim_8x8"]))
    return 0.5 * color + 0.5 * structure


def render_improvement_quality(baseline_metrics, candidate_metrics):
    """Score improvement over the frozen baseline using target-region differences.

    For this controlled edit the unchanged apartment already has high absolute
    similarity. A relative scale therefore assigns the unchanged baseline zero
    and the target reference one. The result blends masked MAE improvement (70%)
    and masked local-SSIM error reduction (30%).
    """
    old = baseline_metrics.get("region_mean") or baseline_metrics["whole"]
    new = candidate_metrics.get("region_mean") or candidate_metrics["whole"]
    def reduction(old_error, new_error):
        if old_error <= 1e-12:
            return 1.0 if new_error <= 1e-12 else 0.0
        return max(0.0, min(1.0, (old_error - new_error) / old_error))
    color = reduction(old["mae"], new["mae"])
    structure = reduction(1.0 - old["ssim_8x8"], 1.0 - new["ssim_8x8"])
    return 0.7 * color + 0.3 * structure


def self_correction_metrics(first_image_metrics, final_image_metrics, neutral_tolerance=0.002):
    """Classify the second render against the first using masked image quality."""
    first = image_quality(first_image_metrics)
    final = image_quality(final_image_metrics)
    delta = final - first
    if delta > neutral_tolerance:
        status, quality = "improved", 1.0
    elif delta < -neutral_tolerance:
        status, quality = "worse", 0.0
    else:
        status, quality = "neutral", 1.0 if first >= 0.98 else 0.5
    return {"status": status, "first_quality": first, "final_quality": final,
            "delta": delta, "quality": quality}


def score_components(geometry, targeting, parameters, render, hygiene, correction=None,
                     baseline_parameters=None, baseline_render=None):
    """Apply MEB-v1 proposed weights while keeping every component visible.

    Weights: targeting 20, directly comparable material parameters 25,
    controlled render 35, hygiene 10, self-correction 10. The preferred mode
    passes metrics for the frozen baseline and measures improvement over it;
    this prevents the unchanged scene from earning high similarity/parameter
    points merely because much of the apartment is unchanged. Geometry is a
    hard gate. Efficiency is reported separately because wall time and token
    counts are not equally observable across providers. Missing comparable
    parameters or first render make ``score_incomplete`` true and omit that
    component from the denominator, so unknown measurements are never invented.
    """
    parameter_quality = parameters.get("quality")
    if baseline_parameters and parameter_quality is not None:
        baseline_quality = baseline_parameters.get("quality")
        if baseline_quality is not None:
            gap = 1.0 - baseline_quality
            parameter_quality = (max(0.0, min(1.0, (parameter_quality - baseline_quality) / gap))
                                 if gap > 1e-12 else (1.0 if parameter_quality >= 1.0 else 0.0))
    render_quality = (render_improvement_quality(baseline_render, render)
                      if baseline_render else image_quality(render))
    components = {
        "object_targeting": (20, targeting["f1"]),
        "material_parameters": (25, parameter_quality),
        "render_similarity": (35, render_quality),
        "scene_hygiene": (10, hygiene["quality"]),
        "self_correction": (10, correction.get("quality") if correction else None),
    }
    rows = {name: {"weight": weight, "quality": quality,
                   "points": weight * quality if quality is not None else None}
            for name, (weight, quality) in components.items()}
    earned = sum(row["points"] for row in rows.values() if row["points"] is not None)
    available = sum(row["weight"] for row in rows.values() if row["points"] is not None)
    hard_fail = geometry["hard_fail"]
    return {"status": "FAILED_GEOMETRY" if hard_fail else "PASS_GEOMETRY",
            "geometry_hard_fail": hard_fail, "components": rows,
            "points_earned": earned, "points_available": available,
            "score_percent": 100 * earned / available if available else None,
            "score_incomplete": available < 100}
