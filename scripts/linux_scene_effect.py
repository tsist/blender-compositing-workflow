# SPDX-License-Identifier: GPL-3.0-or-later
"""Build an editable Bloom effect; verify a cold reopen and output collision on Linux."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"


def worker(stage, dest):
    import bpy
    sys.path.insert(0, str(TOOLS))
    from compositing_workflow_addon import scene_effects as effects
    if bpy.app.version[:2] != (5, 3):
        raise RuntimeError("Blender 5.3.x required")
    scene = bpy.context.scene
    if stage == "build":
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = 1
        scene.render.resolution_x = scene.render.resolution_y = 64
        scene.render.resolution_percentage = 100
        effects.dispatch(scene.name, {"operation": "add", "name": "Soft Bloom",
                         "source": {"kind": "ESSENTIALS", "name": "Bloom"}})
        effects.dispatch(scene.name, {"operation": "update", "name": "Soft Bloom",
                         "preview": False, "render": True})
    state = effects.dispatch(scene.name, {"operation": "inspect"})
    row, = [r for r in state["effects"] if r["name"] == "Soft Bloom"]
    if row["preview"] or not row["render"] or not row["parameters"]:
        raise RuntimeError("Bloom binding, controls or participation flags missing")
    (dest / (stage + ".json")).write_text(json.dumps(row, sort_keys=True))
    if stage == "build":
        if bpy.ops.wm.save_as_mainfile(filepath=str(dest / "effect.blend")) != {"FINISHED"}:
            raise RuntimeError("Could not save candidate")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    binary = args.blender.resolve(strict=True)
    dest = args.output_dir.resolve()
    dest.mkdir(mode=0o700, exist_ok=False)
    project, png = dest / "effect.blend", dest / "preview.png"
    with tempfile.TemporaryDirectory(prefix="comp-linux-") as profile:
        env = dict(os.environ, BLENDER_USER_RESOURCES=profile, PYTHONNOUSERSITE="1")
        cmd = [str(binary), "--background", "--factory-startup", "--disable-autoexec", "-t", "2"]
        for stage in ("build", "reopen"):
            subprocess.run(cmd + ([str(project)] if stage == "reopen" else []) + [
                "--python-exit-code", "1", "--python", __file__, "--", stage, str(dest)], env=env, check=True)
        if (dest / "build.json").read_bytes() != (dest / "reopen.json").read_bytes():
            raise RuntimeError("Effect state changed after reopen")
        for name, should_succeed in (("render", True), ("collision", False)):
            attempt = dest / name
            attempt.mkdir()
            result = attempt / "result.json"
            subprocess.run(cmd + [str(project), "--python-exit-code", "1", "--python",
                           str(TOOLS / "compositing_workflow_addon/workbench_render_worker.py"),
                           "--", "Scene", "1", "PNG", str(png), str(result)], env=env, check=True)
            data = json.loads(result.read_text())
            if data["ok"] != should_succeed:
                raise RuntimeError(f"{name}: unexpected result: {data}")
            if should_succeed:
                if png.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
                    raise RuntimeError("Missing valid PNG")
                signature = (png.stat().st_ino, png.stat().st_mtime_ns, hashlib.sha256(png.read_bytes()).hexdigest())
            elif signature != (png.stat().st_ino, png.stat().st_mtime_ns, hashlib.sha256(png.read_bytes()).hexdigest()):
                raise RuntimeError("Collision modified the existing output")
    print(json.dumps({"verified": True, "effect": "Soft Bloom", "preview_png_sha256": signature[2],
                      "cold_reopen": True, "duplicate_output_preserved": True}))


if __name__ == "__main__":
    if "bpy" in sys.modules:
        phase, output = sys.argv[sys.argv.index("--") + 1:]
        worker(phase, Path(output))
    else:
        main()
