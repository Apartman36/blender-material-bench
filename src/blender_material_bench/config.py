import os
import shutil
from pathlib import Path


def blender_executable(config_value=None):
    value = os.environ.get("BLENDER_EXECUTABLE") or config_value or shutil.which("blender") or "blender"
    found = shutil.which(value)
    if found:
        return found
    if Path(value).is_file():
        return str(Path(value).resolve())
    raise FileNotFoundError(f"Blender executable not found: {value}. Set BLENDER_EXECUTABLE.")
