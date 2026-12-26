"""Verificações do Horizonte M28 sem motor nem credencial.

Requer Windows, o Godot local e os modelos derivados dos veículos. Corre duas instâncias de cada vez.
"""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import io
import itertools
import json
import math
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "desktop"))
import horizonte28 as app

WINDOW = ("--windowed", "--resolution", "960x540")
ROVER = ("sal", "rover", "traverse")
WHEELS = ("lua", "lrv", "circuit")
FLIGHT = ("lua", "lm", "slope")
# O controlador Vulkan repete este par quando a superfície da janela não está disponível. É do
# ambiente, não da cena. Qualquer outro erro continua a chumbar.
SURFACE = re.compile(r"ERROR: Couldn't get Vulkan surface capabilities \(VkResult error -13\)\.\r?\n +at: swap_chain_resize [^\n]*\n")


def run(kind, file, *extra, chosen=None):
    """Corre o Godot e devolve o código e o registo, que não pode conter erros do motor gráfico."""
    name = f"work/offline-{Path(file).stem if file else (chosen or {}).get('vehicle', 'x')}-{kind}{''.join(extra)}.log"
    # A cena não sabe onde está o Python: o ensaio de transporte diz-lho.
    given = [f"interpreter={Path(sys.executable).as_posix()}"] if kind == "fixture" else []
    code = app.launch([kind, *extra, *given, "fluido"], file=file, chosen=chosen, flags=WINDOW, log=name, timeout=58)
    return code, SURFACE.sub("", (app.ROOT / name).read_text("utf8"))


class Roots(unittest.TestCase):
    """O lançador e o motor têm de escolher a mesma pasta; o motor usa as mesmas disposições."""

    def test_the_launcher_root_follows_the_shared_layouts(self):
        cases = json.loads((Path(__file__).parent / "root_layouts.json").read_text("utf-8"))
        for case in cases:
            with self.subTest(case["case"]), tempfile.TemporaryDirectory(prefix="vv-horizon-root-") as folder:
                data = Path(folder).resolve()
                package = data / case["package"]
                package.mkdir(parents=True)
                marker = package / app.MANIFEST_NAME
                if case["marker"] == "file":
                    marker.write_text("{}", "utf-8")
                elif case["marker"] == "folder":
                    marker.mkdir()
                if case["launcher"] == "refused":
                    self.assertRaises(SystemExit, app.installation, package)
                    continue
                expected = data / "horizon" if case["launcher"] == "module" else Path("D:/Dev/BuildCache/vv-play/m32")
                self.assertEqual(app.installation(package)["root"], expected)


PARTS = 6


class Demos(unittest.TestCase):
    """Cada combinação que o lançador aceita tem uma demonstração que chega ao fim. Nada é escrito.

    Está dividida em partes independentes (`offline.Demos.test_part_1` a `test_part_6`), que se podem correr
    ao mesmo tempo em terminais diferentes.
    """

    def ends(self, part):
        built = 0
        for vehicle, world, scenario in list(itertools.product(app.VEHICLES, app.WORLDS, app.SCENARIOS))[part::PARTS]:
            try:
                app.choice(dict(world=world, vehicle=vehicle, scenario=scenario, mode="auto"))
            except ValueError:
                continue
            lines = app.preview.build(world, vehicle, scenario, app.SCENARIOS[scenario].get("light")).splitlines()
            with self.subTest(f"{world} {vehicle} {scenario}"):
                self.assertIn(json.loads(lines[-2])["frame"]["phase"], ("arrived", "landed"))
                self.assertLessEqual(len(lines) - 2, 18000)
            built += 1
        print(f"\nDEMONSTRAÇÕES {built}, parte {part + 1} de {PARTS}")


for _part in range(PARTS):
    setattr(Demos, f"test_part_{_part + 1}", lambda self, part=_part: self.ends(part))


def steps(*combination):
    return [json.loads(line)["frame"] for line in app.preview.build(*combination).splitlines()[1:-1]]


