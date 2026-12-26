"""Lançador e perfil recreativo do Horizonte. A aprovação pertence ao utilizador.

Corre na árvore de desenvolvimento ou dentro do módulo `horizon` que o Studio instala. No módulo, o
código e os ficheiros vêm da pasta do módulo e tudo o que se escreve (gravações, credenciais,
definições, perfil, aprovação, registos) fica em `<dados>/horizon`, fora dele, para uma atualização
do módulo nunca apagar gravações.

O Studio usa `state`, `play`, `demo`, `replay` e `graphics`. As mensagens destas
ações aparecem na interface e estão em inglês. A última linha de stderr explica uma falha.
"""
import argparse
import contextlib
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import secrets
import stat
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "studio/tests"), str(HERE.parent / "scripts/cinematic/m28")]
import godot_launch
import preview

# Só o módulo instalado tem este ficheiro na pasta acima do lançador.
MANIFEST_NAME = "vv-horizon-module.json"
GODOT_NAME = "Godot_v4.7.2-stable_win64.exe"
MODEL_NAMES = {"rover": "rover25.glb", "lm": "lm28.glb", "ingenuity": "ingenuity28.glb"}


def installation(package):
    """Onde estão os ficheiros e onde se escreve, conforme `package` seja o módulo ou o repositório."""
    marker = package / MANIFEST_NAME
    # O motor não segue um marcador que seja ligação; aqui recusa-se, para os dois nunca divergirem.
    if os.path.lexists(marker) and marker.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise SystemExit("The module marker is a link. A module only runs as the Studio installs it.")
    if not marker.is_file():
        caches = Path("D:/Dev/BuildCache/vv-play")
        root = caches / "m32"
        # Prefixo de cada pasta de gravações. As das fases anteriores só se leem.
        shelves = {"": root / "recordings"} | {f"{old}/": caches / old / "recordings" for old in ("m31", "m29", "m28", "m27", "m26", "m25")}
        return dict(module=False, root=root, engine=root / "target/release/vv-horizon.exe", cache=root / "cache",
                    godot=Path("D:/vv-lab-tools/godot-4.7.2/bin") / GODOT_NAME,
                    models={k: (caches / "m25" if k == "rover" else root) / name for k, name in MODEL_NAMES.items()},
                    shelves=shelves)
    # <dados>/modules/horizon/<versão> escreve em <dados>/horizon. O Studio e o terminal do responsável
    # chegam à mesma pasta sem a receberem do ambiente.
    if package.parent.name != "horizon" or package.parent.parent.name != "modules":
        raise SystemExit("This module only runs from where the Studio installs it.")
    root = package.parents[2] / "horizon"
    return dict(module=True, root=root, engine=package / "engine/vv-horizon.exe", cache=package / "cache",
                godot=package / "godot" / GODOT_NAME, models={k: package / "models" / name for k, name in MODEL_NAMES.items()},
                shelves={"": root / "recordings"})


INSTALL = installation(HERE.parent)
MODULE, ROOT, ENGINE, CACHE, GODOT, MODELS, SHELVES = (INSTALL[k] for k in ("module", "root", "engine", "cache", "godot", "models", "shelves"))
# As demonstrações são escritas onde esta instalação pode escrever.
preview.ROOT = ROOT
PROFILE = ROOT / "profile.json"
APPROVAL = ROOT / "approved.txt"
RECORDS = ROOT / "recordings"
TOKENS = ROOT / "tokens"
DAYS = 30
# O que a cena recebe sobre a instalação. Nenhum valor herdado passa.
PLACES = ("VV28_ROOT", "VV28_ENGINE", "VV28_CACHE", "VV28_MODELS", "VV28_SHELVES")
VARIABLES = ("VV28_TOKEN", "VV28_PROFILE", "VV28_FILE", "VV28_SHOT", "VV28_CHOICE", *PLACES)
CATALOGUE = json.loads((HERE / "cinematic/catalogue28.json").read_text("utf8"))
VEHICLES = {v["id"]: v for v in CATALOGUE["vehicles"]}
WORLDS = [w["id"] for w in CATALOGUE["worlds"]]
SCENARIOS = {s["id"]: s for s in CATALOGUE["scenarios"]}
FIELDS = ("vehicle", "world", "scenario", "mode")
PRESETS = ("fluido", "equilibrado", "qualidade")
SETTINGS, LAST = ROOT / "settings.json", ROOT / "last.json"
REPEAT = 30


