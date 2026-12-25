"""Writes desktop/licences, the licence texts the Studio installer ships with its compiled programs.

    cargo metadata --format-version 1 --locked --filter-platform x86_64-pc-windows-msvc --manifest-path MANIFEST > N.json
    python scripts/studio_licences.py --rust-docs FOLDER --metadata 1.json 2.json 3.json

The first command runs once for each of MANIFESTS, in that order: this script starts no program.
Run it after any Cargo.lock behind the installer changes; tests/test_studio_licences.py fails until then.
The texts no crate carries are kept by hand in the same folder: webview2-rs.txt (the licence of
https://github.com/wravery/webview2-rs), webview2-sdk.txt (of the SDK version whose loader webview2-com-sys
links) and nsis.txt (NSIS and Tauri's plugin, in the installer and the uninstaller).
`--rust-docs` is `share/doc/rust` of the toolchain that builds the release (component rust-docs).
Reads the crates from Cargo's registry; downloads nothing.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "desktop/licences"
# The workspaces whose programs the installer holds: Studio and hosts, vv-exec, vv-lab.
MANIFESTS = ("desktop/Cargo.toml", "exec/Cargo.toml", "Cargo.toml")
VENDORED = ("desktop/studio/ui/vendor/three/LICENSE", "desktop/studio/ui/vendor/uplot/LICENSE")
TEXT = re.compile(r"(licen[cs]e|copying|notice|unlicense|copyright)[^/]*(?<!\.rs)$", re.I)
# Crates whose package has no licence text, and the crate that carries the same one.
SAME_AS = {"alloc-stdlib": "alloc-no-stdlib", "selectors": "cssparser"}
RULE = "=" * 100


def locks():
    """The state of the dependencies this folder describes."""
    return {m: hashlib.sha256((REPO / m).with_name("Cargo.lock").read_bytes().replace(b"\r\n", b"\n")).hexdigest() for m in MANIFESTS}


def crates(files):
    """Every registry crate linked into a shipped program (build and test dependencies are not)."""
    found = {}
    for manifest, file in zip(MANIFESTS, files, strict=True):
        data = json.loads(file.read_text("utf-8"))
        if Path(data["workspace_root"]).resolve() != (REPO / manifest).resolve().parent:
            sys.exit(f"{file} does not describe {manifest}")
        packages = {p["id"]: p for p in data["packages"]}
        nodes = {n["id"]: n for n in data["resolve"]["nodes"]}
        todo, seen = list(data["workspace_members"]), set()
        while todo:
            node = todo.pop()
            if node in seen:
                continue
            seen.add(node)
            todo += [d["pkg"] for d in nodes[node]["deps"] if any(k["kind"] is None for k in d["dep_kinds"])]
        found |= {(packages[i]["name"], packages[i]["version"]): packages[i] for i in seen if packages[i]["source"]}
    return dict(sorted(found.items()))


def clean(data):
    return data.decode("utf-8", "replace").replace("\r\n", "\n").strip("\n") + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rust-docs", type=Path, required=True)
    ap.add_argument("--metadata", type=Path, nargs=len(MANIFESTS), required=True)
    options = ap.parse_args()
    packages, owned = crates(options.metadata), {}
    for (name, _), package in packages.items():
        folder = Path(package["manifest_path"]).parent
        owned.setdefault(name, []).extend(clean(f.read_bytes()) for f in sorted(folder.rglob("*")) if f.is_file() and TEXT.match(f.name))
    for name, other in SAME_AS.items():
        owned[name] = owned[name] or owned[other]
    for name in owned:
        if name.startswith("webview2-com"):
            owned[name] = owned[name] or [clean((OUT / "webview2-rs.txt").read_bytes())]
    bare = [name for name, texts in owned.items() if not texts]
    if bare:
        sys.exit(f"no licence text for {bare}")
    users = {}
    for (name, version) in packages:
        for text in owned[name]:
            users.setdefault(text, []).append(f"{name} {version}")
    for vendored in VENDORED:
        users.setdefault(clean((REPO / vendored).read_bytes()), []).append(Path(vendored).parent.name + ".js")
    lines = ["Third-party software in the V&V Lab Studio installer", "",
             "The programs link the Rust crates below; the interface uses three.js and uPlot. The source of each crate is at",
             "https://crates.io/crates/<name>/<version>, unmodified, including the MPL-2.0 ones. The Rust standard library is",
             "covered by rust-library.html, the WebView2 loader by webview2-sdk.txt, and the installer program by nsis.txt. The",
             "Microsoft C runtime and the WebView2 bootstrapper are Microsoft redistributables.",
             "The geographic data is covered by environments/NOTICE.md.", ""]
    lines += [f"{name} {version} | {package['license']}" for (name, version), package in packages.items()]
    for text, names in sorted(users.items(), key=lambda item: item[1]):
        lines += ["", RULE, ", ".join(sorted(set(names))), RULE, "", text.rstrip("\n")]
    (OUT / "THIRD-PARTY.txt").write_text("\n".join(lines) + "\n", "utf-8", newline="\n")
    shutil.copyfile(options.rust_docs / "COPYRIGHT-library.html", OUT / "rust-library.html")
    (OUT / "locks.json").write_text(json.dumps(locks(), indent=2) + "\n", "utf-8", newline="\n")
    print(f"{len(packages)} crates, {len(users)} texts")


if __name__ == "__main__":
    main()
