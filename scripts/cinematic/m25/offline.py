"""Verificações do Horizonte M25 sem motor nem credencial.

Requer Windows, o Godot local, o modelo derivado e a demonstração sintética.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "desktop"))
import horizonte25 as app

WINDOW = ("--windowed", "--resolution", "1152x720")


def run(kind, file, *extra):
    """Corre o Godot e devolve o código e o registo, que não pode conter erros do motor gráfico."""
    log = f"offline-{Path(file).stem if file else 'x'}-{kind}.log"
    code = app.launch([kind, *extra], file=file, flags=WINDOW, log=log, timeout=58)
    return code, (app.ROOT / log).read_text("utf8")


class Offline(unittest.TestCase):
    def setUp(self):
        app.prepare()
        self.tokens = sorted(app.TOKENS.iterdir())

    def tearDown(self):
        self.assertEqual(sorted(app.TOKENS.iterdir()), self.tokens, "a reprodução tocou nas credenciais")

    def test_replay_seek_contact_and_no_engine(self):
        code, log = run("check", app.PREVIEW)
        self.assertEqual(code, 0, log)
        self.assertNotIn("ERROR", log)
        self.assertIn("CHECK 25 posições", log)
        self.assertIn("CONTACTO 1500 poses", log)
        print(next(line for line in log.splitlines() if "CONTACTO" in line))

    def test_transport_records_and_reopens(self):
        code, log = run("fixture", None)
        self.assertEqual(code, 0, log)
        self.assertNotIn("ERROR", log)
        path = app.ROOT / "work/fixture.jsonl"
        rows = [json.loads(line) for line in path.read_text("utf8").splitlines()]
        steps = rows[1:-1]
        self.assertEqual([r["frame"]["tick"] for r in steps], list(range(len(steps))))
        self.assertEqual(rows[-1]["end"], len(steps) - 1)
        sent = [r["command"] for r in steps[1:]]
        self.assertTrue(any(c["throttle"] == 1000 and c["steer"] == 1000 for c in sent))
        self.assertEqual({c["mode"] for c in sent}, {"manual", "assist", "auto"})
        goals = []
        for command in sent:
            if command["goal"] not in goals:
                goals.append(command["goal"])
        self.assertEqual(len(goals), 3, "destino inicial, mapa e terreno")
        self.assertEqual(goals[1], [0, 0])
        self.assertTrue(8 <= sum(c["traction_loss"] for c in sent) <= 12)
        self.assertEqual({r["dusk"] for r in steps}, {True, False})
        self.assertTrue(all(c["steer"] == c["throttle"] == 0 for c in sent if c["mode"] == "auto"))
        code, log = run("check", path)
        self.assertEqual(code, 0, log)

    def test_session_limit_and_terrain_mismatch(self):
        code, log = run("fixture", None, "curta")
        self.assertIn("FIM Fim da sessão de 15 minutos", log)
        self.assertNotIn("ERROR", log)
        code, log = run("fixture", None, "outro")
        self.assertIn("FIM O motor usa outro terreno", log)

    def test_damaged_recordings(self):
        text = app.PREVIEW.read_text("utf8")
        lines = text.splitlines(keepends=True)
        cases = {
            "alterada": (text.replace('"tick":10,"x_mm":-', '"tick":10,"x_mm":-1', 1), 5),
            "terreno": (text.replace(json.loads(lines[0])["terrain"], "0" * 64), 5),
            "salto": ("".join(lines[:20] + lines[21:]), 5),
            "excesso": (text.replace('"slip":0', '"slip":5000', 1), 5),
            "truncada": ("".join(lines[:300]) + lines[300][:40], 0),
        }
        folder = Path(tempfile.mkdtemp(prefix="vv-offline-"))
        paths = {}
        try:
            for name, (content, _) in cases.items():
                paths[name] = app.RECORDS / f"teste-{folder.name}-{name}.jsonl"
                paths[name].write_text(content, "utf8", newline="\n")
            with ThreadPoolExecutor(3) as pool:
                results = dict(zip(paths, pool.map(lambda p: run("check", p), paths.values())))
            for name, (code, log) in results.items():
                self.assertEqual(code, cases[name][1], (name, log))
            self.assertIn("completa false", results["truncada"][1])
        finally:
            for path in paths.values():
                path.unlink(missing_ok=True)
            shutil.rmtree(folder)

    def test_live_requires_a_token(self):
        # Sem credencial, a cena em direto não cria gravação nem inicia o motor.
        before = sorted(app.RECORDS.iterdir())
        with mock.patch.object(app, "issue", side_effect=AssertionError):
            code = app.launch(["drive"], flags=(*WINDOW, "--quit-after", "120"), log="offline-drive.log", timeout=40)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(app.RECORDS.iterdir()), before)

    def test_authorisation_rejects_changes(self):
        if not app.PROFILE.exists():
            self.skipTest("perfil por preparar")
        app.verify()
        with mock.patch.object(app, "digest", return_value="0" * 64):
            self.assertRaises(ValueError, app.verify)
        with mock.patch.object(app.time, "time", return_value=json.loads(app.PROFILE.read_bytes())["expires"] + 1):
            self.assertRaises(ValueError, app.verify)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(app, "APPROVAL", Path(folder) / "approved.txt"):
            self.assertFalse(app.available())
            self.assertRaises(OSError, app.issue)
            app.APPROVAL.write_text("0" * 64, "ascii")
            self.assertRaises(ValueError, app.issue)


if __name__ == "__main__":
    unittest.main()
