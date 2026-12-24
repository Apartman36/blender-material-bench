"""Deterministic scene-bound measurements and exact orthogonal wall footprint QA."""

import math


def polygon_area(points):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))) / 2


def clip_rect(points, rect):
    """Clip a simple polygon to a convex rectangle (signed boundary integration)."""
    for axis, limit, above in [
        (0, rect[0], True),
        (0, rect[2], False),
        (1, rect[1], True),
        (1, rect[3], False),
    ]:
        output = []
        for a, b in zip(points, points[1:] + points[:1]):
            ina = a[axis] >= limit if above else a[axis] <= limit
            inb = b[axis] >= limit if above else b[axis] <= limit
            if ina != inb:
                t = (limit - a[axis]) / (b[axis] - a[axis])
                cross = tuple(a[i] + t * (b[i] - a[i]) for i in range(2))
                output.append(cross)
            if inb:
                output.append(b)
        points = output
        if not points:
            break
    return points


def clear_area(polygon, rectangles):
    """Subtract the UNION of obstacles, including overlapping shaft envelopes."""
    if not rectangles:
        return polygon_area(polygon) / 1e6
    xs = sorted({v for r in rectangles for v in (r[0], r[2])})
    covered = 0
    for x0, x1 in zip(xs, xs[1:]):
        spans = sorted((r[1], r[3]) for r in rectangles if r[0] < x1 and r[2] > x0)
        merged = []
        for y0, y1 in spans:
            if merged and y0 <= merged[-1][1]:
                merged[-1][1] = max(y1, merged[-1][1])
            else:
                merged.append([y0, y1])
        for y0, y1 in merged:
            covered += polygon_area(clip_rect(polygon, (x0, y0, x1, y1)))
    return (polygon_area(polygon) - covered) / 1e6


def subtract_rect(rect, cutter):
    x0, y0, x1, y1 = rect
    a, b, c, d = max(x0, cutter[0]), max(y0, cutter[1]), min(x1, cutter[2]), min(y1, cutter[3])
    if a >= c or b >= d:
        return [rect]
    return [
        r
        for r in [(x0, y0, a, y1), (c, y0, x1, y1), (a, y0, c, b), (a, d, c, y1)]
        if r[2] > r[0] and r[3] > r[1]
    ]


