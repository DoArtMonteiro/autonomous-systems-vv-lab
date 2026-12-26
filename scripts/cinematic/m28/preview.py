"""Demonstrações sintéticas do Horizonte M28, para qualquer mundo e veículo.

Não usam o motor nem reproduzem a sua dinâmica. Um ponto segue um caminho ou um perfil de
descida fixado neste guião, sobre a mesma superfície. Servem para mostrar a cena, as pernas e a
reprodução sem uma sessão autorizada. O cabeçalho marca-as como sintéticas.
"""
import hashlib
import heapq
import json
import math
from pathlib import Path
import struct
import sys

SCENE = Path(__file__).resolve().parents[3] / "desktop/cinematic"
FOLDER = SCENE / "terrain/m28"
CATALOGUE = json.loads((SCENE / "catalogue28.json").read_text("utf8"))
ROOT = Path("D:/Dev/BuildCache/vv-play/m32")
WHEELS = [(-1.1, 1.0947), (1.1, 1.0947), (-1.1, -0.09), (1.1, -0.09), (-1.1, -1.1647), (1.1, -1.1647)]
# altura, raio do pé, distância do pé ao plano da tubeira, centro de massa, impulso, curso
CRAFTS = {"foguetao": (42.0, 8.6, 1.7, 13.5, 2.4, 0.95), "saltador": (13.0, 3.2, 0.9, 4.4, 2.6, 0.62),
          "modulo": (6.6, 4.7, 1.1, 2.5, 2.2, 0.70), "lm": (6.9, 4.18, 0.45, 2.6, 2.2, 0.75),
          "ingenuity": (0.42, 0.47, 0.13, 0.08, 2.0, 0.11), "octo": (1.5, 1.30, 0.25, 0.75, 2.2, 0.22),
          "quad": (0.40, 0.42, 0.16, 0.14, 2.2, 0.10), "garca": (2.9, 2.1, 0.55, 1.15, 2.15, 0.35),
          "dirigivel": (8.4, 2.4, 0.7, 3.6, 0.8, 0.45), "gannet": (24.0, 4.8, 1.1, 9.0, 2.3, 0.80),
          "libelinha": (3.2, 1.56, 0.30, 1.10, 2.1, 0.20)}
ROTORS = ("ingenuity", "octo", "quad", "garca", "libelinha")
# Viram a proa para o destino.
TURNS = ("quad", "garca", "dirigivel", "libelinha")
# Declive em que cada veículo pousa sem risco de tombar.
STEEP = {"foguetao": 0.11, "saltador": 0.16, "gannet": 0.16, "libelinha": 0.18}
# Veículos com cinemática própria, em preview_fleet.py.
FLEET = ("roaz", "garajau", "caranguejo", "pelicano", "cabra", "marmota", "cegonha")
# distância entre eixos e entre rodas, centro de massa, curso em repouso e máximo, velocidade, curvatura máxima
BUGGIES = {"lrv": (2.29, 1.83, 0.62, 0.08, 0.26, 4.2, 0.30), "dune": (2.90, 2.00, 0.74, 0.13, 0.42, 9.5, 0.18),
           "mula": (3.60, 2.60, 1.30, 0.18, 0.55, 6.0, 0.30), "lontra": (4.8, 2.8, 0.90, 0.20, 0.55, 11.0, 0.14)}
# Segundos parado num destino das demonstrações livres, antes do seguinte.
PAUSE = 4.0


def points(world):
    """Pontos de percurso e de água do mundo, se os tiver."""
    found = json.loads((FOLDER / "points.json").read_text("utf8"))
    return found.get("worlds", found).get(world.name, {})