class Movement(unittest.TestCase):
    """Cinemática própria dos veículos do M31 e do M32, sem Godot."""

    def test_boats_never_leave_the_water(self):
        for combination in (("ilhas", "roaz", "circuit"), ("ilhas", "garajau", "free-drive"), ("serra", "garajau", "circuit"),
                            ("serra", "roaz", "traverse"), ("karst", "roaz", "circuit"), ("ilhas", "garajau", "circuit")):
            world = app.preview.World(combination[0])
            centre = {"roaz": 0.45, "garajau": 0.10}[combination[1]]
            with self.subTest(combination):
                for frame in steps(*combination):
                    w, x, y, z = (v / 1e6 for v in frame["attitude"])
                    # A origem do modelo, na linha de água, fica `centre` abaixo do centro.
                    east = frame["place"][0] / 1000 - centre * 2 * (x * z + w * y)
                    north = frame["place"][1] / 1000 - centre * 2 * (y * z - w * x)
                    if world.meta.get("sea"):
                        self.assertLess(world.height(east, north), 0, frame["tick"])
                    else:
                        self.assertTrue(world.wet(east, north), frame["tick"])

    def test_planted_walker_feet_hold_the_ground(self):
        for combination in (("vulcao", "caranguejo", "summit"), ("ilhas", "caranguejo", "free-drive")):
            world = app.preview.World(combination[0])
            frames = steps(*combination)
            with self.subTest(combination):
                for before, frame in zip([frames[0], *frames], frames):
                    for i, foot in enumerate(frame["feet"]):
                        if frame["ground"] >> i & 1:
                            self.assertAlmostEqual(foot[2] / 1000, world.height(foot[0] / 1000, foot[1] / 1000), delta=0.002)
                            if before["ground"] >> i & 1:
                                self.assertEqual(foot, before["feet"][i], frame["tick"])
                self.assertEqual(frames[-1]["ground"], 63)

    def test_the_floatplane_clears_the_relief(self):
        world = app.preview.World("ilhas")
        for scenario in ("free", "hop", "survey", "descent", "no-engine"):
            with self.subTest(scenario):
                frames = steps("ilhas", "pelicano", scenario)
                for frame in frames:
                    east, north, up = (v / 1000 for v in frame["place"])
                    ground = world.height(east, north)
                    # Sobre terra, em qualquer passo, a folga mantém-se; pousado só pode estar na água.
                    if ground > 0:
                        self.assertGreaterEqual(up - 1.9 - ground, 25, frame["tick"])
                goal, site = frames[-1]["goal"], frames[-1]["site"]
                end = [v / 1000 for v in frames[-1]["place"][:2]]
                self.assertLess(min(math.dist(end, [v / 1000 for v in site]), math.dist(end, [v / 1000 for v in goal])), 45)

    def test_velocity_matches_displacement(self):
        for combination in (("ilhas", "roaz", "circuit"), ("serra", "garajau", "traverse"), ("colinas", "caranguejo", "circuit"),
                            ("ilhas", "pelicano", "free"), ("ilhas", "pelicano", "no-engine"), ("serra", "libelinha", "no-engine"),
                            ("serra", "cabra", "circuit"), ("gelo", "marmota", "free-drive"), ("serra", "cegonha", "free"),
                            ("ilhas", "cegonha", "no-engine")):
            frames = steps(*combination)
            with self.subTest(combination):
                for before, frame in zip(frames, frames[1:]):
                    moved = [(b - a) / 0.05 for a, b in zip(before["place"], frame["place"])]
                    self.assertLess(math.dist(moved, frame["velocity"]), 60, frame["tick"])
                    self.assertLess(math.dist(before["place"], frame["place"]), 2500, frame["tick"])
                    turn = sum(a * b for a, b in zip(before["attitude"], frame["attitude"])) / 1e12
                    self.assertGreater(abs(turn), 0.999, frame["tick"])


    def test_the_motorcycle_leans_into_the_turn(self):
        turning, frames = 0, steps("colinas", "cabra", "circuit")
        for i in range(30, len(frames)):
            curve = frames[i]["curve"]
            # Numa curva que já dura um segundo e meio, o lado de dentro desce. Positiva é à direita.
            if frames[i]["speed"] > 4000 and all(f["curve"] * curve > 0 and abs(f["curve"]) > 25 for f in frames[i - 30:i + 1]):
                w, x, y, z = (v / 1e6 for v in frames[i]["attitude"])
                turning += 1
                self.assertLess(2 * (x * z - w * y) * curve, 0, frames[i]["tick"])
        self.assertGreater(turning, 20)

    def test_the_snowcat_turns_in_place_with_opposed_tracks(self):
        frames = steps("serra", "marmota", "free-drive")
        opposed = [f for f in frames if f["wheel"][0] * f["wheel"][1] < 0 and abs(f["speed"]) < 500]
        self.assertGreater(len(opposed), 20)
        for before, frame in zip(frames, frames[1:]):
            for side in (0, 1):
                self.assertAlmostEqual((frame["travel"][side] - before["travel"][side]) / 0.05, before["wheel"][side], delta=400)

    def test_the_bush_plane_rolls_on_dry_ground_and_stops_at_the_goal(self):
        for world_name in ("costa", "serra", "karst", "ilhas"):
            world = app.preview.World(world_name)
            for scenario in ("free", "descent", "no-engine"):
                with self.subTest(f"{world_name} {scenario}"):
                    frames = steps(world_name, "cegonha", scenario)
                    for frame in frames:
                        if "ground" in frame["feet"]:
                            east, north = (v / 1000 for v in frame["place"][:2])
                            self.assertFalse(world.wet(east, north), frame["tick"])
                    end = [v / 1000 for v in frames[-1]["place"][:2]]
                    self.assertLess(math.dist(end, [v / 1000 for v in frames[-1]["site"]]), 2)
                    self.assertEqual(frames[-1]["feet"], ["ground", "ground", "ground", "stowed"])


