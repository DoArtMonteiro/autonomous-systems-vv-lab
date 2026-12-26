"""Pontos de jogo de cada mundo do M28, só para a cena: portas do circuito, ponto mais alto e locais planos.

Lê os .bin gerados por worlds.py e escreve desktop/cinematic/terrain/m28/points.json. É determinista
e `--check` compara o ficheiro registado. Coordenadas em milímetros, x a este e y a norte.
"""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import struct
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worlds  # noqa: E402

FOLDER = Path(__file__).resolve().parents[3] / "desktop/cinematic/terrain/m28"
OUTPUT = FOLDER / "points.json"
NAMES = ["sal", "colinas", "desfiladeiro", "lua", "tita", "vulcao", "gelo", "costa", "serra", "noctis", "karst", "ilhas"]
# Nos mundos grandes o cume fica a menos disto do centro, para um veículo de rodas lá chegar a tempo.
NEAR = 230.0
CELL = 2.0
STEEPEST = 0.36
# No gelo o declive útil é menor: só se conta com esta parte da aderência do solo firme.
HOLD = 0.62
CLEARANCE = 2.0
MARGIN = 6.0
# Barcos: a água ligada à amarração mede-se a esta distância das margens e das pedras.
SEA_CLEARANCE = 6.0
# Mundos com água navegável e a distância à margem exigida na amarração.
NAVIGABLE = {"serra": 25.0, "karst": 12.0, "ilhas": 25.0}
GATE_SHORE = 12.0
# Percurso no arquipélago: saída da enseada, farol, mar aberto e regresso. Cada troço é em linha reta.
ILHAS_SEA_GATES = ((150.0, -322.0), (392.0, -392.0), (262.0, -568.0), (-178.0, -560.0), (-262.0, -372.0), (-6.0, -338.0))
ILHAS_SEA_SURVEY = ((-24.0, -482.0), (-396.0, 44.0), (338.0, 392.0))
# Levantamento em terra: três locais planos da ilha principal. Cada troço, a contar da origem, tem menos de
# LEG metros, para os aparelhos de curto alcance, e os rovers chegam lá por terra.
ILHAS_SURVEY = ((234.0, -148.0), (-12.0, -180.0), (-216.0, -44.0))
LEG = 380.0
# Última porta do arquipélago, já na estrada do cume: parte a subida em dois troços, para o rover mais lento
# cumprir cada um dentro do prazo do motor.
ILHAS_CLIMB = (103.0, 74.0)


class World:
    def __init__(self, name):
        data = (FOLDER / f"{name}.bin").read_bytes()
        length, = struct.unpack_from("<I", data, 4)
        self.meta = json.loads(data[8:8 + length])
        self.size, self.step = self.meta["size"], self.meta["step_mm"] / 1000
        self.half = (self.size - 1) / 2 * self.step
        self.limit = self.meta["limit_mm"] / 1000
        heights = np.frombuffer(data, "<i2", self.size**2, 8 + length)
        self.heights = heights.reshape(self.size, self.size) * (self.meta["unit_um"] / 1e6)
        first = len(data) - 16 * self.meta["stones"]
        rocks = [struct.unpack_from("<2i4H", data, first + 16 * i) for i in range(self.meta["stones"])]
        self.stones = np.array([(x / 1000, y / 1000, r / 1000) for x, y, r, *_ in rocks if r > 250] or [(1e6, 1e6, 0)])
        self.water = [[v / 1000 for v in capsule] for capsule in self.meta.get("water", [])]
        # O ficheiro da base costeira é anterior ao campo `water` e as gravações ligam-se aos seus bytes.
        self.sea = shoreline(self) if "launch" in self.meta else []
        self.water += self.sea
        # No arquipélago a água é tudo o que fica abaixo de zero, sem cápsulas.
        self.ocean = bool(self.meta.get("sea"))

    def height(self, x, y):
        """Altura com a diagonal do motor, para vetores de pontos."""
        u = np.clip((np.asarray(x) + self.half) / self.step, 0, self.size - 1.001)
        v = np.clip((np.asarray(y) + self.half) / self.step, 0, self.size - 1.001)
        i, j = u.astype(int), v.astype(int)
        f, g = u - i, v - j
        h = self.heights
        a, b, c, d = h[j, i], h[j, i + 1], h[j + 1, i], h[j + 1, i + 1]
        return np.where(f + g <= 1, a + (b - a) * f + (c - a) * g, d + (c - d) * (1 - f) + (b - d) * (1 - g))

    def clearance(self, x, y):
        return float(np.min(np.hypot(self.stones[:, 0] - x, self.stones[:, 1] - y) - self.stones[:, 2]))