class World:
    def __init__(self, name):
        self.name = name
        self.data = (FOLDER / f"{name}.bin").read_bytes()
        count, = struct.unpack_from("<I", self.data, 4)
        self.meta = json.loads(self.data[8:8 + count])
        extra = json.loads((FOLDER / "points.json").read_text("utf8")).get(name, {})
        self.meta.setdefault("water", extra.get("water", []))
        self.first = 8 + count
        self.size, self.step = self.meta["size"], self.meta["step_mm"] / 1000
        self.half = (self.size - 1) / 2 * self.step
        self.unit = self.meta["unit_um"] / 1e6
        stones = len(self.data) - self.meta["stones"] * 16
        self.stones = [struct.unpack_from("<2i4H", self.data, stones + 16 * i) for i in range(self.meta["stones"])]

    def height(self, x, y):
        u = min(max((x + self.half) / self.step, 0), self.size - 1.001)
        v = min(max((y + self.half) / self.step, 0), self.size - 1.001)
        i, j = int(u), int(v)
        f, g = u - i, v - j
        a, b = struct.unpack_from("<2h", self.data, self.first + 2 * (j * self.size + i))
        c, d = struct.unpack_from("<2h", self.data, self.first + 2 * ((j + 1) * self.size + i))
        return (a + (b - a) * f + (c - a) * g if f + g <= 1 else d + (c - d) * (1 - f) + (b - d) * (1 - g)) * self.unit

    def sand(self, x, y):
        i, j = round((x + self.half) / self.step), round((y + self.half) / self.step)
        return self.data[self.first + 2 * self.size**2 + j * self.size + i] / 255

    def wet(self, x, y, margin=0.0, water=None):
        """Se o ponto, em metros, está na água ou a menos de `margin` dela."""
        if water is None and self.meta.get("sea") and self.height(x, y) < 0:
            return True
        for ax, ay, bx, by, radius in self.meta.get("water", []) if water is None else water:
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x * 1000 - ax) * dx + (y * 1000 - ay) * dy) / max(1, dx * dx + dy * dy)))
            if math.hypot(x * 1000 - ax - t * dx, y * 1000 - ay - t * dy) < radius + margin * 1000:
                return True
        return False

    def path(self, start, goal):
        """Caminho de menor declive numa grelha, longe das pedras. Células de oito metros nos mundos grandes."""
        cell = 8.0 if self.meta["limit_mm"] > 200_000 else 4.0
        reach = int((self.meta["limit_mm"] / 1000 - 4) / cell)
        blocked = set()
        for x, y, radius, *_ in self.stones:
            x, y, keep = x / 1000, y / 1000, radius / 1000 + 2.6
            if radius > 250:
                near = range(-int(keep / cell) - 1, int(keep / cell) + 2)
                spots = ((round(x / cell) + i, round(y / cell) + j) for i in near for j in near)
                blocked |= {p for p in spots if math.dist((p[0] * cell, p[1] * cell), (x, y)) < keep}
        # A água é uma barreira.
        for capsule in self.meta.get("water", []):
            low, high = [[pick(capsule[k], capsule[k + 2]) / 1000 + side * (capsule[4] / 1000 + 3.0) for k in (0, 1)]
                         for pick, side in ((min, -1), (max, 1))]
            blocked |= {(i, j) for i in range(math.floor(low[0] / cell), math.ceil(high[0] / cell) + 1)
                        for j in range(math.floor(low[1] / cell), math.ceil(high[1] / cell) + 1)
                        if self.wet(i * cell, j * cell, 3.0, [capsule])}
        level = {}
        # Só o hovercraft atravessa o mar.
        sea = self.meta.get("sea") and getattr(self, "dry", True)
        # O andarilho não trepa paredes; o passo a meio apanha as que são mais curtas do que a célula.
        walking = getattr(self, "walking", False)

        def h(p):
            if p not in level:
                level[p] = self.height(p[0] * cell, p[1] * cell)
            return level[p]

        a, b = (tuple(round(v / cell) for v in p) for p in (start, goal))
        queue, cost, back = [(0, a)], {a: 0}, {}
        while queue:
            _, p = heapq.heappop(queue)
            if p == b:
                break
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    q = (p[0] + dx, p[1] + dy)
                    if q == p or max(map(abs, q)) > reach or q != b and (q in blocked or sea and h(q) < 0.1):
                        continue
                    run = math.hypot(dx, dy)
                    slope = abs(h(q) - h(p)) / (run * cell)
                    new = cost[p] + run * (1 + 30 * slope**2 + (400 if slope > 0.45 else 0))
                    if walking:
                        middle = self.height((p[0] + q[0]) * cell / 2, (p[1] + q[1]) * cell / 2)
                        if max(abs(middle - h(p)), abs(h(q) - middle)) > 0.35 * run * cell:
                            new += 4000 * run
                    if new < cost.get(q, 1e18):
                        cost[q], back[q] = new, p
                        heapq.heappush(queue, (new + math.dist(q, b), q))
        points = [goal]
        p = back.get(b)
        while p is not None and p != a:
            points.append((p[0] * cell, p[1] * cell))
            p = back.get(p)
        points = [start, *reversed(points)]
        for _ in range(3):
            points = [points[0], *(tuple((a[k] + 2 * b[k] + c[k]) / 4 for k in (0, 1)) for a, b, c in zip(points, points[1:], points[2:])), points[-1]]
        return points


