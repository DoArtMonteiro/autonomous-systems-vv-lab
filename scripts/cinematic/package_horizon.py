r"""Packages the playable simulation (Horizon) as a separately installable Studio module.

Build the engine first, with the C runtime linked in and no local paths inside it (PowerShell, in the
repository root; `$env:USERPROFILE` keeps the user name out of the panic messages):

    $env:CARGO_TARGET_DIR='D:/Dev/BuildCache/vv-play/m29/target-module'
    $env:CARGO_ENCODED_RUSTFLAGS=@('-Ctarget-feature=+crt-static', '-Clink-arg=/PDBALTPATH:%_PDB%',
        "--remap-path-prefix=$env:USERPROFILE=home", "--remap-path-prefix=$PWD=vv-lab") -join [char]0x1f
    cargo build --release --locked --offline --bin vv-horizon

    python -B scripts/cinematic/package_horizon.py            writes the zip and its .sha256
    python -B scripts/cinematic/package_horizon.py --check    reports size and problems, writes nothing

The zip holds, in the layout of the repository so that the launcher and the scene find each other:

    vv-horizon-module.json          manifest (schema vv-horizon-module.v1)
    python/                         official CPython embeddable distribution, for the launcher
    godot/                          official Godot 4.7.2 Windows binary
    engine/vv-horizon.exe           the recreational engine, static C runtime
    desktop/, scripts/              launcher, scene, previews
    models/, cache/                 derived vehicle models and prepared textures
    LICENSES/                       licence texts and NOTICE.md
    *Horizonte29.cmd                the owner's approve, prepare and revoke commands

Nothing is downloaded here. The two upstream zips must already be on disk and are compared with the
hashes published by their projects. So must the licence texts those zips do not hold, in the licences
folder: LIBRARY_TEXTS names where each comes from, RUST_TEXTS the standard library's notices, copied
from the documentation of the toolchain that builds the engine. Each has its SHA-256 recorded. A package that lacks one of them, or holds a path of this computer, a recording, an
approval, a token or a log, is not written.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
import zipfile

REPO = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(REPO / "desktop/studio/tests"), str(REPO / "desktop")]
import godot_launch  # noqa: E402
import package_module as cinematic  # noqa: E402

VERSION = "0.1.0"
MANIFEST = "vv-horizon-module.json"
SCHEMA = "vv-horizon-module.v1"
INTERFACE = "vv-horizon-launch.v1"
CACHES = Path("D:/Dev/BuildCache/vv-play")
# Official embeddable package and its SHA-256 from https://www.python.org/ftp/python/index-windows.json.
PYTHON_VERSION = "3.14.11"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embeddable-amd64.zip"
PYTHON_SHA256 = "516a66eb4ac3e0ae7d3ec16ae637f7857b4e7e50bfd7655a66a3c483cfbc8c47"
GODOT_ZIP = Path("D:/vv-lab-tools/godot-4.7.2/Godot_v4.7.2-stable_win64.exe.zip")
# Licence texts of the libraries inside the CPython package that its LICENSE.txt does not hold, at the
# versions CPython v3.14.11 builds with (PCbuild/get_externals.bat). LibTomMath is not listed there:
# its version in the package is not established, and v1.3.0 is the release the text was taken from.
# Fetched unchanged from the projects' own repositories: (file, what it covers, source, SHA-256).
_RAW = "https://raw.githubusercontent.com"
LIBRARY_TEXTS = (
    ("cpython-Doc-license.rst", "expat (`pyexpat.pyd`), libmpdec 4.0.0 (`_decimal.pyd`), mimalloc and the other software incorporated in CPython",
     f"{_RAW}/python/cpython/v3.14.11/Doc/license.rst", "8a7329b25131f64b2bea284155f0824876b1af9f4a2f970e6335751d97dfa6dd"),
    ("zlib-ng-LICENSE.md", "zlib-ng 2.2.5 (in `python314.dll`)",
     f"{_RAW}/zlib-ng/zlib-ng/2.2.5/LICENSE.md", "6c9f0d975b41afaa34d22f55bb8986ce69e5cb7ad327cb2b28820cd425edf5ee"),
    ("xz-COPYING.txt", "liblzma of XZ Utils 5.2.5 (`_lzma.pyd`)",
     f"{_RAW}/tukaani-project/xz/v5.2.5/COPYING", "bcb02973ef6e87ea73d331b3a80df7748407f17efdb784b61b47e0e610d3bb5c"),
    ("sqlite-LICENSE.md", "SQLite 3.50.4 (`sqlite3.dll`)",
     f"{_RAW}/sqlite/sqlite/version-3.50.4/LICENSE.md", "a7a58d6022c090c528e3167026167b3141d682efc6a3c188b473ba59f1788fc7"),
    ("libtommath-LICENSE.txt", "LibTomMath (`libtommath.dll`)",
     f"{_RAW}/libtom/libtommath/v1.3.0/LICENSE", "2fa64b163659f41965c9815882a8296d3d03ff546b76153e11445f9bdecf955a"),
    ("hacl-Hacl_Hash_SHA2.h", "HACL* hash functions (in `python314.dll`): the MIT notice at the head of the file",
     f"{_RAW}/python/cpython/v3.14.11/Modules/_hacl/Hacl_Hash_SHA2.h", "442d8997d2bcda20ddf628665e2e69945400e1ab3019bc14fc7c8e20db20c320"),
)
# The standard library's copyright notices and the two licences it is offered under, from
# `share/doc/rust/` of the toolchain, kept in `rust-std/` of the licences folder: (file, SHA-256).
# They belong to one toolchain, so an engine built with another is refused: the library leaves its
# commit in every program it is linked into.
RUST_VERSION = "1.99.0"
RUST_COMMIT = "b940084d7eb6a299eb4bfeb8e34901bc051e7ac4"
RUST_TEXTS = (
    ("COPYRIGHT-library.html", "5647be074c8edf7339fd863055923a8fc80bc5610a8d4661ec3b767b9d392c27"),
    ("licenses/MIT.txt", "b85dcd3e453d05982552c52b5fc9e0bdd6d23c6f8e844b984a88af32570b0cc0"),
    ("licenses/Apache-2.0.txt", "074e6e32c86a4c0ef8b3ed25b721ca23aca83df277cd88106ef7177c354615ff"),
)
# Scripts of the M25 game itself, which the M28 scene does not load.
UNUSED = ("desktop/cinematic/scripts/m25.gd", "desktop/cinematic/scripts/m25_menu.gd")
PREVIEWS = "desktop/cinematic/assets/m28/previews"
COMMANDS = {"AprovarHorizonte29.cmd": "approve", "PrepararHorizonte29.cmd": "prepare", "RevogarHorizonte29.cmd": "revoke"}
# Folders whose content is an upstream release, verified by hash and left as published.
UPSTREAM = ("python/", "godot/")
# These name the development folders as their fallback. Inside a module the launcher replaces them
# (preview.py, and the VV28_* variables that m28_places.gd reads; m28_rover.gd replaces the model
# path of m25_rover.gd).
DEVELOPMENT_PATHS_ALLOWED = ("desktop/horizonte28.py", "scripts/cinematic/m28/preview.py",
                             "desktop/cinematic/scripts/m28_places.gd", "desktop/cinematic/scripts/m25_rover.gd")
ENGINE_NAME = "engine/vv-horizon.exe"
# The engine's development folder, and the manifest name an engine must know to find its data folder
# when it runs inside a module: without it, live sessions would be refused on every computer.
ENGINE_DEVELOPMENT_ROOT = b"D:/Dev/BuildCache/vv-play/m29"

FORBIDDEN_NAMES = {"approved.txt", "profile.json", "launch.json", "settings.json", "last.json", "session.lock", "override.cfg"}
FORBIDDEN_SUFFIXES = (".jsonl", ".log", ".used", ".pyc", ".pdb")
FORBIDDEN_FOLDERS = {"recordings", "tokens", "logs", "work", "__pycache__", ".godot"}
# A user profile folder, written with either separator, escaped or not.
PERSONAL = re.compile(rb"(?i)(?:[a-z]:|\A|[\x00\s\"'=])(?:\\{1,2}|/)(?:users|home)(?:\\{1,2}|/)(?!(?:public|default)\b)[a-z0-9_.-]+")
MACHINE = re.compile(rb"(?i)[a-z]:(?:\\{1,2}|/)(?:dev|vv-lab-tools|vvwt)(?:\\{1,2}|/)")
# An interpreter named by an absolute path exists only where it was installed: a `Python314` folder,
# or an interpreter's program under any folder. No file of a module may rely on one.
INTERPRETER = re.compile(rb"(?i)[a-z]:(?:\\{1,2}|/)(?:python[0-9]*(?:\\{1,2}|/)"
                         rb"|(?:[^\\/\"'\x00\r\n:*?<>|]{1,64}(?:\\{1,2}|/)){0,8}(?:pythonw?[0-9.]*|py|node|ruby|perl|pwsh|powershell)\.exe)")


def sha256(path, algorithm="sha256"):
    h = hashlib.new(algorithm)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def problems(name, data):
    """Why the file `name` of a module, with content `data`, must not be shipped. Empty when it may."""
    path = PurePosixPath(name)
    found = []
    if path.name.lower() in FORBIDDEN_NAMES or path.name.lower().endswith(FORBIDDEN_SUFFIXES) \
            or FORBIDDEN_FOLDERS & {part.lower() for part in path.parts[:-1]}:
        found.append(f"{name}: a recording, approval, token, setting or log does not belong in a module")
    if name.startswith(UPSTREAM):
        return found
    # Dropping the zero bytes also reads UTF-16 text inside programs.
    views = (data, data.replace(b"\x00", b""))
    for view in views:
        if match := PERSONAL.search(view):
            found.append(f"{name}: holds a personal path ({match[0][:60].decode('utf-8', 'replace').strip()!r})")
            break
    for view in views:
        if match := INTERPRETER.search(view):
            found.append(f"{name}: names an interpreter by an absolute path ({match[0][:60].decode('utf-8', 'replace')!r})")
            break
    if name == ENGINE_NAME:
        if MANIFEST.encode() not in data:
            found.append(f"{name}: knows only the development folder, so live sessions would not work from a module")
        views = tuple(view.replace(ENGINE_DEVELOPMENT_ROOT, b"") for view in views)
    if name not in DEVELOPMENT_PATHS_ALLOWED:
        for view in views:
            if match := MACHINE.search(view):
                line = view[max(0, match.start() - 4):match.start() + 60].split(b"\n")[0].split(b"\x00")[0]
                found.append(f"{name}: holds a path of the development computer ({line.decode('utf-8', 'replace').strip()!r})")
                break
    if name == ENGINE_NAME and re.search(rb"(?i)vcruntime\d+\.dll|api-ms-win-crt", data):
        found.append(f"{name}: needs the Visual C++ runtime; build it with -C target-feature=+crt-static")
    return found


def scene_models():
    """The hash the scene requires of each derived model, read from the scripts that load them."""
    scripts = REPO / "desktop/cinematic/scripts"
    craft = (scripts / "m28_craft.gd").read_text("utf-8")
    block = craft[craft.index("const DERIVED"):]
    block = block[:block.index("\n}")]
    found = dict(re.findall(r'"(\w+)":[^\n]*?"([0-9a-f]{64})"', block))
    rover = re.search(r'const SHA := "([0-9a-f]{64})"', (scripts / "m25_rover.gd").read_text("utf-8"))
    return found | ({"rover": rover[1]} if rover else {})


def upstream(zip_path, expected, algorithm, what):
    if not zip_path.is_file():
        sys.exit(f"{what} is missing: {zip_path}")
    if sha256(zip_path, algorithm) != expected:
        sys.exit(f"{zip_path} does not match the published {algorithm.upper()} of {what}")
    return zipfile.ZipFile(zip_path)


def extract_flat(archive, folder):
    """Extracts a verified archive that holds plain file names only."""
    folder.mkdir(parents=True, exist_ok=True)
    for entry in archive.infolist():
        if entry.filename != Path(entry.filename).name or entry.is_dir():
            sys.exit(f"unexpected entry in {archive.filename}: {entry.filename}")
        (folder / entry.filename).write_bytes(archive.read(entry))


def rust_licences(folder):
    """Copies the licence files of every crate the engine can link, from Cargo's registry. Returns the
    NOTICE lines and the crates whose own package holds no licence text."""
    import tomllib

    packages = tomllib.loads((REPO / "Cargo.lock").read_text("utf-8"))["package"]
    by_name = {}
    for package in packages:
        by_name.setdefault(package["name"], []).append(package)
    root = tomllib.loads((REPO / "Cargo.toml").read_text("utf-8"))["package"]["name"]
    queue, seen = [root], {}
    while queue:
        name, _, version = queue.pop().partition(" ")
        for package in by_name[name]:
            key = (package["name"], package["version"])
            if key in seen or (version and package["version"] != version.split()[0]):
                continue
            seen[key] = package
            queue += package.get("dependencies", [])
    registry = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo") / "registry/src"
    lines, bare = [], []
    for (name, version), package in sorted(seen.items()):
        if "source" not in package:
            continue
        sources = sorted(registry.glob(f"*/{name}-{version}"))
        # Cargo only fetches what it compiles: a locked crate of another platform is not here and is
        # not in the engine.
        if not sources:
            continue
        manifest = tomllib.loads((sources[0] / "Cargo.toml").read_text("utf-8"))["package"]
        texts = [p for p in sorted(sources[0].iterdir()) if p.is_file() and p.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "UNLICENSE", "NOTICE"))]
        for text in texts:
            target = folder / f"{name}-{version}" / text.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(text, target)
        if not texts:
            bare.append(f"{name} {version}")
        lines.append(f"| {name} {version} | {manifest.get('license', 'see licence file')} |")
    if not lines:
        sys.exit(f"no crate sources in {registry}; build the engine first")
    return lines, bare


def stale(engine):
    """The sources newer than the engine or outside this repository, from the dependency file cargo writes beside it."""
    engine = Path(engine)
    listed = engine.with_suffix(".d")
    if not listed.is_file():
        return [f"{listed.name} is missing"]
    names = listed.read_text("utf-8").splitlines()[0].split(".exe: ", 1)[-1].replace("\\ ", "\0").split()
    built = engine.stat().st_mtime
    paths = [Path(name.replace("\0", " ")) for name in names]
    return [p.name for p in paths if not p.is_file() or p.stat().st_mtime > built or not p.resolve().is_relative_to(REPO)]


def licence_texts(folder, library_texts, engine):
    """Copies into `folder` the licence texts the upstream zips do not hold. Refuses the package when
    one is missing or is not the text recorded, or when they are not those of `engine`'s toolchain."""
    if f"/rustc/{RUST_COMMIT}".encode() not in Path(engine).read_bytes():
        sys.exit(f"Not packaged: the standard library notices recorded are those of Rust {RUST_VERSION} "
                 f"(commit {RUST_COMMIT}), and {engine} does not hold that library")
    wanted = []
    for name, what, source, digest in LIBRARY_TEXTS:
        path = Path(library_texts) / name
        if not path.is_file() or sha256(path) != digest:
            sys.exit(f"Not packaged: the licence text of {what} is missing or differs: {path}\n"
                     f"Fetch it unchanged from {source} (SHA-256 {digest}).")
        wanted.append((path, folder / "python" / name))
    for name, digest in RUST_TEXTS:
        path = Path(library_texts) / "rust-std" / name
        if not path.is_file() or sha256(path) != digest:
            sys.exit(f"Not packaged: the standard library notice {name} is missing or differs: {path}\n"
                     f"Copy it from share/doc/rust/ of the Rust {RUST_VERSION} toolchain (SHA-256 {digest}).")
        wanted.append((path, folder / "rust-std" / name))
    for source, target in wanted:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def cc0_notice(files):
    """The repository's CC0 notice, reduced to the scans this module holds."""
    source = (REPO / "desktop/cinematic/assets/cc0/NOTICE-cc0.md").read_text("utf-8").splitlines()
    held = {name.split("/")[5] for name in files if name.startswith("desktop/cinematic/assets/cc0/") and name.count("/") > 5}
    # rocks.glb holds reductions of the five Namaqualand scans (docs/m26.md).
    rows = [line for line in source if line.startswith("| ") and (line.startswith("| rocks |") or any(f"(`{name}`)" in line for name in held))]
    missing = [name for name in held if not any(f"(`{name}`)" in row for row in rows)]
    if missing:
        sys.exit(f"Not packaged: no CC0 record of {', '.join(sorted(missing))}")
    return "\n".join(["# Avisos de licença de ativos CC0", "",
                      f"Este módulo traz {len(rows)} digitalizações CC0 1.0 (domínio público), ou reduções delas. Não é exigida atribuição; a lista regista a proveniência.", "",
                      "| Categoria | Ativo | Fonte | Autor | Licença |", "|---|---|---|---|---|", *rows, "", source[-1], ""])


