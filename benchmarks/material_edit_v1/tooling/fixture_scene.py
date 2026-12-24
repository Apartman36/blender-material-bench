"""Create author-only negative-control .blend files for evaluator dry runs."""

import argparse
import sys
from pathlib import Path

import bpy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=("moved", "junk"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else [])
    if args.kind == "moved":
        bpy.data.objects["floor_plate"].location.x += 0.05
    else:
        source = bpy.data.objects["floor_plate"].material_slots[0].material
        for index in range(8):
            material = source.copy()
            material.name = f"Junk.{index:03d}"
            material.use_fake_user = True  # Save unused junk for the hygiene test.
    args.output.resolve().parent.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(args.output.resolve()))
    print("MEB_FIXTURE_OK", args.kind, flush=True)


if __name__ == "__main__":
    main()
