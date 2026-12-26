"""Cinemática das demonstrações sintéticas do M31 e do M32: barcos, andarilho, hidroavião,
autorrotação, mota de trilho, limpa-neves e avião de mato.

Como em `preview.py`, não há motor: são guiões fechados sobre o mesmo mundo, sem acaso. Os
limites, as fases e os campos são os que as cronologias da cena aceitam. Unidades internas em
metros e radianos, com o rumo contado do norte para leste.
"""
import heapq
import math

import preview

DT = 0.05
PAUSE = preview.PAUSE


def milli(values):
    return [round(v * 1000) for v in values]


def wrap(angle):
    return (angle + math.pi) % math.tau - math.pi


def clamp(value, low, high):
    return min(high, max(low, value))


def bearing(a, b):
    return math.atan2(b[0] - a[0], b[1] - a[1])


def ahead(yaw):
    return math.sin(yaw), math.cos(yaw)


def along(point, yaw, far):
    return point[0] + math.sin(yaw) * far, point[1] + math.cos(yaw) * far


def attitude(yaw, pitch, roll):
    """Quaternião com rumo, depois nariz acima, depois asa direita abaixo."""
    a, b = math.cos(yaw / 2), -math.sin(yaw / 2)
    c, d = math.cos(pitch / 2), math.sin(pitch / 2)
    e, f = math.cos(roll / 2), math.sin(roll / 2)
    w, x, y, z = a * c, a * d, b * d, b * c
    return w * e - y * f, x * e - z * f, y * e + w * f, z * e + x * f


def upward(q):
    w, x, y, z = q
    return 2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)


def smoothed(values, half):
    """Média móvel, com os extremos refletidos para o primeiro e o último valor não mudarem."""
    n = len(values)
    half = min(half, n - 1)
    if half < 1:
        return list(values)
    first, last = 2 * values[0], 2 * values[-1]
    wide = [first - v for v in values[half:0:-1]] + list(values) + [last - v for v in values[-2:-2 - half:-1]]
    total, sums = 0.0, [0.0]
    for v in wide:
        total += v
        sums.append(total)
    return [(sums[i + 2 * half + 1] - sums[i]) / (2 * half + 1) for i in range(n)]


def resample(points, step=1.0):
    """Pontos igualmente espaçados ao longo de uma linha quebrada."""
    result, left = [points[0]], step
    for a, b in zip(points, points[1:]):
        long, done = math.dist(a, b), 0.0
        while long - done >= left:
            done += left
            left = step
            result.append((a[0] + (b[0] - a[0]) * done / long, a[1] + (b[1] - a[1]) * done / long))
        left -= long - done
    if math.dist(result[-1], points[-1]) > 0.05:
        result.append(points[-1])
    return result