def notice(crates, bare):
    """The origin and licence of every class of file in the module."""
    cc0 = "desktop/cinematic/assets/cc0"
    return f"""# Horizon module {VERSION}: origin and licences

A local, recreational simulation. It has no scientific validation. NASA and JPL do not endorse it and
have no affiliation with it.

| Files | Origin | Licence or terms |
|---|---|---|
| `godot/` | Godot Engine {cinematic.GODOT_VERSION}, official Windows binary, {cinematic.GODOT_ZIP_URL} | MIT, and the third-party components listed in `godot-COPYRIGHT.txt` |
| `python/` | CPython {PYTHON_VERSION} embeddable package, {PYTHON_URL} | PSF License Agreement. `python/LICENSE.txt` holds the licences of CPython, the Microsoft runtime, bzip2, libffi, OpenSSL (the Apache 2.0 text), Zstandard and Tcl/Tk. The other bundled libraries are listed below |
| `python/vcruntime140*.dll` | Microsoft Visual C++ runtime, as shipped by the CPython package | Microsoft redistributable terms, see `python/LICENSE.txt` |
| `engine/vv-horizon.exe` | This repository, with the Rust standard library and the crates below; the Microsoft C runtime is linked in | No licence stated yet for the project's own code; Rust standard library: MIT or Apache-2.0 (`rust-std/`); Microsoft runtime: Visual Studio redistributable terms |
| `desktop/`, `scripts/` (launcher, scene, shaders, catalogue) | This repository | No licence stated yet for the project's own work |
| `desktop/cinematic/terrain/`, `assets/stage.glb`, `assets/boot-splash.png`, `assets/m28/*.glb`, `assets/m28/world/` | Own designs, generated by the scripts of this repository | No licence stated yet for the project's own work |
| `{cc0}/` textures, `desktop/cinematic/assets/m28/rocks.glb`, `cache/` | Scans from ambientCG and Poly Haven, and reductions of them; see `NOTICE-cc0.md` | CC0 1.0 |
| `models/rover25.glb` | Derived from the NASA/JPL-Caltech Perseverance model, https://science.nasa.gov/resource/mars-perseverance-rover-3d-model/ | NASA media usage guidelines, https://www.nasa.gov/nasa-brand-center/images-and-media/ (not an open licence) |
| `models/lm28.glb`, `models/ingenuity28.glb` | Derived from NASA and NASA/JPL-Caltech models, https://github.com/nasa/NASA-3D-Resources | NASA media usage guidelines (not an open licence) |
| `{PREVIEWS}/` | Pictures rendered from this scene, some showing the NASA-derived models | As the models they show |

## Libraries of the CPython package not covered by `python/LICENSE.txt`

Each file is in `python/` of this folder, unchanged from the address given.

| Covers | File | Source | SHA-256 |
|---|---|---|---|
""" + "".join(f"| {what} | `{name}` | {source} | `{digest}` |\n" for name, what, source, digest in LIBRARY_TEXTS) + f"""
## Rust standard library

Copied unchanged from `share/doc/rust/` of the Rust {RUST_VERSION} toolchain (commit `{RUST_COMMIT}`), which
built the engine, to `rust-std/`: {", ".join(f"`{name}`" for name, _ in RUST_TEXTS)}.

## Rust crates of the engine

| Crate | Licence |
|---|---|
""" + "\n".join(crates) + "\n" + (f"\nThese crates ship no licence text in their own package: {', '.join(bare)}.\n" if bare else "")


