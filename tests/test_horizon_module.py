"""The playable simulation as an installed module: where the launcher reads and writes, and what the
packager refuses to ship. Starts no program, prepares no profile and approves nothing."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock
import zipfile

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts/cinematic"))
import package_horizon as pack  # noqa: E402

LAUNCHER = "desktop/horizonte28.py"
CODE = (LAUNCHER, "desktop/studio/tests/godot_launch.py", "desktop/studio/tests/studio_launch.py",
        "scripts/cinematic/m28/preview.py", "scripts/cinematic/m28/preview_fleet.py", "desktop/cinematic/catalogue28.json")
SHARED = ("godot_launch", "studio_launch", "preview")


def put(root, name, content=b"x"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


@contextlib.contextmanager
def launcher(script):
    """The launcher at `script`, loaded with its own helpers and not the repository's."""
    saved = {name: sys.modules.pop(name, None) for name in SHARED}
    paths = list(sys.path)
    bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        space = runpy.run_path(str(script))
        # The functions share this dictionary, not the copy that run_path returns.
        yield space["installation"].__globals__
    finally:
        sys.dont_write_bytecode = bytecode
        sys.path[:] = paths
        for name, module in saved.items():
            sys.modules.pop(name, None)
            if module:
                sys.modules[name] = module


def fake_module(data, version="0.1.0"):
    """A module folder where the Studio puts one, holding what the launcher binds and nothing heavy."""
    package = data / "modules/horizon" / version
    for name in CODE:
        target = package / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, target)
    put(package, "vv-horizon-module.json", b"{}")
    scene = package / "desktop/cinematic"
    for name in ("project.godot", "m28.tscn", "assets/boot-splash.png", "assets/stage.glb", "terrain/travessia25.bin",
                 "terrain/m28/sal.bin", "scripts/guard.gd", "scripts/stage.gd", "scripts/assets.gd",
                 *(f"shaders/{n}.gdshader" for n in ("plume", "heat_haze", "hull", "m25_sky", "m25_track", "m25_ground"))):
        put(scene, name)
    for ground in ("Ground079L", "Ground093A"):
        for kind in ("albedo", "normal_gl", "roughness"):
            content = f"{ground} {kind}".encode()
            texture = put(scene, f"assets/cc0/ground/{ground}/{ground}_{kind}.jpg", content)
            put(package, f"cache/{texture.stem}-{hashlib.sha256(content).hexdigest()[:12]}.bin")
    for name in ("python/python.exe", "python/python314.zip", "engine/vv-horizon.exe", "godot/Godot_v4.7.2-stable_win64.exe",
                 "models/rover25.glb", "models/lm28.glb", "models/ingenuity28.glb"):
        put(package, name)
    return package


