import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "projects/example_room"


@pytest.fixture
def geometry_data():
    return json.loads((FIXTURE / "geometry_spec.json").read_text(encoding="utf-8"))


@pytest.fixture
def design_data():
    return json.loads((FIXTURE / "design_spec.json").read_text(encoding="utf-8"))