class Offline(unittest.TestCase):
    def setUp(self):
        app.prepare()
        self.before = [sorted(p.iterdir()) for p in (app.TOKENS, app.RECORDS)]
        self.sent = mock.patch.object(app, "issue", side_effect=AssertionError("credencial pedida sem sessão em direto"))
        self.sent.start()

    def tearDown(self):
        self.sent.stop()
        self.assertEqual([sorted(p.iterdir()) for p in (app.TOKENS, app.RECORDS)], self.before)

    def test_replay_seek_and_no_engine(self):
        cases = [ROVER, WHEELS, FLIGHT, ("sal", "dune", "summit", "night"), ("vulcao", "foguetao", "engine-out"), ("tita", "octo", "survey"),
                 ("gelo", "modulo", "descent"), ("costa", "ingenuity", "hop"), ("tita", "saltador", "hop")]
        paths = [app.preview.write(*c) for c in cases]
        # Uma gravação de cada fase anterior continua a abrir.
        for shelf in ("m25/", "m26/", "m27/", "m28/", "m29/", "m31/"):
            paths += sorted(app.SHELVES[shelf].glob("*.jsonl"))[-1:]
        # O M28 só deixou demonstrações fora da prateleira; abrem-se todas por cópia, sem lhes tocar.
        for old in sorted(app.SHELVES["m28/"].parent.glob("demo-*.jsonl")):
            paths.append(app.ROOT / f"work/m28-{old.name}")
            paths[-1].write_bytes(old.read_bytes())
        # As demonstrações do M27 ficam fora das prateleiras; abrem-se por cópia, sem lhes tocar.
        for name in ("lm-hop", "lrv-circuit", "dune-night"):
            old = app.SHELVES["m27/"].parent / f"demo-colinas-{name}.jsonl"
            if old.exists():
                paths.append(app.ROOT / f"work/m27-{name}.jsonl")
                paths[-1].write_bytes(old.read_bytes())
        self.opens(paths)

    def test_new_scenarios_and_vehicles(self):
        cases = [("sal", "modulo", "free"), ("lua", "lrv", "free-drive"), ("costa", "garca", "free"), ("costa", "dirigivel", "free"),
                 ("tita", "quad", "survey"), ("noctis", "mula", "free-drive"),
                 ("serra", "gannet", "free"), ("costa", "lontra", "free-drive"),
                 ("karst", "lontra", "free-drive"), ("karst", "mula", "free-drive"),
                 ("serra", "roaz", "free-drive"), ("ilhas", "garajau", "circuit"), ("tita", "caranguejo", "free-drive"),
                 ("serra", "libelinha", "no-engine"), ("ilhas", "pelicano", "free"), ("ilhas", "pelicano", "no-engine"),
                 ("serra", "cabra", "circuit"), ("gelo", "marmota", "free-drive"), ("serra", "cegonha", "free"),
                 ("ilhas", "cegonha", "no-engine")]
        self.opens([app.preview.write(*c) for c in cases])

    def opens(self, paths):
        """Abre, salta na cronologia e clica: a gravação não aceita destinos."""
        print("", *(f"ABRE {path.parent.parent.name}/{path.parent.name}/{path.name}" for path in paths), sep="\n")
        with ThreadPoolExecutor(2) as pool:
            for path, (code, log) in zip(paths, pool.map(lambda p: run("check", p), paths)):
                with self.subTest(path.name):
                    self.assertEqual(code, 0, log)
                    self.assertNotIn("ERROR", log)
                    self.assertRegex(log, r"CHECK \d\d+ posições")
                    self.assertRegex(log, r"CLIQUE (Scripted demonstration|Replay)\. It cannot respond to a new destination\.")

    def test_a_click_on_water(self):
        every = (dict(world="serra", vehicle="modulo", scenario="free", mode="auto"),
                 dict(world="serra", vehicle="lrv", scenario="free-drive", mode="auto"),
                 dict(world="serra", vehicle="lontra", scenario="free-drive", mode="auto"))
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: run("fixture", None, "missao", "agua", chosen=c), every))
        for (code, log), note in zip(results, ("water, cannot land", "water, will stop at the shore", "open water, can hover there")):
            self.assertEqual(code, 0, log)
            self.assertNotIn("ERROR", log)
            self.assertIn("SOBRE " + note, log)
        self.assertIn("MISSAO agua | Refused: that is water", results[0][1])

    def test_refusals_and_causes_the_demos_do_not_produce(self):
        """Gravações sintéticas alteradas: recusa por alcance, com `need` acima do depósito, e água."""
        def altered(world, vehicle, scenario, change):
            """Altera os passos de uma demonstração e volta a assiná-la."""
            lines = app.preview.build(world, vehicle, scenario).splitlines()[:-1]
            rows = [json.loads(line) for line in lines[1:]]
            for i, row in enumerate(rows):
                change(row["frame"], len(rows) - i)
            body = "".join(line + "\n" for line in [lines[0], *(json.dumps(row, separators=(",", ":")) for row in rows)])
            return body + json.dumps(dict(end=len(rows) - 1, sha256=hashlib.sha256(body.encode()).hexdigest())) + "\n"

        def range_(frame, left):
            if frame["verdict"] == "accepted":
                frame.update(verdict="range", need=9000)

        def wet(phase):
            return lambda frame, left: left <= 40 and frame.update(cause="water", phase=phase or frame["phase"])

        far = altered("sal", "modulo", "free", range_)

        cases = {"alcance": (far, "refused"), "afundado": (altered("serra", "modulo", "free", wet("lost")), "MISSAO Vehicle lost"),
                 "margem": (altered("lua", "lrv", "free-drive", wet(None)), "CHECK"),
                 "margem-seis": (altered("sal", "rover", "traverse", wet(None)), "CHECK")}
        for name, (content, _) in cases.items():
            (app.ROOT / f"work/agua-{name}.jsonl").write_text(content, "utf8", newline="\n")
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda n: run("check", app.ROOT / f"work/agua-{n}.jsonl"), cases))
        for (name, (_, expected)), (code, log) in zip(cases.items(), results):
            with self.subTest(name):
                self.assertEqual(code, 0, log)
                self.assertNotIn("ERROR", log)
                self.assertIn(expected, log)

    def test_a_click_overrides_the_course_and_it_resumes(self):
        every = (dict(world="desfiladeiro", vehicle="modulo", scenario="survey", mode="auto"),
                 dict(world="sal", vehicle="lrv", scenario="circuit", mode="auto"))
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: run("fixture", None, "missao", "percurso", chosen=c), every))
        for chosen, (code, log) in zip(every, results):
            with self.subTest(chosen["scenario"]):
                self.assertEqual(code, 0, log)
                self.assertNotIn("ERROR", log)
                rows = [json.loads(line) for line in (app.ROOT / f"work/fixture-{chosen['vehicle']}.jsonl").read_text("utf8").splitlines()][1:-1]
                sent = [row["command"]["goal"] for row in rows[1:]]
                goals = [goal for i, goal in enumerate(sent) if not i or goal != sent[i - 1]]
                # Ponto do percurso, ponto clicado e outra vez o mesmo ponto, ainda por cumprir ou o seguinte.
                self.assertEqual(len(goals), 3, goals)
                self.assertGreater(math.dist(goals[0], goals[1]), 5000, goals)
                self.assertGreater(math.dist(goals[1], goals[2]), 5000, goals)
                self.assertLess(math.dist(goals[0], goals[2]), 5, goals)

    def test_a_late_decision_keeps_the_queue(self):
        """O mesmo guião com a decisão a chegar depois: aceitações e uma recusa com paragens em fila."""
        chosen = dict(world="sal", vehicle="modulo", scenario="free", mode="auto")
        code, log = run("fixture", None, "missao", "lento", chosen=chosen)
        self.assertEqual(code, 0, log)
        self.assertNotIn("ERROR", log)
        said = dict(line[7:].split(" | ", 1) for line in log.splitlines() if line.startswith("MISSAO "))
        self.assertRegex(said["plano"], "^Planning the route")
        self.assertIn("fila 2", said["fila"])
        self.assertRegex(said["paragem2"], "^Landed .*fila 1")
        self.assertRegex(said["recusa"], r"^Refused: too steep there \| Keeping the previous destination \| fila 1")
        self.assertRegex(said["pousado"], "^Landed .*fila 0")
        self.assertRegex(said["regresso"], "^Taking off")
        rows = [json.loads(line) for line in (app.ROOT / "work/fixture-modulo.jsonl").read_text("utf8").splitlines()][1:-1]
        self.assertTrue(any(row["frame"].get("planning") and row["frame"]["verdict"] == "none" for row in rows), "nenhuma decisão tardia")

    def test_clicks_become_a_mission(self):
        """Cliques e teclas reais contra respostas fixas que avaliam o destino como o motor."""
        every = (dict(world="sal", vehicle="modulo", scenario="free", mode="auto"),
                 dict(world="sal", vehicle="lrv", scenario="free-drive", mode="auto"))
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: run("fixture", None, "missao", chosen=c), every))
        for chosen, (code, log) in zip(every, results):
            vehicle = chosen["vehicle"]
            flying = vehicle == "modulo"
            with self.subTest(vehicle):
                self.assertEqual(code, 0, log)
                self.assertNotIn("ERROR", log)
                said = dict(line[7:].split(" | ", 1) for line in log.splitlines() if line.startswith("MISSAO "))
                down = "Landed" if flying else "Arrived"
                self.assertIn(f"Parked, waiting for a destination | Click anywhere to {'fly' if flying else 'drive'} there", said["inicio"])
                self.assertRegex(said["manual"], "^Destination stored")
                self.assertIn("fila 2", said["fila"])
                self.assertRegex(said["paragem2"], f"^{down} .*fila 1")
                self.assertRegex(said["recusa"], r"^Refused: too steep there \| Keeping the previous destination \| fila 1" if flying else "^Retargeted")
                self.assertRegex(said["pousado"], f"^{down} .*fila 0" if flying else "^Closest point reached")
                self.assertRegex(said["fim"], f"^{down} ")
                self.assertRegex(said["regresso"], "^Taking off" if flying else "^Driving")
                rows = [json.loads(line) for line in (app.ROOT / f"work/fixture-{vehicle}.jsonl").read_text("utf8").splitlines()][1:-1]
                sent = [row["command"]["goal"] for row in rows[1:]]
                if flying:
                    self.assertEqual(sum(row["command"]["stop"] for row in rows[1:]), 1, "um só pedido de pousar aqui")
                changed = [i for i in range(1, len(sent)) if sent[i] != sent[i - 1]]
                goals = [sent[0]] + [sent[i] for i in changed]
                # Metros a partir da partida: os cliques do guião, os saltos para a paragem seguinte e o regresso.
                start = goals[0]
                offsets = [[(g[0] - start[0]) / 1000, (g[1] - start[1]) / 1000] for g in goals]
                # No ar, "pousar aqui" é um pedido à parte: o objetivo não muda até ao regresso.
                expected = [(0, 0), (14, 26), (8, 48), (112, 20), (8, 48), (40, 16), (-18, 10), (0, 0)] if flying else \
                    [(0, 0), (14, 26), (8, 48), (112, 20), (-18, 10), None, (0, 0)]
                self.assertEqual(len(offsets), len(expected), offsets)
                for got, want in zip(offsets, expected):
                    if want:
                        self.assertLess(math.dist(got, want), 1.5, offsets)
                # A paragem seguinte só é enviada depois de três segundos parado na anterior.
                stops = (changed[1], changed[4]) if flying else (changed[1],)
                for i in stops:
                    before = [row["frame"]["phase"] for row in rows[i - 59:i + 1]]
                    self.assertTrue(set(before) <= {"landed", "arrived"}, (i, before))

    def test_wheel_contact_in_every_world(self):
        code, log = run("sweep", None)
        lines = [line for line in log.splitlines() if line.startswith("CONTACTO")]
        print("", *lines, sep="\n")
        self.assertEqual((code, len(lines)), (0, len(app.CATALOGUE["worlds"])), log)

    def test_transport_records_and_reopens(self):
        rover = dict(world="sal", vehicle="rover", scenario="traverse", mode="manual")
        wheels = dict(world="lua", vehicle="dune", scenario="night", mode="manual")
        flight = dict(world="lua", vehicle="modulo", scenario="descent", mode="manual")
        every = (rover, wheels, flight)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda c: run("fixture", None, chosen=c), every))
        sent = {}
        for chosen, (code, log) in zip(every, results):
            self.assertEqual(code, 0, log)
            self.assertNotIn("ERROR", log)
            path = app.ROOT / f"work/fixture-{chosen['vehicle']}.jsonl"
            rows = [json.loads(line) for line in path.read_text("utf8").splitlines()]
            steps = rows[1:-1]
            self.assertTrue(rows[0]["synthetic"] and not rows[0]["scientific"])
            self.assertEqual([r["frame"]["tick"] for r in steps], list(range(len(steps))))
            self.assertEqual(rows[-1]["end"], len(steps) - 1)
            commands = sent[chosen["vehicle"]] = [r["command"] for r in steps[1:]]
            self.assertEqual({c["mode"] for c in commands}, {"manual", "assist", "auto"})
            goals = list(dict.fromkeys(tuple(c["goal"]) for c in commands))
            print(chosen["vehicle"], goals)
            self.assertEqual(len(goals), 3, "destino inicial, mapa e terreno")
            self.assertEqual(goals[1], (0, 0))
            self.assertEqual({r["light"] for r in steps}, {"night", "day"} if chosen is wheels else {"day", "low"})
            code, log = run("check", path)
            self.assertEqual(code, 0, log)
        for name in ("rover", "dune"):
            self.assertTrue(any(c["throttle"] == 1000 and c["steer"] == 1000 for c in sent[name]))
            self.assertTrue(8 <= sum(c["traction_loss"] for c in sent[name]) <= 12)
        self.assertEqual(sum(c["right"] for c in sent["dune"]), 1, "endireitar é um pedido único")
        voo = sent["modulo"]
        self.assertTrue(any(c["lift"] == 1000 and max(map(abs, c["lean"])) > 700 for c in voo))
        for field in ("legs", "exact", "failure", "wind"):
            self.assertEqual({c[field] for c in voo}, {True, False}, field)
        self.assertTrue(all(c["lean"] == [0, 0] and c["lift"] == c["turn"] == 0 for c in voo if c["mode"] == "auto"))

    def test_session_limit_and_terrain_mismatch(self):
        chosen = dict(world="sal", vehicle="rover", scenario="traverse", mode="manual")
        with ThreadPoolExecutor(2) as pool:
            short, other = pool.map(lambda e: run("fixture", None, e, chosen=chosen | {"curta": {}, "outro": {"vehicle": "modulo", "scenario": "descent"}}[e]), ("curta", "outro"))
        self.assertIn("FIM The 15 minute session ended", short[1])
        self.assertNotIn("ERROR", short[1])
        self.assertIn("FIM The engine uses a different terrain", other[1])

    def test_damaged_recordings(self):
        text = app.preview.build(*ROVER)
        fly = app.preview.build("lua", "modulo", "descent")
        roll = app.preview.build(*WHEELS)
        lines = text.splitlines(keepends=True)
        cases = {
            "alterada": (text.replace('"tick":10,"x_mm":-', '"tick":10,"x_mm":-1', 1), 5),
            "terreno": (text.replace(json.loads(lines[0])["terrain"], "0" * 64), 5),
            "mundo": (text.replace('"world": "sal"', '"world": "../../x"', 1), 4),
            "veiculo": (text.replace('"vehicle": "rover"', '"vehicle": "outro"', 1), 5),
            "salto": ("".join(lines[:20] + lines[21:]), 5),
            "excesso": (text.replace('"slip":0', '"slip":5000', 1), 5),
            "rota": (text.replace('"route":[[', '"route":[["a",', 1), 5),
            "atitude": (fly.replace('"attitude":[', '"attitude":[7', 1), 5),
            "pe": (fly.replace('"stowed"', '"outro"', 1), 5),
            "mola": (roll.replace('"stroke":[', '"stroke":[90', 1), 5),
            "fase": (roll.replace('"phase":"cruise"', '"phase":"outra"', 1), 5),
            "antiga": (text.replace(json.loads(lines[0])["terrain"], "0" * 64).replace('"scientific": false', '"scientific": false, "old": true', 1), 5),
            "truncada": ("".join(lines[:300]) + lines[300][:40], 0),
        }
        for (name, (content, _)) in cases.items():
            self.assertNotIn(content, (text, fly, roll), name)
            (app.ROOT / f"work/dano-{name}.jsonl").write_text(content, "utf8", newline="\n")
        with ThreadPoolExecutor(2) as pool:
            results = dict(zip(cases, pool.map(lambda n: run("check", app.ROOT / f"work/dano-{n}.jsonl"), cases)))
        for name, (code, log) in results.items():
            self.assertEqual(code, cases[name][1], (name, log))
        self.assertIn("completa false", results["truncada"][1])

    def test_files_outside_the_folders_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.jsonl"
            path.write_text(app.preview.build(*ROVER), "utf8", newline="\n")
            self.assertEqual(run("check", path)[0], 5)
        for name in ("../profile.json", "m25/../profile.json", "m26/../../m28/profile.json", "m24/x.jsonl", "a/b.jsonl", "x.txt", ""):
            self.assertRaises(ValueError, app.recording, name)
        good = dict(world="sal", vehicle="rover", scenario="traverse", mode="auto")
        self.assertEqual(app.choice(good), good)
        for bad in (None, [], {}, good | {"world": "../x"}, good | {"extra": 1}, good | {"mode": None}, good | {"scenario": "descent"},
                    good | {"vehicle": "octo", "scenario": "hop"}):
            self.assertRaises(ValueError, app.choice, bad)

    def test_a_malformed_recording_does_not_hide_the_others(self):
        good = {"vehicle": "lm", "world": "lua", "scenario": "slope"}
        cases = {"boa": (good, '{"frame":{"tick":40,"phase":"landed"}}'), "nula": (None, "{}"), "lista": (good, "[]\n{\"frame\":[]}"),
                 "infinito": (good, '{"frame":{"tick":1e999}}'), "texto": (good | {"vehicle": "\ud800"}, "{}"), "tipo": (good | {"world": []}, "{}"),
                 "enorme": (good, '{"frame":{"tick":1' + "0" * 400 + "}}")}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(app, "SHELVES", {"": Path(folder)}):
            for name, (head, rest) in cases.items():
                (Path(folder) / f"{name}.jsonl").write_text(json.dumps(head) + "\n" + rest + "\n", "utf8")
            found = app.recordings()
        self.assertEqual([(r["id"], r["outcome"], r["seconds"]) for r in found], [("boa.jsonl", "Landed", 2)])

    def test_one_window_at_a_time(self):
        with app.alone():
            with self.assertRaisesRegex(ValueError, "already open"), app.alone():
                pass
        with app.alone():
            pass

    def test_the_launcher_cannot_reach_the_fixture(self):
        # Sem o interpretador, que só este ficheiro passa, a cena recusa o ensaio de transporte.
        chosen = dict(world="lua", vehicle="modulo", scenario="descent", mode="manual")
        code = app.launch(["fixture", "fluido"], chosen=chosen, flags=(*WINDOW, "--quit-after", "60"), log="work/offline-nofixture.log", timeout=40)
        self.assertEqual(code, 5)
        source = Path(app.__file__).read_text("utf-8")
        self.assertNotIn("fixture", source)
        self.assertNotIn("interpreter=", source)

    def test_live_requires_a_token(self):
        # Sem credencial, a cena em direto não cria gravação nem inicia o motor.
        chosen = dict(world="lua", vehicle="modulo", scenario="descent", mode="manual")
        code = app.launch(["live"], chosen=chosen, flags=(*WINDOW, "--quit-after", "60"), log="work/offline-live.log", timeout=40)
        self.assertEqual(code, 0)