def shoreline(world, radius=28.0):
    """Mar a sul em cápsulas encostadas à cota zero, até passar o limite da área."""
    south = np.arange(-world.limit - 12, 0, 0.25)
    x = np.arange(-world.limit - 16, world.limit + 17, 8.0)
    y = np.array([south[np.argmax(world.height(np.full_like(south, v), south) >= 0)] for v in x])
    y -= radius * np.hypot(1, np.gradient(y, x))
    return [(a, b, c, d, radius) for a, b, c, d in zip(x, y, x[1:], y[1:])]


def reachable(world):
    """Células de 2 m ligadas à partida. Devolve o eixo, as alturas, o declive e a máscara."""
    reach = int((world.limit - MARGIN) / CELL)
    axis = np.arange(-reach, reach + 1) * CELL
    x, y = np.meshgrid(axis, axis)
    z = world.height(x, y)
    gx = (world.height(x + 1, y) - world.height(x - 1, y)) / 2
    gy = (world.height(x, y + 1) - world.height(x, y - 1)) / 2
    slope = np.hypot(gx, gy)
    steepest = min(STEEPEST, HOLD * world.meta["grip"][0] / 1000)
    free = slope <= steepest
    if world.water:
        free &= worlds.capsule_gap(x, y, world.water) > CLEARANCE
    if world.ocean:
        free &= z > 0.4
    for sx, sy, radius in world.stones:
        keep = radius + CLEARANCE
        cols = np.flatnonzero(np.abs(axis - sx) < keep)
        rows = np.flatnonzero(np.abs(axis - sy) < keep)
        if cols.size and rows.size:
            box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
            free[box] &= np.hypot(x[box] - sx, y[box] - sy) >= keep
    size = len(axis)
    height, open_ = z.tolist(), free.tolist()
    seen = np.zeros((size, size), bool)
    sx, sy = (v / 1000 for v in world.meta["start"][:2])
    near = np.where(free, np.hypot(x - sx, y - sy), np.inf)
    j, i = (int(v) for v in np.unravel_index(np.argmin(near), near.shape))
    seen[j, i] = True
    queue = deque([(j, i)])
    while queue:
        j, i = queue.popleft()
        for dj in (-1, 0, 1):
            for di in (-1, 0, 1):
                a, b = j + dj, i + di
                if not (0 <= a < size and 0 <= b < size) or seen[a, b] or not open_[a][b]:
                    continue
                if abs(height[a][b] - height[j][i]) > steepest * CELL * math.hypot(di, dj):
                    continue
                seen[a, b] = True
                queue.append((a, b))
    return axis, z, slope, seen


def gates(world, axis, slope, seen):
    """Circuito de seis portas em volta de um centro, afinado até todas ficarem acessíveis e afastadas."""
    x, y = np.meshgrid(axis, axis)
    clear = np.ones_like(seen)
    for sx, sy, radius in world.stones:
        keep = radius + 4.0
        cols = np.flatnonzero(np.abs(axis - sx) < keep)
        rows = np.flatnonzero(np.abs(axis - sy) < keep)
        if cols.size and rows.size:
            box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
            clear[box] &= np.hypot(x[box] - sx, y[box] - sy) >= keep
    good = seen & clear & (slope <= 0.2)
    px, py = x[good], y[good]
    sx, sy = (v / 1000 for v in world.meta["start"][:2])
    gx, gy = (v / 1000 for v in world.meta["goal"])
    best = None
    for cx, cy in ((sx * 0.5 + gx * 0.5, sy * 0.5 + gy * 0.5), (0.0, 0.0), (sx * 0.6, sy * 0.6), (gx * 0.6, gy * 0.6)):
        for radius in (70.0, 60.0, 80.0, 52.0, 90.0):
            first = math.atan2(sy - cy, sx - cx) + 0.5
            points = []
            for k in range(6):
                angle = first + k * math.pi / 3
                # O raio varia para o traçado não ser um hexágono regular.
                r = radius * (1.0, 0.82, 1.08, 0.9, 1.0, 0.86)[k]
                gap = np.hypot(px - cx - r * math.cos(angle), py - cy - r * math.sin(angle))
                at = int(np.argmin(gap))
                points.append((float(px[at]), float(py[at]), float(gap[at])))
            spacing = [math.dist(points[k][:2], points[(k + 1) % 6][:2]) for k in range(6)]
            miss = sum(p[2] for p in points) + 100 * sum(max(0, 40 - d) + max(0, d - 110) for d in spacing)
            if best is None or miss < best[0]:
                best = (miss, points, spacing)
    if min(best[2]) < 40 or max(best[2]) > 110:
        raise ValueError(f"{world.meta['name']}: circuito sem espaçamento válido {best[2]}")
    return [(p[0], p[1]) for p in best[1]]