class Water:
    """Onde um casco com `depth` metros de calado pode estar."""

    def __init__(self, world, depth):
        self.world, self.depth = world, depth
        self.sea = bool(world.meta.get("sea"))
        self.edge = world.meta["limit_mm"] / 1000 - 8
        solid = [(x / 1000, y / 1000, radius / 1000) for x, y, radius, *_ in world.stones]
        solid += [(b[0] / 1000, b[1] / 1000, 1.2) for b in world.meta.get("buoys", [])]
        solid += [(b[0] / 1000, b[1] / 1000, 2.5) for b in world.meta.get("dinghies", [])]
        self.solid, self.capsules = {}, {}
        for x, y, radius in solid:
            self._file(self.solid, x - radius - 16, y - radius - 16, x + radius + 16, y + radius + 16, (x, y, radius))
        for capsule in world.meta.get("water", []):
            ax, ay, bx, by, radius = (v / 1000 for v in capsule)
            self._file(self.capsules, min(ax, bx) - radius, min(ay, by) - radius, max(ax, bx) + radius, max(ay, by) + radius, capsule)

    @staticmethod
    def _file(shelf, x0, y0, x1, y1, item):
        for i in range(int(x0 // 32), int(x1 // 32) + 1):
            for j in range(int(y0 // 32), int(y1 // 32) + 1):
                shelf.setdefault((i, j), []).append(item)

    def level(self, x, y):
        """Altura da superfície: o mar está em zero, os lagos e rios à altura do terreno."""
        return 0.0 if self.sea else self.world.height(x, y)

    def open(self, x, y, margin=0.0):
        if max(abs(x), abs(y)) > self.edge:
            return False
        cell = int(x // 32), int(y // 32)
        if any(math.hypot(x - a, y - b) < r + margin for a, b, r in self.solid.get(cell, ())):
            return False
        if not self.sea:
            return self.world.wet(x, y, -margin, self.capsules.get(cell, []))
        height, deep = self.world.height, -self.depth
        if height(x, y) > deep:
            return False
        r, d = margin, margin * 0.7071
        return not margin or all(height(x + a, y + b) < deep / 2 for a, b in
                                 ((r, 0), (-r, 0), (0, r), (0, -r), (d, d), (-d, d), (d, -d), (-d, -d)))

    def clear(self, a, b, margin):
        count = int(math.dist(a, b) / 3) + 1
        return all(self.open(a[0] + (b[0] - a[0]) * i / count, a[1] + (b[1] - a[1]) * i / count, margin) for i in range(count + 1))

    def plan(self, start, goal, margin):
        """Caminho só por água. Alivia a folga quando um canal é estreito."""
        for keep in (margin, margin * 0.65, margin * 0.4, 1.0):
            found = self._search(start, goal, keep)
            if found:
                return found
        raise ValueError(f"Sem caminho na água em {self.world.name}.")

    def _search(self, start, goal, margin):
        cell = 6.0 if self.sea else 3.5
        a, b = (tuple(round(v / cell) for v in p) for p in (start, goal))
        near, wide = {}, {}

        def free(p):
            if p not in near:
                x, y = p[0] * cell, p[1] * cell
                close = min(math.dist((x, y), start), math.dist((x, y), goal)) < 2.5 * max(margin, cell)
                near[p] = self.open(x, y, 0.0 if close else margin)
            return near[p]

        def cost_of(p):
            if p not in wide:
                wide[p] = 1.0 if self.open(p[0] * cell, p[1] * cell, 2.5 * margin) else 2.2
            return wide[p]

        queue, cost, back = [(0, a)], {a: 0}, {}
        while queue:
            _, p = heapq.heappop(queue)
            if p == b:
                break
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    q = (p[0] + dx, p[1] + dy)
                    if q == p or q != b and not free(q):
                        continue
                    new = cost[p] + math.hypot(dx, dy) * cost_of(q)
                    if new < cost.get(q, 1e18):
                        cost[q], back[q] = new, p
                        heapq.heappush(queue, (new + math.dist(q, b), q))
        if b != a and b not in back:
            return None
        points, p = [goal], back.get(b)
        while p is not None and p != a:
            points.append((p[0] * cell, p[1] * cell))
            p = back.get(p)
        points = [start, *reversed(points)]
        # Atalha os degraus da grelha onde a linha reta também é água.
        short, i = [points[0]], 0
        while i < len(points) - 1:
            j = i + 1
            while j + 1 < len(points) and self.clear(points[i], points[j + 1], margin):
                j += 1
            short.append(points[j])
            i = j
        dense = resample(short)
        xs, ys = (smoothed([p[k] for p in dense], 6) for k in (0, 1))
        return list(zip(xs, ys))


# Seno e cosseno do ângulo de bolina, comprimento máximo e mínimo de um bordo: os do motor.
CLOSE, REACHING, BOARD, SHORTEST, LIVELY = 0.695, 0.719, 70.0, 14.0, 1.4


def polar(c):
    """Fração da velocidade do vento que o veleiro alcança. `c` é o cosseno do ângulo ao vento."""
    points = ((-1.0, 0.52), (-0.6, 0.72), (0.0, 0.70), (0.5, 0.56), (0.70, 0.45), (0.80, 0.0))
    if c >= 0.8:
        return 0.0
    k = max(1, next((i for i, p in enumerate(points) if c < p[0]), 1))
    (a, low), (b, high) = points[k - 1], points[k]
    return low + (high - low) * clamp((c - a) / (b - a), 0.0, 1.0)


class Helm:
    """Segue caminhos na água com curvatura limitada. Nunca avança para fora dela."""

    def __init__(self, water, place, yaw, top, accel, brake, tight, wind=None):
        self.water, self.x, self.y, self.yaw = water, *place, yaw
        self.top, self.accel, self.brake, self.tight, self.wind = top, accel, brake, tight, wind
        self.v = self.curve = self.trim = 0.0

    def state(self):
        return self.x, self.y, self.yaw, self.v, self.curve, self.trim

    def limits(self, path, stop):
        """Velocidade máxima em cada ponto, a contar com as curvas e a margem que aí vêm."""
        limit, narrow = [], self.top
        for i, point in enumerate(path):
            a, b = path[max(0, i - 5)], path[min(len(path) - 1, i + 5)]
            bend = abs(wrap(bearing(point, b) - bearing(a, point))) / 5 if a != point != b else 0.0
            if i % 4 == 0:
                narrow = self.top if self.water.open(*point, 10.0) else 7.0 if self.water.open(*point, 5.0) else 4.0
            limit.append(min(narrow, math.sqrt(3.5 / max(bend, 0.001))))
        # Numa porta de passagem abranda, porque o caminho seguinte pode virar muito.
        limit[-1] = 0.6 if stop else min(limit[-1], 6.0)
        for i in range(len(path) - 2, -1, -1):
            limit[i] = min(limit[i], math.sqrt(limit[i + 1]**2 + 2 * self.brake * 0.7 * math.dist(path[i], path[i + 1])))
        return limit

    def follow(self, path, stop):
        """Gera um estado por passo até chegar ao fim de `path`. Com `stop`, pára lá."""
        limit, end, index = self.limits(path, stop), path[-1], 0
        tack = sailed = motoring = 0.0
        into = math.atan2(-self.wind[0], -self.wind[1]) if self.wind else 0.0
        for step in range(9000):
            span = range(index, min(len(path), index + (90 if self.wind else 25)))
            index = min(span, key=lambda i: math.dist(path[i], (self.x, self.y)))
            left = math.dist(end, (self.x, self.y))
            done = len(path) - 1 - index
            if stop and (left < 3.0 or done < 2 and left < 16) or not stop and (left < 9.0 or done < 3 and left < 30):
                break
            look = int(4 + 0.7 * self.v)
            target = path[min(len(path) - 1, index + look)]
            course = bearing((self.x, self.y), target)
            sheet = beating = 0
            if self.wind:
                motoring = max(0.0, motoring - DT)
                sheet = 0 if motoring or stop and left < 30 else 1
                far = path[min(len(path) - 1, index + 28)]
                wanted = bearing((self.x, self.y), far)
                if sheet and math.cos(wanted - into) > CLOSE - (0.03 if tack else 0.0):
                    def room(side):
                        way = into + side * math.atan2(REACHING, CLOSE)
                        count = 0
                        while count < 10 and self.water.open(*along((self.x, self.y), way, 4 * count + 6), 3.0):
                            count += 1
                        return count

                    sailed += self.v * DT
                    if not tack:
                        lean = 1.0 if wrap(wanted - into) > 0 else -1.0
                        tack, sailed = -lean if room(-lean) > room(lean) + 4 else lean, 0.0
                    elif sailed > SHORTEST and step % 4 == 0:
                        # Vira quando acaba a água, o bordo vai longo ou se afasta demasiado do caminho.
                        aside = math.dist(path[index], (self.x, self.y)) > 30 and \
                            wrap(bearing((self.x, self.y), path[index]) - into) * tack < 0
                        if room(tack) < 5 and room(-tack) > room(tack) or sailed > BOARD or aside:
                            tack, sailed = -tack, 0.0
                    if step % 10 == 0 and room(tack) < 3 and room(-tack) < 3:
                        motoring, sheet = 10.0, 0
                    else:
                        course, beating = into + tack * math.atan2(REACHING, CLOSE), 1
                else:
                    tack = 0.0
            error = wrap(course - self.yaw)
            if beating:
                bend = clamp(error * 0.4, -self.tight, self.tight)
            elif abs(error) > math.pi / 2:
                bend = math.copysign(self.tight, error)
            else:
                bend = clamp(2 * math.sin(error) / max(4.0, math.dist(target, (self.x, self.y))), -self.tight, self.tight)
            # Depressa não vira apertado: a aceleração lateral tem limite.
            most = min(self.tight, 5.0 / max(1.0, self.v * self.v))
            self.curve += clamp(clamp(bend, -most, most) - self.curve, -0.014, 0.014)
            wanted = max(0.8, min(limit[index], self.top / (1 + 1.4 * abs(error))))
            accel, brake = self.accel, self.brake
            if self.wind:
                self.trim += clamp(sheet - self.trim, -0.8 * DT, 0.8 * DT)
                if sheet:
                    blow = math.hypot(*self.wind)
                    sail = LIVELY * blow * polar(math.cos(self.yaw - into)) * self.trim
                    wanted = min(limit[index], max(1.2, sail))
                    accel, brake = min(accel, 0.22 * abs(wanted - self.v) + 0.05), min(brake, 0.1 * abs(wanted - self.v) + 0.05)
                    if limit[index] < self.v:
                        brake = self.brake
                else:
                    wanted = min(wanted, 2.5)
            # Com terra à proa, trava a tempo em vez de parar de repente.
            reach = self.v * self.v / (4 * self.brake) + 0.6 * self.v + 3
            if self.v > 1.2 and not self.water.open(*along((self.x, self.y), self.yaw + self.curve * reach / 2, reach), 0.5):
                wanted, brake = 1.2, 2 * self.brake
            self.v += clamp(wanted - self.v, -brake * DT, accel * DT)
            yaw = self.yaw + self.v * self.curve * DT
            x, y = along((self.x, self.y), (self.yaw + yaw) / 2, self.v * DT)
            if self.water.open(*along((x, y), yaw, 3.0), 0.5) and self.water.open(x, y, 1.0):
                self.x, self.y, self.yaw = x, y, yaw
            else:
                # Junto à margem perde a velocidade e roda até a proa voltar à água.
                motoring = 10.0
                self.yaw += clamp(wrap(bearing((self.x, self.y), target) - self.yaw), -0.5 * DT, 0.5 * DT)
                self.v = max(0.0, self.v - 5.0 * DT)
                x, y = along((self.x, self.y), self.yaw, self.v * DT)
                if self.water.open(x, y, 0.3):
                    self.x, self.y = x, y
                else:
                    self.v = 0.0
            yield self.state()
        while stop and self.v > 0:
            self.v = max(0.0, self.v - self.brake * DT)
            self.curve *= 0.95
            self.yaw += self.v * self.curve * DT
            x, y = along((self.x, self.y), self.yaw, self.v * DT)
            if not self.water.open(x, y):
                self.v = 0.0
            else:
                self.x, self.y = x, y
            yield self.state()

    def rest(self, seconds):
        self.v = self.curve = 0.0
        for _ in range(int(seconds / DT)):
            self.trim = max(0.0, self.trim - 0.8 * DT)
            yield self.state()


# calado de navegação, folga do planeamento, centro, cruzeiro, aceleração, travagem, curvatura, imersão
BOATS = {"roaz": (0.8, 8.0, 0.45, 14.0, 2.5, 2.2, 0.11, 0.42), "garajau": (1.8, 8.0, 0.10, 6.5, 0.8, 0.6, 0.13, 0.40)}


def swell(wind, time, x, y, room):
    """Ondulação do motor: cresce com o vento e desaparece junto à margem."""
    blow = math.hypot(*wind)
    high = 0.016 * min(9.0, blow) * room / 45.0
    u, v = (x * wind[0] + y * wind[1]) / blow, (x * wind[1] - y * wind[0]) / blow
    wave = lambda turns: math.sin(math.tau * turns)
    return high * (0.55 * wave(u / 17 - time / 3.3) + 0.30 * wave((u + 0.6 * v) / 9 - time / 2.4) + 0.15 * wave((u - 0.8 * v) / 5 - time / 1.8))


def boat(world, vehicle, scenario):
    depth, margin, centre, top, accel, brake, tight, sag = BOATS[vehicle]
    sail = vehicle == "garajau"
    points = preview.points(world)
    water = Water(world, depth)
    wind = [v / 1000 for v in world.meta["wind_mm_s"]]
    start = [v / 1000 for v in points["moor"][:2]]
    gates = [(x / 1000, y / 1000) for x, y in points["sea_gates"]]
    goals = gates if scenario == "circuit" else gates[0::2] if scenario == "free-drive" else [gates[2]]
    helm = Helm(water, start, math.radians(points["moor"][2] / 1000), top, accel, brake, tight, wind if sail else None)

    def voyage():
        """Estado, destino, caminho novo e se já chegou."""
        here, route = tuple(start), None
        if scenario == "free-drive":
            for state in helm.rest(PAUSE):
                yield state, tuple(start), None, False
        for i, goal in enumerate(goals):
            path = water.plan(here, goal, margin)
            route = path[::8] + path[-1:]
            stop = scenario != "circuit" or i == len(goals) - 1
            for state in helm.follow(path, stop):
                yield state, goal, route, False
                route = None
            here = (helm.x, helm.y)
            if scenario == "free-drive" and i < len(goals) - 1:
                for state in helm.rest(PAUSE):
                    yield state, goal, None, True
        for state in helm.rest(4.0):
            yield state, goals[-1], None, True

    roll = pitch = pace = 0.0
    bow = stern = level = 0.0
    room = open_ = 4.0
    travel = 0.0
    before = None
    for tick, ((x, y, yaw, v, curve, trim), goal, route, arrived) in enumerate(voyage()):
        time = tick * DT
        fore = ahead(yaw)
        if tick % 10 == 0:
            open_ = next((r for r in (45.0, 15.0) if water.open(x, y, r)), 4.0)
        room += (open_ - room) * DT / 1.5
        # Ondulação à proa e à popa dá o caimento; a meio dá o arfar.
        waves = (swell(wind, time, x + fore[0] * d, y + fore[1] * d, room) for d in (2.6, -2.6, 0.0))
        # O casco não acompanha a ondulação curta quando a cruza depressa.
        bow, stern, level = (old + (new - old) * DT / 0.25 for old, new in zip((bow, stern, level), waves))
        gain = (v - pace) / DT if tick else 0.0
        pace = v
        if sail:
            blow = math.hypot(*wind)
            side = (wind[0] * fore[1] - wind[1] * fore[0]) / blow
            lean = clamp(0.055 * blow * side * trim * (1 - 0.3 * v / top), -0.35, 0.35)
            nose, rise = 0.0, 0.0
        else:
            ratio = clamp((v / 18.0 - 0.15) / 0.55, 0.0, 1.0)
            lean = clamp(0.55 * v * v * curve / 9.81, -0.30, 0.30)
            nose = 0.10 * 4 * ratio * (1 - ratio) + 0.03 * ratio + 0.012 * max(0.0, gain)
            rise = 0.12 * ratio
        roll += (lean - roll) * DT / 0.8
        pitch += (nose - pitch) * DT / 0.5
        tipped = pitch + math.atan2(bow - stern, 5.2)
        q = attitude(yaw, tipped, roll)
        up = upward(q)
        origin = (x, y, water.level(x, y) + level + rise)
        place = [o + u * centre for o, u in zip(origin, up)]
        speed = [(a - b) / DT for a, b in zip(place, before)] if before else [0.0] * 3
        before = place
        turn = v * curve
        spin = 28.0 * clamp(v / top, 0.0, 1.0)
        travel += spin * DT
        frame = dict(tick=tick, place=milli(place), attitude=[round(c * 1e6) for c in q], velocity=milli(speed),
                     spin=[0, 0, round(-turn * 1000)], speed=round(v * 1000), curve=round(curve * 1000),
                     wheel=[round(spin * 1000)] * 4, travel=[round(travel * 1000)] * 4, stroke=[round(sag * 1000)] * 4, ground=15,
                     slip=0, grip=min(1000, round(1000 * abs(v * turn) / 6)), grade=0, cross=0, sand=0, mode="auto",
                     phase="arrived" if arrived else "cruise", cause="none", attempts=0, goal=milli(goal), traction_loss=False,
                     wind=milli(wind), trim=round(trim * 1000))
        if route:
            frame["route"] = [milli(p) for p in route]
        yield frame


# Repouso dos pés: direita e frente do centro. A ordem é a de legs.rs; os trípodes também.
REST = ((-2.15, 2.15), (2.15, 2.15), (-2.60, 0.0), (2.60, 0.0), (-2.15, -2.15), (2.15, -2.15))
TRIPODS = ((0, 3, 4), (1, 2, 5))
STRIDE = 8
CENTRE = 1.75


def walker(world, scenario):
    """Primeiro o percurso do corpo; depois os pés, que já sabem onde o corpo vai estar."""
    world.dry = world.walking = True
    route = preview.Route(world, scenario, DT)
    x, y = route.points[0]
    first = route.look[min(2, len(route.look) - 1)]
    yaw = bearing((x, y), first)
    v = turn = 0.0
    track, over = [], 0
    while len(track) < 17900 and over < 90:
        over += route.arrived
        stopped = route.stopped
        note = route.note({})
        track.append((x, y, yaw, v, turn, stopped, note))
        target = route.aim((x, y), 3.0)
        stopped = route.stopped
        error = wrap(bearing((x, y), target) - yaw)
        grade = abs(world.height(*along((x, y), yaw, 2.0)) - world.height(*along((x, y), yaw, -2.0))) / 4
        rate = 0.0 if stopped else clamp(1.2 * error, -0.6, 0.6)
        wanted = 0.0 if stopped or abs(error) > 1.0 else 2.2 / (1 + 0.7 * abs(error) + 1.2 * grade)
        if not stopped and (not route.left or route.hold):
            wanted = min(wanted, 0.5 + 0.6 * math.dist((x, y), route.goal))
        turn += clamp(rate - turn, -1.5 * DT, 1.5 * DT)
        v += clamp(wanted - v, -1.6 * DT, 1.0 * DT)
        middle = yaw + turn * DT / 2
        x, y = along((x, y), middle, v * DT)
        yaw += turn * DT

    def stance(k, leg):
        px, py = track[min(k, len(track) - 1)][:2]
        # Declive geral debaixo do corpo: os pés acompanham-no, mas não os degraus.
        slope = [clamp((world.height(px + a, py + b) - world.height(px - a, py - b)) / 6, -0.6, 0.6) for a, b in ((3, 0), (0, 3))]
        heading = track[min(k, len(track) - 1)][2]
        right, front = REST[leg]
        s, c = math.sin(heading), math.cos(heading)
        under = world.height(px, py)
        best = None
        # Ao lado de uma parede ou de um degrau, o pé chega-se ao corpo.
        for near in (1.0, 0.85, 0.7, 0.55, 0.4):
            r, f = right * near, front * near
            at = [round((px + r * c + f * s) * 1000) / 1000, round((py - r * s + f * c) * 1000) / 1000]
            found = (*at, world.height(*at))
            off = found[2] - under - (found[0] - px) * slope[0] - (found[1] - py) * slope[1]
            # Para baixo a perna chega ao limite mais cedo do que para cima.
            if -0.2 < off < 0.45:
                return found
            off = abs(off)
            if best is None or off < best[0]:
                best = off, found
        return best[1]

    feet = [stance(0, i) for i in range(6)]
    swings = {}
    pitch = roll = level = None
    before = None
    for tick, (x, y, yaw, v, turn, stopped, note) in enumerate(track):
        phase = tick % STRIDE
        if phase == 0:
            for leg, (_, landing) in swings.items():
                feet[leg] = landing
            # Cada pé pousa onde o repouso vai estar a meio do apoio que se segue.
            targets = {i: stance(tick + STRIDE * 3 // 2, i) for i in TRIPODS[tick // STRIDE % 2]}
            moving = any(math.dist(feet[i][:2], p[:2]) > 0.12 for i, p in targets.items())
            swings = {i: (feet[i], p) for i, p in targets.items()} if moving else {}
        tips, levels, ground = list(feet), [p[2] for p in feet], 63
        if phase:
            part = phase / STRIDE
            ease = part * part * (3 - 2 * part)
            for leg, (a, b) in swings.items():
                tip = [a[k] + (b[k] - a[k]) * ease for k in range(3)]
                levels[leg] = tip[2]
                # O pé sai e pousa devagar na vertical.
                tip[2] = max(tip[2] + (0.4 + 0.5 * abs(b[2] - a[2])) * (4 * part * (1 - part))**2, world.height(tip[0], tip[1]))
                tips[leg] = tip
                ground &= ~(1 << leg)
        now = [(levels[0] + levels[1] - levels[4] - levels[5]) / 8.6,
               (levels[1] + levels[3] + levels[5] - levels[0] - levels[2] - levels[4]) / 13.8, sum(levels) / 6]
        if level is None:
            pitch, roll, level = now
        pitch, roll, level = (old + (new - old) * DT / 0.2 for old, new in zip((pitch, roll, level), now))
        s, c = math.sin(yaw), math.cos(yaw)
        up = (-0.7 * (pitch * s + roll * c), -0.7 * (pitch * c - roll * s), 1.0)
        long = math.sqrt(sum(a * a for a in up))
        up = tuple(a / long for a in up)
        q = preview.upright(yaw, up)
        place = (x + up[0] * CENTRE, y + up[1] * CENTRE, level + up[2] * CENTRE)
        speed = [(a - b) / DT for a, b in zip(place, before)] if before else [0.0] * 3
        before = place
        yield dict(tick=tick, place=milli(place), attitude=[round(a * 1e6) for a in q], velocity=milli(speed),
                   spin=[0, 0, round(-turn * 1000)], speed=round(v * 1000), curve=round(clamp(turn / max(v, 0.6), -1, 1) * 1000),
                   wheel=[0] * 4, travel=[0] * 4, stroke=[50 if ground >> i & 1 else 0 for i in (0, 1, 4, 5)], ground=ground,
                   slip=0, grip=min(1000, round(1000 * math.hypot(pitch, roll) / 0.8)), grade=round(pitch * 1000),
                   cross=round(roll * 1000), sand=round(1000 * world.sand(x, y)), mode="auto",
                   phase="arrived" if stopped else "cruise", cause="none", attempts=0, traction_loss=False,
                   feet=[milli(p) for p in tips], **note)


def autorotation(world):
    """Libelinha sem motor: desce com o rotor a girar, arredonda e pousa devagar."""
    spot = world.meta["sites"][0]
    site = preview.level_site(world, "libelinha", (spot["x"] / 1000, spot["y"] / 1000))
    g = world.meta["gravity_mm_s2"] / 1000
    reach = preview.CRAFTS["libelinha"][3] + preview.CRAFTS["libelinha"][2]
    # Altura sobre o pouso: queda até à descida estável, descida, arredondamento e assentar.
    heights, sinks, high, sink = [], [], 230.0, 0.0
    while high > 0:
        brake = math.sqrt(2 * 2.8 * max(0.0, high - 0.4)) + 0.7
        sink = min(8.7, sink + 5.0 * DT, brake)
        heights.append(high)
        sinks.append(sink)
        high -= sink * DT
    heights.append(0.0)
    sinks.append(sink)
    count = len(heights)
    paces = [19.0 * preview.smooth((count - 1 - i) * DT / 10.0) for i in range(count)]
    left, total = [0.0] * count, 0.0
    for i in range(count - 1, -1, -1):
        left[i] = total
        total += paces[i] * DT

    def blocked(way):
        """Quanto o relevo ultrapassa a descida, vindo de `way`."""
        worst = 0.0
        for i in range(0, count - 60, 10):
            p = along(site, way, -left[i])
            if max(map(abs, p)) > world.meta["limit_mm"] / 1000:
                return 1e9
            worst = max(worst, world.height(*p) + 12 - (world.height(*site) + heights[i]))
        return worst

    way = min((k * math.tau / 16 for k in range(16)), key=blocked)
    stand = preview.Stand(world, "libelinha", site, way)

    def position(t):
        i = clamp(t / DT, 0.0, count - 1)
        a, part = int(i), i - int(i)
        b = min(count - 1, a + 1)
        far = left[a] + (left[b] - left[a]) * part
        return (*along(site, way, -far), stand.mean + reach + heights[a] + (heights[b] - heights[a]) * part)

    length = (count - 1) * DT
    before = tuple(2 * a - b for a, b in zip(position(0.0), position(DT)))
    rotor, peak = 1.0, [0.0] * 4
    for tick in range(count - 1 + 160):
        t = tick * DT
        after = t - length
        feet, strokes = ["air"] * 4, [0.0] * 4
        if after < 0:
            at = position(t)
            p, n = position(t - DT), position(t + DT)
            push = [(p[i] + n[i] - 2 * at[i]) / DT**2 if 0 < tick < count - 2 else 0.0 for i in range(3)]
            k = preview.smooth(heights[min(tick, count - 1)] / 6)
            lean = (clamp(push[0], -4, 4) * k, clamp(push[1], -4, 4) * k, g + clamp(push[2], -3, 3) + 6)
            phase = "final" if heights[tick] < 45 else "transit"
            # A rotação desce um pouco no início, estabiliza e gasta-se no arredondamento.
            flare = preview.smooth(1 - heights[tick] / 14)
            rotor = (0.94 + 0.06 * math.exp(-t / 1.2)) * (1 - flare) + 0.70 * flare + 0.02 * math.sin(0.8 * t) * (1 - flare)
        else:
            at, lean, strokes = stand.pose(after, g)
            feet, phase = ["ground"] * 4, "landed" if after > 1.2 else "final"
            rotor = 0.70 - 0.3 * preview.smooth(after / 5)
            peak = [max(a, b) for a, b in zip(peak, strokes)]
        q = preview.upright(way, lean)
        speed = [(a - b) / DT for a, b in zip(at, before)]
        before = at
        tips = [preview.turned(q, (a, b, -reach)) for a, b in stand.body]
        height = min(at[2] + p[2] - world.height(at[0] + p[0], at[1] + p[1]) for p in tips)
        down = phase == "landed"
        yield dict(tick=tick, place=milli(at), attitude=[round(v * 1e6) for v in q], velocity=milli(speed), spin=[0, 0, 0],
                   throttle=0, gimbal=[0, 0], fuel=600, legs=1000, stroke=milli(strokes), feet=feet, height=max(0, round(height * 1000)),
                   mode="auto", phase=phase, cause="failure", goal=milli(site), site=milli(site), slope=round(stand.slope * 1000),
                   margin=round(stand.margin * 1000) if after >= 0 else -1, touch=[700, 100] if after >= 0 else [0, 0], wind=[0, 0],
                   verdict="accepted", pending=not down, need=0, tilt=round(rotor * 1000), peak=milli(peak),
                   lean=25 if after >= 0 else 0, failure=True)


# Hidroavião. Distâncias da água e do ar em metros, velocidades em m/s; as do motor onde as há.
RADIUS, LANE, FINAL, STOPPED, TOUCH = 250.0, 13.0, 420.0, 330.0, 40.0
CLIMB, SLOPE, GLIDE, CLEAR, HIGH = 0.11, 0.11, 0.075, 27.0, 230.0
CRUISE, APPROACH, LIFT, FLOATS = 38.0, 31.0, 28.0, 1.9
TURNS = ((1, 1), (-1, -1), (1, -1), (-1, 1))


def dubins(a, way, b, end, first, last, step=4.0, radius=RADIUS):
    """Curva, reta e curva entre duas poses, como em sky.rs. `None` se esses lados não servirem."""
    def centre(at, heading, side):
        return at[0] + math.cos(heading) * side * radius, at[1] - math.sin(heading) * side * radius

    one, two = centre(a, way, first), centre(b, end, last)
    gap, long = bearing(one, two), math.dist(one, two)
    if long < 1:
        return None
    if first != last:
        if long <= 2 * radius:
            return None
        gap += first * math.asin(2 * radius / long)

    def arc(middle, from_, to, side):
        turn = ((to - from_) * side) % math.tau
        if turn > math.tau - 0.02:
            turn = 0.0
        count = max(1, int(turn * radius / step))
        return [(middle[0] - math.cos(from_ + side * turn * i / count) * side * radius,
                 middle[1] + math.sin(from_ + side * turn * i / count) * side * radius) for i in range(count + 1)]

    head, tail = arc(one, way, gap, first), arc(two, gap, end, last)
    out, back = head[-1], tail[0]
    far = math.dist(out, back)
    if far > 1 and abs(wrap(bearing(out, back) - gap)) > 0.1:
        return None
    count = max(1, int(far / step))
    middle = [(out[0] + (back[0] - out[0]) * i / count, out[1] + (back[1] - out[1]) * i / count) for i in range(1, count)]
    return head + middle + tail


class Seaplane:
    def __init__(self, world, powered):
        self.world, self.powered = world, powered
        self.water = Water(world, 0.7)
        self.wind = [v / 1000 for v in world.meta["wind_mm_s"]]
        upwind = math.atan2(-self.wind[0], -self.wind[1])
        self.headings = [k * math.tau / 16 for k in range(16)] + [upwind]

    def against(self, way):
        """Quanto o vento pesa contra uma corrida: nada de frente, muito pelas costas."""
        fore = ahead(way)
        tail = fore[0] * self.wind[0] + fore[1] * self.wind[1]
        return 30 * tail + 12 * abs(fore[0] * self.wind[1] - fore[1] * self.wind[0])

    def lane(self, at, way, long):
        return all(self.water.open(*along(at, way, 20 * i), LANE) for i in range(int(long / 20) + 1))

    def departures(self, here):
        found = []
        for ring in range(9):
            for k in range(12 if ring else 1):
                at = along(here, k * math.tau / 12, 55 * ring)
                if not self.water.open(*at, LANE + 4):
                    continue
                found += [(55 * ring + self.against(way), at, way) for way in self.headings if self.lane(at, way, 440)]
            if len(found) > 40:
                break
        return sorted(found)[:6]

    def landings(self, goal):
        """Corridas de amaragem que param junto a `goal`: custo, início e rumo."""
        found = []
        for ring in range(8):
            for k in range(12 if ring else 1):
                stop = along(goal, k * math.tau / 12, 65 * ring)
                if not self.water.open(*stop, LANE):
                    continue
                for way in self.headings:
                    at = along(stop, way, -STOPPED)
                    if self.lane(at, way, 400):
                        found.append((4 * 65 * ring + self.against(way), at, way))
            if len(found) > 30:
                break
        return sorted(found)[:12]

    def clear(self, path, altitude):
        """Sobre terra, a altura fica pelo menos `CLEAR` metros acima do relevo, também dos lados."""
        far, total = 0.0, sum(math.dist(a, b) for a, b in zip(path, path[1:]))
        # O motor deixa voar até 1250 m do centro.
        edge = self.world.meta["limit_mm"] / 1000 + 500
        for i in range(1, len(path)):
            far += math.dist(path[i - 1], path[i])
            if i % 3 and i != len(path) - 1:
                continue
            p, way = path[i], bearing(path[i - 1], path[i])
            if max(map(abs, p)) > edge:
                return False
            ground = max(self.world.height(*q) for q in (p, along(p, way + math.pi / 2, 14), along(p, way - math.pi / 2, 14)))
            if ground > 0 and altitude(far, total - far) < ground + CLEAR:
                return False
        return True

    @staticmethod
    def final(d):
        """Altura na reta final a `d` metros do toque: acaba com a descida nula."""
        return GLIDE * (math.hypot(d, 60) - 60)

    def profile(self, cruise):
        short = self.final(FINAL + TOUCH)
        return lambda s, d: min(CLIMB * s, cruise, self.final(d) if d < FINAL + TOUCH else short + SLOPE * (d - FINAL - TOUCH))

    def choose(self, starts, runs):
        """O melhor par de corridas e curvas que passa o relevo: caminho no ar, altura, saída e chegada."""
        options = []
        for cost, at, way in starts:
            lift = along(at, way, 300)
            for land, run, final in runs:
                for first, last in TURNS:
                    path = dubins(lift, way, along(run, final, -FINAL), final, first, last)
                    if path is None:
                        continue
                    path += resample([path[-1], along(run, final, TOUCH)], 4.0)[1:]
                    total = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
                    # Um voo curto demais não chega à altura de cruzeiro.
                    options.append((total + 3 * max(0, 1500 - total) + cost + 3 * land, len(options), path, (at, way), (run, final), (first, last)))
        options.sort()
        for cruise in (90.0, 120.0, 180.0, 260.0):
            for option in options:
                if self.clear(option[2], self.profile(cruise)):
                    return option[2], self.profile(cruise), option[3], option[4], option[5]
        raise ValueError("Sem percurso para o hidroavião.")

    def glide(self, moor):
        """Chegada do ar a 230 m, longe do ancoradouro, para amarar junto dele."""
        short = self.final(FINAL + TOUCH)
        options = []
        for cost, run, final in self.landings(moor):
            into = along(run, final, -FINAL)
            for r in (480.0, 600.0):
                for k in range(16):
                    at = along((0.0, 0.0), k * math.tau / 16, r)
                    if math.dist(at, moor) < 420:
                        continue
                    for turn in (-0.6, 0.0, 0.6):
                        way = bearing(at, into) + turn
                        for first, last in TURNS:
                            path = dubins(at, way, into, final, first, last)
                            if path is None:
                                continue
                            path += resample([path[-1], along(run, final, TOUCH)], 4.0)[1:]
                            total = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
                            if 1400 < total < 2800:
                                options.append((abs(total - 1900) + 3 * cost, len(options), path, (run, final), total))
        for _, _, path, run, total in sorted(options):
            altitude = lambda s, d, total=total: self.final(d) if d < FINAL + TOUCH else \
                short + (HIGH - short) * (d - FINAL - TOUCH) / (total - FINAL - TOUCH)
            if self.clear(path, altitude):
                return path, altitude, run
        raise ValueError("Sem planeio para o hidroavião.")

    # Cada amostra: x, y, altura da linha de água, fase, motor, flapes, caimento, no ar.
    def taxi(self, place, yaw, goal):
        """Navega até `goal`. Devolve as amostras e a pose final."""
        helm = Helm(self.water, place, yaw, 6.0, 0.9, 0.9, 0.07)
        rows = [(x, y, 0.0, "taxi", 0.22, 0.0, 0.0, False) for x, y, *_ in helm.follow(self.water.plan(place, goal, 14.0), True)]
        return rows, (helm.x, helm.y), helm.yaw

    def align(self, place, yaw, way):
        """Devagar, com os lemes de água, até apontar à corrida. Devolve também a velocidade com que acaba."""
        rows, v = [], 0.0
        while abs(wrap(way - yaw)) > 1e-3:
            v = min(1.6, v + 0.6 * DT)
            yaw += clamp(wrap(way - yaw), -0.2 * v * DT, 0.2 * v * DT)
            next_ = along(place, yaw, v * DT)
            if self.water.open(*next_, 4.0):
                place = next_
            rows.append((*place, 0.0, "taxi", 0.2, 0.0, 0.0, False))
        return rows, place, v

    def takeoff(self, place, way, v):
        fore = ahead(way)
        fast = LIFT + fore[0] * self.wind[0] + fore[1] * self.wind[1]
        rows, far = [], 0.0
        while v < fast:
            v = min(fast, v + 1.35 * DT)
            far += v * DT
            nose = 0.05 * preview.smooth(v / 8) + 0.09 * preview.smooth((v / fast - 0.75) / 0.25)
            rows.append((*along(place, way, far), 0.0, "ascent", 1.0, 0.5, nose, False))
        return rows, along(place, way, far)

    def fly(self, path, altitude, engine, climbing):
        """Percorre o caminho no ar à velocidade sobre o solo que o vento deixa."""
        far = [0.0]
        for a, b in zip(path, path[1:]):
            far.append(far[-1] + math.dist(a, b))
        total, rows, s, k = far[-1], [], 0.0, 0
        cruise = max(altitude(far[i], total - far[i]) for i in range(len(far)))
        while s < total - 0.5:
            while k < len(path) - 2 and far[k + 1] < s:
                k += 1
            a, b = path[k], path[k + 1]
            part = clamp((s - far[k]) / max(1e-6, far[k + 1] - far[k]), 0.0, 1.0)
            d = total - s
            if not engine:
                air = APPROACH - 2 * preview.smooth(1 - d / 250)
            else:
                air = LIFT + (CRUISE - LIFT) * preview.smooth(s / 450) if climbing else CRUISE
                air += (APPROACH - air) * preview.smooth((750 - d) / 350)
                air -= 2 * preview.smooth(1 - d / 250)
            way = bearing(a, b)
            ground = air + math.sin(way) * self.wind[0] + math.cos(way) * self.wind[1]
            h = altitude(s, d)
            if d < FINAL + TOUCH:
                phase, throttle, flaps = "final", 0.08 + 0.3 * preview.smooth((d - TOUCH) / 150), 1.0
            elif climbing and h < 0.9 * cruise and s < total / 2:
                phase, throttle, flaps = "ascent", 0.9, 0.5
            else:
                phase, throttle, flaps = "transit", 0.55, 0.35
            rows.append((a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part, h, phase, throttle if engine else 0.0,
                         flaps, 0.04 + 0.06 * preview.smooth((CRUISE - air) / 9), True))
            s += ground * DT
        return rows

    def rollout(self, run, way):
        """Do toque à paragem, no fim da corrida."""
        fore = ahead(way)
        fast = APPROACH - 2 + fore[0] * self.wind[0] + fore[1] * self.wind[1]
        long = STOPPED - TOUCH
        brake = fast * fast / (2 * long)
        rows, t = [], 0.0
        while t < fast / brake:
            t = min(fast / brake, t + DT)
            v = fast - brake * t
            rows.append((*along(run, way, TOUCH + fast * t - brake * t * t / 2), 0.0, "taxi", 0.0,
                         preview.smooth(v / 10), 0.09 * preview.smooth((v - 4) / 16), False))
        return rows, along(run, way, STOPPED)


def plane(world, scenario):
    powered = scenario != "no-engine"
    craft = Seaplane(world, powered)
    points = preview.points(world)
    moor = tuple(v / 1000 for v in points["moor"][:2])
    heading = math.radians(points["moor"][2] / 1000)
    survey = [(x / 1000, y / 1000) for x, y in points["sea_survey"]]
    if scenario == "hop":
        gates = [(x / 1000, y / 1000) for x, y in points["sea_gates"]]
        goals = [next((g for g in gates if math.dist(g, moor) > 380), gates[-1])]
    else:
        goals = survey if scenario == "survey" else survey[:2] if scenario == "free" else [moor]
    place = moor
    tick, previous = 0, None

    def parked(at, seconds, goal, site, pending):
        row = (*at, 0.0, "landed", 0.0, 0.0, 0.0, False)
        return [row] * int(seconds / DT), goal, site, pending

    def stages():
        """Troços seguidos: amostras, destino, onde acaba e se ainda há viagem."""
        nonlocal place, heading
        if scenario == "free":
            yield parked(moor, PAUSE, moor, moor, False)
        for i, goal in enumerate(goals):
            if scenario in ("descent", "no-engine"):
                path, altitude, (run, way) = craft.glide(moor)
                rows = craft.fly(path, altitude, powered, False)
            else:
                starts, runs = craft.departures(place), craft.landings(goal)
                _, _, (at, way), (run, final), turns = craft.choose(starts, runs)
                rows, place, heading = craft.taxi(place, heading, at)
                more, place, pace = craft.align(place, heading, way)
                rows += more
                more, lifted = craft.takeoff(place, way, pace)
                rows += more
                # O caminho no ar parte de onde a corrida de facto acabou.
                for side in (turns, *TURNS):
                    path = dubins(lifted, way, along(run, final, -FINAL), final, *side)
                    if path:
                        path += resample([path[-1], along(run, final, TOUCH)], 4.0)[1:]
                        altitude = next((a for a in map(craft.profile, (90.0, 120.0, 180.0, 260.0)) if craft.clear(path, a)), None)
                        if altitude:
                            break
                rows += craft.fly(path, altitude, True, True)
                way = final
            more, place = craft.rollout(run, way)
            rows += more
            heading = way
            if powered and math.dist(place, goal) > 40:
                more, place, heading = craft.taxi(place, heading, goal)
                rows += more
            yield rows, goal, place, True
            yield parked(place, PAUSE if i < len(goals) - 1 else 6.0, goal, place, False)

    fuel, touch = 1.0, [0, 0]
    for rows, goal, site, pending in stages():
        xs, ys, hs = (smoothed(smoothed([r[k] for r in rows], 12), 12) for k in (0, 1, 2))
        throttle, flaps, nose = (smoothed([r[k] for r in rows], 16) for k in (4, 5, 6))
        yaws, rates, banks, pitches = [], [], [], []
        yaw = previous[0] if previous else heading if not pending else None
        for i in range(len(rows)):
            a, b = max(0, i - 1), i if i else min(1, len(rows) - 1)
            dx, dy, dh = xs[b] - xs[a], ys[b] - ys[a], hs[b] - hs[a]
            flat = math.hypot(dx, dy)
            now = math.atan2(dx, dy) if flat > 0.004 else yaw if yaw is not None else heading
            rate = wrap(now - yaw) / DT if yaw is not None and i else 0.0
            yaw = now
            yaws.append(yaw)
            rates.append(rate)
            air = preview.smooth(hs[i] / 3)
            banks.append(air * clamp(math.atan(flat / DT * rate / 9.81), -0.6, 0.6))
            pitches.append(nose[i] + (math.atan2(dh, flat) if flat > 0.2 else 0.0))
        if rows[0][7]:
            banks[0], pitches[0], rates[0] = banks[1], pitches[1], rates[1]
        banks, pitches = smoothed(banks, 10), smoothed(pitches, 10)
        for i, row in enumerate(rows):
            phase, h = row[3], hs[i]
            q = attitude(yaws[i], pitches[i], banks[i])
            up = upward(q)
            at = [o + u * FLOATS for o, u in zip((xs[i], ys[i], h), up)]
            last = previous[1] if previous else None
            if last is None and row[7]:
                # Já vinha em voo: a primeira amostra só dá a velocidade ao primeiro passo.
                previous = (yaws[i], at, False, 0.0)
                continue
            speed = [(a - b) / DT for a, b in zip(at, last)] if last else [0.0] * 3
            wet = [max(0.0, 0.32 - h - y * math.sin(pitches[i]) + x * math.sin(banks[i])) if h < 0.3 else 0.0
                   for x, y in ((-1.45, 2.2), (1.45, 2.2), (-1.45, -2.2), (1.45, -2.2))]
            floating = h < 0.3
            if previous and floating and not previous[2]:
                touch = [round(1000 * max(0.0, -previous[3])), round(1000 * math.hypot(speed[0], speed[1]))]
            roll_rate = (banks[i] - banks[i - 1]) / DT if i else 0.0
            pitch_rate = (pitches[i] - pitches[i - 1]) / DT if i else 0.0
            fuel = max(0.0, fuel - throttle[i] * DT / 1500)
            ground = world.height(xs[i], ys[i])
            yield dict(tick=tick, place=milli(at), attitude=[round(v * 1e6) for v in q], velocity=milli(speed),
                       spin=milli((pitch_rate, roll_rate, -rates[i])), throttle=round(1000 * clamp(throttle[i], 0, 1)),
                       gimbal=[round(1000 * clamp(v, -1, 1)) for v in (roll_rate / 0.9, pitch_rate / 0.45)],
                       fuel=round(1000 * fuel), legs=1000, stroke=milli(wet), feet=["ground" if d > 0 else "air" for d in wet],
                       height=max(0, round(1000 * (h - max(0.0, ground)))), mode="auto", phase=phase,
                       cause="none" if powered else "failure", goal=milli(goal), site=milli(site if phase == "landed" or not powered else goal),
                       slope=0, margin=1000 if phase == "landed" else -1, touch=touch, failure=not powered, wind=milli(craft.wind),
                       verdict="none" if scenario == "free" and tick < PAUSE / DT else "accepted",
                       pending=pending and phase != "landed", need=0, tilt=round(1000 * clamp(flaps[i], 0, 1)))
            previous = (yaws[i], at, floating, speed[2])
            tick += 1


# Avião de mato. Velocidades em m/s; o nariz em repouso e as rodas vêm de src/bin/vv_horizon/bush.rs.
TAKE, ALIGHT, FAST, TURN = 18.0, 20.0, 36.0, 90.0
REST_NOSE, RUN, TOUCHDOWN, ROLLED = math.radians(11.98), 140.0, 12.0, 105.0


class Field:
    """Faixas de terra lisas e secas para o avião de mato e os caminhos no ar entre elas."""

    def __init__(self, world):
        self.world = world
        self.wind = [v / 1000 for v in world.meta["wind_mm_s"]]
        self.edge = world.meta["limit_mm"] / 1000 - 10
        upwind = math.atan2(-self.wind[0], -self.wind[1])
        self.headings = [k * math.tau / 16 for k in range(16)] + [upwind]
        self.stones = set()
        for x, y, radius, *_ in world.stones:
            x, y, keep = x / 1000, y / 1000, radius / 1000 + 6.0
            if radius > 250:
                n = int(keep / 3) + 1
                self.stones |= {(i, j) for i in range(round(x / 3) - n, round(x / 3) + n + 1)
                                for j in range(round(y / 3) - n, round(y / 3) + n + 1) if math.dist((3 * i, 3 * j), (x, y)) < keep}

    def clear(self, at, way, slope):
        last, side = None, way + math.pi / 2
        for i in range(int(RUN / 6) + 1):
            c = along(at, way, 6 * i)
            if max(map(abs, c)) > self.edge or (round(c[0] / 3), round(c[1] / 3)) in self.stones or self.world.wet(*c, 7.0):
                return False
            h = self.world.height(*c)
            left, right = (self.world.height(*along(c, side, s * 6)) for s in (-1, 1))
            if abs(left - right) > slope * 12 or last is not None and abs(h - last) > slope * 6:
                return False
            last = h
        return True

    def runs(self, near, back=0.0, most=8):
        """Faixas que passam por `near` a `back` metros do início, da mais próxima e menos ventosa."""
        for slope in (0.07, 0.12, 0.20):
            found = []
            for ring in range(12):
                for k in range(12 if ring else 1):
                    spot = along(near, k * math.tau / 12, 25 * ring)
                    for way in self.headings:
                        at = along(spot, way, -back)
                        if self.clear(at, way, slope):
                            fore = ahead(way)
                            tail = fore[0] * self.wind[0] + fore[1] * self.wind[1]
                            found.append((25 * ring + 8 * tail, len(found), at, way))
                if len(found) > most:
                    break
            if found:
                return [(at, way) for _, _, at, way in sorted(found)[:most]]
        raise ValueError("Sem faixa para o avião de mato.")

    def profile(self, path, low, high, cruise, gliding, steep=1.0, spare=9.0):
        """Altura absoluta ao longo do caminho, ou `None` se raspar no relevo."""
        far = [0.0]
        for a, b in zip(path, path[1:]):
            far.append(far[-1] + math.dist(a, b))
        total = far[-1]

        def altitude(s):
            d = total - s
            down = high + (0.11 if gliding else 0.09) * steep * d * preview.smooth(d / 60)
            up = cruise if gliding else min(cruise, low + 0.14 * steep * s)
            return min(down, up)

        for p, s in zip(path, far):
            if 90 < s < total - 140 and altitude(s) < self.world.height(*p) + spare:
                return None
        return altitude, far

    def route(self, lift, way, runs):
        """Do fim da descolagem até ao toque numa das faixas."""
        low = self.world.height(*lift)
        options = []
        for run, final in runs:
            touch = along(run, final, TOUCHDOWN)
            for first, last in TURNS:
                path = dubins(along(lift, way, 40), way, along(run, final, -220), final, first, last, radius=TURN)
                if path:
                    path = [lift, *path, *resample([path[-1], touch], 4.0)[1:]]
                    options.append((sum(math.dist(a, b) for a, b in zip(path, path[1:])), len(options), path, run, final, touch))
        # Em vales apertados aceita subir e descer mais depressa e passar mais perto do relevo.
        for steep, spare in ((1.0, 9.0), (1.7, 4.0), (2.8, 3.0)):
            for cruise in (45.0, 70.0, 110.0, 180.0):
                for _, _, path, run, final, touch in sorted(options):
                    high = self.world.height(*touch)
                    found = self.profile(path, low, high, max(low, high) + cruise, False, steep, spare)
                    if found:
                        return path, *found, run, final
        raise ValueError("Sem percurso para o avião de mato.")

    def glide(self, runs):
        """Chegada do ar, a cerca de 90 m de altura."""
        options = []
        for run, final in runs:
            touch = along(run, final, TOUCHDOWN)
            into = along(run, final, -220)
            for r in (350.0, 500.0, 250.0):
                for k in range(16):
                    at = along((0.0, 0.0), k * math.tau / 16, r)
                    for first, last in TURNS:
                        path = dubins(at, bearing(at, into), into, final, first, last, radius=TURN)
                        if path:
                            path += resample([path[-1], touch], 4.0)[1:]
                            total = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
                            options.append((abs(total - 900), len(options), path, run, final, touch))
        for top in (80.0, 120.0, 190.0):
            for _, _, path, run, final, touch in sorted(options):
                high = self.world.height(*touch)
                found = self.profile(path, high, high, high + top, True)
                if found:
                    return path, *found, run, final
        raise ValueError("Sem planeio para o avião de mato.")

    # Cada amostra: x, y, altitude das rodas (ou `None` no solo), fase, motor, flapes, cauda no chão, rumo.
    def taxi(self, place, yaw, goal):
        """Rola até `goal`, rodando no lugar quando o caminho começa de lado."""
        self.world.dry = True
        points = resample(self.world.path(place, goal), 1.0)
        rows, first = [], bearing(place, points[min(6, len(points) - 1)])
        while abs(wrap(first - yaw)) > 0.02:
            yaw += clamp(wrap(first - yaw), -0.7 * DT, 0.7 * DT)
            rows.append((*place, None, "taxi", 0.25, 0.0, 1.0, yaw))
        far = [0.0]
        for a, b in zip(points, points[1:]):
            far.append(far[-1] + math.dist(a, b))
        s, v, k = 0.0, 0.0, 0
        while s < far[-1] - 0.05:
            while k < len(points) - 2 and far[k + 1] < s:
                k += 1
            part = clamp((s - far[k]) / max(1e-6, far[k + 1] - far[k]), 0.0, 1.0)
            at = tuple(points[k][i] + (points[k + 1][i] - points[k][i]) * part for i in (0, 1))
            yaw += clamp(wrap(bearing(points[k], points[min(k + 4, len(points) - 1)]) - yaw), -1.2 * DT, 1.2 * DT)
            v = min(v + 1.0 * DT, 5.0, 0.6 + math.sqrt(1.6 * (far[-1] - s)))
            s += v * DT
            rows.append((*at, None, "taxi", 0.25, 0.0, 1.0, yaw))
        return rows, goal, yaw

    def turn(self, place, yaw, way):
        rows = []
        while abs(wrap(way - yaw)) > 0.005:
            yaw += clamp(wrap(way - yaw), -0.7 * DT, 0.7 * DT)
            rows.append((*place, None, "taxi", 0.3, 0.5, 1.0, yaw))
        return rows

    def takeoff(self, at, way):
        rows, v, s = [], 0.0, 0.0
        while v < TAKE:
            v = min(TAKE, v + 2.4 * DT)
            s += v * DT
            rows.append((*along(at, way, s), None, "ascent", 1.0, 0.5, 1.0 - preview.smooth((v - 6) / 6), way))
        return rows, along(at, way, s)

    def fly(self, path, altitude, far, engine, climbing):
        total, rows, s, k = far[-1], [], 0.0, 0
        while s < total - 0.3:
            while k < len(path) - 2 and far[k + 1] < s:
                k += 1
            a, b = path[k], path[k + 1]
            part = clamp((s - far[k]) / max(1e-6, far[k + 1] - far[k]), 0.0, 1.0)
            d = total - s
            air = TAKE + (FAST - TAKE) * preview.smooth(s / 250) if climbing else FAST
            air += (ALIGHT - air) * preview.smooth((380 - d) / 220)
            if not engine:
                air = min(air, 24.0)
            way = bearing(a, b)
            if d < 230:
                phase, throttle, flaps = "final", 0.1 + 0.3 * preview.smooth((d - 40) / 90), 1.0
            elif climbing and s < 320:
                phase, throttle, flaps = "ascent", 0.95, 0.45
            else:
                phase, throttle, flaps = "transit", 0.6, 0.0
            rows.append((a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part, altitude(s), phase,
                         throttle if engine else 0.0, flaps, preview.smooth(1 - d / 25), None))
            s += max(8.0, air + math.sin(way) * self.wind[0] + math.cos(way) * self.wind[1]) * DT
        return rows

    def rollout(self, run, way):
        rows, t, long = [], 0.0, ROLLED - TOUCHDOWN
        brake = ALIGHT * ALIGHT / (2 * long)
        while t < ALIGHT / brake:
            t = min(ALIGHT / brake, t + DT)
            v = ALIGHT - brake * t
            rows.append((*along(run, way, TOUCHDOWN + ALIGHT * t - brake * t * t / 2), None, "taxi", 0.0,
                         preview.smooth(v / 8), preview.smooth((11 - v) / 7), way))
        return rows, along(run, way, ROLLED)


def bush(world, scenario):
    powered, field = scenario != "no-engine", Field(world)
    start = tuple(v / 1000 for v in world.meta["start"][:2])
    park, heading = field.runs(start)[0]
    survey = preview.targets(world, "survey")
    far = max(survey, key=lambda p: math.dist(p, start))
    goals = [far] if scenario == "hop" else survey[:3] if scenario == "survey" else survey[:2] if scenario == "free" else [park]
    place = park

    def parked(at, yaw, seconds, goal, site):
        return [(*at, None, "landed", 0.0, 0.0, 1.0, yaw)] * int(seconds / DT), goal, site, False

    def stages():
        nonlocal place, heading
        if scenario == "free":
            yield parked(park, heading, PAUSE, park, park)
        for i, goal in enumerate(goals):
            rows, end = [], tuple(goal)
            if scenario in ("descent", "no-engine"):
                path, altitude, marks, run, way = field.glide(field.runs(park, ROLLED))
                rows = field.fly(path, altitude, marks, powered, False)
            else:
                # Muitas chegadas possíveis: num vale, só alguns rumos deixam descer.
                arrivals = field.runs(end, ROLLED, 48)
                for at, way in field.runs(place):
                    try:
                        more, lifted = field.takeoff(at, way)
                        path, altitude, marks, run, final = field.route(lifted, way, arrivals)
                        break
                    except ValueError:
                        continue
                else:
                    raise ValueError("Sem descolagem para o avião de mato.")
                rows, place, heading = field.taxi(place, heading, at)
                rows += field.turn(place, heading, way)
                rows += more + field.fly(path, altitude, marks, True, True)
                way = final
            more, place = field.rollout(run, way)
            rows += more
            heading = way
            if powered and math.dist(place, end) > 4:
                more, place, heading = field.taxi(place, heading, end)
                rows += more
            yield rows, end if powered else place, place, True
            yield parked(place, heading, PAUSE if i < len(goals) - 1 else 6.0, end if powered else place, place)

    fuel, touch, previous, tick = 1.0, [0, 0], None, 0
    for rows, goal, site, pending in stages():
        xs, ys = (smoothed(smoothed([r[k] for r in rows], 6), 6) for k in (0, 1))
        grounds = [world.height(x, y) for x, y in zip(xs, ys)]
        hs = [max(0.0, r[2] - g) if r[2] is not None else 0.0 for r, g in zip(rows, grounds)]
        zs = smoothed([g + h for g, h in zip(grounds, hs)], 10)
        hs = [max(0.0, z - g) if r[2] is not None else 0.0 for r, z, g in zip(rows, zs, grounds)]
        throttle, flaps, tail = (smoothed([r[k] for r in rows], 10) for k in (4, 5, 6))
        yaws, rates, banks, pitches = [], [], [], []
        yaw = previous[0] if previous else None
        for i, row in enumerate(rows):
            a, b = max(0, i - 1), i if i else min(1, len(rows) - 1)
            dx, dy = xs[b] - xs[a], ys[b] - ys[a]
            flat = math.hypot(dx, dy)
            now = row[7] if row[7] is not None else math.atan2(dx, dy) if flat > 0.004 else yaw if yaw is not None else heading
            rate = wrap(now - yaw) / DT if yaw is not None and i else 0.0
            yaw = now
            yaws.append(yaw)
            rates.append(clamp(rate, -1.0, 1.0))
            air = preview.smooth(hs[i] / 4)
            banks.append(air * clamp(math.atan(flat / DT * rate / 9.81), -0.55, 0.55))
            f, l = along((xs[i], ys[i]), yaw, 2.0), along((xs[i], ys[i]), yaw + math.pi / 2, 1.05)
            r = along((xs[i], ys[i]), yaw - math.pi / 2, 1.05)
            slope = math.atan2(world.height(*f) - grounds[i], 2.0)
            cross = math.atan2(world.height(*r) - world.height(*l), 2.1)
            climb = math.atan2(zs[b] - zs[a], flat) if flat > 0.2 else 0.0
            pitches.append((1 - air) * (slope + REST_NOSE * tail[i]) + air * (climb + 0.05 + REST_NOSE * 0.6 * tail[i]))
            banks[-1] += (1 - air) * cross
        banks, pitches = smoothed(banks, 8), smoothed(pitches, 8)
        for i, row in enumerate(rows):
            h, phase = hs[i], row[3]
            q = attitude(yaws[i], pitches[i], banks[i])
            up = upward(q)
            down = h < 0.06
            # Rotação sobre as rodas principais, 0,35 m à frente da origem, e amortecedores comprimidos.
            nose = REST_NOSE * tail[i]
            lift = -(0.35 * math.sin(nose) + 0.38 * (math.cos(nose) - 1)) - (0.08 if down else 0.0)
            base = (xs[i], ys[i], grounds[i] + h + lift)
            at = [o + u * 1.25 for o, u in zip(base, up)]
            last = previous[1] if previous else None
            if last is None and row[2] is not None:
                previous = (yaws[i], at, False, 0.0)
                continue
            speed = [(a - b) / DT for a, b in zip(at, last)] if last else [0.0] * 3
            tailed = down and tail[i] > 0.9
            strokes = [0.08 if down else 0.0, 0.08 if down else 0.0, 0.05 if tailed else 0.0, 0.0]
            if previous and down and not previous[2]:
                touch = [round(1000 * max(0.0, -previous[3])), round(1000 * math.hypot(speed[0], speed[1]))]
            roll_rate = clamp((banks[i] - banks[i - 1]) / DT, -1.0, 1.0) if i else 0.0
            pitch_rate = clamp((pitches[i] - pitches[i - 1]) / DT, -1.0, 1.0) if i else 0.0
            fuel = max(0.0, fuel - throttle[i] * DT / 1800)
            yield dict(tick=tick, place=milli(at), attitude=[round(v * 1e6) for v in q], velocity=milli(speed),
                       spin=milli((pitch_rate, roll_rate, -rates[i])), throttle=round(1000 * clamp(throttle[i], 0, 1)),
                       gimbal=[round(1000 * clamp(v, -1, 1)) for v in (roll_rate / 0.9, pitch_rate / 0.45)],
                       fuel=round(1000 * fuel), legs=1000, stroke=milli(strokes),
                       feet=["ground" if down else "air"] * 2 + ["ground" if tailed else "air", "stowed"],
                       height=max(0, round(1000 * h)), mode="auto", phase=phase, cause="none" if powered else "failure",
                       goal=milli(goal), site=milli(site if phase == "landed" or not powered else goal), slope=0,
                       margin=1000 if phase == "landed" else -1, touch=touch, failure=not powered, wind=milli(field.wind),
                       verdict="none" if scenario == "free" and tick < PAUSE / DT else "accepted",
                       pending=pending and phase != "landed", need=0, tilt=round(1000 * clamp(flaps[i], 0, 1)))
            previous = (yaws[i], at, down, speed[2])
            tick += 1


def ground_frame(tick, x, y, yaw, pitch, roll, level, centre, before, **more):
    """Um passo de um veículo terrestre: `level` é a altura do solo por baixo do centro."""
    q = attitude(yaw, pitch, roll)
    up = upward(q)
    place = (x + up[0] * centre, y + up[1] * centre, level + up[2] * centre)
    speed = [(a - b) / DT for a, b in zip(place, before)] if before else [0.0] * 3
    return place, dict(tick=tick, place=milli(place), attitude=[round(v * 1e6) for v in q], velocity=milli(speed), **more)


def bike(world, scenario):
    """Mota: segue o percurso, inclina-se o que a velocidade e a curva pedem e trava antes de parar."""
    world.dry = True
    route = preview.Route(world, scenario, DT)
    x, y = route.points[0]
    yaw = bearing((x, y), route.look[min(3, len(route.look) - 1)])
    g = world.meta["gravity_mm_s2"] / 1000
    base, centre, sag, top, tight = 1.45, 0.62, 0.09, 13.0, 0.55
    v = curve = lean = 0.0
    pitch = level = before = None
    travel = [0.0, 0.0]
    tick = over = 0
    while tick <= 17000 and over < 80:
        over += route.arrived
        front, back = (world.height(*along((x, y), yaw, far)) for far in (base / 2, -base / 2))
        slope, middle = math.atan2(front - back, base), (front + back) / 2
        pitch, level = (slope, middle) if pitch is None else (pitch + (slope - pitch) * 0.45, level + (middle - level) * 0.6)
        squeeze = [clamp(sag + h - level - math.tan(pitch) * far, 0.02, 0.26) for h, far in ((front, base / 2), (back, -base / 2))]
        turn = v * curve
        before, frame = ground_frame(
            tick, x, y, yaw, pitch, lean, level, centre, before, spin=[0, 0, round(-turn * 1000)], speed=round(v * 1000),
            curve=round(curve * 1000), wheel=[round(v * 1000)] * 4, travel=milli([travel[0], travel[0], travel[1], travel[1]]),
            stroke=milli([squeeze[0], squeeze[0], squeeze[1], squeeze[1]]), ground=15, slip=0,
            grip=min(1000, round(1000 * (abs(math.tan(pitch)) + abs(math.tan(lean))) / 0.9)), grade=round(math.tan(pitch) * 1000),
            cross=0, sand=round(1000 * world.sand(x, y)), mode="auto", phase="arrived" if route.stopped else "cruise", cause="none",
            attempts=0, traction_loss=False)
        yield route.note(frame)
        tick += 1
        target = route.aim((x, y), 2.5 + 0.45 * v)
        error = wrap(bearing((x, y), target) - yaw)
        bend = math.copysign(tight, error) if abs(error) > math.pi / 2 else 2 * math.sin(error) / max(2.5, math.dist(target, (x, y)))
        # A curvatura não pede mais aderência do que a mota tem à velocidade a que vai.
        most = min(tight, 0.65 * g / max(1.0, v * v))
        curve = clamp(curve + clamp(clamp(bend, -most, most) - curve, -0.02, 0.02), -most, most)
        wanted = 0.0 if route.stopped else min(top / (1 + 2.5 * abs(math.tan(pitch)) + 1.5 * abs(error)),
                                               math.sqrt(0.55 * g / max(0.004, abs(bend))))
        if not route.stopped and (not route.left or route.hold):
            wanted = min(wanted, 0.7 + math.sqrt(0.25 * g * max(0.0, math.dist((x, y), route.goal) - 1.5)))
        v += clamp(wanted - v, -0.55 * g * DT, min(3.2, 0.4 * g) * DT)
        lean += clamp(math.atan(v * v * curve / g) - lean, -1.1 * DT, 1.1 * DT)
        half = yaw + v * curve * DT / 2
        x, y = along((x, y), half, v * DT / math.hypot(1.0, math.tan(pitch)))
        yaw += v * curve * DT
        travel = [travel[0] + v * DT, travel[1] + v * DT]


def snowcat(world, scenario):
    """Lagartas: começa de costas para o caminho e roda no lugar, com uma lagarta para cada lado."""
    world.dry = True
    route = preview.Route(world, scenario, DT)
    x, y = route.points[0]
    yaw = bearing((x, y), route.look[min(3, len(route.look) - 1)]) + 2.2
    g = world.meta["gravity_mm_s2"] / 1000
    base, width, centre, sag, top = 3.40, 2.15, 0.90, 0.08, 4.5
    v = turn = 0.0
    pivoting = False
    pitch = roll = level = before = None
    travel = [0.0, 0.0]
    tick = over = 0
    while tick <= 17000 and over < 80:
        over += route.arrived
        s, c = math.sin(yaw), math.cos(yaw)
        # Pontas das lagartas: frente esquerda e direita, trás esquerda e direita.
        spots = [(-width / 2, base / 2), (width / 2, base / 2), (-width / 2, -base / 2), (width / 2, -base / 2)]
        h = [world.height(x + r * c + f * s, y - r * s + f * c) for r, f in spots]
        now = (math.atan2((h[0] + h[1] - h[2] - h[3]) / 2, base), math.atan2((h[0] + h[2] - h[1] - h[3]) / 2, width), sum(h) / 4)
        pitch, roll, level = now if pitch is None else (pitch + (now[0] - pitch) * 0.3, roll + (now[1] - roll) * 0.3,
                                                        level + (now[2] - level) * 0.5)
        squeeze = [clamp(sag + a - level - math.tan(pitch) * f + math.tan(roll) * r, 0.0, 0.24) for a, (r, f) in zip(h, spots)]
        belts = [v + turn * width / 2, v - turn * width / 2]
        before, frame = ground_frame(
            tick, x, y, yaw, pitch, roll, level, centre, before, spin=[0, 0, round(-turn * 1000)], speed=round(v * 1000),
            curve=round(clamp(turn / max(abs(v), 1.6), -0.5, 0.5) * 1000), wheel=milli([belts[0], belts[1], belts[0], belts[1]]),
            travel=milli([travel[0], travel[1], travel[0], travel[1]]), stroke=milli(squeeze),
            ground=sum((value > 0) << i for i, value in enumerate(squeeze)), slip=0,
            grip=min(1000, round(1000 * abs(math.tan(pitch)) / 0.9)), grade=round(math.tan(pitch) * 1000),
            cross=round(math.tan(roll) * 1000), sand=round(1000 * world.sand(x, y)), mode="auto",
            phase="arrived" if route.stopped else "align" if pivoting else "cruise", cause="none", attempts=0, traction_loss=False)
        yield route.note(frame)
        tick += 1
        target = route.aim((x, y), 4.0)
        error = wrap(bearing((x, y), target) - yaw)
        # Como no motor: começa com o destino a mais de 50 graus e só larga quando o tem quase à frente.
        pivoting = not route.stopped and math.cos(error) < (0.95 if pivoting else 0.64)
        rate = 0.0 if route.stopped else clamp(1.4 * error, -0.8, 0.8)
        if not pivoting:
            rate = clamp(rate, -0.5 * abs(v), 0.5 * abs(v))
        wanted = 0.0 if route.stopped or pivoting else top / (1 + 0.8 * abs(math.tan(pitch)) + 0.8 * abs(error))
        # Abranda pela travagem que o mundo permite, para parar no destino sem o passar.
        if wanted and (not route.left or route.hold):
            wanted = min(wanted, 0.6 + math.sqrt(min(3.0, 0.5 * g) * max(0.0, math.dist((x, y), route.goal) - 3.0)))
        turn += clamp(rate - turn, -1.6 * DT, 1.6 * DT)
        v += clamp(wanted - v, -min(3.0, 0.5 * g) * DT, min(1.6, 0.35 * g) * DT)
        half = yaw + turn * DT / 2
        x, y = along((x, y), half, v * DT / math.hypot(1.0, math.tan(pitch)))
        yaw += turn * DT
        travel = [travel[0] + (v + turn * width / 2) * DT, travel[1] + (v - turn * width / 2) * DT]


def frames(world, vehicle, scenario):
    if vehicle == "cegonha":
        return bush(world, scenario)
    if vehicle == "cabra":
        return bike(world, scenario)
    if vehicle == "marmota":
        return snowcat(world, scenario)
    if vehicle == "caranguejo":
        return walker(world, scenario)
    if vehicle == "pelicano":
        return plane(world, scenario)
    if vehicle == "libelinha":
        return autorotation(world)
    return boat(world, vehicle, scenario)
