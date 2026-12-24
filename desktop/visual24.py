"""Travessia do Sal com modelo NASA/JPL-Caltech e perfil visual adicional."""
from travessia import GODOT, HERE, godot_launch, sandbox
import os
import json
import sys

ROOT = sandbox.BASE
PROFILE = ROOT / "visual.json"
SIGN = ROOT / "visual.approved"
MODEL = ROOT / "perseverance.glb"


def identity():
    files = [HERE/"visual24.py", HERE/"cinematic/m24.tscn"]
    files += [HERE/f"cinematic/scripts/m24_{item}.gd" for item in ("geology","vehicle","view","hud")]
    files += sorted((HERE/"cinematic/assets/cc0/ground/Ground079L").glob("*.jpg"))
    return dict(base=sandbox.verify(), model=sandbox.digest(MODEL),
                files={str(p.relative_to(HERE)):sandbox.digest(p) for p in files})


def verify():
    if json.loads(PROFILE.read_bytes()) != identity():
        raise ValueError("A apresentação mudou.")
    return sandbox.digest(PROFILE)


def ready():
    return sandbox.available() and SIGN.is_file() and SIGN.read_text("ascii")==verify()


def launch(action):
    env = dict(os.environ)
    for k in ("VV24_FILE","VV24_TOKEN","VV24_EVIDENCE","VV24_SEAL","VV24_ART","VV24_PROFILE"):
        env.pop(k,None)
    flags = ["--fullscreen"]
    args = [action]
    if action=="menu":
        args.append("ready" if ready() else "locked")
    elif action in ("drive","mission"):
        if not ready():
            raise ValueError("Perfil visual sem aprovação")
        token, digest = sandbox.issue()
        env.update(VV24_TOKEN=token,VV24_PROFILE=digest,VV24_ART=verify(),VV24_SEAL=sandbox.digest(SIGN))
        if "--evidence" in sys.argv:
            env["VV24_EVIDENCE"]="yes"
    elif action=="capture":
        args = ["explore","capture"]
        flags = ["--windowed","--resolution","1440x900","--quit-after","2600"]
        env["VV24_FILE"]=str(max(sandbox.RECORDS.glob("*.jsonl"),key=lambda p:p.stat().st_mtime))
    else:
        name = (ROOT/"selected.txt").read_text("utf8").strip()
        if name!="M23":
            path = sandbox.RECORDS/name
            if path.resolve().parent!=sandbox.RECORDS or path.name!=name or not name.endswith(".jsonl"):
                raise ValueError("Gravação inválida")
            env["VV24_FILE"]=str(path)
    argv = [str(GODOT),"--path",str(HERE/"cinematic"),*flags,"--log-file",str(ROOT/"visual.log"),
            "res://m24.tscn","--",*args]
    return godot_launch.run(argv,env=env,timeout=35 if action=="capture" else None).returncode


def main():
    sandbox.prepare()
    os.environ.update(TEMP=str(ROOT),TMP=str(ROOT))
    if "--prepare" in sys.argv:
        with PROFILE.open("x") as f:
            json.dump(identity(),f,indent=2)
        print(verify())
        return 0
    if "--approve" in sys.argv:
        digest = verify()
        print(PROFILE.read_text(),digest)
        print("Extensão visual local NASA/JPL-Caltech. Mantém os limites do perfil M24.")
        if input("Escreva APROVAR "+digest[:12]+"\n")!="APROVAR "+digest[:12] or verify()!=digest:
            return 1
        with SIGN.open("x") as f:
            f.write(digest)
        return 0
    if "--capture" in sys.argv:
        return launch("capture")
    while True:
        code = launch("menu")
        if code not in (21,22,23,24):
            return code
        result = launch({21:"drive",22:"mission",23:"explore",24:"inspect"}[code])
        if result:
            return result


if __name__=="__main__":
    sys.exit(main())