def flat_sites(world):
    """Três locais planos, escolhidos para ficarem o mais afastados possível uns dos outros e da partida."""
    reach = int((min(world.limit, NEAR + 60) - MARGIN - 9) / 3)
    axis = np.arange(-reach, reach + 1) * 3.0
    x, y = np.meshgrid(axis, axis)
    centre = world.height(x, y)
    worst = np.zeros_like(centre)
    for radius in (3.0, 6.0, 9.0):
        for k in range(16):
            a = k * math.pi / 8
            rise = world.height(x + radius * math.cos(a), y + radius * math.sin(a)) - centre
            worst = np.maximum(worst, np.abs(rise) / radius)
    good = worst < math.tan(math.radians(5.0))
    if world.water:
        good &= worlds.capsule_gap(x, y, world.water) > 14.0
    clear = np.full_like(centre, np.inf)
    for sx, sy, radius in world.stones:
        clear = np.minimum(clear, np.hypot(x - sx, y - sy) - radius)
    good &= clear > 11.0
    px, py = x[good], y[good]
    if px.size < 3:
        raise ValueError(f"{world.meta['name']}: faltam locais planos")
    chosen = [(world.meta["start"][0] / 1000, world.meta["start"][1] / 1000)]
    for _ in range(3):
        gap = np.min([np.hypot(px - a, py - b) for a, b in chosen], axis=0)
        # Longe dos anteriores, mas sem encostar ao limite.
        score = np.minimum(gap, 150.0) - 0.25 * np.clip(np.maximum(np.abs(px), np.abs(py)) - 0.8 * world.limit, 0, None)
        at = int(np.argmax(score))
        chosen.append((float(px[at]), float(py[at])))
    return chosen[1:]


def offshore(world, radius):
    """Função que diz se cada ponto está na água a pelo menos `radius` metros da margem e das pedras."""
    stones = world.stones
    if world.ocean:
        # Dilatação da terra por um disco, com a transformada de Fourier, na grelha do motor.
        reach = int(radius / world.step) + 1
        v, u = np.mgrid[-reach:reach + 1, -reach:reach + 1] * world.step
        shape = [world.size + 2 * reach] * 2
        near = np.fft.irfft2(np.fft.rfft2(world.heights >= 0, shape) * np.fft.rfft2(np.hypot(u, v) <= radius, shape), shape)
        wet = near[reach:-reach, reach:-reach] < 0.5

        def shore(x, y):
            i = np.clip(np.rint((x + world.half) / world.step), 0, world.size - 1).astype(int)
            j = np.clip(np.rint((y + world.half) / world.step), 0, world.size - 1).astype(int)
            return wet[j, i]
    else:
        def shore(x, y):
            return worlds.capsule_gap(x, y, world.water) <= -radius

    def test(x, y):
        x, y = np.asarray(x, float), np.asarray(y, float)
        ok = shore(x, y) & (np.maximum(np.abs(x), np.abs(y)) <= world.limit - MARGIN)
        for sx, sy, stone in stones:
            if ok.ndim == 0:
                ok = ok & (np.hypot(x - sx, y - sy) >= stone + radius)
                continue
            box = (np.abs(x - sx) < stone + radius) & (np.abs(y - sy) < stone + radius)
            ok[box] &= np.hypot(x[box] - sx, y[box] - sy) >= stone + radius
        return ok

    return test