class Authorisation(unittest.TestCase):
    def test_only_the_exact_phrase_approves_the_profile_shown(self):
        """Usa uma pasta própria e um conteúdo fictício. Não toca no perfil real."""
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            root = Path(folder).resolve()
            content = {"files": "a"}
            paths = dict(ROOT=root, PROFILE=root / "profile.json", APPROVAL=root / "approved.txt", RECORDS=root / "recordings", TOKENS=root / "tokens")
            with mock.patch.multiple(app, manifest=lambda expires: dict(content, expires=expires), **paths), \
                    mock.patch.object(app.sys, "stdin") as terminal, mock.patch("builtins.input") as answer:
                self.assertEqual(app.authorisation()[2], app.PREPARE)
                self.assertRaises(SystemExit, app.approve)
                app.prepare_profile()
                self.assertEqual(app.authorisation()[2], app.APPROVE)
                phrase = "APROVAR " + app.verify()[:12]
                terminal.isatty.return_value = False
                self.assertRaises(SystemExit, app.approve)
                terminal.isatty.return_value = True
                answer.side_effect = ["sim"]
                self.assertRaises(SystemExit, app.approve)

                def changed(_):
                    content["files"] = "b"
                    return phrase
                answer.side_effect = changed
                self.assertRaises((SystemExit, ValueError), app.approve)
                self.assertFalse(app.APPROVAL.exists())
                content["files"] = "a"
                answer.side_effect = [phrase]
                app.approve()
                self.assertTrue(app.available())
                app.issue()
                self.assertRaises(SystemExit, app.approve)
                self.assertRaises(SystemExit, app.prepare_profile)
                content["files"] = "b"
                self.assertRaises(ValueError, app.issue)
                self.assertRaises(SystemExit, app.approve)
                app.prepare_profile()
                self.assertFalse(app.available())
                self.assertRaises(ValueError, app.issue)

    def test_rejects_changes(self):
        if not app.PROFILE.exists():
            self.skipTest("perfil por preparar")
        app.verify()
        expires = json.loads(app.PROFILE.read_bytes())["expires"]
        with mock.patch.object(app, "digest", return_value="0" * 64):
            self.assertRaises(ValueError, app.verify)
        with mock.patch.object(app.time, "time", return_value=expires + 1):
            self.assertRaises(ValueError, app.verify)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(app, "APPROVAL", Path(folder) / "approved.txt"), \
                mock.patch.object(app, "TOKENS", Path(folder)):
            self.assertFalse(app.available())
            self.assertRaises(ValueError, app.issue)
            app.APPROVAL.write_text("0" * 64, "ascii")
            self.assertRaises(ValueError, app.issue)


if __name__ == "__main__":
    unittest.main()
