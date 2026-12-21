# Next experiments

## Apartment #2 first

Use a second real dimensioned plan with a materially different layout. Ask an LLM to author the versioned schema, then review source evidence and run QA without modifying `src/`. Measure time spent correcting the specification, unsupported primitives, assumptions, number of render iterations and wall-clock build/render cost. Freeze independently reviewed dimensions as regression targets.

Include a new doorway cut, different ceiling levels, furniture rotation and a kitchen arrangement unlike the first fixture. Keep at least one source conflict explicit. The synthetic `projects/example_room` smoke case proves the runtime is independent, but cannot substitute for this real-case experiment.

## Likely next foundation changes

- Reusable door/window/cabinet assemblies generated from compact parameters, with field-level provenance carried to generated parts.
- Constraint dependencies so a reviewed wall edit can update openings/cabinet placements coherently; preserve explicit conflict handling.
- General polygon/angled-wall area and intersection QA. Current AABB collisions are conservative.
- Immutable artifact bundles or output locking before concurrent execution.
- A durable iteration index linking GeometrySpec, DesignSpec, ChangeSet, render contract and review decisions.

## Later input and feedback layers

- PDF/SVG/vector ingestion and raster/OCR adapters that produce evidence candidates, not arbitrary Blender code.
- Human/LLM extraction into validated geometry with reviewed assumptions and source conflicts.
- Text feedback interpretation into the existing ChangeSet; add voice transcription before that same boundary.
- Retrieval over approved external text/catalog exports, keeping identity evidence separate from visual approximation.

## Asset and rendering layer

Map semantic product/material identity to a representation plus source and license: for example light natural oak → procedural or PBR binding → author/source URL, license version, attribution, permitted uses and content hash. Consider CC0 assets, manufacturer catalogs, licensed PBR libraries and user-owned models only after each binding is approved for reuse. Do not scrape or bulk-import by default.

Add material baking and product assemblies before expecting GLB to match Cycles closely. Then implement a browser GLB review/walkthrough viewer. Remote Blender workers should consume the same validated JSON jobs and report manifest fields; no queue, cluster or database is needed for the next experiment.

## Deliberately outside V1

SaaS, auth, payments, public website, database server, GPU cluster, transcription, Unreal/D5, marketplace scraping, full archive import, complex BIM/IFC and autonomous design approval.
