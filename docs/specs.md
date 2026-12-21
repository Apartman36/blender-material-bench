# Version 1.0 contracts

Published schemas are in `schemas/`. Regenerate the four runtime schemas with `blender-material-bench schemas schemas`; `tools/create_catalog_fixture.py` publishes the catalog schema. Models are the source of truth. Unsupported versions are rejected; no automatic schema upgrade exists.

## Provenance

Every `Sourced` value carries:

```json
{
  "provenance": {
    "status": "INFERRED",
    "file": "plan.pdf",
    "pages": [5],
    "label": "Reviewed furniture placement",
    "method": "manual_review",
    "confidence": "medium",
    "assumption": false,
    "notes": "Placement inferred from the dimensioned plan"
  },
  "field_provenance": {
    "size_mm/0": {
      "status": "SOURCE_TRUTH",
      "file": "plan.pdf",
      "pages": [5],
      "label": "2000",
      "method": "pdf_text",
      "confidence": "high",
      "assumption": false,
      "notes": "Direct label, not an as-built measurement"
    }
  }
}
```

`field_provenance` paths are relative JSON paths. Numeric array indices address vector components, such as `size_mm/0`; unknown paths fail validation. Object-level evidence is the fallback. `SOURCE_TRUTH` means the cited source actually supplies the claim, not that it is universally correct. `INFERRED` is a documented derivation. `ASSUMED` must set `assumption: true`. `MANUAL_OVERRIDE` records an intentional decision. Source conflicts remain in notes and assumptions.

## GeometrySpec

Required top-level fields: `schema_version`, `project_id`, `units: mm`, `coordinates: X_RIGHT_Y_FORWARD_Z_UP`, `origin_description`, `ceiling_height_mm`, `provenance`, and nonempty `entities`.

Each entity has `id`, `kind`, `category`, `collection`, `role`, provenance and optional field overrides. Categories distinguish walls, floor, ceiling, window, door, fixed, furniture and kitchen. `hide_in_plan` changes render visibility only. `collision_check` opts a primary mass into conservative wall intersection checks.

| Kind | Construction fields |
|---|---|
| `wall` | `start_mm`, `end_mm`, `thickness_mm`, `height_mm`, `base_mm` |
| `box` | `center_mm`, `size_mm`, `rotation_deg`, positive `scale` |
| `cylinder` | `center_mm`, `radius_mm`, `depth_mm`, `rotation_deg`, positive `scale`, `segments` |
| `prism` | simple `polygon_mm`, `bottom_mm`, `top_mm` |

Rotations use Blender XYZ Euler degrees. Box/cylinder centers are world positions. Prism polygon coordinates are world XY. Scale is a dimensionless positive vector, chiefly used for elliptical placeholders. Dimensions must be positive; NaN/infinity, degenerate/self-intersecting polygons and duplicate IDs are rejected. `cutouts` are world-space box subtractions; their evidence can be recorded at entity field paths.

Openings specify `type` (`window`, `door`, `passage`), world-space `center_mm`/`size_mm`/rotation, `wall_ids`, `representation_ids` and `mode`. New walls normally use `cut_wall`; `presegmented` retains reviewed explicit jamb/lintel pieces. Window/door representation meshes are separate ordinary entities. The spec does not infer sill/frame/hinge details.

Rooms contain a polygon, optional shaft/nonusable rectangles, `expected_area_m2`, tolerance and separate `source_area_m2`. A room polygon is the measurement domain; wall footprints are subtracted. `dimensions` preserve source facts. `measurements` reference real object min/max/center coordinates and define a gap or Euclidean diagonal with expected millimetres and tolerance. They are regression constraints, not generative equations. `kitchen_runs` references kitchen entity IDs and a planning path.

Changing geometry must update its intended measurements, opening assemblies and relevant provenance. The engine does not solve an equation graph or automatically move dependent cabinetry.

## ProjectSpec

Paths `geometry`, optional `design` and optional `baseline` are relative to the project file. `output_root` is also relative; the project ID is appended. The optional `blender_executable` is overridden by the environment. Cameras hold world position/target in mm, lens, shift and optional orthographic scale; lights hold position/target, power, size and optional rectangular second dimension. Project IDs must agree across bound specs.

## DesignSpec

Contains material profiles, role-to-material `assignments`, scenarios and optional shader `surface_bands`. Profiles specify approximate sRGB hex, roughness, metallic, transmission and one of the implemented procedural patterns. Source evidence never implies a measured color conversion. GeometrySpec contains no material-profile IDs or finish colors.

Scenario overrides apply in the requested order on a fresh copy of base assignments. Unknown roles and material IDs fail. `--all-scenarios` starts each scenario from the base rather than applying previous variants cumulatively. Backsplash variants are ordinary overrides. A surface band defines an axis-aligned world-space min/max mask and binds a finish role to a host role; it adds no geometry.

## ChangeSet

```json
{
  "schema_version": "1.0",
  "project_id": "example_room",
  "changes": [{
    "target": "kitchen.lower_facades",
    "property": "material",
    "value": "MAT_CABINET_SAPPHIRE",
    "provenance": {
      "status": "MANUAL_OVERRIDE", "file": "client_feedback",
      "pages": [], "label": "Use muted sapphire", "method": "reviewed_text",
      "confidence": "high", "assumption": false, "notes": "Example only"
    }
  }]
}
```

Application returns a new DesignSpec. Geometry changes, free-form property paths, code evaluation and natural-language parsing are not implemented. Selected scenario overrides take precedence over the updated base assignments. Omit a scenario/default scenario to evaluate a feedback-modified base directly, or intentionally revise the relevant scenario too.

## CatalogExport

Catalog entries support kinds `PaintColor`, `Material`, `KitchenFinish`, `FurnitureProduct`, `Vendor`, `DesignCombination`, and `SourceEvidence`. They hold text identity/code/vendor, evidence, related IDs, optional approximate Blender material representation and licensing metadata. All relationship IDs must exist. Asset URI bindings require explicit usable licensing metadata; no assets are downloaded by this interface.

The nine-entry curated fixture is enough to prove interchange. It preserves G482, two 30YY codes, oak/cappuccino/cashmere/sapphire directions and two kitchen combinations. Its exact source references come from frozen reports; no photos are included.
