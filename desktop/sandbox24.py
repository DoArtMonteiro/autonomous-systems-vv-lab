"""Perfil recreativo local. A aprovação pertence ao utilizador."""
import hashlib
import json
from pathlib import Path
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
BASE = Path("D:/Dev/BuildCache/vv-play/m24")
ENGINE = Path("D:/Dev/BuildCache/vv-m20-resume/studio-exec-check/debug/vv-play.exe")
GODOT = Path("D:/vv-lab-tools/godot-4.7.2/bin/Godot_v4.7.2-stable_win64.exe")
PROFILE = BASE / "profile.json"
APPROVAL = BASE / "approved.txt"
RECORDS = BASE / "recordings"
TOKENS = BASE / "tokens"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare():
    for path in (BASE, RECORDS, TOKENS):
        path.mkdir(parents=True, exist_ok=True)
        if path.resolve() != path:
            raise ValueError("Pasta redirecionada")


def manifest(expires):
    paths = ["sandbox24.py", "travessia.py", "studio/tests/godot_launch.py",
             "studio/tests/studio_launch.py", "cinematic/project.godot", "cinematic/m23.tscn",
             "cinematic/shaders/sky.gdshader", "cinematic/scripts/guard.gd"]
    paths += ["cinematic/scripts/"+name+".gd" for name in
              ("m23", "m23_world", "m23_rover", "m24_menu")]
    return dict(id="m24-v1", expires=expires, exe=digest(ENGINE), godot=digest(GODOT),
                files={p: digest(HERE / p) for p in paths},
                engine="vv-play / ground-v2 / DominantAxis / exact observations",
                scenario="Travessia do Sal / start 1000,1000 / goal 8000,8000 mm",
                commands="manual assist auto, dx dy integers -1..1, goal 0..10000 mm per axis, traction_loss bool",
                environment="day/dusk visual only", rng=0, scientific=False,
                seconds=900, ticks=9000, hz=10, concurrent=1, engine_cpu_percent=15,
                engine_memory_mib=256, recording_mib=8, total_recordings_mib=256,
                output=str(RECORDS), token_seconds=30)


def verify():
    prepare()
    data = PROFILE.read_bytes()
    item = json.loads(data)
    if not time.time() < item["expires"] <= time.time()+30*86400 or item != manifest(item["expires"]):
        raise ValueError("Perfil expirado ou alterado")
    return hashlib.sha256(data).hexdigest()


def available():
    try:
        return APPROVAL.is_file() and verify() == APPROVAL.read_text("ascii").strip()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def issue():
    fingerprint = verify()
    if APPROVAL.read_text("ascii").strip() != fingerprint:
        raise ValueError("Perfil sem aprovação")
    if sum(f.stat().st_size for f in RECORDS.iterdir()) > 248*1024**2:
        raise ValueError("Espaço para gravações esgotado")
    name = secrets.token_hex(32)
    with (TOKENS / (name+".json")).open("x", encoding="ascii") as f:
        json.dump(dict(profile=fingerprint, expires=int(time.time())+30), f)
    return name, fingerprint


def manage(action):
    prepare()
    if action == "revoke":
        APPROVAL.unlink(missing_ok=True)
        print("Autorização revogada.")
        return
    if action == "prepare":
        with PROFILE.open("x", encoding="ascii") as f:
            json.dump(manifest(int(time.time())+30*86400), f, indent=2)
    fingerprint = verify()
    print(PROFILE.read_text("ascii"), fingerprint)
    if action == "approve":
        print("Condução local reutilizável até",time.ctime(json.loads(PROFILE.read_bytes())["expires"]))
        print("15 minutos por sessão. Sem campanhas. Revogar em Revogar.cmd.")
        if input("Para aprovar, escreva APROVAR "+fingerprint[:12]+"\n") != "APROVAR "+fingerprint[:12]:
            raise SystemExit("Sem aprovação.")
        if verify() != fingerprint:
            raise SystemExit("Perfil alterado.")
        with APPROVAL.open("x",encoding="ascii") as f:
            f.write(fingerprint)
        print("Perfil aprovado.")


if __name__ == "__main__":
    manage(sys.argv[1])