def connected(world, at):
    """Água ligada a `at` com a folga dos barcos: teste de pertença por ponto."""
    reach = int((world.limit - MARGIN) / CELL)
    axis = np.arange(-reach, reach + 1) * CELL
    free = offshore(world, SEA_CLEARANCE)(*np.meshgrid(axis, axis)).tolist()
    index = lambda v: int(np.clip(round(v / CELL) + reach, 0, 2 * reach))
    size = len(axis)
    seen = np.zeros((size, size), bool)
    j, i = index(at[1]), index(at[0])
    seen[j, i] = free[j][i]
    queue = deque([(j, i)] if free[j][i] else [])
    while queue:
        j, i = queue.popleft()
        for a, b in ((j - 1, i), (j + 1, i), (j, i - 1), (j, i + 1)):
            if 0 <= a < size and 0 <= b < size and not seen[a, b] and free[a][b]:
                seen[a, b] = True
                queue.append((a, b))
    return lambda p: bool(seen[index(p[1]), index(p[0])])


def run_length(test, start, degrees, most=1200.0):
    """Comprimento da reta navegável desde `start` no rumo dado, em passos de dois metros."""
    a = math.radians(degrees)
    d = np.arange(0.0, most, 2.0)
    ok = test(start[0] + d * math.sin(a), start[1] + d * math.cos(a))
    return float(d[-1] if ok.all() else max(d[np.argmin(ok)] - 2.0, 0.0))


def mooring(world, name):
    """Amarração com rumo, seis portas em circuito e, no arquipélago, três locais de água."""
    keep, gate = offshore(world, NAVIGABLE[name]), offshore(world, GATE_SHORE)
    broad = offshore(world, SEA_CLEARANCE)
    survey = ()
    if name == "ilhas":
        start, gates, survey = (112.0, -140.0), ILHAS_SEA_GATES, ILHAS_SEA_SURVEY
        heading = max(range(150, 211), key=lambda h: (run_length(gate, start, h), -abs(h - 170)))
    elif name == "karst":
        # Rio a norte do vau: a reta mais comprida que sai de um ponto do eixo.
        line = [(float(worlds.karst_x(y)), float(y)) for y in np.arange(40.0, 700.0, 4.0)]
        best = max(((run_length(broad, p, h), -i, h) for i, p in enumerate(line) for h in
                    (math.degrees(math.atan2(worlds.karst_x(p[1] + 40 * s) - p[0], 40 * s)) % 360 for s in (1, -1))
                    if bool(keep(*p))), key=lambda item: item[:2])
        start, heading = line[-best[1]], best[2]
        onward = 1 if math.cos(math.radians(heading)) > 0 else -1
        ys = [start[1] + onward * 55.0 * k for k in (1, 3, 5, 6, 4, 2)]
        if max(ys) > 720 or min(ys) < 40:
            ys = [start[1] - onward * 55.0 * k for k in (1, 3, 5, 6, 4, 2)]
        # Sobre os troços retos que o motor conhece, onde o rio tem exatamente a meia largura.
        gates = []
        for y in ys:
            ax, ay, bx, by, _ = next(c for c in world.water if c[4] == 13.0 and min(c[1], c[3]) <= y <= max(c[1], c[3]))
            gates.append((ax + (bx - ax) * (y - ay) / (by - ay), y))
    else:
        # Lago: o eixo principal da zona larga, com as portas numa elipse por dentro dela.
        axis_x, axis_y = np.arange(-420.0, 100.0, 3.0), np.arange(-590.0, -230.0, 3.0)
        x, y = np.meshgrid(axis_x, axis_y)
        inside = offshore(world, NAVIGABLE[name] + 1.0)(x, y)
        cloud = np.stack((x[inside], y[inside]), axis=1)
        centre = cloud.mean(axis=0)
        major = np.linalg.eigh(np.cov((cloud - centre).T))[1][:, 1]
        along = (cloud - centre) @ major
        start = tuple(float(v) for v in cloud[np.argmin(along)])
        heading = max(range(0, 360, 2), key=lambda h: run_length(keep, start, h))
        gates = []
        for k in range(6):
            a = k * math.pi / 3 + math.atan2(major[1], major[0])
            out = run_length(gate, centre, math.degrees(math.atan2(math.cos(a), math.sin(a))) % 360)
            gates.append((float(centre[0] + 0.82 * out * math.cos(a)), float(centre[1] + 0.82 * out * math.sin(a))))
    mm = lambda p: [round(p[0] * 1000), round(p[1] * 1000)]
    reaches = connected(world, start)
    wrong = [p for p in gates if not bool(gate(*p)) or not reaches(p)]
    wrong += [p for p in survey if not bool(gate(*p)) or not reaches(p)]
    if not bool(keep(*start)) or wrong or len(gates) != 6:
        raise ValueError(f"{name}: água sem folga ou sem ligação: amarração {start}, pontos {wrong}")
    ahead = run_length(broad, start, heading)
    info = f"amarração {mm(start)} rumo {heading:.0f}, reta {ahead:.0f} m, {len(gates)} portas de água ligadas"
    out = {"moor": [*mm(start), round(heading * 1000) % 360000], "sea_gates": [mm(p) for p in gates]}
    if survey:
        out["sea_survey"] = [mm(p) for p in survey]
    return info, out