def stage(options, root):
    """Builds the module's tree in `root`. Returns the crates without a licence text."""
    import horizonte28 as app

    app.CACHE = Path(options.cache)
    files = {}
    try:
        bound = app.bound_files()
    except (OSError, ValueError) as problem:
        sys.exit(f"the scene is not ready to be packaged: {problem}")
    for name in bound:
        files[name] = app.CACHE / name.partition("/")[2] if name.startswith("cache/") else REPO / name
    for name in UNUSED:
        files.pop(name, None)
    previews = sorted((REPO / PREVIEWS).glob("*.jpg"))
    if not previews:
        sys.exit(f"no previews in {PREVIEWS}")
    files.update({f"{PREVIEWS}/{p.name}": p for p in previews})
    wanted = scene_models()
    for key, file_name in app.MODEL_NAMES.items():
        source = Path(getattr(options, key))
        if not source.is_file() or sha256(source) != wanted.get(key):
            sys.exit(f"{source} is missing or is not the model the scene loads")
        files[f"models/{file_name}"] = source
    engine = Path(options.engine)
    if not engine.is_file():
        sys.exit(f"the engine is not built: {engine}\n\n{__doc__}")
    if old := stale(engine):
        sys.exit(f"the engine was not built from these sources as they are now ({', '.join(old[:4])}); build it again\n\n{__doc__}")
    files[ENGINE_NAME] = engine

    for name, source in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

    with upstream(Path(options.python_zip), PYTHON_SHA256, "sha256", "the CPython embeddable package") as archive:
        extract_flat(archive, root / "python")
    licences = root / "LICENSES"
    with upstream(Path(options.godot_zip), cinematic.GODOT_ZIP_SHA512, "sha512", "Godot " + cinematic.GODOT_VERSION) as archive, \
            tempfile.TemporaryDirectory(prefix="vv-horizon-godot-") as scratch:
        scratch = Path(scratch)
        extract_flat(archive, scratch / "bin")
        (root / "godot").mkdir()
        shutil.copyfile(scratch / "bin" / cinematic.GODOT_EXE, root / "godot" / cinematic.GODOT_EXE)
        # The licence texts are compiled into the binary; a throwaway project asks for them.
        (scratch / "project").mkdir()
        (scratch / "project/project.godot").write_text(f'config_version=5\n\n[application]\n\nconfig/name="{cinematic.DEV_NAME}"\n', "utf-8")
        shutil.copyfile(REPO / "desktop/cinematic/tools/licence_dump.gd", scratch / "project/licence_dump.gd")
        out = godot_launch.run([str(scratch / "bin" / cinematic.GODOT_CONSOLE), "--headless", "--path", str(scratch / "project"),
                                "-s", "res://licence_dump.gd", "--", str(licences)], capture_output=True, text=True, timeout=120)
        if out.returncode != 0 or not (licences / "godot-LICENSE.txt").is_file():
            sys.exit("could not dump the Godot licence texts: " + out.stderr[-500:])
    (licences / "NOTICE-cc0.md").write_text(cc0_notice(files), "utf-8", newline="\n")
    licence_texts(licences, options.licences, engine)
    crates, bare = rust_licences(licences / "rust")
    (licences / "NOTICE.md").write_text(notice(crates, bare), "utf-8", newline="\n")
    for name, action in COMMANDS.items():
        (root / name).write_text(f'@echo off\n"%~dp0python\\python.exe" -I -X utf8 -B "%~dp0desktop\\horizonte28.py" {action}\npause\n',
                                 "ascii", newline="\r\n")
    return bare