@unittest.skipUnless(os.name == "nt" and sys.version_info >= (3, 11), "the launcher is for Windows and Python 3.11")
class Relocation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="vv-horizon-test-")
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name).resolve()

    def test_a_module_reads_from_itself_and_writes_only_beside_the_modules(self):
        package = fake_module(self.data)
        with launcher(package / LAUNCHER) as app:
            data = self.data / "horizon"
            self.assertTrue(app["MODULE"])
            self.assertEqual(app["ROOT"], data)
            read = [app[k] for k in ("ENGINE", "GODOT", "CACHE", "HERE")] + list(app["MODELS"].values())
            self.assertTrue(all(p.is_relative_to(package) for p in read), read)
            written = [app[k] for k in ("PROFILE", "APPROVAL", "RECORDS", "TOKENS", "SETTINGS", "LAST")]
            self.assertTrue(all(p.parent == data for p in written), written)
            self.assertEqual(app["SHELVES"], {"": data / "recordings"})
            self.assertEqual(app["preview"].ROOT, data)
            places = app["places"]()
            given = [places["VV28_ROOT"], places["VV28_ENGINE"], places["VV28_CACHE"], *json.loads(places["VV28_MODELS"]).values(),
                     *json.loads(places["VV28_SHELVES"])]
            self.assertTrue(all(Path(p).is_relative_to(package) or Path(p).is_relative_to(data) for p in given), given)
            self.assertTrue(set(places) <= set(app["VARIABLES"]), "inherited values must be dropped")
            self.assertEqual(app["APPROVE"], f'cmd /c "{package / "AprovarHorizonte32.cmd"}"')
            self.assertEqual(app["PREPARE"], f'cmd /c "{package / "PrepararHorizonte32.cmd"}"')
            self.assertTrue({"AprovarHorizonte32.cmd", "PrepararHorizonte32.cmd"} <= set(pack.COMMANDS))
            state = app["state"]()
            self.assertEqual((state["authorised"], state["approve_command"], state["recordings"]), (False, app["PREPARE"], []))
            for name in ("m28/a.jsonl", "../a.jsonl", "a.txt"):
                self.assertRaises(ValueError, app["recording"], name)
        self.assertEqual([p for p in package.rglob("__pycache__")], [])

    def test_the_profile_binds_the_module_and_an_update_keeps_the_recordings(self):
        package = fake_module(self.data)
        with launcher(package / LAUNCHER) as app:
            app["prepare"]()
            record = put(app["RECORDS"], "2026-01-01T00-00-00.jsonl", b"{}")
            bound = app["manifest"](int(time.time()) + 3600)
            self.assertEqual(bound["id"], "m32-v1")
            self.assertTrue({"python/python.exe", "python/python314.zip", LAUNCHER, "desktop/cinematic/project.godot"} <= set(bound["files"]))
            self.assertEqual(sum(name.startswith("cache/") for name in bound["files"]), 6)
            app["PROFILE"].write_text(json.dumps(bound), "utf-8")
            app["verify"]()
            self.assertFalse(app["available"](), "a profile alone authorises nothing")
            for name in ("engine/vv-horizon.exe", "python/python.exe", "desktop/cinematic/scripts/guard.gd", "models/lm28.glb"):
                original = (package / name).read_bytes()
                (package / name).write_bytes(b"changed")
                self.assertRaises(ValueError, app["verify"])
                (package / name).write_bytes(original)
                app["verify"]()
        shutil.rmtree(package)
        with launcher(fake_module(self.data, "0.2.0") / LAUNCHER) as app:
            self.assertEqual(app["RECORDS"] / record.name, record)
            self.assertEqual(record.read_bytes(), b"{}")

    def test_a_module_outside_the_studio_layout_does_not_run(self):
        package = fake_module(self.data)
        for elsewhere in (self.data / "Downloads/0.1.0", self.data / "modules/cinematic/0.1.0"):
            shutil.copytree(package, elsewhere)
            with self.assertRaises(SystemExit), launcher(elsewhere / LAUNCHER):
                pass

    def refused_with_marker(self, package):
        with self.assertRaises(SystemExit) as refused, launcher(package / LAUNCHER):
            pass
        self.assertIn("link", str(refused.exception))

    def test_a_marker_that_is_a_junction_is_refused(self):
        import _winapi

        package = fake_module(self.data)
        (package / "vv-horizon-module.json").unlink()
        (self.data / "elsewhere").mkdir()
        _winapi.CreateJunction(str(self.data / "elsewhere"), str(package / "vv-horizon-module.json"))
        self.refused_with_marker(package)

    def test_a_marker_that_is_a_symbolic_link_is_refused(self):
        package = fake_module(self.data)
        marker = package / "vv-horizon-module.json"
        marker.unlink()
        try:
            marker.symlink_to(put(self.data, "marker.json", b"{}"))
        except OSError as problem:
            if problem.winerror != 1314:
                raise
            self.skipTest("this account cannot create symbolic links (Windows error 1314); the file link is not exercised")
        self.refused_with_marker(package)

    def test_the_repository_uses_m32_and_only_reads_the_older_shelves(self):
        with launcher(REPO / LAUNCHER) as app:
            self.assertFalse(app["MODULE"])
            self.assertEqual(app["ROOT"].name, "m32")
            self.assertEqual(app["ENGINE"].parts[-4:], ("m32", "target", "release", "vv-horizon.exe"))
            self.assertEqual({k: v.parent.name for k, v in app["SHELVES"].items()},
                             {"": "m32", "m31/": "m31", "m29/": "m29", "m28/": "m28", "m27/": "m27", "m26/": "m26", "m25/": "m25"})
            for key in ("PROFILE", "APPROVAL", "RECORDS", "TOKENS", "SETTINGS", "LAST", "CACHE"):
                self.assertNotIn("m28", app[key].parts)
            self.assertEqual(app["recording"]("m28/a.jsonl").parent, app["SHELVES"]["m28/"])
            self.assertRaises(ValueError, app["recording"], "m28/../a.jsonl")