def targets(world, scenario):
    """Destinos do cenário, em metros, pela ordem em que se cumprem."""
    key = {"circuit": "gates", "summit": "summit", "survey": "survey", "free": "survey", "free-drive": "gates"}.get(scenario)
    if key is None:
        return [[v / 1000 for v in world.meta["goal"]]]
    found = points(world).get(key)
    if found is None:
        # Mundo sem pontos de percurso: três lugares entre a partida e os locais do ficheiro.
        start = world.meta["start"][:2]
        places = [world.meta["goal"], *([s["x"], s["y"]] for s in world.meta["sites"])]
        found = [[(a + b) / 2 for a, b in zip(start, places[0])], places[0], places[-1]]
    elif scenario == "free-drive":
        found = found[0::2]
    return [[x / 1000, y / 1000] for x, y in (found if key != "summit" else [found])]


class Route:
    """Percurso por vários destinos. Cada troço planeia-se quando o anterior termina."""

    def __init__(self, world, scenario, step):
        self.world, self.left = world, targets(world, scenario)
        start = [v / 1000 for v in world.meta["start"][:2]]
        self.points, self.arrived = [start], False
        # Em condução livre começa sem destino e espera em cada um antes do seguinte.
        self.hold = int(PAUSE / step) if scenario == "free-drive" else 0
        self.wait = 0
        if self.hold:
            self.look = world.path(start, self.left[0])
            self.goal, self.index, self.fresh = start, 1, True
        else:
            self.advance()
            self.look = self.points

    @property
    def stopped(self):
        return self.arrived or self.wait > 0

    def advance(self):
        self.goal = self.left.pop(0)
        self.points = self.world.path(self.points[-1], self.goal)
        self.index, self.fresh = 1, True

    def aim(self, at, near):
        """Ponto a seguir a partir da posição atual."""
        while self.index < len(self.points) - 1 and math.dist(at, self.points[self.index]) < near:
            self.index += 1
        if self.index >= len(self.points) - 1 and math.dist(at, self.goal) < (4.0 if self.left else 2.0):
            if self.left:
                self.wait += 1
                if self.wait > self.hold:
                    self.wait = 0
                    self.advance()
            else:
                self.arrived = True
        return self.points[min(self.index, len(self.points) - 1)]

    def note(self, frame):
        frame["goal"] = [round(v * 1000) for v in self.goal]
        if self.fresh:
            frame["route"] = [[round(x * 1000), round(y * 1000)] for x, y in self.points]
            self.fresh = False
        return frame


def rover(world, scenario):
    route = Route(world, scenario, 0.1)
    x, y = route.points[0]
    points = route.look
    yaw = math.atan2(points[min(2, len(points) - 1)][0] - x, points[min(2, len(points) - 1)][1] - y)
    speed = wheel = curve = 0.0
    travel = [0.0] * 6
    tick = over = 0
    while tick <= 8900 and over < 40:
        arrived = route.stopped
        over += route.arrived
        s, c = math.sin(yaw), math.cos(yaw)
        spots = [(x + r * c + f * s, y - r * s + f * c) for r, f in WHEELS]
        levels = [world.height(*p) for p in spots]
        soil = sum(world.sand(*p) for p in spots) / 6
        grade = (levels[0] + levels[1] - levels[4] - levels[5]) / 2 / 2.2594
        cross = (levels[1] + levels[3] + levels[5] - levels[0] - levels[2] - levels[4]) / 3 / 2.2
        turn = speed * curve
        frame = dict(tick=tick, x_mm=round(x * 1000), y_mm=round(y * 1000), yaw_mdeg=round(math.degrees(yaw) * 1000) % 360000,
                     speed_mm_s=round(speed * 1000), drift_mm_s=0, wheel_mm_s=round(wheel * 1000),
                     turn_mdeg_s=round(math.degrees(turn) * 1000), curve=round(curve * 1000), pivot=0,
                     sway=[0, round(-speed * turn * 900), 0], travel_mm=[round(t * 1000) for t in travel], slip=0,
                     grip=min(1000, round(1000 * abs(grade) / 0.6)), grade=round(grade * 1000), cross=round(cross * 1000),
                     sand=round(soil * 1000), mode="auto", phase="arrived" if arrived else "cruise", cause="none", attempts=0,
                     traction_loss=False)
        yield route.note(frame)
        tick += 1
        target = route.aim((x, y), 5.0)
        arrived = route.stopped
        error = (math.atan2(target[0] - x, target[1] - y) - yaw + math.pi) % math.tau - math.pi
        curve += max(-0.03, min(0.03, max(-0.33, min(0.33, 0.55 * error)) - curve))
        wanted = 0.0 if arrived else 2.6 / (1 + 2.2 * abs(grade) + abs(error))
        wheel += max(-0.15, min(0.1, wanted - wheel))
        speed += max(-0.2, min(0.11, wheel - speed))
        ahead = speed * 0.1 / math.sqrt(1 + grade**2 + cross**2)
        middle = yaw + ahead * curve / 2
        x, y, yaw = x + ahead * math.sin(middle), y + ahead * math.cos(middle), yaw + ahead * curve
        for i, (r, f) in enumerate(WHEELS):
            travel[i] += wheel * 0.1 * math.hypot(1 - curve * r, curve * (f + 0.09))


