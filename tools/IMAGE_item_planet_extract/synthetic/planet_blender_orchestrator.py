# PLANET BLENDER ORCHESTRATOR
# Drive Blender to render centered, opacity-isolated planet PNGs via parameter wedging.
#
# STATUS: stub / scaffolding. The heavy lifting lives in a Blender addon
# (not in this repo yet) that provides two operators:
#   - "planet_gen.build_planet" : construct a planet object + material from params
#   - "planet_gen.build_scene"  : construct a render scene (camera, light, transparent world)
#
# This orchestrator expands a parameter wedge, writes a driver file per job,
# and spawns `blender --background --python <driver>` for each render.
#
# Usage:
#   python planet_blender_orchestrator.py out_renders \
#       --wedge wedge.json --blender "C:/Program Files/Blender/blender.exe" \
#       --addon planet_gen
#
# Dry-run (prints jobs without invoking Blender):
#   python planet_blender_orchestrator.py out_renders --wedge wedge.json --dry-run
#
# VERSION::20260808

#region IMPORTS
# Argparse, itertools, JSON, OS, subprocess, tempfile, typing
from __future__ import annotations

import argparse
import itertools
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from typing import Any, Dict, List, Optional
#endregion


#region DRIVER
# Auto-generated Blender driver template and builder
DRIVER_TEMPLATE = '''\
# AUTO-GENERATED DRIVER - Blender --background --python <this file>
import bpy
import json
import sys

PARAMS = json.loads({params_json!r})
OUTPUT_PATH = {output_path!r}
ADDON_MODULE = {addon!r}

try:
    # Ensure addon is enabled
    if ADDON_MODULE and ADDON_MODULE not in bpy.context.preferences.addons:
        bpy.ops.preferences.addon_enable(module=ADDON_MODULE)
except Exception as e:
    print(f"[orchestrator] addon_enable failed: {{e}}")

# Reset to empty scene
bpy.ops.wm.read_factory_settings(use_empty=True)

# Build planet + scene via the addon operators. These operators are expected
# to read their params from the window manager dict (a common addon pattern).
bpy.context.window_manager["planet_gen_params"] = PARAMS

try:
    bpy.ops.planet_gen.build_planet()
    bpy.ops.planet_gen.build_scene()
except Exception as e:
    print(f"[orchestrator] addon operators failed: {{e}}")
    sys.exit(2)

# Render settings: transparent background, PNG RGBA
scene = bpy.context.scene
scene.render.film_transparent = True
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.filepath = OUTPUT_PATH

bpy.ops.render.render(write_still=True)
print(f"[orchestrator] rendered -> {{OUTPUT_PATH}}")
'''


#endregion

#region WEDGE
# Parameter wedge expansion (Cartesian product or explicit list)
def expand_wedge(wedge: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Accept either:
      - {"param": [v1, v2, ...], ...}  -> Cartesian product
      - {"items": [{...}, {...}]}       -> explicit list of param dicts
    """
    if "items" in wedge and isinstance(wedge["items"], list):
        return list(wedge["items"])
    keys = list(wedge.keys())
    values = [wedge[k] if isinstance(wedge[k], list) else [wedge[k]] for k in keys]
    combos: List[Dict[str, Any]] = []
    for combo in itertools.product(*values):
        combos.append(dict(zip(keys, combo)))
    return combos


def build_driver(params: Dict[str, Any], output_path: str, addon: str) -> str:
    return DRIVER_TEMPLATE.format(
        params_json=json.dumps(params),
        output_path=output_path.replace("\\", "/"),
        addon=addon,
    )


#endregion

#region RENDER
# Headless Blender invocation via temp driver file
def run_blender_job(
    blender_exe: str,
    params: Dict[str, Any],
    output_path: str,
    addon: str,
    extra_args: Optional[List[str]] = None,
) -> int:
    """Write a driver file and invoke Blender headlessly. Returns exit code."""
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    driver_text = build_driver(params, output_path, addon)
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp:
        tmp.write(driver_text)
        driver_path = tmp.name
    try:
        cmd = [blender_exe, "--background", "--python", driver_path]
        if extra_args:
            cmd.extend(extra_args)
        print(f"  running: {cmd}")
        return subprocess.call(cmd)
    finally:
        try:
            os.unlink(driver_path)
        except Exception:
            pass


#endregion

#region ORCH
# Main orchestration: expand wedge, run jobs, write manifest
def orchestrate(
    out_folder: str,
    wedge: Dict[str, Any],
    blender_exe: Optional[str],
    addon: str,
    dry_run: bool = False,
    resolution: int = 512,
) -> None:
    os.makedirs(out_folder, exist_ok=True)
    combos = expand_wedge(wedge)
    print(f"Wedge expanded to {len(combos)} render job(s)")
    
    manifest: List[Dict[str, Any]] = []
    for i, params in enumerate(combos):
        # Propagate standard render params if not set
        params = {"resolution": resolution, **params}
        name = f"planet_blender_{i:04d}.png"
        output_path = os.path.join(out_folder, name)
        entry = {"file": name, "params": params}
        manifest.append(entry)
        
        if dry_run:
            print(f"  [{i+1}/{len(combos)}] DRY {params} -> {output_path}")
            continue
        
        if not blender_exe:
            print("  ERROR: --blender not provided and not --dry-run; aborting")
            return
        
        code = run_blender_job(blender_exe, params, output_path, addon)
        if code != 0:
            print(f"  [{i+1}/{len(combos)}] FAILED code={code} {params}")
        else:
            print(f"  [{i+1}/{len(combos)}] ok -> {output_path}")
    
    manifest_path = os.path.join(out_folder, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump({
            "count": len(combos),
            "addon": addon,
            "resolution": resolution,
            "dry_run": dry_run,
            "items": manifest,
        }, f, indent=2)
    print(f"Wrote manifest: {manifest_path}")


#endregion

#region ENTRY
# CLI entry point
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Orchestrate Blender planet renders via parameter wedging.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            Example wedge.json (Cartesian product):
              {
                "atmosphere_thickness": [0.0, 0.1, 0.3],
                "surface_material":     ["rocky", "gas_giant", "ice"],
                "light_angle_deg":      [0, 45, 135]
              }
            Or explicit list:
              { "items": [
                  {"atmosphere_thickness": 0.2, "surface_material": "rocky"},
                  {"atmosphere_thickness": 0.0, "surface_material": "ice"}
              ]}
        """),
    )
    parser.add_argument("out_folder", help="Destination folder for renders")
    parser.add_argument("--wedge", required=True,
                        help="Path to wedge JSON or inline JSON string")
    parser.add_argument("--blender", default=os.environ.get("BLENDER_EXE"),
                        help="Path to blender executable (or set BLENDER_EXE env)")
    parser.add_argument("--addon", default="planet_gen",
                        help="Blender addon module name providing planet_gen.* operators")
    parser.add_argument("--resolution", type=int, default=512)
    parser.add_argument("--dry-run", action="store_true",
                        help="Print jobs without invoking Blender")
    args = parser.parse_args(argv)
    
    if os.path.exists(args.wedge):
        with open(args.wedge, "r", encoding="utf-8") as f:
            wedge = json.load(f)
    else:
        wedge = json.loads(args.wedge)
    
    orchestrate(
        out_folder=args.out_folder,
        wedge=wedge,
        blender_exe=args.blender,
        addon=args.addon,
        dry_run=args.dry_run,
        resolution=args.resolution,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
#endregion