class Packaging(unittest.TestCase):
    def test_recordings_approvals_tokens_and_logs_are_refused(self):
        for name in ("recordings/a.txt", "x/2026.jsonl", "approved.txt", "desktop/profile.json", "tokens/ab.json", "a/ab.used",
                     "horizonte.log", "logs/a.txt", "settings.json", "desktop/__pycache__/a.pyc", "desktop/cinematic/.godot/a.cfg",
                     "desktop/cinematic/override.cfg", "work/a.png", "python/launch.json"):
            self.assertTrue(pack.problems(name, b""), name)
        for name in ("desktop/horizonte28.py", "desktop/cinematic/scripts/m28_timeline.gd", "python/python314.zip"):
            self.assertEqual(pack.problems(name, b"plain"), [], name)

    def test_personal_paths_are_refused_in_text_and_programs(self):
        cases = [rb"C:\Users\someone\.cargo\registry", b'"c:/users/bob/project"', rb"C:\\Users\\bob\\x", b"/home/bob/x",
                 "D:\\Users\\Ana\\a.rs".encode("utf-16-le"), rb"\\?\C:\Users\bob"]
        for data in cases:
            self.assertTrue(pack.problems("desktop/cinematic/models/a.glb", b"head\x00" + data + b"\x00tail"), data)
        # Not even the two files that may name the development folders.
        self.assertTrue(pack.problems("desktop/horizonte28.py", rb"C:\Users\bob\x"))
        for data in (rb"C:\Users\Public\x", b"the users/ and home pages", b"res://scripts/home.gd", b"/rustc/abc/library/std"):
            self.assertEqual(pack.problems("desktop/a.gd", data), [], data)
        self.assertEqual(pack.problems("godot/Godot.exe", rb"C:\Users\upstream\x"), [], "published binaries stay as published")

    def test_paths_of_the_development_computer_are_refused(self):
        data = b'const CACHE := "D:/Dev/BuildCache/vv-play/m31/cache/"'
        self.assertTrue(pack.problems("desktop/cinematic/scripts/m28_world.gd", data))
        self.assertTrue(pack.problems("desktop/cinematic/scripts/m28_world.gd", rb"D:\vv-lab-tools\godot"))
        for name in pack.DEVELOPMENT_PATHS_ALLOWED:
            self.assertEqual(pack.problems(name, data), [], name)

    def test_interpreters_named_by_an_absolute_path_are_refused(self):
        cases = [b'OS.execute_with_pipe("C:/Python314/python.exe", [])', rb"C:\Python312\Lib", rb"c:\\python3\\x",
                 rb"C:\Program Files\Python314\pythonw.exe", b"E:/tools/node/node.exe", rb"C:\Windows\py.exe",
                 "C:/Python314/python.exe".encode("utf-16-le")]
        # The files that may name development folders may not name an interpreter either.
        for name in ("desktop/cinematic/scripts/m28.gd", pack.DEVELOPMENT_PATHS_ALLOWED[0], "models/a.glb"):
            for data in cases:
                self.assertIn("interpreter", " ".join(pack.problems(name, b"head\x00" + data + b"\x00tail")), (name, data))
        for data in (b'"%~dp0python\\python.exe" -I', b"python/python.exe", b"https://www.python.org/ftp/python/3.14.11/",
                     b"res://python/a.gd", b"parent/python.exe"):
            self.assertEqual(pack.problems("desktop/a.gd", data), [], data)

    def test_an_engine_older_than_its_sources_is_refused(self):
        with tempfile.TemporaryDirectory(prefix="vv-horizon-test-") as folder:
            folder = Path(folder)
            engine, source = put(folder, "vv-horizon.exe", b"MZ"), put(folder, "with space/pilot.rs", b"fn main() {}")
            self.assertEqual(pack.stale(engine), ["vv-horizon.d is missing"])
            put(folder, "vv-horizon.d", f"{engine}: {str(source).replace(' ', chr(92) + ' ')}\n".encode())
            os.utime(source, (1_000, 1_000))
            self.assertEqual(pack.stale(engine), ["pilot.rs"], "an engine of another checkout")
            with mock.patch.object(pack, "REPO", folder.resolve()):
                self.assertEqual(pack.stale(engine), [])
                os.utime(engine, (500, 500))
                self.assertEqual(pack.stale(engine), ["pilot.rs"])

    def test_a_package_without_every_licence_text_is_refused(self):
        with tempfile.TemporaryDirectory(prefix="vv-horizon-test-") as folder:
            folder = Path(folder)
            texts, out = folder / "texts", folder / "out"
            engine = put(folder, "engine.exe", f"MZ\0/rustc/{pack.RUST_COMMIT}\\library".encode())
            recorded, rust = [], []
            for name, what, source, _ in pack.LIBRARY_TEXTS:
                put(texts, name, name.encode())
                recorded.append((name, what, source, hashlib.sha256(name.encode()).hexdigest()))
            for name, _ in pack.RUST_TEXTS:
                put(texts, f"rust-std/{name}", name.encode())
                rust.append((name, hashlib.sha256(name.encode()).hexdigest()))
            original = pack.LIBRARY_TEXTS, pack.RUST_TEXTS
            pack.LIBRARY_TEXTS, pack.RUST_TEXTS = tuple(recorded), tuple(rust)
            try:
                pack.licence_texts(out, texts, engine)
                self.assertEqual((out / "python" / recorded[0][0]).read_bytes(), recorded[0][0].encode())
                self.assertTrue((out / "rust-std" / rust[0][0]).is_file())
                notice = pack.notice([], [])
                for name, _, source, digest in recorded:
                    self.assertTrue(all(part in notice for part in (name, source, digest)), name)
                self.assertIn(pack.RUST_COMMIT, notice)
                for broken in (texts / recorded[1][0], texts / "rust-std" / rust[2][0]):
                    good = broken.read_bytes()
                    broken.write_bytes(b"another text")
                    self.assertRaises(SystemExit, pack.licence_texts, folder / "refused", texts, engine)
                    broken.unlink()
                    self.assertRaises(SystemExit, pack.licence_texts, folder / "refused", texts, engine)
                    broken.write_bytes(good)
                other = put(folder, "other.exe", b"MZ\0/rustc/" + b"c" * 40 + b"\\library")
                self.assertRaises(SystemExit, pack.licence_texts, folder / "refused", texts, other)
                self.assertFalse((folder / "refused").exists(), "nothing is copied from an incomplete set")
            finally:
                pack.LIBRARY_TEXTS, pack.RUST_TEXTS = original

    def test_the_engine_needs_no_runtime_and_knows_the_module(self):
        good = b"MZ\x00vv-horizon-module.json\x00D:/Dev/BuildCache/vv-play/m32\x00KERNEL32.dll"
        self.assertEqual(pack.problems(pack.ENGINE_NAME, good), [])
        for data, why in ((b"MZ\x00D:/Dev/BuildCache/vv-play/m32", "development folder"),
                          (good + b"\x00VCRUNTIME140.dll", "runtime"),
                          (good + b"\x00api-ms-win-crt-heap-l1-1-0.dll", "runtime"),
                          (good + b"\x00D:/Dev/Worktrees/x", "development computer")):
            self.assertIn(why, " ".join(pack.problems(pack.ENGINE_NAME, data)), data)

    def test_the_models_are_the_ones_the_scene_loads(self):
        found = pack.scene_models()
        self.assertEqual(set(found), {"rover", "lm", "ingenuity"})
        self.assertTrue(all(len(v) == 64 for v in found.values()))

    def test_a_package_is_listed_hashed_and_refused_as_a_whole(self):
        with tempfile.TemporaryDirectory(prefix="vv-horizon-test-") as folder:
            root, out = Path(folder) / "module", Path(folder) / "out"
            put(root, "python/python.exe", b"MZ")
            put(root, "desktop/horizonte28.py", b"print()")
            self.assertEqual(pack.refusals(root), [])
            module = pack.manifest(root)
            self.assertEqual(module["disk_bytes"], 9)
            self.assertEqual(module["entry"], {"exe": "python/python.exe", "project": "desktop/cinematic", "launcher": LAUNCHER})
            target, digest = pack.write_zip(root, module, out)
            self.assertEqual(Path(f"{target}.sha256").read_text("ascii"), f"{digest}  {target.name}\n")
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(sorted(archive.namelist()), sorted([pack.MANIFEST, *(f["path"] for f in module["files"])]))
                for entry in module["files"]:
                    self.assertEqual(hashlib.sha256(archive.read(entry["path"])).hexdigest(), entry["sha256"])
            put(root, "desktop/approved.txt", b"0" * 64)
            self.assertTrue(pack.refusals(root))


if __name__ == "__main__":
    unittest.main()