def upright(yaw, up):
    """Quaternião com a frente no rumo dado e a vertical do corpo em `up`."""
    lean, half = tilt(up), yaw / 2
    a, (b, c, d) = math.cos(half), (0.0, 0.0, -math.sin(half))
    w, x, y, z = lean
    return (w * a - x * b - y * c - z * d, w * b + x * a + y * d - z * c, w * c - x * d + y * a + z * b, w * d + x * c - y * b + z * a)


def buggy(world, vehicle, scenario):
    """Quatro rodas: a carroçaria segue o plano dos contactos com atraso e as molas absorvem a diferença."""
    base, track, centre, sag, stroke, top, tight = BUGGIES[vehicle]
    world.dry = vehicle != "lontra"
    route = Route(world, scenario, 0.05)
    x, y = route.points[0]
    ahead_ = route.look[min(2, len(route.look) - 1)]
    yaw = math.atan2(ahead_[0] - x, ahead_[1] - y)
    spots = [(-track / 2, base / 2), (track / 2, base / 2), (-track / 2, -base / 2), (track / 2, -base / 2)]
    speed = curve = 0.0
    travel, body, before, dt = [0.0] * 4, None, None, 0.05
    g = world.meta["gravity_mm_s2"] / 1000
    tick = over = 0
    while tick <= 17000 and over < 80:
        over += route.arrived
        s, c = math.sin(yaw), math.cos(yaw)
        wheels = [(x + r * c + f * s, y - r * s + f * c) for r, f in spots]
        h = [world.height(*p) for p in wheels]
        # O hovercraft flutua no mar, cujo fundo fica abaixo do zero.
        if vehicle == "lontra" and (world.name == "costa" or world.meta.get("sea")):
            h = [max(v, 0.0) for v in h]
        now = [sum(h) / 4, (h[0] + h[1] - h[2] - h[3]) / 2 / base, (h[1] + h[3] - h[0] - h[2]) / 2 / track]
        body = [b + (n - b) * k for b, n, k in zip(body, now, (0.70, 0.60, 0.60))] if body else now
        level, grade, cross = body
        # Eixos do mundo: x para leste e y para norte; o rumo conta-se do norte para leste.
        up = (-(grade * s + cross * c), -(grade * c - cross * s), 1.0)
        n = math.sqrt(sum(v * v for v in up))
        up = tuple(v / n for v in up)
        q = upright(yaw, up)
        at = (x + up[0] * centre, y + up[1] * centre, level + up[2] * centre)
        springs = [min(stroke, max(0.0, sag + a - level - grade * f - cross * r)) for a, (r, f) in zip(h, spots)]
        turn = speed * curve
        pace = [(a - b) / dt for a, b in zip(at, before)] if before else [0.0] * 3
        before = at
        milli = lambda v: [round(k * 1000) for k in v]
        yield route.note(dict(tick=tick, place=milli(at), attitude=[round(v * 1e6) for v in q], velocity=milli(pace),
                              spin=[0, 0, round(-turn * 1000)], speed=round(speed * 1000), curve=round(curve * 1000),
                              wheel=[round(speed * 1000)] * 4, travel=milli(travel), stroke=milli(springs), ground=sum((v > 0) << i for i, v in enumerate(springs)), slip=0,
                              grip=min(1000, round(1000 * (abs(grade) + speed**2 * abs(curve) / g) / 0.8)), grade=round(grade * 1000),
                              cross=round(cross * 1000), sand=round(1000 * sum(world.sand(*p) for p in wheels) / 4), mode="auto",
                              phase="arrived" if route.stopped else "cruise", cause="none", attempts=0, traction_loss=False))
        tick += 1
        # Um ponto dentro do raio de viragem do hovercraft deixava-o a rodar à volta dele sem o alcançar.
        target = route.aim((x, y), max(3.0 + 0.7 * speed, 1.0 / tight if vehicle == "lontra" else 0.0))
        error = (math.atan2(target[0] - x, target[1] - y) - yaw + math.pi) % math.tau - math.pi
        # Com o ponto para trás, vira no máximo; a perseguição pura quase não viraria e afastava-se.
        bend = math.copysign(tight, error) if abs(error) > math.pi / 2 else 2 * math.sin(error) / max(3.0, math.dist(target, (x, y)))
        curve += max(-0.02, min(0.02, max(-tight, min(tight, bend)) - curve))
        wanted = 0.0 if route.stopped else min(top / (1 + 2.0 * abs(grade) + 1.2 * abs(error)), math.sqrt(0.30 * g / max(0.004, abs(curve))))
        if not route.left or route.hold:
            wanted = min(wanted, 0.6 + 0.35 * math.dist((x, y), route.goal)) if not route.stopped else 0.0
        speed += max(-0.12, min(0.07, wanted - speed))
        middle = yaw + speed * dt * curve / 2
        ahead = speed * dt / math.sqrt(1 + grade**2 + cross**2)
        x, y, yaw = x + ahead * math.sin(middle), y + ahead * math.cos(middle), yaw + speed * dt * curve
        travel = [t + speed * dt * (1 - curve * r) for t, (r, f) in zip(travel, spots)]


