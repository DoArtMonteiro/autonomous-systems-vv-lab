"""The licence texts shipped with the Studio installer describe the current dependencies."""
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import studio_licences as licences  # noqa: E402


class StudioLicences(unittest.TestCase):
    def test_the_texts_were_written_for_the_locked_dependencies(self):
        recorded = json.loads((licences.OUT / "locks.json").read_text("utf-8"))
        self.assertEqual(recorded, licences.locks(), "a Cargo.lock changed: run scripts/studio_licences.py")

    def test_the_installer_ships_the_folder(self):
        config = json.loads((ROOT / "desktop/studio/tauri.conf.json").read_text("utf-8"))
        self.assertEqual(config["bundle"]["resources"]["../licences/"], "licences/")
        text = (licences.OUT / "THIRD-PARTY.txt").read_text("utf-8")
        head, _, sections = text.partition(licences.RULE)
        listed = [line.split(" | ")[0] for line in head.splitlines() if " | " in line]
        self.assertGreater(len(listed), 200)
        named = {name for line in sections.splitlines() for name in line.split(", ")}
        self.assertEqual([name for name in listed if name not in named], [], "crates without a licence text")
        for name in ("three.js", "uplot.js"):
            self.assertIn(name, named)
        for vendored in licences.VENDORED:
            self.assertIn(licences.clean((ROOT / vendored).read_bytes()).strip(), text)
        for name, words in (("webview2-sdk.txt", "WebView2"), ("webview2-rs.txt", "Bill Avery"), ("nsis.txt", "zlib/libpng"), ("nsis.txt", "Tauri")):
            self.assertIn(words, (licences.OUT / name).read_text("utf-8"))
        sys.path.insert(0, str(ROOT / "scripts/cinematic"))
        import package_horizon
        page = (licences.OUT / "rust-library.html").read_bytes().replace(b"\r\n", b"\n")
        self.assertIn(hashlib.sha256(page).hexdigest(), str(package_horizon.RUST_TEXTS), "the page of another Rust version")
        self.assertIn("No licence has been stated yet", (licences.OUT / "PROJECT.txt").read_text("utf-8"))
        self.assertIn("licences/PROJECT.txt", config["bundle"]["copyright"])


if __name__ == "__main__":
    unittest.main()
