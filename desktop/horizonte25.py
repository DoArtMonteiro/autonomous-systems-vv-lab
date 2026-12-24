"""Lançador e perfil recreativo do Horizonte M25. A aprovação pertence ao utilizador."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "studio/tests"))
import godot_launch

ROOT = Path("D:/Dev/BuildCache/vv-play/m25")
ENGINE = ROOT / "target/release/vv-drive.exe"
MODEL = ROOT / "rover25.glb"
GODOT = Path("D:/vv-lab-tools/godot-4.7.2/bin/Godot_v4.7.2-stable_win64.exe")
PROFILE = ROOT / "profile.json"
APPROVAL = ROOT / "approved.txt"
RECORDS = ROOT / "recordings"
TOKENS = ROOT / "tokens"
PREVIEW = ROOT / "preview.jsonl"
ROCKS = ("namaqualand_boulder_03", "namaqualand_boulder_05", "namaqualand_boulder_06", "namaqualand_boulders_01")
DAYS = 30
VARIABLES = ("VV25_TOKEN", "VV25_PROFILE", "VV25_FILE", "VV25_SHOT")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare():
    for path in (ROOT, RECORDS, TOKENS, ROOT / "work"):
        path.mkdir(parents=True, exist_ok=True)
        if path.resolve() != path:
            raise ValueError("Pasta redirecionada")


def bound_files():
    scene = HERE / "cinematic"
    if (scene / "override.cfg").exists():
        raise ValueError("override.cfg altera o projeto Godot sem constar do perfil")
    files = [HERE / "horizonte25.py", HERE / "studio/tests/godot_launch.py", HERE / "studio/tests/studio_launch.py",
             scene / "project.godot", scene / "m25.tscn", scene / "terrain/travessia25.bin",
             scene / "scripts/guard.gd", scene / "assets/boot-splash.png"]
    files += sorted((scene / "scripts").glob("m25*.gd")) + sorted((scene / "shaders").glob("m25*.gdshader"))
    for name in ("Ground079L", "Ground093A"):
        files += sorted((scene / "assets/cc0/ground" / name).glob("*.jpg"))
    files += sorted(scene / f"assets/cc0/rocks/{n}/{n}.glb" for n in ROCKS)
    return {path.relative_to(HERE).as_posix(): digest(path) for path in files}


def manifest(expires):
    return dict(id="m25-v1", expires=expires, exe=digest(ENGINE), godot=digest(GODOT), model=digest(MODEL),
                files=bound_files(),
                engine="vv-drive, modelo reduzido recreativo, observações exatas",
                scenario="Travessia do Sal 1:1, partida -62000,-58000 mm, destino inicial 56000,52000 mm",
                commands="manual assist auto, steer e throttle inteiros -1000..1000, goal -86000..86000 mm, traction_loss bool",
                rng=0, scientific=False, seconds=900, ticks=9000, hz=10, concurrent=1,
                engine_cpu_percent=15, engine_memory_mib=256, recording_mib=8, total_recordings_mib=256,
                output=str(RECORDS), token_seconds=30)


def verify():
    prepare()
    data = PROFILE.read_bytes()
    item = json.loads(data)
    now = time.time()
    if not now < item["expires"] <= now + DAYS * 86400 or item != manifest(item["expires"]):
        raise ValueError("Perfil expirado ou alterado")
    return hashlib.sha256(data).hexdigest()


def available():
    try:
        return APPROVAL.read_text("ascii").strip() == verify()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def issue():
    fingerprint = verify()
    if APPROVAL.read_text("ascii").strip() != fingerprint:
        raise ValueError("Perfil sem aprovação")
    if sum(f.stat().st_size for f in RECORDS.iterdir()) > 248 * 1024**2:
        raise ValueError("Espaço para gravações esgotado")
    name = secrets.token_hex(32)
    with (TOKENS / (name + ".json")).open("x", encoding="ascii") as f:
        json.dump(dict(profile=fingerprint, expires=int(time.time()) + 30), f)
    return name, fingerprint


def prepare_profile():
    prepare()
    if PROFILE.exists():
        if APPROVAL.exists():
            raise SystemExit("Existe um perfil aprovado. Revoga-o antes de preparar outro.")
        PROFILE.replace(ROOT / f"superseded-{digest(PROFILE)[:8]}.json")
    with PROFILE.open("x", encoding="utf8") as f:
        json.dump(manifest(int(time.time()) + DAYS * 86400), f, indent=2, ensure_ascii=False)
    print("Perfil por aprovar:", verify())


def approve():
    if not sys.stdin.isatty():
        raise SystemExit("A aprovação exige um terminal interativo.")
    fingerprint = verify()
    print(PROFILE.read_text("utf8"), "\n", fingerprint, sep="")
    print("Condução local reutilizável até", time.ctime(json.loads(PROFILE.read_bytes())["expires"]))
    print("15 minutos por sessão. Sem campanhas. Revogar em RevogarHorizonte25.cmd.")
    phrase = "APROVAR " + fingerprint[:12]
    if input(f"Para aprovar, escreve {phrase}\n") != phrase:
        raise SystemExit("Sem aprovação.")
    if verify() != fingerprint:
        raise SystemExit("Perfil alterado.")
    with APPROVAL.open("x", encoding="ascii") as f:
        f.write(fingerprint)
    print("Perfil aprovado.")


def revoke():
    APPROVAL.unlink(missing_ok=True)
    print("Autorização revogada.")


def recording(name):
    path = RECORDS / name
    if path.name != name or path.suffix != ".jsonl" or path.resolve().parent != RECORDS.resolve():
        raise ValueError("Gravação inválida")
    return path


def launch(args, *, file=None, live=False, flags=("--fullscreen",), log="horizonte.log", timeout=None, shot=""):
    """Só as sessões em direto emitem uma credencial. A reprodução nunca a recebe."""
    prepare()
    os.environ.update(TEMP=str(ROOT), TMP=str(ROOT))
    env = {k: v for k, v in os.environ.items() if k not in VARIABLES}
    if live:
        token, fingerprint = issue()
        env.update(VV25_TOKEN=token, VV25_PROFILE=fingerprint)
    if file:
        env["VV25_FILE"] = str(file)
    if shot:
        env["VV25_SHOT"] = shot
    argv = [str(GODOT), "--path", str(HERE / "cinematic"), *flags, "--log-file", str(ROOT / log),
            "res://m25.tscn", "--", *args]
    return godot_launch.run(argv, env=env, timeout=timeout).returncode


def play():
    while True:
        code = launch(["menu", "ready" if available() else "locked"])
        if code in (21, 22):
            result = launch([{21: "drive", 22: "mission"}[code]], live=True)
        elif code == 23:
            result = launch(["replay"], file=recording((ROOT / "selected.txt").read_text("utf8").strip()))
        elif code == 24:
            result = launch(["replay"], file=PREVIEW)
        else:
            return code
        if result:
            print(f"O Godot terminou com o código {result}. Consulta {ROOT / 'horizonte.log'}", file=sys.stderr)
            return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", default="play",
                        choices=["play", "demo", "replay", "prepare", "approve", "revoke", "status"])
    parser.add_argument("name", nargs="?")
    args = parser.parse_args()
    if args.action == "play":
        return play()
    if args.action == "demo":
        return launch(["replay"], file=PREVIEW)
    if args.action == "replay":
        return launch(["replay"], file=recording(args.name or ""))
    if args.action == "status":
        print("Autorizado" if available() else "Por autorizar")
        return 0
    return {"prepare": prepare_profile, "approve": approve, "revoke": revoke}[args.action]()


if __name__ == "__main__":
    sys.exit(main())