def tilt(axis):
    """Quaternião que leva a vertical ao vetor dado, sem rotação própria."""
    n = math.sqrt(sum(v * v for v in axis))
    x, y, z = (v / n for v in axis)
    q = (1 + z, -y, x, 0.0)
    n = math.sqrt(sum(v * v for v in q))
    return tuple(v / n for v in q)


def turned(q, v):
    w, a, b, c = q
    x, y, z = v
    t = (2 * (b * z - c * y), 2 * (c * x - a * z), 2 * (a * y - b * x))
    return (x + w * t[0] + b * t[2] - c * t[1], y + w * t[1] + c * t[0] - a * t[2], z + w * t[2] + a * t[1] - b * t[0])


def smooth(t):
    t = min(1.0, max(0.0, t))
    return t * t * t * (t * (6 * t - 15) + 10)


class Stand:
    """Veículo pousado: plano dos quatro pés e curso de cada perna."""

    def __init__(self, world, craft, site, yaw=0.0):
        _, foot, drop, centre, _, self.stroke = CRAFTS[craft]
        self.site, self.reach, self.yaw = site, centre + drop, yaw
        d = math.sqrt(0.5) * foot
        self.body = [(d, d), (-d, d), (-d, -d), (d, -d)]
        s, c = math.sin(yaw), math.cos(yaw)
        self.corners = [(x * c + y * s, y * c - x * s) for x, y in self.body]
        h = [world.height(site[0] + a, site[1] + b) for a, b in self.corners]
        self.mean = sum(h) / 4
        self.gx, self.gy = (sum(v * p[i] for v, p in zip(h, self.corners)) / (4 * d * d) for i in (0, 1))
        self.slope = math.hypot(self.gx, self.gy)
        self.spare = [v - self.mean - self.gx * a - self.gy * b for v, (a, b) in zip(h, self.corners)]
        self.margin = max(0.0, d / self.reach - self.slope)

    def pose(self, after, g):
        """Posição, vertical e cursos `after` segundos depois do contacto."""
        settle = 1 - math.exp(-3.2 * after) * math.cos(7 * after)
        sink = self.stroke * (0.12 * g / 9.81 * settle + 0.30 * math.exp(-4 * after) * math.sin(7 * after))
        lean = (-self.gx * settle, -self.gy * settle, 1.0)
        up = turned(tilt(lean), (0, 0, 1))
        at = (self.site[0] + up[0] * self.reach, self.site[1] + up[1] * self.reach, self.mean + up[2] * self.reach - sink)
        return at, lean, [max(0.0, sink + s) for s in self.spare]