def evaluate(spec, objects, baseline=None):
    checks = []
    warnings = []
    areas = {}

    def check(id, actual, expected, tolerance):
        checks.append(
            dict(
                id=id,
                actual=actual,
                expected=expected,
                tolerance=tolerance,
                passed=abs(actual - expected) <= tolerance,
            )
        )

    def endpoint(p):
        lo, hi = objects[p["object_id"]]["bounds_mm"]
        axis = p["axis"]
        return (
            lo[axis] if p["edge"] == "min" else hi[axis] if p["edge"] == "max" else (lo[axis] + hi[axis]) / 2
        )

    for m in spec["measurements"]:
        values = [endpoint(b) - endpoint(a) for a, b in m["pairs"]]
        value = values[0] if m["kind"] == "gap" else math.sqrt(sum(v * v for v in values))
        check(m["id"], value, m["expected_mm"], m["tolerance_mm"])
    # Legacy segmented openings are declarations about an existing void. Reject
    # edits that disconnect the declaration from its jamb/lintel geometry.
    for opening in spec["openings"]:
        if opening["mode"] != "presegmented":
            continue
        if any(abs(v) > 1e-6 for v in opening["rotation_deg"]):
            warnings.append("Rotated presegmented opening QA is unsupported; use cut_wall mode.")
            check("opening." + opening["id"], 0, 1, 0)
            continue
        low = [c - s / 2 for c, s in zip(opening["center_mm"], opening["size_mm"])]
        high = [c + s / 2 for c, s in zip(opening["center_mm"], opening["size_mm"])]
        consistent = True
        for name in opening["wall_ids"]:
            a, b = objects[name]["bounds_mm"]
            overlap = [min(high[i], b[i]) - max(low[i], a[i]) for i in range(3)]
            # Each referenced jamb/sill/lintel touches the envelope, without
            # occupying its interior. 0.1 mm is migration tolerance only.
            if min(overlap) < -0.1 or min(overlap) > 0.1:
                consistent = False
        check("opening." + opening["id"], int(consistent), 1, 0)
    walls = []
    area_supported = True
    for e in spec["entities"]:
        if e["category"] != "wall":
            continue
        lo, hi = objects[e["id"]]["bounds_mm"]
        if not lo[2] <= 0.001 < hi[2]:
            continue
        if e["kind"] != "wall" or (
            abs(e["start_mm"][0] - e["end_mm"][0]) > 0.001 and abs(e["start_mm"][1] - e["end_mm"][1]) > 0.001
        ):
            area_supported = False
            continue
        pieces = [(lo[0], lo[1], hi[0], hi[1])]
        cutters = e["cutouts"] + [
            o for o in spec["openings"] if o["mode"] == "cut_wall" and e["id"] in o["wall_ids"]
        ]
        for c in cutters:
            x, y, z = c["center_mm"]
            dx, dy, dz = c["size_mm"]
            if z - dz / 2 <= 0.001 < z + dz / 2:
                if any(abs(v) > 1e-6 for v in c.get("rotation_deg", (0, 0, 0))):
                    area_supported = False
                    continue
                pieces = [
                    p
                    for rect in pieces
                    for p in subtract_rect(rect, (x - dx / 2, y - dy / 2, x + dx / 2, y + dy / 2))
                ]
        walls.extend(pieces)
    if not area_supported and spec["rooms"]:
        warnings.append("Room area QA supports axis-aligned wall footprints/cutouts only in V1.")
        check("area_algorithm_supported", 0, 1, 0)
    else:
        for room in spec["rooms"]:
            area = clear_area(room["polygon_mm"], walls + room["nonusable_rects_mm"])
            areas[room["id"]] = area
            if room["expected_area_m2"] is not None:
                check("area." + room["id"], area, room["expected_area_m2"], room["area_tolerance_m2"])
            if room["source_area_m2"] is not None and abs(area - room["source_area_m2"]) > 0.01:
                warnings.append(
                    f"{room['id']}: model {area:.6f} m2 versus source label {room['source_area_m2']:.6f} m2; retained discrepancy."
                )
    shell = [
        objects[e["id"]]["bounds_mm"]
        for e in spec["entities"]
        if e["category"] in ("wall", "floor", "ceiling")
    ]
    shell_bounds = (
        [[fn(b[edge][axis] for b in shell) for axis in range(3)] for edge, fn in [(0, min), (1, max)]]
        if shell
        else None
    )
    collisions = []
    for e in spec["entities"]:
        if not e["collision_check"]:
            continue
        lo, hi = objects[e["id"]]["bounds_mm"]
        for w in spec["entities"]:
            if w["category"] != "wall" or w["id"] == e["id"]:
                continue
            a, b = objects[w["id"]]["bounds_mm"]
            overlap = [min(hi[i], b[i]) - max(lo[i], a[i]) for i in range(3)]
            if min(overlap) > 1:
                collisions.append(dict(object=e["id"], wall=w["id"], overlap_mm=overlap))
    check("primary_mass_wall_collisions", len(collisions), 0, 0)
    max_delta = 0
    if baseline:
        missing = sorted(set(baseline["objects"]) - set(objects))
        extra = sorted(set(objects) - set(baseline["objects"]))
        check("baseline.semantic_object_set", len(missing) + len(extra), 0, 0)
        for name, old in baseline["objects"].items():
            if name not in objects:
                continue
            delta = max(
                abs(x - y) for a, b in zip(old["bounds_mm"], objects[name]["bounds_mm"]) for x, y in zip(a, b)
            )
            max_delta = max(max_delta, delta)
            check("baseline." + name, delta, 0, baseline["tolerance_mm"])
        if shell_bounds and baseline.get("shell_bounds_mm"):
            for i in range(2):
                for j in range(3):
                    check(
                        f"baseline.shell.{i}.{j}",
                        shell_bounds[i][j],
                        baseline["shell_bounds_mm"][i][j],
                        baseline["tolerance_mm"],
                    )
    return dict(
        passed=all(c["passed"] for c in checks),
        pass_count=sum(c["passed"] for c in checks),
        fail_count=sum(not c["passed"] for c in checks),
        checks=checks,
        warnings=warnings,
        areas_m2=areas,
        shell_bounds_mm=shell_bounds,
        collisions=collisions,
        baseline_max_bound_delta_mm=max_delta,
    )
