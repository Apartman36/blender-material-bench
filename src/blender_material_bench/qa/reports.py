"""Review artifacts from actual run manifests and independent baseline bounds."""

import csv
import html
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def comparison(spec, baseline, snapshot, destination):
    destination.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, old in sorted(baseline["objects"].items()):
        current = snapshot.get(name)
        delta = (
            max(
                abs(a - b)
                for old_row, new_row in zip(old["bounds_mm"], current["bounds_mm"])
                for a, b in zip(old_row, new_row)
            )
            if current
            else None
        )
        rows.append(
            dict(
                semantic_id=name,
                max_bounds_delta_mm=delta,
                passed=delta is not None and delta <= baseline["tolerance_mm"],
            )
        )
    with (destination / "baseline_comparison.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    all_bounds = [o["bounds_mm"] for o in baseline["objects"].values()]
    lo = [min(b[0][i] for b in all_bounds) for i in range(3)]
    hi = [max(b[1][i] for b in all_bounds) for i in range(3)]
    margin = 65
    scale = min(550 / (hi[0] - lo[0]), 750 / (hi[1] - lo[1]))
    img = Image.new("RGB", (1350, 950), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=19)

    def rect(bounds, offset, color):
        a, b = bounds
        draw.rectangle(
            (
                offset + margin + (a[0] - lo[0]) * scale,
                100 + (hi[1] - b[1]) * scale,
                offset + margin + (b[0] - lo[0]) * scale,
                100 + (hi[1] - a[1]) * scale,
            ),
            outline=color,
            width=2,
        )

    draw.text((40, 25), "Saved Stage 5A baseline bounds", fill="black", font=font)
    draw.text((710, 25), "Generic rebuild bounds (same scale)", fill="black", font=font)
    for e in spec.entities:
        if e.hide_in_plan or e.category in ("ceiling", "floor"):
            continue
        if e.id in baseline["objects"]:
            rect(baseline["objects"][e.id]["bounds_mm"], 0, "#697986")
        if e.id in snapshot:
            rect(snapshot[e.id]["bounds_mm"], 670, "#286d67")
    draw.text(
        (40, 910),
        "AABB diagnostic: rotated doors/chairs show bounding rectangles. Exact deltas in CSV.",
        fill="black",
        font=font,
    )
    path = destination / "baseline_comparison.png"
    img.save(path)
    return rows, path


def review_pack(project, geometry, baseline, output):
    manifests = []
    for path in sorted((output / "reports").glob("*/manifest.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("passed"):
            manifests.append(data)
    if not manifests:
        raise ValueError("No successful harness runs for review pack")
    latest = manifests[-1]
    destination = output / "reports" / "review_pack"
    destination.mkdir(parents=True, exist_ok=True)
    if baseline:
        snapshot = json.loads(Path(latest["output_paths"]["geometry_snapshot"]).read_text(encoding="utf-8"))
        comparison(geometry, baseline, snapshot, output / "qa")
    images = []
    for scenario in sorted((output / "renders").iterdir()) if (output / "renders").exists() else []:
        for path in sorted(scenario.glob("*.png")):
            if path.stem != "TOP_ORTHO":
                images.append((scenario.name + " / " + path.stem, path))
    if images:
        width, height = 500, 400
        columns = min(3, len(images))
        rows = (len(images) + columns - 1) // columns
        sheet = Image.new("RGB", (columns * width, rows * height), "#f0f0ee")
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default(size=16)
        for i, (label, path) in enumerate(images):
            with Image.open(path) as source:
                thumb = source.convert("RGB")
                thumb.thumbnail((width, height - 35))
                x = (i % columns) * width
                y = (i // columns) * height
                sheet.paste(thumb, (x + (width - thumb.width) // 2, y + 35))
                draw.text((x + 8, y + 8), label, fill="black", font=font)
        sheet.save(destination / "scenario_comparison.png")

    def link(path):
        return html.escape(Path(path).relative_to(output).as_posix())

    body = [
        '<!doctype html><meta charset="utf-8"><title>Apartment review pack</title>',
        "<style>body{font:17px system-ui;max-width:1150px;margin:40px auto;color:#233}img{max-width:100%}td,th{padding:9px;border-bottom:1px solid #ccc;text-align:left}code{overflow-wrap:anywhere}</style>",
        f"<h1>{html.escape(project.project_id)} — Harness V1 review</h1>",
        "<p>Drawing-derived model. Source conflicts and assumptions remain review items.</p>",
        f"<p>{latest['mesh_count']} meshes; {latest['qa']['pass_count']} QA checks passed; {latest['qa']['fail_count']} failed.</p>",
        "<p>Geometry fingerprint: <code>" + latest["geometry_fingerprint"] + "</code></p>",
        "<h2>Usable room areas</h2><table><tr><th>Room</th><th>Model m²</th><th>Source label m²</th></tr>",
    ]
    for room in geometry.rooms:
        body.append(
            f"<tr><td>{html.escape(room.id)}</td><td>{latest['qa']['areas_m2'].get(room.id, 0):.6f}</td><td>{room.source_area_m2}</td></tr>"
        )
    body += (
        ["</table>", "<h2>Warnings</h2>", "<ul>"]
        + [
            f"<li>{html.escape(w)}</li>"
            for w in sorted({w for m in manifests for w in m.get("warnings", [])})
        ]
        + ["</ul>"]
    )
    if images:
        body += [
            '<h2>Material comparisons</h2><img src="scenario_comparison.png" alt="Fixed camera scenario comparisons">'
        ]
    if baseline:
        body += [
            '<h2>Baseline comparison</h2><img src="../../qa/baseline_comparison.png" alt="Stage 5A and generic model bounds">'
        ]
    body += [
        "<h2>Runs</h2><table><tr><th>Action</th><th>Blender seconds</th><th>Render seconds</th><th>Fingerprint</th></tr>"
    ]
    for m in manifests:
        body.append(
            f"<tr><td>{m['action']}</td><td>{m.get('blender_duration_s', 0):.2f}</td><td>{m.get('render_duration_s', 0):.2f}</td><td><code>{m['geometry_fingerprint'][:16]}</code></td></tr>"
        )
    body += ["</table>", "<h2>Assumptions requiring review</h2><ul>"]
    body += [
        f"<li><b>{html.escape(a.id)}</b>: {html.escape(a.text)} — {html.escape(a.reason)}</li>"
        for a in geometry.assumptions
    ]
    body += ["</ul>", "<p>GLB export uses simplified PBR appearance; procedural patterns are not baked.</p>"]
    path = destination / "index.html"
    path.write_text("\n".join(body), encoding="utf-8")
    return path