def level_site(world, craft, spot):
    """Local mais próximo de `spot` em que o veículo se aguenta."""
    for ring in range(16):
        for k in range(16 if ring else 1):
            site = (spot[0] + 3 * ring * math.cos(k * math.pi / 8), spot[1] + 3 * ring * math.sin(k * math.pi / 8))
            stand = Stand(world, craft, site)
            if stand.slope < STEEP.get(craft, 0.25) and max(map(abs, stand.spare)) < 0.10 + 0.05 * CRAFTS[craft][1] \
                    and not world.wet(*site, CRAFTS[craft][1]):
                return site
    return tuple(spot)


def heading(craft, begin, site, before):
    if craft not in TURNS or math.dist(begin, site) < 2:
        return before
    return math.atan2(site[0] - begin[0], site[1] - begin[1])


def flight(world, craft, scenario, failed):
    start = next(s for s in CATALOGUE["scenarios"] if s["id"] == scenario)["start"]
    if start == "livre":
        yield from free(world, craft)
        return
    spots = [(s["x"] / 1000, s["y"] / 1000) for s in world.meta["sites"]]
    goals = targets(world, scenario) if scenario == "survey" else [spots[start == "encosta"]]
    begin, tick, yaw = tuple(v / 1000 for v in world.meta["start"][:2]), 0, 0.0
    for i, goal in enumerate(goals):
        site = level_site(world, craft, goal)
        if start != "salto":
            back = 1.0 if start == "descida" else 0.18
            begin = (site[0] - 80 * back, site[1] - 58 * back)
        way = heading(craft, begin, site, yaw)
        for frame in leg(world, craft, start, begin, site, 160 if i == len(goals) - 1 else 60, (yaw, way)):
            yield frame | dict(tick=tick, failure=failed)
            tick += 1
        begin, yaw = site, way


