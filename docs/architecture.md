# Architecture and boundaries

## Data before code

The production engine does not import apartment-specific code. `GeometrySpec` compiles to a finite set of deterministic primitives. `ProjectSpec` binds paths, camera/light rig and execution configuration. `DesignSpec` owns material profiles and semantic assignments. `ChangeSet` produces a new design with recorded feedback evidence.

Host validation uses Pydantic 2 and rejects extra fields. The CLI resolves project paths relative to the project file, checks project IDs/material coverage/rig IDs, writes the normalized job, and invokes Blender with an argument list (no shell). The worker imports `bpy`, builds the scene, runs QA, locks geometry, applies design and produces outputs. Blender does not import host schema dependencies.

```mermaid
flowchart LR
  A[Reviewed source evidence] --> B[GeometrySpec]
  P[ProjectSpec] --> V[Host validator]
  B --> V
  D[DesignSpec] --> V
  V --> J[Normalized JSON job]
  J --> G[Generic Blender builder]
  G --> Q[Geometry QA and lock]
  Q --> M[Semantic material application]
  M --> R[Render / GLB]
  R --> F[Review pack]
  F --> C[Structured ChangeSet]
  C --> D
  K[Curated catalog JSON] --> D
```

## Determinism contract

Entities are built in sorted semantic-ID order. Measurements are in millimetres; Blender vertices/transforms use metres. No random placement, external assets, source-dependent imports or LLM code execution occurs at runtime. Cycles uses a fixed seed; GPU pixels can vary slightly.

The fingerprint covers every mesh's matrix, local vertices, face connectivity, bounds, semantic ID and modifiers. Materials, cameras, lights and render visibility are excluded intentionally. Every scenario application and render asserts the same geometry snapshot. Saved scenes embed the geometry-spec digest and geometry fingerprint; reopening checks both.

New and old mesh topology need not be byte-identical. Migration QA compares the independent saved Stage 5A semantic object set and all bounds, shell bounds, usable areas, positions and clearances. Rebuild/reopen determinism is checked using the new engine's stronger mesh/transform fingerprint.

## Openings and assemblies

Walls are centreline segments with thickness, base and height. A `cut_wall` opening cuts a world-space box from each referenced wall. A cut must actually remove volume. Window/door frame/leaf meshes are explicit semantic primitives linked through `representation_ids`; there are no assumed vendor profiles.

For the migrated case, `presegmented` openings describe already-reviewed jamb/sill/lintel pieces. QA checks that the envelope touches its host pieces without occupying their interiors. Updating an opening requires updating its representation and constraints as a coherent geometry revision. Furniture and kitchen assemblies are groups of ordinary primitives. `kitchen_runs` identifies membership and planning path; it does not generate manufacturing cabinetry.

## Geometry QA limits

Room areas subtract the union of actual axis-aligned wall footprints and explicit nonusable shaft rectangles from room polygons. Overlapping obstacles are counted once. Floor-level cutouts are accounted for. Unsupported angled footprint/cutout cases fail room-area QA instead of returning an inflated claim of correctness. Primary mass collision checks use AABBs and can be conservative for rotated shapes/openings.

Room expected values, source labels and tolerances are separate. Main/bathroom values agree with the source to rounding. Corridor source disagreement stays a warning because the software baseline itself is preserved.

## Design boundary

Material roles are semantic names stored on geometry. DesignSpec maps them to material IDs, and scenarios override the mapping. Surface-band masks operate inside shaders. No material routine may add, move, resize or delete geometry. ChangeSet currently changes materials only and validates target/material IDs and project identity.

The catalog JSON adapter reads `CatalogExport` JSON. It cannot mutate a database, scrape posts or fetch photos. Evidence remains distinct from approximate Blender appearance. Future retrieval should select catalog entries, then produce DesignSpec; it must not emit arbitrary `bpy` instructions.

## Outputs and concurrency

Each project owns scene, renders, QA, exports and reports. Run manifests and normalized jobs are retained by unique timestamp/UUID. Canonical scene/export and same-scenario image paths are mutable conveniences; use separate `--output` roots for immutable experiments or concurrent workers. No output locking or job queue is implemented.

GLB exports semantic meshes and approximate PBR appearance. The worker actually reimports the artifact and verifies object IDs and world bounds. Shader texture baking and a browser viewer are separate future layers.

## Source migration

Migration and regression checks read preserved scenes independently, verify source hashes, and execute only the trusted builder against declarative JSON specs.

No copy of the old monolithic builder is shipped. See [migration plan](migration-plan.md) for the classification made before implementation.