def owner_command(action, launcher):
    """O que o responsável escreve num terminal. O módulo traz o próprio Python."""
    return f'cmd /c "{HERE.parent / launcher}"' if MODULE else f'python -B "{HERE / "horizonte28.py"}" {action}'


# Os nomes dos comandos do módulo são os que o empacotador escreve (package_horizon.py).
APPROVE, PREPARE = owner_command("approve", "AprovarHorizonte32.cmd"), owner_command("prepare", "PrepararHorizonte32.cmd")
REVOKE = "RevogarHorizonte32.cmd"
FAILURES = {4: "A vehicle or world file is missing or damaged.", 5: "This recording cannot be opened.",
            78: "The simulation window refused to start outside the development launcher."}
# Dão ao Godot prioridade acima do normal, para a imagem não parar quando outros processos ocupam o computador.
PRIORITY = 0x8000 if os.name == "nt" else 0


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
    for name in ("override.cfg", ".godot/extension_list.cfg"):
        if (scene / name).exists():
            raise ValueError(f"{name} altera o projeto Godot sem constar do perfil")
    files = [HERE / "horizonte28.py", Path(preview.__file__), Path(preview.__file__).with_name("preview_fleet.py"), HERE / "studio/tests/godot_launch.py", HERE / "studio/tests/studio_launch.py",
             scene / "project.godot", scene / "m28.tscn", scene / "catalogue28.json", scene / "assets/boot-splash.png", scene / "assets/stage.glb",
             scene / "terrain/travessia25.bin", *(scene / "scripts" / f"{n}.gd" for n in ("guard", "stage", "assets")),
             *(scene / "shaders" / f"{n}.gdshader" for n in ("plume", "heat_haze", "hull", "m25_sky", "m25_track", "m25_ground"))]
    for phase in ("m25", "m28", "m31", "m32"):
        files += sorted((scene / "scripts").glob(phase + "*.gd"))
    for phase in ("m28", "m31", "m32"):
        files += sorted((scene / "shaders").glob(phase + "*.gdshader"))
    files += sorted(p for p in (scene / "terrain/m28").iterdir() if p.is_file())
    # As imagens de previews/ só servem o Studio e não entram na cena.
    files += sorted(p for p in (scene / "assets/m28").rglob("*") if p.is_file() and "previews" not in p.parts and p.suffix != ".import")
    for name in ("ground/Ground079L", "ground/Ground093A", "hull/Metal016", "hull/Metal027", "hull/Metal046B"):
        files += sorted((scene / "assets/cc0" / name).glob("*.jpg"))
    if MODULE:
        # O Python que corre o lançador faz parte do que se aprova.
        files += sorted(p for p in (HERE.parent / "python").rglob("*") if p.is_file())
    # O nome de cada textura em cache deriva do conteúdo da origem, tal como em m28_world.gd.
    cached = [CACHE / f"{path.stem}-{digest(path)[:12]}.bin" for path in files if path.parent.parent.name == "ground"]
    if len(cached) != 6 or not all(path.is_file() for path in cached):
        raise ValueError("Texturas por preparar. Abre primeiro uma demonstração em cada tipo de solo.")
    return {path.relative_to(HERE.parent).as_posix(): digest(path) for path in files} | {f"cache/{p.name}": digest(p) for p in cached}