def free(world, craft):
    """Voo livre: parado sem destino e, depois, três destinos, com pausa e reabastecimento em cada um."""
    begin, tick, yaw = tuple(v / 1000 for v in world.meta["start"][:2]), 0, 0.0
    goals = [level_site(world, craft, goal) for goal in targets(world, "free")]
    stand = Stand(world, craft, begin)
    at, lean, strokes = stand.pose(99, world.meta["gravity_mm_s2"] / 1000)
    milli = lambda v: [round(x * 1000) for x in v]
    parked = dict(place=milli(at), attitude=[round(v * 1e6) for v in tilt(lean)], velocity=[0, 0, 0], spin=[0, 0, 0], throttle=0, gimbal=[0, 0],
                  fuel=1000, legs=1000, stroke=milli(strokes), feet=["ground"] * 4, height=0, mode="auto", phase="landed", cause="none",
                  goal=milli(begin), site=milli(begin), slope=round(stand.slope * 1000), margin=round(stand.margin * 1000), touch=[0, 0],
                  wind=[0, 0], verdict="none", pending=False, need=0, tilt=400 if craft == "libelinha" else 0)

    def wait(frame, seconds):
        nonlocal tick
        full = frame["fuel"]
        for i in range(int(seconds / 0.05)):
            fuel = min(1000, full + (1000 - full) * i // int(seconds / 0.05 - 1))
            yield frame | dict(tick=tick, failure=False, fuel=fuel, velocity=[0, 0, 0], throttle=0)
            tick += 1

    yield from wait(parked, PAUSE)
    for site in goals:
        way = heading(craft, begin, site, yaw)
        for frame in leg(world, craft, "salto", begin, site, 30, (yaw, way)):
            yield frame | dict(tick=tick, failure=False)
            tick += 1
        yield from wait(frame, PAUSE)
        begin, yaw = site, way


def leg(world, craft, start, begin, site, rest, yaws=(0.0, 0.0)):
    """Um voo entre dois pontos, com um perfil de altura fixado por este guião."""
    foot, drop, centre, power = CRAFTS[craft][1:5]
    g = world.meta["gravity_mm_s2"] / 1000
    reach, rotor, hop, dt = centre + drop, craft in ROTORS, start == "salto", 0.05
    origin, stand = Stand(world, craft, begin, yaws[0]), Stand(world, craft, site, yaws[1])
    away = math.dist(begin, site)
    slow = math.sqrt(9.81 / g) ** 0.7
    ship, winged = craft == "dirigivel", craft == "garca"
    # O helicóptero não anda de lado: aponta ao destino antes de avançar e, já em voo, vem apontado.
    lead = 0.0
    if craft == "libelinha":
        lead, yaws = (4.5, yaws) if hop else (0.0, (yaws[1], yaws[1]))
    if hop:
        pace = {"ingenuity": 5.0, "quad": 12.0, "garca": 34.0, "dirigivel": 8.0}.get(craft, 9.0 if away < 250 else 16.0)
        length = max(20 * slow, away / pace + (20 if ship or winged else 8))
        top = max(8.0, 0.10 * away) if rotor else max(45.0, 0.30 * away)
        top = 30.0 if ship else min(top, 70.0 if winged else 140.0)
        length += lead
    else:
        length, top = (20 * slow, 230.0) if start == "descida" else (14 * slow, 20.0 if rotor else 85.0)
        if craft == "libelinha":
            length, top = (45.0, 230.0) if start == "descida" else (length, top)

    def shape(u):
        # Asas e invólucro sobem cedo e cruzam a uma altura quase constante.
        if winged or ship:
            return smooth(u / 0.22) * smooth((1 - u) / 0.26)
        return math.sin(math.pi * smooth(u)) ** 1.3

    def gone(u):
        """Fração do percurso horizontal já feita."""
        held = lead / length
        return smooth((u - held) / (0.82 - held))

    def ground(u):
        return origin.mean + (stand.mean - origin.mean) * smooth(u)

    if hop:
        # Passa acima do relevo do caminho com folga.
        for k in range(4, 37):
            u = k / 40
            p = [begin[i] + (site[i] - begin[i]) * gone(u) for i in (0, 1)]
            top = max(top, min(260.0, (world.height(*p) + 6 + foot - ground(u)) / max(0.2, shape(u))))

    def place(t):
        u = min(1.0, max(0.0, t / length))
        x, y = (begin[i] + (site[i] - begin[i]) * gone(u) for i in (0, 1))
        if hop:
            h = ground(u) + top * shape(u)
        else:
            h = stand.mean + top * (1 - u) ** 2.2 + 0.7 * max(0.0, length - t)
        return x, y, h + reach

    wait = 20 if hop else 0
    peak = [0.0] * 4
    still, tilted, _ = origin.pose(99, g)
    turn = (yaws[1] - yaws[0] + math.pi) % math.tau - math.pi
    before = None
    if craft == "libelinha" and not hop:
        # Já vem em voo: o primeiro passo tem a velocidade do percurso.
        before = tuple(2 * a - b for a, b in zip(place(0), place(dt)))
    for tick in range(wait + int(length / dt) + rest):
        t = (tick - wait) * dt
        after = t - length
        feet, strokes, phase, thrust = ["air"] * 4, [0.0] * 4, "transit", 0.0
        yaw = yaws[0] + turn * smooth((t - 0.5) / 4.0 if lead else (t - 1.0) / 4.0)
        vector = 0.0
        if t < 0:
            (at, lean, strokes), phase, feet = origin.pose(99, g), "landed", ["ground"] * 4
        elif after < 0:
            at = place(t)
            p, n = place(t - dt), place(min(length, t + dt))
            push = [(p[i] + n[i] - 2 * at[i]) / dt**2 for i in range(3)]
            lean = (max(-3, min(3, push[0])), max(-3, min(3, push[1])), max(0.4 * g, g + push[2]) + 6)
            thrust = min(1.0, max(0.12, (g + push[2]) / g / power))
            height = at[2] - reach - world.height(at[0], at[1])
            close = not (winged or ship) or math.dist(at[:2], site) < 40
            phase = "final" if close and height < 45 and t > length * 0.6 else "ascent" if hop and t < length * 0.3 else "transit"
            blend = smooth(-after / 1.5)
            if winged or ship:
                vector = smooth((t - 4) / 6) * smooth((-after - 5) / 7) * (0.6 if ship else 1.0)
                blend *= 0.12 if ship else 1 - 0.85 * vector
                thrust = 0.3 if ship else thrust * (1 - 0.45 * vector)
            lean = (lean[0] * blend, lean[1] * blend, lean[2])
            if ship:
                lean = (lean[0] + 0.12 * math.sin(0.7 * t), lean[1], lean[2])
            if hop:
                # Levanta da pose em que estava parado.
                k = smooth(t / 1.5)
                at = tuple(a + (b - c) * (1 - k) for a, b, c in zip(at, still, place(0)))
                lean = tuple(b * lean[2] * (1 - k) + a * k for a, b in zip(lean, tilted))
        else:
            at, lean, strokes = stand.pose(after, g)
            feet, phase = ["ground"] * 4, "landed" if after > 1.2 else "final"
            yaw = yaws[1]
        q = upright(yaw, lean)
        speed = [(a - b) / dt for a, b in zip(at, before)] if before else [0.0] * 3
        before = at
        tips = [turned(q, (a, b, -reach)) for a, b in stand.body]
        height = min(at[2] + p[2] - world.height(at[0] + p[0], at[1] + p[1]) for p in tips)
        opened = min(1.0, max(0.0, 1.3 - (at[2] - reach - stand.mean - 25) / 25)) if t > length * 0.4 else (max(0.0, 1 - max(0.0, t) / 2) if hop else 0.0)
        opened = 1.0 if rotor or ship or craft == "lm" or t < 0 else opened
        if opened < 1.0 and all(f == "air" for f in feet):
            feet = ["stowed" if opened == 0 else "air"] * 4
        milli = lambda v: [round(x * 1000) for x in v]
        down = phase == "landed" and after >= 0
        if after >= 0:
            peak = [max(a, b) for a, b in zip(peak, strokes)]
        left = max(0.0, 1 - max(0.0, t) / length)
        yield dict(place=milli(at), attitude=[round(v * 1e6) for v in q], velocity=milli(speed), spin=[0, 0, 0],
                   throttle=round(thrust * 1000), gimbal=[0, 0], fuel=round(1000 - 400 * min(1, max(0, t / length))), legs=round(opened * 1000),
                   stroke=milli(strokes), feet=feet, height=round(height * 1000), mode="auto", phase=phase, cause="none",
                   goal=milli(site), site=milli(site), slope=round(stand.slope * 1000),
                   margin=round(stand.margin * 1000) if after >= 0 else -1, touch=[700, 100] if after >= 0 else [0, 0], wind=[0, 0],
                   verdict="accepted", pending=not down, need=0 if down else round(400 * left),
                   # No helicóptero é a rotação do rotor: parte do ralenti e volta a ele.
                   tilt=round(1000 - 600 * (smooth((after - 1) / 3) if after >= 0 else 1 - smooth(1 + t) if t < 0 else 0))
                   if craft == "libelinha" else round(vector * 1000),
                   peak=milli(peak), lean=25 if after >= 0 else 0)


def build(name, vehicle, scenario, light=None):
    world = World(name)
    entry = next(s for s in CATALOGUE["scenarios"] if s["id"] == scenario)
    head = dict(schema="vv-recreational.v3", profile="sem-perfil", session="preview", world=name, vehicle=vehicle,
                scenario=scenario, engine="nenhum, guião cinemático", synthetic=True,
                terrain=hashlib.sha256(world.data).hexdigest(), scientific=False)
    if vehicle in FLEET or (vehicle, scenario) == ("libelinha", "no-engine"):
        import preview_fleet
        frames = preview_fleet.frames(world, vehicle, scenario)
    elif vehicle in CRAFTS:
        frames = flight(world, vehicle, scenario, entry.get("failure", False))
    else:
        frames = rover(world, scenario) if vehicle == "rover" else buggy(world, vehicle, scenario)
    lines = [json.dumps(head, ensure_ascii=False)]
    lines += [json.dumps(dict(frame=f, command=None, ms=0.0, light=light or "day"), separators=(",", ":")) for f in frames]
    body = "\n".join(lines) + "\n"
    return body + json.dumps(dict(end=len(lines) - 2, sha256=hashlib.sha256(body.encode()).hexdigest())) + "\n"


def write(name, vehicle, scenario, light=None):
    path = ROOT / f"demo-{name}-{vehicle}-{scenario}.jsonl"
    path.write_text(build(name, vehicle, scenario, light), encoding="utf8", newline="\n")
    return path


if __name__ == "__main__":
    print(write(*sys.argv[1:5]))
