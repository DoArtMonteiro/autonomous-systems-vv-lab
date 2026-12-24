"""Lançador de desenvolvimento da Travessia do Sal."""
import argparse
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "studio/tests"))
import godot_launch
import sandbox24 as sandbox

ROOT = Path("D:/Dev/BuildCache/vv-play/m23")
GODOT = Path("D:/vv-lab-tools/godot-4.7.2/bin/Godot_v4.7.2-stable_win64.exe")


def interactive():
    sandbox.prepare()
    os.environ.update(TEMP=str(sandbox.BASE), TMP=str(sandbox.BASE))
    action = "menu"
    while True:
        env = dict(os.environ)
        for key in ("VV24_TOKEN", "VV24_PROFILE", "VV24_FILE"):
            env.pop(key, None)
        args = [action]
        if action == "menu":
            args.append("ready" if sandbox.available() else "locked")
        elif action in ("drive", "mission"):
            token, profile = sandbox.issue()
            env.update(VV24_TOKEN=token, VV24_PROFILE=profile)
        else:
            name = (sandbox.BASE / "selected.txt").read_text("utf8").strip()
            if name != "M23":
                source = sandbox.RECORDS / name
                if source.resolve().parent != sandbox.RECORDS or source.name != name or not name.endswith(".jsonl"):
                    raise ValueError("Gravação inválida")
                env["VV24_FILE"] = str(source)
        argv = [str(GODOT), "--path", str(HERE / "cinematic"), "--fullscreen",
                "res://m23.tscn", "--", *args]
        code = godot_launch.run(argv, env=env).returncode
        if action != "menu":
            if code:
                return code
            action = "menu"
            continue
        if code not in (21,22,23,24):
            return code
        action = {21:"drive",22:"mission",23:"explore",24:"inspect"}[code]


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    for flag in ("check", "fixture", "replay", "menu-check"):
        modes.add_argument("--"+flag, action="store_true")
    args = parser.parse_args()
    sandbox.prepare()
    ROOT.mkdir(parents=True, exist_ok=True)
    if ROOT.resolve() != ROOT:
        raise RuntimeError("Diretório de desenvolvimento redirecionado.")
    os.environ.update(TEMP=str(ROOT), TMP=str(ROOT))
    mode = next((name for name, enabled in vars(args).items() if enabled), "explore")
    if mode == "explore":
        return interactive()
    mode = mode.replace("_","-")
    testing = True
    flags = ["--windowed", "--resolution", "1152x720", "--quit-after", "4000", "--log-file", str(ROOT / (mode+".log"))] if testing else ["--fullscreen"]
    argv = [str(GODOT), "--path", str(HERE / "cinematic"), *flags,
            "res://m23.tscn", "--", mode]
    result = godot_launch.run(argv, timeout=40 if testing else None)
    if result.returncode:
        print("Não foi possível concluir o percurso no Godot.", file=sys.stderr)
        return result.returncode
    if testing:
        log = (ROOT / (mode+".log")).read_text("utf8")
        marker = {"menu-check": "MENU OK", "fixture": "END fixture",
                  "replay": "REPLAY 80 3 2.0", "check": "CHECK OK"}[mode]
        if "ERROR:" in log or marker not in log:
            raise RuntimeError(f"Percurso incompleto. Consulte {mode}.log")
    return 0


if __name__ == "__main__":
    sys.exit(main())