def manifest(expires):
    return dict(id="m32-v1", expires=expires, exe=digest(ENGINE), godot=digest(GODOT), models={k: digest(v) for k, v in MODELS.items()},
                files=bound_files(),
                engine="vv-horizon, modelos recreativos de condução e voo, observações exatas",
                choices=dict(vehicles=list(VEHICLES), worlds=WORLDS,
                             scenarios=list(SCENARIOS), modes=[m["id"] for m in CATALOGUE["modes"]]),
                commands="rover: mode, steer e throttle -1000..1000, goal, traction_loss; quatro rodas: os mesmos e right; "
                         "voo: mode, lean, lift e turn -1000..1000, legs, goal, exact, failure, wind, stop",
                rng=0, scientific=False, seconds=900, ticks=dict(rover=9000, rodas=18000, voo=18000), hz=dict(rover=10, rodas=20, voo=20), concurrent=1,
                engine_cpu_percent=15, engine_memory_mib=256, recording_mib=24, total_recordings_mib=512,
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
    if not APPROVAL.exists() or APPROVAL.read_text("ascii").strip() != fingerprint:
        raise ValueError("Live sessions are no longer approved.")
    if sum(f.stat().st_size for f in RECORDS.iterdir()) > 488 * 1024**2:
        raise ValueError(f"There is no space left for recordings. Remove some from {RECORDS}.")
    name = secrets.token_hex(32)
    with (TOKENS / (name + ".json")).open("x", encoding="ascii") as f:
        json.dump(dict(profile=fingerprint, expires=int(time.time()) + 30), f)
    return name, fingerprint


def prepare_profile():
    prepare()
    if available():
        raise SystemExit("Existe um perfil aprovado e válido. Revoga-o antes de preparar outro.")
    item = manifest(int(time.time()) + DAYS * 86400)
    # Uma aprovação de ficheiros que já mudaram não autoriza nada.
    APPROVAL.unlink(missing_ok=True)
    if PROFILE.exists():
        PROFILE.replace(ROOT / f"superseded-{digest(PROFILE)[:8]}.json")
    with PROFILE.open("x", encoding="utf8") as f:
        json.dump(item, f, indent=2, ensure_ascii=False)
    print("Perfil por aprovar:", verify())


def approve():
    if not sys.stdin.isatty():
        raise SystemExit("A aprovação exige um terminal interativo.")
    if available():
        raise SystemExit("O perfil já está aprovado.")
    try:
        fingerprint = verify()
    except (OSError, ValueError, KeyError, TypeError) as problem:
        raise SystemExit(f"Perfil em falta, expirado ou alterado ({problem}).\nPrepara outro e volta a aprovar:\n  {PREPARE}")
    print(PROFILE.read_text("utf8"), "\n", fingerprint, sep="")
    print("Condução e voo locais, reutilizáveis até", time.ctime(json.loads(PROFILE.read_bytes())["expires"]))
    print(f"15 minutos por sessão. Sem campanhas. Revogar em {REVOKE}.")
    phrase = "APROVAR " + fingerprint[:12]
    if input(f"Para aprovar, escreve {phrase}\n") != phrase:
        raise SystemExit("Sem aprovação.")
    if verify() != fingerprint:
        raise SystemExit("Perfil alterado.")
    with APPROVAL.open("w", encoding="ascii") as f:
        f.write(fingerprint)
    print("Perfil aprovado.")


def revoke():
    APPROVAL.unlink(missing_ok=True)
    print("Autorização revogada.")


def recording(name):
    """Caminho de uma gravação, a partir do identificador que `state` devolve."""
    shelf, _, name = name.rpartition("/")
    folder = SHELVES.get(shelf + "/" if shelf else "")
    path = folder / name if folder and name else None
    if path is None or path.name != name or path.suffix != ".jsonl" or path.resolve().parent != folder.resolve():
        raise ValueError("This recording does not exist.")
    return path


def choice(data):
    """Aceita só combinações que o catálogo oferece. O motor volta a validar as suas."""
    if not isinstance(data, dict) or set(data) != set(FIELDS):
        raise ValueError("Incomplete choice.")
    vehicle = VEHICLES.get(data["vehicle"])
    if vehicle is None or data["world"] not in WORLDS \
            or data["mode"] not in [m["id"] for m in CATALOGUE["modes"]]:
        raise ValueError("Unknown vehicle, world or control mode.")
    if data["world"] in vehicle["unavailable"]:
        raise ValueError(vehicle["unavailable"][data["world"]])
    if data["scenario"] not in vehicle["scenarios"]:
        raise ValueError(f"{vehicle['name']} does not support this scenario.")
    return data


def summary(shelf, path):
    """Lê só o cabeçalho e o fim de uma gravação."""
    with path.open("rb") as f:
        head = json.loads(f.readline(65536))
        if not isinstance(head, dict):
            raise ValueError("Cabeçalho inválido")
        f.seek(max(0, path.stat().st_size - 131072))
        rows = []
        for line in f.read().splitlines()[-4:]:
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    rows = [r for r in rows if isinstance(r, dict)]
    frame = next((r["frame"] for r in reversed(rows) if "frame" in r), {"tick": 0})
    vehicle, world = head.get("vehicle", "rover"), head.get("world", "sal")
    if vehicle not in VEHICLES or world not in WORLDS or not isinstance(frame, dict) or type(frame["tick"]) is not int:
        raise ValueError("Gravação inválida")
    # As gravações anteriores usam os nomes do motor.
    named = {"travessia": "traverse", "descida": "descent", "encosta": "slope", "salto": "hop"}
    scenario = head.get("scenario", "traverse")
    ends = {"arrived": "Arrived", "landed": "Landed", "tipped": "Tipped over", "lost": "Vehicle lost"}
    return dict(id=shelf + path.name, started=path.name[:19], vehicle=vehicle, world=world,
                scenario=named.get(scenario, scenario if scenario in SCENARIOS else "traverse"), seconds=round(frame["tick"] * (0.1 if vehicle == "rover" else 0.05)),
                complete=bool(rows) and "end" in rows[-1], outcome=ends.get(frame.get("phase"), "Ended"))


def recordings(limit=200):
    found = []
    for shelf, folder in SHELVES.items():
        for path in folder.glob("*.jsonl") if folder.is_dir() else ():
            try:
                found.append(summary(shelf, path))
            except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
                continue  # Uma gravação ilegível não impede o Studio de mostrar as outras.
    return sorted(found, key=lambda r: r["started"], reverse=True)[:limit]


def saved(path, valid):
    try:
        return valid(json.loads(path.read_text("utf8")))
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return None


def graphics(preset=None):
    values = saved(SETTINGS, lambda v: v if isinstance(v, dict) else None) or {}
    if preset:
        prepare()
        SETTINGS.write_text(json.dumps(values | {"preset": preset}), "utf8")
        return preset
    return values.get("preset") if values.get("preset") in PRESETS else "equilibrado"


def authorisation():
    """Estado da autorização, explicação e comando que o responsável tem de executar a seguir."""
    if available():
        until = time.strftime("%Y-%m-%d", time.localtime(json.loads(PROFILE.read_bytes())["expires"]))
        return True, f"Live sessions are approved until {until}.", APPROVE
    if not PROFILE.exists():
        return False, "The session profile has not been prepared yet. Prepare it first, then approve it. Demonstrations and replays work.", PREPARE
    try:
        verify()
    except (OSError, ValueError, KeyError, TypeError):
        return False, "The profile expired or its files changed, so live sessions are blocked. Prepare it again, then approve it. Demonstrations and replays work.", PREPARE
    return False, "Live sessions wait for your approval. Demonstrations and replays work.", APPROVE


def state():
    ready, text, command = authorisation()
    return dict(schema="vv-horizon-state.v1", catalogue=CATALOGUE, authorised=ready, authorisation=text,
                approve_command=command, busy=busy(), last=saved(LAST, choice),
                graphics=dict(preset=graphics()), recordings=recordings())


def places():
    """Diz à cena onde estão o motor, a cache, os modelos e as pastas, para ela não ter caminhos fixos."""
    values = (ROOT.as_posix(), ENGINE.as_posix(), CACHE.as_posix(), json.dumps({k: v.as_posix() for k, v in MODELS.items()}),
              json.dumps([p.as_posix() for p in (*SHELVES.values(), ROOT / "work")]))
    return dict(zip(PLACES, values))


def launch(args, *, file=None, chosen=None, live=False, flags=("--fullscreen",), log="horizonte.log", timeout=None, shot=""):
    """Só as sessões em direto emitem uma credencial. A reprodução nunca a recebe."""
    prepare()
    os.environ.update(TEMP=str(ROOT), TMP=str(ROOT))
    env = {k: v for k, v in os.environ.items() if k not in VARIABLES} | places()
    if live:
        token, fingerprint = issue()
        env.update(VV28_TOKEN=token, VV28_PROFILE=fingerprint)
    if chosen:
        env["VV28_CHOICE"] = json.dumps(chosen)
    if file:
        env["VV28_FILE"] = str(file)
    if shot:
        env["VV28_SHOT"] = shot
    argv = [str(GODOT), "--path", str(HERE / "cinematic"), *flags, "--log-file", str(ROOT / log),
            "res://m28.tscn", "--", *args]
    return godot_launch.run(argv, env=env, timeout=timeout, creationflags=PRIORITY).returncode


def finish(code):
    if code:
        print(FAILURES.get(code, f"The simulation window closed with code {code}. Details: {ROOT / 'horizonte.log'}"), file=sys.stderr)
    return code


@contextlib.contextmanager
def alone():
    """Uma janela de cada vez, mesmo que o Studio feche e volte a abrir. O sistema liberta o ficheiro se o processo morrer."""
    prepare()
    with (ROOT / "session.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("A simulation window is already open. Close it first.") from None
        yield


def busy():
    """Diz se há uma janela do simulador aberta, para um Studio reaberto o mostrar."""
    try:
        with alone():
            return False
    except (OSError, ValueError):
        return True


def demo(chosen):
    """Demonstração sintética: não usa o motor nem precisa de autorização."""
    LAST.write_text(json.dumps(chosen), "utf8")
    path = preview.write(chosen["world"], chosen["vehicle"], chosen["scenario"], SCENARIOS[chosen["scenario"]].get("light"))
    try:
        return finish(launch(["replay"], file=path))
    finally:
        path.unlink(missing_ok=True) # O guião refaz-se em segundos; não fica nada guardado.


def play(chosen):
    if not available():
        raise SystemExit(authorisation()[1])
    LAST.write_text(json.dumps(chosen), "utf8")
    code = REPEAT
    while code == REPEAT:
        code = launch(["live"], chosen=chosen, live=True)
    return finish(code)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action")
    for name in ("play", "demo"):
        action = actions.add_parser(name)
        for field in FIELDS:
            action.add_argument("--" + field)
    actions.add_parser("replay").add_argument("--recording", required=True)
    actions.add_parser("graphics").add_argument("--preset", required=True, choices=PRESETS)
    for name in ("state", "prepare", "approve", "revoke", "status"):
        actions.add_parser(name)
    args = parser.parse_args()
    if args.action in (None, "play", "demo"):
        # Sem opções, repete a última escolha.
        base = saved(LAST, choice) or dict(vehicle="rover", world="sal", scenario="traverse", mode="auto")
        given = {f: getattr(args, f, None) for f in FIELDS}
        try:
            prepare()
            chosen = choice({f: given[f] or base[f] for f in FIELDS})
            with alone():
                return demo(chosen) if args.action == "demo" else play(chosen)
        except ValueError as problem:
            raise SystemExit(str(problem))
    if args.action == "replay":
        try:
            path = recording(args.recording)
            with alone():
                return finish(launch(["replay"], file=path))
        except ValueError as problem:
            raise SystemExit(str(problem))
    if args.action == "state":
        sys.stdout.reconfigure(encoding="utf8")
        print(json.dumps(state(), ensure_ascii=False))
        return 0
    if args.action == "graphics":
        graphics(args.preset)
        return 0
    if args.action == "status":
        print("Autorizado" if available() else "Por autorizar")
        return 0
    return {"prepare": prepare_profile, "approve": approve, "revoke": revoke}[args.action]()


if __name__ == "__main__":
    sys.exit(main())
