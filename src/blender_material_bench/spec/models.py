"""Host-side validation. The Blender worker receives only validated JSON."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ID = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$", max_length=100)]
Positive = Annotated[float, Field(gt=0)]
Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]
Size3 = tuple[Positive, Positive, Positive]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class SourceEvidence(Model):
    status: Literal["SOURCE_TRUTH", "INFERRED", "ASSUMED", "MANUAL_OVERRIDE"]
    file: str
    pages: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list)
    label: str
    method: str
    confidence: Literal["high", "medium", "low"]
    assumption: bool
    notes: str = ""

    @model_validator(mode="after")
    def truth_consistent(self):
        if self.status == "SOURCE_TRUTH" and self.assumption:
            raise ValueError("SOURCE_TRUTH cannot be marked as an assumption")
        if self.status == "ASSUMED" and not self.assumption:
            raise ValueError("ASSUMED must be explicitly flagged")
        return self


class Sourced(Model):
    provenance: SourceEvidence
    # Relative JSON paths, e.g. size_mm/0, override object-level evidence.
    field_provenance: dict[str, SourceEvidence] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_field_paths(self):
        data = self.model_dump()
        for path in self.field_provenance:
            if not path or path.split("/")[0] in ("provenance", "field_provenance"):
                raise ValueError(f"Invalid evidence path: {path}")
            value = data
            try:
                for part in path.split("/"):
                    if isinstance(value, (list, tuple)):
                        idx = int(part)
                        if idx < 0:
                            raise ValueError("Negative index is not allowed")
                        value = value[idx]
                    else:
                        value = value[part]
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                raise ValueError(f"Evidence refers to missing field: {path}") from exc
        return self


class Cutout(Model):
    center_mm: Vec3
    size_mm: Size3
    rotation_deg: Vec3 = (0, 0, 0)


class Entity(Sourced):
    id: ID
    category: Literal["wall", "floor", "ceiling", "window", "door", "fixed", "furniture", "kitchen"]
    collection: ID
    role: ID
    hide_in_plan: bool = False
    collision_check: bool = False
    cutouts: list[Cutout] = Field(default_factory=list)


class Box(Entity):
    kind: Literal["box"]
    center_mm: Vec3
    size_mm: Size3
    rotation_deg: Vec3 = (0, 0, 0)
    scale: Size3 = (1, 1, 1)


class Wall(Entity):
    kind: Literal["wall"]
    category: Literal["wall"] = "wall"
    start_mm: Vec2
    end_mm: Vec2
    thickness_mm: Positive
    height_mm: Positive
    base_mm: float = 0

    @model_validator(mode="after")
    def nonzero(self):
        if self.start_mm == self.end_mm:
            raise ValueError("Wall endpoints must differ")
        return self


def polygon_check(points):
    points = [tuple(p) for p in points]
    if len(points) < 3:
        raise ValueError("Polygon must have at least 3 vertices")
    if len(set(points)) != len(points):
        raise ValueError("Polygon must have distinct vertices; do not repeat the closing vertex")
    pairs = list(zip(points, points[1:] + points[:1]))
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in pairs) / 2
    if abs(area) < 1e-6:
        raise ValueError("Polygon must have nonzero area")

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on(a, b, c):
        return abs(cross(a, b, c)) < 1e-8 and all(min(a[k], b[k]) <= c[k] <= max(a[k], b[k]) for k in (0, 1))

    for i, (a, b) in enumerate(pairs):
        for j, (c, d) in enumerate(pairs):
            if j <= i + 1 or (i == 0 and j == len(pairs) - 1):
                continue
            if (cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0) or any(
                (on(a, b, c), on(a, b, d), on(c, d, a), on(c, d, b))
            ):
                raise ValueError("Polygon self-intersection")


class Prism(Entity):
    kind: Literal["prism"]
    polygon_mm: Annotated[list[Vec2], Field(min_length=3)]
    bottom_mm: float
    top_mm: float

    @model_validator(mode="after")
    def valid_prism(self):
        polygon_check(self.polygon_mm)
        if self.top_mm <= self.bottom_mm:
            raise ValueError("Prism top must exceed bottom")
        return self


class Cylinder(Entity):
    kind: Literal["cylinder"]
    center_mm: Vec3
    radius_mm: Positive
    depth_mm: Positive
    rotation_deg: Vec3 = (0, 0, 0)
    scale: Size3 = (1, 1, 1)
    segments: Annotated[int, Field(ge=12, le=256)] = 64


GeometryEntity = Annotated[Box | Wall | Prism | Cylinder, Field(discriminator="kind")]


class Opening(Sourced):
    id: ID
    type: Literal["window", "door", "passage"]
    center_mm: Vec3
    size_mm: Size3
    rotation_deg: Vec3 = (0, 0, 0)
    mode: Literal["cut_wall", "presegmented"]
    wall_ids: list[ID]
    representation_ids: list[ID] = Field(default_factory=list)


class Room(Sourced):
    id: ID
    polygon_mm: Annotated[list[Vec2], Field(min_length=3)]
    nonusable_rects_mm: list[tuple[float, float, float, float]] = Field(default_factory=list)
    expected_area_m2: Positive | None = None
    area_tolerance_m2: Positive = 0.00001
    source_area_m2: Positive | None = None

    @model_validator(mode="after")
    def valid_room(self):
        polygon_check(self.polygon_mm)
        for x0, y0, x1, y1 in self.nonusable_rects_mm:
            if x1 <= x0 or y1 <= y0:
                raise ValueError("Nonusable rectangle must have positive area")
        return self


class KitchenRun(Sourced):
    id: ID
    entity_ids: Annotated[list[ID], Field(min_length=1)]
    path_mm: Annotated[list[Vec2], Field(min_length=2)]


class Assumption(Model):
    id: ID
    text: str
    reason: str
    confidence: Literal["high", "medium", "low"]
    needs_review: bool = True


class DimensionFact(Sourced):
    id: ID
    value: float
    unit: Literal["mm", "m2"] = "mm"


class Endpoint(Model):
    object_id: ID
    edge: Literal["min", "max", "center"]
    axis: Literal[0, 1, 2]


class Measurement(Model):
    id: ID
    # gap = b-a; diagonal = sqrt(sum((b_i-a_i)^2)); extent is a gap within one object.
    kind: Literal["gap", "diagonal"]
    pairs: Annotated[list[tuple[Endpoint, Endpoint]], Field(min_length=1, max_length=3)]
    expected_mm: float
    tolerance_mm: Positive = 0.1


class GeometrySpec(Sourced):
    schema_version: Literal["1.0"]
    project_id: ID
    units: Literal["mm"]
    coordinates: Literal["X_RIGHT_Y_FORWARD_Z_UP"]
    origin_description: str
    ceiling_height_mm: Positive
    metadata: dict[str, str] = Field(default_factory=dict)
    entities: Annotated[list[GeometryEntity], Field(min_length=1)]
    openings: list[Opening] = Field(default_factory=list)
    rooms: list[Room] = Field(default_factory=list)
    kitchen_runs: list[KitchenRun] = Field(default_factory=list)
    dimensions: list[DimensionFact] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    measurements: list[Measurement] = Field(default_factory=list)

    @model_validator(mode="after")
    def references(self):
        ids = [
            e.id
            for group in (
                self.entities,
                self.openings,
                self.rooms,
                self.kitchen_runs,
                self.dimensions,
                self.assumptions,
                self.measurements,
            )
            for e in group
        ]
        if len(ids) != len(set(ids)):
            raise ValueError("Semantic IDs must be unique across the geometry spec")
        entities = {e.id: e for e in self.entities}
        for opening in self.openings:
            if not opening.wall_ids:
                raise ValueError("Opening must reference its host wall or jamb/lintel pieces")
            for key in opening.wall_ids:
                if key not in entities or entities[key].kind != "wall":
                    raise ValueError(f"Opening references unknown/non-wall {key}")
            if any(key not in entities for key in opening.representation_ids):
                raise ValueError("Opening representation is missing")
        for run in self.kitchen_runs:
            if any(key not in entities or entities[key].category != "kitchen" for key in run.entity_ids):
                raise ValueError("Kitchen run references missing/non-kitchen entity")
        for m in self.measurements:
            if m.kind == "gap" and len(m.pairs) != 1:
                raise ValueError("Gap has exactly one pair")
            if any(p.object_id not in entities for pair in m.pairs for p in pair):
                raise ValueError("Measurement references unknown object")
        return self


class Material(Sourced):
    id: ID
    color_srgb: Annotated[str, Field(pattern=r"^[0-9A-Fa-f]{6}$")]
    roughness: Annotated[float, Field(ge=0, le=1)] = 0.6
    metallic: Annotated[float, Field(ge=0, le=1)] = 0
    transmission: Annotated[float, Field(ge=0, le=1)] = 0
    pattern: Literal["solid", "oak", "stone", "marble", "textile"] = "solid"
    appearance: Literal["approximate"] = "approximate"
    catalog_ids: list[ID] = Field(default_factory=list)


class SurfaceBand(Sourced):
    id: ID
    role: ID
    material_role: ID
    min_mm: Vec3
    max_mm: Vec3

    @model_validator(mode="after")
    def ordered(self):
        if any(b <= a for a, b in zip(self.min_mm, self.max_mm)):
            raise ValueError("Surface band bounds must be increasing")
        return self


class Scenario(Sourced):
    id: ID
    label: str
    overrides: dict[ID, ID]


class DesignSpec(Sourced):
    schema_version: Literal["1.0"]
    project_id: ID
    materials: Annotated[list[Material], Field(min_length=1)]
    assignments: dict[ID, ID]
    surface_bands: list[SurfaceBand] = Field(default_factory=list)
    scenarios: list[Scenario] = Field(default_factory=list)
    textile_direction: str = ""

    @model_validator(mode="after")
    def references(self):
        ids = [m.id for m in self.materials]
        if len(ids) != len(set(ids)) or len({s.id for s in self.scenarios}) != len(self.scenarios):
            raise ValueError("Duplicate material or scenario ID")
        for assignments in [self.assignments] + [s.overrides for s in self.scenarios]:
            if any(v not in ids for v in assignments.values()):
                raise ValueError("Unknown material in assignments")
        for s in self.scenarios:
            if set(s.overrides) - self.assignments.keys():
                raise ValueError("Scenario targets unknown semantic role")
        for b in self.surface_bands:
            if b.role not in self.assignments or b.material_role not in self.assignments:
                raise ValueError("Surface band targets unknown role")
        if len({b.id for b in self.surface_bands}) != len(self.surface_bands):
            raise ValueError("Duplicate surface band ID")
        if len({b.role for b in self.surface_bands}) != len(self.surface_bands):
            raise ValueError("Duplicate surface band host role")
        return self


class Change(Sourced):
    target: ID
    property: Literal["material"]
    value: ID


class ChangeSet(Model):
    schema_version: Literal["1.0"]
    project_id: ID
    changes: Annotated[list[Change], Field(min_length=1)]


class Camera(Model):
    id: ID
    position_mm: Vec3
    target_mm: Vec3
    lens_mm: Positive = 32
    ortho_scale_mm: Positive | None = None
    shift_y: float = 0
    plan: bool = False

    @model_validator(mode="after")
    def direction(self):
        if self.position_mm == self.target_mm:
            raise ValueError("Camera must have a nonzero viewing direction")
        return self


class Light(Model):
    id: ID
    position_mm: Vec3
    target_mm: Vec3
    power_w: Positive
    size_mm: Positive
    size_y_mm: Positive | None = None
    color: tuple[
        Annotated[float, Field(ge=0, le=1)],
        Annotated[float, Field(ge=0, le=1)],
        Annotated[float, Field(ge=0, le=1)],
    ] = (1, 1, 1)

    @model_validator(mode="after")
    def direction(self):
        if self.position_mm == self.target_mm:
            raise ValueError("Light must have a nonzero aiming direction")
        return self


class ProjectSpec(Model):
    schema_version: Literal["1.0"]
    project_id: ID
    geometry: str
    design: str | None = None
    baseline: str | None = None
    output_root: str = "../../outputs"
    cameras: list[Camera] = Field(default_factory=list)
    lights: list[Light] = Field(default_factory=list)
    default_scenario: ID | None = None
    blender_executable: str | None = None

    @model_validator(mode="after")
    def unique_rig(self):
        ids = [x.id for x in self.cameras + self.lights]
        if len(ids) != len(set(ids)):
            raise ValueError("Camera/light IDs must be unique")
        return self
