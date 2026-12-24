"""Small procedural shaders; color values are explicitly approximate sRGB."""

import bpy


def linear(hex_value):
    def channel(v):
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return tuple(channel(int(hex_value[i : i + 2], 16) / 255) for i in (0, 2, 4)) + (1,)


def shader(profile):
    material = bpy.data.materials.new(profile["id"])
    material.use_nodes = True
    material["appearance"] = "approximate; not a measured manufacturer color"
    nt = material.node_tree
    bs = nt.nodes.get("Principled BSDF")
    color = linear(profile["color_srgb"])
    material.diffuse_color = color
    bs.inputs["Base Color"].default_value = color
    bs.inputs["Roughness"].default_value = profile["roughness"]
    bs.inputs["Metallic"].default_value = profile["metallic"]
    transmission = bs.inputs.get("Transmission Weight") or bs.inputs.get("Transmission")
    if transmission is not None:
        transmission.default_value = profile["transmission"]
    pattern = profile["pattern"]
    if pattern != "solid":
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        vector = geo.outputs["Position"]
        if pattern == "oak":
            scale = nt.nodes.new("ShaderNodeVectorMath")
            scale.operation = "MULTIPLY"
            scale.inputs[1].default_value = (35, 35, 1.5)
            nt.links.new(vector, scale.inputs[0])
            vector = scale.outputs["Vector"]
        if pattern == "marble":
            texture = nt.nodes.new("ShaderNodeTexWave")
            texture.wave_type = "BANDS"
            texture.bands_direction = "DIAGONAL"
            texture.inputs["Scale"].default_value = 1.3
            texture.inputs["Distortion"].default_value = 6
        else:
            texture = nt.nodes.new("ShaderNodeTexNoise")
            texture.inputs["Scale"].default_value = 650 if pattern == "textile" else 3.5
        nt.links.new(vector, texture.inputs["Vector"])
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.94 if pattern == "marble" else 0.1
        ramp.color_ramp.elements[0].color = color
        ramp.color_ramp.elements[1].position = 0.99 if pattern == "marble" else 0.9
        ramp.color_ramp.elements[1].color = tuple(
            c * (0.60 if pattern == "marble" else 0.85) for c in color[:3]
        ) + (1,)
        nt.links.new(texture.outputs["Fac"], ramp.inputs[0])
        nt.links.new(ramp.outputs["Color"], bs.inputs["Base Color"])
    return material


def band_material(base, finish, band):
    """World-space shader mask: no new panels or geometry."""
    mat = finish.copy()
    mat.name = band["id"] + "_" + finish.name
    nt = mat.node_tree
    bs = nt.nodes.get("Principled BSDF")
    finish_socket = (
        bs.inputs["Base Color"].links[0].from_socket if bs.inputs["Base Color"].is_linked else None
    )
    finish_color = tuple(bs.inputs["Base Color"].default_value)
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Position"], sep.inputs[0])
    mask = None
    for axis in range(3):
        for op, limit in [
            ("GREATER_THAN", band["min_mm"][axis] / 1000),
            ("LESS_THAN", band["max_mm"][axis] / 1000),
        ]:
            node = nt.nodes.new("ShaderNodeMath")
            node.operation = op
            nt.links.new(sep.outputs[axis], node.inputs[0])
            node.inputs[1].default_value = limit
            if mask is None:
                mask = node.outputs[0]
            else:
                mul = nt.nodes.new("ShaderNodeMath")
                mul.operation = "MULTIPLY"
                nt.links.new(mask, mul.inputs[0])
                nt.links.new(node.outputs[0], mul.inputs[1])
                mask = mul.outputs[0]
    try:
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        factor_in = next(s for s in mix.inputs if s.name == "Factor" and s.type == "VALUE")
        color_a = next(s for s in mix.inputs if s.name == "A" and s.type == "RGBA")
        color_b = next(s for s in mix.inputs if s.name == "B" and s.type == "RGBA")
        color_out = next(s for s in mix.outputs if s.type == "RGBA")
    except (RuntimeError, StopIteration):
        mix = nt.nodes.new("ShaderNodeMixRGB")
        factor_in, color_a, color_b, color_out = mix.inputs[0], mix.inputs[1], mix.inputs[2], mix.outputs[0]
    nt.links.new(mask, factor_in)
    color_a.default_value = base.diffuse_color
    if finish_socket:
        nt.links.new(finish_socket, color_b)
    else:
        color_b.default_value = finish_color
    nt.links.new(color_out, bs.inputs["Base Color"])
    mat.diffuse_color = base.diffuse_color
    return mat


def apply(design, assignments):
    mats = {p["id"]: shader(p) for p in design["materials"]}
    bands = {
        b["role"]: band_material(mats[assignments[b["role"]]], mats[assignments[b["material_role"]]], b)
        for b in design["surface_bands"]
    }
    result = {}
    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        role = obj["role"]
        material = bands.get(role) or mats[assignments[role]]
        obj.data.materials.clear()
        obj.data.materials.append(material)
        for polygon in obj.data.polygons:
            polygon.material_index = 0
        result[obj.name] = assignments[role]
    return result


def diagnostics():
    colors = {
        "wall": "CCCCCC",
        "floor": "909090",
        "ceiling": "DDDDDD",
        "window": "AEC3CB",
        "door": "686868",
        "fixed": "B5B5B5",
        "kitchen": "777777",
        "furniture": "AAAAAA",
    }
    mats = {
        k: shader(
            dict(
                id="diagnostic_" + k, color_srgb=v, roughness=0.8, metallic=0, transmission=0, pattern="solid"
            )
        )
        for k, v in colors.items()
    }
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.data.materials.append(mats[o["category"]])