def manifest(root):
    files = [{"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size, "sha256": sha256(p)}
             for p in root.rglob("*") if p.is_file()]
    files.sort(key=lambda e: e["path"])
    return {
        "schema": SCHEMA,
        "module": "horizon",
        "name": "VV Lab Horizon simulation",
        "version": VERSION,
        "studio_contract": {"interface": INTERFACE},
        "godot": {"version": cinematic.GODOT_VERSION, "licence": "MIT", "source": cinematic.GODOT_ZIP_URL, "zip_sha512": cinematic.GODOT_ZIP_SHA512},
        "python": {"version": PYTHON_VERSION, "licence": "PSF-2.0", "source": PYTHON_URL, "zip_sha256": PYTHON_SHA256},
        "entry": {"exe": "python/python.exe", "project": "desktop/cinematic", "launcher": "desktop/horizonte28.py"},
        "scientific": False,
        "disk_bytes": sum(e["bytes"] for e in files),
        "licences": [{"component": "Origin and licence of every class of file", "file": "LICENSES/NOTICE.md"}],
        "files": files,
    }


def refusals(root):
    found = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            found += problems(path.relative_to(root).as_posix(), path.read_bytes())
    return found


def write_zip(root, module, out):
    """Writes the zip and its .sha256 sidecar; both appear only when complete."""
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"vv-horizon-{module['version']}.zip"
    part = target.with_suffix(".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr(MANIFEST, json.dumps(module, indent=1) + "\n")
        for entry in module["files"]:
            archive.write(root / entry["path"], entry["path"])
    part.replace(target)
    digest = sha256(target)
    Path(f"{target}.sha256").write_text(f"{digest}  {target.name}\n", "ascii", newline="\n")
    return target, digest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", default=CACHES / "m29/target-module/release/vv-horizon.exe")
    ap.add_argument("--cache", default=CACHES / "m29/cache")
    ap.add_argument("--rover", default=CACHES / "m25/rover25.glb")
    ap.add_argument("--lm", default=CACHES / "m29/lm28.glb")
    ap.add_argument("--ingenuity", default=CACHES / "m29/ingenuity28.glb")
    ap.add_argument("--godot-zip", default=GODOT_ZIP)
    ap.add_argument("--python-zip", default=CACHES / f"m29/dl-python/python-{PYTHON_VERSION}-embeddable-amd64.zip")
    ap.add_argument("--licences", default=CACHES / "m29/dl-licences", help="the folder with the LIBRARY_TEXTS and RUST_TEXTS files")
    ap.add_argument("--out", default=CACHES / "m29/module")
    ap.add_argument("--check", action="store_true", help="report size and problems without writing the zip")
    options = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="vv-horizon-") as tmp:
        root = Path(tmp) / "module"
        root.mkdir()
        bare = stage(options, root)
        module = manifest(root)
        found = refusals(root)
        report = {"files": len(module["files"]), "disk_bytes": module["disk_bytes"], "crates_without_licence_text": bare, "problems": found}
        if options.check:
            print(json.dumps(report, indent=1))
            return 1 if found else 0
        if found:
            print(json.dumps(report, indent=1))
            sys.exit("Not packaged: fix the problems above.")
        target, digest = write_zip(root, module, Path(options.out))
        print(json.dumps(report | {"zip": str(target), "sha256": digest, "zip_bytes": target.stat().st_size}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