def island_sites(world, axis, seen):
    """Os locais de ILHAS_SURVEY, confirmados: acessíveis por terra, planos, sem árvores e a troços curtos."""
    turn = np.linspace(0.0, 2 * math.pi, 16, endpoint=False)
    last = (0.0, 0.0)
    for x, y in ILHAS_SURVEY:
        here = float(world.height(x, y))
        rise = max(float(np.abs(world.height(x + r * np.cos(turn), y + r * np.sin(turn)) - here).max()) / r for r in (3.0, 6.0, 9.0))
        reached = bool(seen[np.argmin(np.abs(axis - y)), np.argmin(np.abs(axis - x))])
        # A cena planta árvores onde a mata passa de 0,15: nenhuma a menos de 12 m.
        near = np.arange(-12.0, 12.1, 1.5)
        gx, gy = np.meshgrid(near + x, near + y)
        wood = worlds.ilhas_wood(gx, gy, world.height(gx, gy), worlds.ilhas_coast(gx, gy)[0], worlds.ilhas_road_gap(gx, gy))
        if wood[np.hypot(gx - x, gy - y) <= 12.0].max() >= 0.15:
            raise ValueError(f"ilhas: local ({x}, {y}) com árvores")
        if not reached or rise >= math.tan(math.radians(5.0)) or math.dist(last, (x, y)) > LEG:
            raise ValueError(f"ilhas: local ({x}, {y}) recusado: acessível {reached}, declive {rise:.2f}")
        last = (x, y)
    return list(ILHAS_SURVEY)


def points(name):
    world = World(name)
    axis, z, slope, seen = reachable(world)
    top = np.where(seen, z, -np.inf)
    if world.limit > 200:
        top = np.where(np.hypot(*np.meshgrid(axis, axis)) <= NEAR, top, -np.inf)
    j, i = np.unravel_index(np.argmax(top), top.shape)
    mm = lambda p: [round(p[0] * 1000), round(p[1] * 1000)]
    goal = [v / 1000 for v in world.meta["goal"]]
    info = (f"{name}: {int(seen.sum())} células acessíveis, {100 * seen.mean():.0f}%, "
            f"destino acessível {bool(seen[np.argmin(np.abs(axis - goal[1])), np.argmin(np.abs(axis - goal[0]))])}")
    sea = {"water": [[round(float(v) * 1000) for v in capsule] for capsule in world.sea]} if world.sea else {}
    course = gates(world, axis, slope, seen)
    if name == "ilhas":
        x, y = ILHAS_CLIMB
        if not seen[np.argmin(np.abs(axis - y)), np.argmin(np.abs(axis - x))] or any(math.hypot(x - sx, y - sy) < r + 4.0 for sx, sy, r in world.stones):
            raise ValueError("ilhas: a porta da subida não está acessível")
        course[-1] = ILHAS_CLIMB
    survey = island_sites(world, axis, seen) if world.ocean else flat_sites(world)
    found = sea | {"gates": [mm(p) for p in course],
                   "summit": mm((float(axis[i]), float(axis[j]))), "survey": [mm(p) for p in survey]}
    if name in NAVIGABLE:
        more, water = mooring(world, name)
        info, found = f"{info}; {more}", found | water
    return info, found


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="compara com o ficheiro registado")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    result = {}
    with ThreadPoolExecutor(6) as pool:
        for name, (info, found) in zip(NAMES, pool.map(points, NAMES)):
            result[name] = found
            print(info)
    text = json.dumps(result, separators=(",", ":")) + "\n"
    if args.check:
        same = OUTPUT.read_text("ascii") == text
        print("points.json", "coincide" if same else "difere")
        return 0 if same else 1
    OUTPUT.write_text(text, "ascii", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
