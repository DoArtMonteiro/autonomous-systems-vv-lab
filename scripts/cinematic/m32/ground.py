"""Dois veículos terrestres originais em GLB: cabra (mota elétrica de trilho) e marmota (trator de neve de lagartas).

    blender --factory-startup --disable-autoexec --background --python-exit-code 1 \
        --python ground.py -- <pasta_saida> [cabra marmota]

Proveniência: geometria, materiais e texturas gerados integralmente por este guião, sem modelos ou
marcas de terceiros. Não reproduzem produtos reais. Usa os auxiliares de ../m28 e ../m31 sem os alterar.

Eixos como em vehicles.py: x = esquerda, y = cima, z = frente, em metros. O nariz aponta para +z. A origem
está no solo, no eixo longitudinal, a meio da distância entre eixos (cabra) ou do apoio das lagartas
(marmota). Todos os nós são irmãos na raiz e têm rotação nula em repouso.

Lagartas: o perfil transversal de Track_L e Track_R é constante. As garras vivem na textura (recorte
alfa MASK em lâminas e tiras), por isso basta deslocar o UV ao longo de V para as ver andar. V do glTF =
comprimento de arco na linha primitiva a dividir pelo passo do elo, de 0 a um número inteiro.
"""
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
for folder in ("m28", "m31"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / folder))

import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402
import numpy as np  # noqa: E402

from vehicles import (X, Y, Z, Part, box, coil, disc, encode_normal, export, frame, lathe, loft,  # noqa: E402
                      material, move, node, panel, report, reset, ring, rot, sweep, textured_uv, tube)
from boats import glazing  # noqa: E402
from walker import bolts, plate, spline3, worn  # noqa: E402


def finish(name, origin, part, sharp=36, tile=1.2, parent_data=None):
    if parent_data is not None:
        return node(name, origin, None, mesh=parent_data)
    item = node(name, origin, part, sharp)
    textured_uv(item, tile)
    return item


def placed(part, at):
    """Peça modelada em torno da origem, levada para `at`."""
    out = Part()
    out.merge(part, move(at))
    return out


def both(part, build):
    """Constrói o lado esquerdo (+x) e a sua imagem à direita."""
    side = Part()
    build(side)
    part.merge(side)
    part.merge(side.mirrored())


def bar(part, a, b, width, height, mat, bevel=0.008, up=Y):
    """Barra de secção retangular entre dois pontos."""
    a, b = Vector(a), Vector(b)
    turn = frame((0, 0, 0), b - a, up)
    box(part, (width, height, (b - a).length), (a + b) / 2, mat, bevel, turn)


def side_plate(part, outline, x0, x1, mat, holes=()):
    """Chapa vertical: contorno (z, y) entre os planos x0 e x1."""
    plate(part, outline, x0, x1, mat, holes,
          Matrix(((0, 0, 1, 0), (0, 1, 0, 0), (1, 0, 0, 0), (0, 0, 0, 1))))


def circle(cz, cy, r, sides=12, phase=0.0):
    return [(cz + r * math.cos(2 * math.pi * (i + phase) / sides), cy + r * math.sin(2 * math.pi * (i + phase) / sides))
            for i in range(sides)]


def polar(z, y, r, a, x=0.0):
    """Ponto de uma roda em torno de x: ângulo 0 à frente, 90 graus em cima."""
    return Vector((x, y + r * math.sin(a), z + r * math.cos(a)))


def turned_x(part, profile, mat, sides, at=(0, 0, 0)):
    """Perfil [(x, raio)] rodado em torno do eixo x."""
    lathe(part, [(r, x) for x, r in profile], mat, sides, move(at) @ rot(Z, -90))


# ================================================================ cabra

RAKE = math.radians(26.0)
AXIS = Vector((0.0, math.cos(RAKE), -math.sin(RAKE)))  # eixo da direção, de baixo para cima
AHEAD = Vector((0.0, math.sin(RAKE), math.cos(RAKE)))  # perpendicular ao eixo, para a frente
WHEEL_R, HALF_BASE, TRAIL = 0.33, 0.725, 0.10
OFFSET = (WHEEL_R * math.tan(RAKE) - TRAIL) * math.cos(RAKE)


def steer_z(y):
    return HALF_BASE - OFFSET / math.cos(RAKE) - (y - WHEEL_R) * math.tan(RAKE)


HEAD_PIVOT = Vector((0.0, 0.93, steer_z(0.93)))
SWING_PIVOT = Vector((0.0, 0.40, -0.11))
FRONT_AXLE = Vector((0.0, WHEEL_R, HALF_BASE))
REAR_AXLE = Vector((0.0, WHEEL_R, -HALF_BASE))


def fork_at(y, x=0.0):
    """Ponto de uma bainha da forqueta à altura `y` (passa pelo eixo da roda da frente)."""
    return Vector((x, y, HALF_BASE - (y - WHEEL_R) * math.tan(RAKE)))


def cabra_materials():
    return {
        "shell": worn("cabra_lime", (0.42, 0.62, 0.012), 0.05, 0.36, 101),
        "shell_dark": worn("cabra_olive", (0.085, 0.120, 0.012), 0.05, 0.50, 103),
        "frame": worn("cabra_frame", (0.062, 0.066, 0.074), 0.65, 0.42, 105),
        "case": worn("cabra_case", (0.030, 0.032, 0.037), 0.55, 0.50, 107),
        "cast": worn("cabra_cast", (0.21, 0.22, 0.235), 0.80, 0.48, 109),
        "bronze": worn("cabra_bronze", (0.46, 0.235, 0.050), 0.92, 0.32, 111),
        "rim": worn("cabra_rim", (0.028, 0.030, 0.034), 0.80, 0.34, 113),
        "alu": worn("cabra_alu", (0.66, 0.67, 0.69), 0.92, 0.34, 115),
        "chrome": material("cabra_chrome", (0.80, 0.81, 0.83), 1.0, 0.12),
        "steel": worn("cabra_steel", (0.40, 0.40, 0.41), 0.95, 0.40, 117),
        "chain": material("cabra_chain", (0.17, 0.15, 0.12), 0.9, 0.42),
        "rubber": worn("cabra_rubber", (0.016, 0.016, 0.017), 0.0, 0.82, 119),
        "seat": worn("cabra_seat", (0.020, 0.021, 0.024), 0.0, 0.70, 121),
        "stitch": material("cabra_stitch", (0.34, 0.50, 0.02), 0.0, 0.75),
        "cable": material("cabra_cable", (0.010, 0.010, 0.012), 0.0, 0.50),
        "power": material("cabra_power", (0.90, 0.20, 0.004), 0.0, 0.48),
        "spring": material("cabra_spring", (0.72, 0.45, 0.01), 0.45, 0.34),
        "plate": material("cabra_white", (0.68, 0.69, 0.66), 0.0, 0.42),
        "lens": material("cabra_lens", (0.012, 0.018, 0.030), 0.4, 0.06),
        "lamp": material("lamp", (0.90, 0.92, 0.95), 0.1, 0.12, emit=(0.55, 0.55, 0.50)),
        "tail": material("tail_lamp", (0.45, 0.01, 0.005), 0.1, 0.18, emit=(0.18, 0.0, 0.0)),
        "amber": material("cabra_indicator", (0.85, 0.30, 0.005), 0.1, 0.2, emit=(0.20, 0.06, 0.0)),
        "screen": material("cabra_screen", (0.005, 0.040, 0.050), 0.1, 0.12, emit=(0.01, 0.20, 0.22)),
    }


def knob(part, a, x0, x1, half, mat, top0, top1, skew=0.0):
    """Taco de borracha: tronco de pirâmide sobre a carcaça, entre os planos x0 e x1."""
    pts = []
    for x, top, da in ((x0, top0, 0.0), (x1, top1, skew)):
        centre = a + da
        pts += [polar(0, 0, top - 0.020, centre - half, x), polar(0, 0, top - 0.020, centre + half, x),
                polar(0, 0, top, centre + half * 0.68, x), polar(0, 0, top, centre - half * 0.68, x)]
    part.add(pts, [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)], mat)


def bike_wheel(part, m, rear):
    """Roda em torno da origem: pneu de tacos, aro, 32 raios cruzados, cubo, disco (e carreto atrás)."""
    rubber, rim, alu, steel, bronze = m["rubber"], m["rim"], m["alu"], m["steel"], m["bronze"]
    carcass = [(-0.026, 0.243), (-0.040, 0.252), (-0.046, 0.270), (-0.046, 0.288), (-0.040, 0.303), (-0.026, 0.312),
               (0.0, 0.316), (0.026, 0.312), (0.040, 0.303), (0.046, 0.288), (0.046, 0.270), (0.040, 0.252),
               (0.026, 0.243), (0.0, 0.250), (-0.026, 0.243)]
    turned_x(part, carcass, rubber, 56)
    count = 32
    for k in range(count):
        a = 2 * math.pi * k / count
        # Fila central alternada e duas filas de ombro desencontradas.
        shift = 0.010 if k % 2 else -0.010
        knob(part, a, shift - 0.017, shift + 0.017, 0.040, rubber, WHEEL_R, WHEEL_R)
        for side in (-1, 1):
            knob(part, a + math.pi / count, side * 0.020, side * 0.0500, 0.047, rubber, 0.3285, 0.3105, 0.012 * side)
    for x in (-0.0465, 0.0465):
        ring(part, (x, 0, 0), X, 0.268, 0.0022, rubber, 56, 5)
    # Aro em U com rebordos.
    turned_x(part, [(-0.030, 0.232), (-0.030, 0.250), (-0.024, 0.250), (-0.021, 0.232), (-0.010, 0.222),
                    (0.010, 0.222), (0.021, 0.232), (0.024, 0.250), (0.030, 0.250), (0.030, 0.232), (0.016, 0.212),
                    (-0.016, 0.212), (-0.030, 0.232)], rim, 56)
    # Cubo com duas flanges.
    width = 0.064 if rear else 0.050
    hub = 0.052 if rear else 0.034
    turned_x(part, [(-width, 0.0), (-width, 0.022), (-width + 0.008, hub + 0.014), (-width + 0.016, hub + 0.014),
                    (-width + 0.022, hub * 0.72), (width - 0.022, hub * 0.72), (width - 0.016, hub + 0.014),
                    (width - 0.008, hub + 0.014), (width, 0.022), (width, 0.0)], bronze, 24)
    disc(part, (0, 0, 0), X, 0.013, 2 * width + 0.050, steel, 12, 0.002)
    for side in (-1, 1):
        disc(part, (side * (width + 0.006), 0, 0), X, 0.022, 0.012, alu, 12, 0.002)
    spokes = 32
    for i in range(spokes):
        side = 1 if i % 2 else -1
        lead = 1 if (i // 2) % 2 else -1
        a = 2 * math.pi * i / spokes
        start = polar(0, 0, hub + 0.008, a + lead * 0.95, side * (width - 0.012 + 0.003 * lead))
        end = polar(0, 0, 0.2215, a, side * 0.009)
        tube(part, start, end, 0.0021, m["chrome"], 5)
        tube(part, end.lerp(start, 0.10), end, 0.0038, steel, 5)
    # Válvula.
    tube(part, polar(0, 0, 0.213, -1.47), polar(0, 0, 0.185, -1.47), 0.0045, alu, 8)
    # Disco de travão perfurado, sobre braços.
    side = -1 if rear else 1
    x = side * (width + 0.010)
    radius = 0.105 if rear else 0.135
    holes = [circle(math.cos(2 * math.pi * k / 18) * (radius - 0.017), math.sin(2 * math.pi * k / 18) * (radius - 0.017),
                    0.0062, 8) for k in range(18)]
    side_plate(part, circle(0, 0, radius, 44), x - 0.0025, x + 0.0025, steel,
               holes + [circle(0, 0, radius - 0.034, 36)])
    for k in range(6):
        a = 2 * math.pi * k / 6
        bar(part, polar(0, 0, 0.018, a, x), polar(0, 0, radius - 0.028, a + 0.22, x), 0.005, 0.018, m["frame"], 0.001, X)
        disc(part, polar(0, 0, radius - 0.032, a + 0.22, x), X, 0.008, 0.009, bronze, 8, 0.001)
    disc(part, (x, 0, 0), X, 0.040, 0.008, m["frame"], 20, 0.001)
    if rear:
        sprocket_teeth(part, m, CHAIN_X, CHAIN_REAR, SPROCKET_REAR)
        for k in range(6):
            disc(part, polar(0, 0, 0.040, 2 * math.pi * (k + 0.5) / 6, CHAIN_X + 0.005), X, 0.0065, 0.006, steel, 8, 0.001)


CHAIN_X, LINK = 0.078, 0.0159
SPROCKET_REAR, SPROCKET_DRIVE = 46, 15
CHAIN_REAR = LINK * SPROCKET_REAR / (2 * math.pi)
CHAIN_DRIVE = LINK * SPROCKET_DRIVE / (2 * math.pi)


def sprocket_teeth(part, m, x, pitch, count, at=(0.0, 0.0)):
    outline = []
    for k in range(count):
        a = 2 * math.pi * k / count
        step = 2 * math.pi / count
        for f, r in ((-0.36, pitch - 0.006), (-0.16, pitch + 0.006), (0.16, pitch + 0.006), (0.36, pitch - 0.006)):
            outline.append((r * math.cos(a + step * f), r * math.sin(a + step * f)))
    holes = [circle(0, 0, pitch * 0.30, 16)]
    if pitch > 0.07:
        for k in range(6):
            a = 2 * math.pi * k / 6
            holes.append(circle(pitch * 0.62 * math.cos(a), pitch * 0.62 * math.sin(a), pitch * 0.20, 14))
    side_plate(part, [(z + at[0], y + at[1]) for z, y in outline], x - 0.0030, x + 0.0030,
               m["rim"] if pitch > 0.07 else m["steel"], [[(z + at[0], y + at[1]) for z, y in h] for h in holes])


def loop_points(c0, r0, c1, r1, count):
    """Pontos igualmente espaçados numa correia fechada em torno de dois círculos (z, y); r0 atrás."""
    d = Vector((c1[0] - c0[0], c1[1] - c0[1]))
    base = math.atan2(d.y, d.x)
    spread = math.acos((r0 - r1) / d.length)
    segments = []
    for centre, r, a0, a1 in ((c0, r0, base + spread, base + 2 * math.pi - spread),
                              (c1, r1, base - spread, base + spread)):
        segments.append(("arc", centre, r, a0, a1))
    first, second = segments
    out = []

    def point(seg, a):
        return Vector((seg[1][0] + seg[2] * math.cos(a), seg[1][1] + seg[2] * math.sin(a)))

    parts = [(first[2] * (first[4] - first[3]), lambda s: point(first, first[3] + s / first[2])),
             (None, (point(first, first[4]), point(second, second[3]))),
             (second[2] * (second[4] - second[3]), lambda s: point(second, second[3] + s / second[2])),
             (None, (point(second, second[4]), point(first, first[3])))]
    lengths = [p[0] if p[0] is not None else (p[1][1] - p[1][0]).length for p in parts]
    total = sum(lengths)
    for i in range(count):
        s = total * i / count
        for length, (arc_length, fn) in zip(lengths, parts):
            if s <= length:
                out.append(fn(s) if arc_length is not None else fn[0].lerp(fn[1], s / length))
                break
            s -= length
    return out, total


def chain(part, m):
    c0, c1 = (REAR_AXLE.z, REAR_AXLE.y), (SWING_PIVOT.z, SWING_PIVOT.y)
    total = loop_points(c0, CHAIN_REAR, c1, CHAIN_DRIVE, 4)[1]
    count = int(round(total / LINK / 2)) * 2
    pts, _ = loop_points(c0, CHAIN_REAR, c1, CHAIN_DRIVE, count)
    vec = [Vector((CHAIN_X, p.y, p.x)) for p in pts]
    for i, p in enumerate(vec):
        q = vec[(i + 1) % count]
        disc(part, p, X, 0.0052, 0.0105, m["steel"], 8, 0.001)
        offset = 0.0072 if i % 2 else 0.0048
        for side in (-offset, offset):
            d = (q - p).normalized()
            bar(part, p - d * 0.005 + X * side, q + d * 0.005 + X * side, 0.0022, 0.0105, m["chain"], 0.0, X)


def cabra_fork(m):
    part = Part()
    frame_, cast, chrome, rubber, alu, bronze = (m[k] for k in ("frame", "cast", "chrome", "rubber", "alu", "bronze"))

    def leg(side_part):
        x = 0.098
        low, high = fork_at(0.33, x), fork_at(1.075, x)
        # Pé fundido, bainha inferior, fole e haste cromada.
        tube(side_part, fork_at(0.285, x), fork_at(0.385, x), 0.033, cast, 20)
        tube(side_part, fork_at(0.385, x), fork_at(0.545, x), 0.029, cast, 24)
        tube(side_part, fork_at(0.545, x), fork_at(0.562, x), 0.034, frame_, 24)
        tube(side_part, fork_at(0.55, x), high, 0.0205, chrome, 20)
        start, end = fork_at(0.562, x), fork_at(0.765, x)
        length = (end - start).length
        folds = 11
        profile = [(0, 0.0), (0.0222, 0.0)]
        for k in range(folds):
            t = length * (k + 0.5) / folds
            profile += [(0.0325 - 0.0006 * k, t - length / folds * 0.22), (0.0335 - 0.0006 * k, t),
                        (0.0240, t + length / folds * 0.40)]
        profile += [(0.0222, length), (0, length)]
        lathe(side_part, profile, rubber, 20, frame(start, end - start) @ rot(X, 90))
        for y in (0.566, 0.758):
            tube(side_part, fork_at(y - 0.004, x), fork_at(y + 0.004, x), 0.0305 if y < 0.6 else 0.0260, m["steel"], 20)
        tube(side_part, high, fork_at(1.092, x), 0.019, bronze, 16)
        disc(side_part, fork_at(1.098, x), AXIS, 0.011, 0.010, alu, 8, 0.001)
        disc(side_part, (x + 0.028, low.y, low.z), X, 0.017, 0.016, alu, 6, 0.002)
        for dy in (0.300, 0.362):
            disc(side_part, fork_at(dy, x + 0.030), X, 0.006, 0.012, m["steel"], 8, 0.001)

    both(part, leg)
    # Mesas de direção, coluna e avanços do guiador.
    for y, thick, mat in ((0.805, 0.036, frame_), (1.035, 0.030, bronze)):
        centre = Vector((0, y, steer_z(y))).lerp(fork_at(y), 0.55)
        axis_turn = rot(X, -math.degrees(RAKE))
        box(part, (0.150, thick, 0.062), centre, mat, 0.010, axis_turn)
        for side in (-1, 1):
            p = fork_at(y, side * 0.098)
            tube(part, p - AXIS * thick / 2, p + AXIS * thick / 2, 0.032, mat, 20)
            disc(part, p + AHEAD * -0.034, X, 0.005, 0.030, m["steel"], 8, 0.001)
    head = Vector((0, 0.93, steer_z(0.93)))
    tube(part, head - AXIS * 0.140, head + AXIS * 0.150, 0.014, m["steel"], 14)
    disc(part, head + AXIS * 0.148, AXIS, 0.020, 0.014, alu, 6, 0.002)
    bar_y, bar_z = 1.150, 0.300
    for side in (-1, 1):
        foot = Vector((side * 0.036, 1.048, steer_z(1.048) + 0.012))
        top = Vector((side * 0.036, bar_y - 0.020, bar_z + 0.006))
        bar(part, foot, top, 0.028, 0.030, alu, 0.008, Z)
        disc(part, (side * 0.036, bar_y, bar_z), X, 0.022, 0.030, alu, 16, 0.004)
    # Guiador: largura total 0,80 m.
    right = [(0.0, bar_y, bar_z), (0.075, bar_y, bar_z), (0.155, bar_y + 0.052, bar_z - 0.018),
             (0.240, bar_y + 0.058, bar_z - 0.040), (0.392, bar_y + 0.058, bar_z - 0.066)]
    path = [(-x, y, z) for x, y, z in reversed(right[1:])] + right
    sweep(part, path, 0.0115, frame_, 12, 0.03)
    sweep(part, [(-0.160, bar_y + 0.052, bar_z - 0.019), (0.160, bar_y + 0.052, bar_z - 0.019)], 0.007, frame_, 8)
    box(part, (0.130, 0.030, 0.030), (0, bar_y + 0.052, bar_z - 0.019), m["shell_dark"], 0.012)

    def controls(side):
        d = (Vector((0.392, bar_y + 0.058, bar_z - 0.066)) - Vector((0.240, bar_y + 0.058, bar_z - 0.040))).normalized()
        tip = Vector((0.400, bar_y + 0.058, bar_z - 0.0675))
        side_part = Part()
        tube(side_part, tip - d * 0.125, tip - d * 0.004, 0.0165, rubber, 16)
        for k in range(8):
            ring(side_part, tip - d * (0.018 + 0.013 * k), d, 0.0166, 0.0016, rubber, 16, 5)
        disc(side_part, tip - d * 0.129, d, 0.022, 0.008, rubber, 16, 0.002)
        disc(side_part, tip, d, 0.014, 0.012, bronze, 12, 0.002)
        clamp = tip - d * 0.150
        disc(side_part, clamp, d, 0.019, 0.028, m["case"], 14, 0.003)
        box(side_part, (0.040, 0.030, 0.034), clamp + Vector((0, 0.006, 0.022)), m["case"], 0.008)
        pivot = clamp + Vector((0.008, -0.002, 0.040))
        sweep(side_part, [pivot, pivot + Vector((0.045, -0.004, 0.022)), pivot + Vector((0.105, -0.012, 0.022)),
                          pivot + Vector((0.150, -0.014, 0.010))], 0.0055, alu, 8, 0.03)
        lathe(side_part, [(0, -0.008), (0.0085, -0.005), (0.0095, 0.0), (0.0085, 0.005), (0, 0.008)], alu, 10,
              move(pivot + Vector((0.152, -0.014, 0.009))))
        disc(side_part, pivot, Y, 0.007, 0.018, m["steel"], 8, 0.001)
        # Protetor de mão.
        guard = [tip + Vector((0.000, 0.000, 0.012)), tip + Vector((-0.004, 0.004, 0.072)),
                 tip + Vector((-0.075, -0.002, 0.098)), clamp + Vector((-0.012, 0.000, 0.058))]
        sweep(side_part, guard, 0.0065, alu, 8, 0.035)
        shield = spline3([tip + Vector((0.004, -0.006, 0.070)), tip + Vector((-0.060, -0.002, 0.102)),
                          tip + Vector((-0.135, -0.010, 0.080))], 6)
        loft(side_part, [[p + Vector((0, -0.030 + 0.012 * abs(i - 6) / 6, -0.004)), p + Vector((0, 0.018, -0.012)),
                          p + Vector((0, 0.016, -0.006)), p + Vector((0, -0.030 + 0.012 * abs(i - 6) / 6, 0.004))]
                         for i, p in enumerate(shield)], m["shell"])
        return side_part if side > 0 else side_part.mirrored()

    part.merge(controls(1))
    part.merge(controls(-1))
    for side in (-1, 1):
        box(part, (0.050, 0.034, 0.042), (side * 0.205, bar_y + 0.056, bar_z - 0.034), m["case"], 0.010)
    disc(part, (-0.206, bar_y + 0.078, bar_z - 0.034), Y, 0.009, 0.012, m["tail"], 10, 0.002)
    disc(part, (0.206, bar_y + 0.078, bar_z - 0.034), Y, 0.009, 0.012, m["amber"], 10, 0.002)
    # Painel de instrumentos.
    turn = rot(X, 28)
    at = Vector((0, 1.152, 0.352))
    box(part, (0.098, 0.030, 0.070), at, m["case"], 0.012, turn)
    box(part, (0.078, 0.004, 0.050), at + (turn @ Vector((0, 0.0165, 0))), m["screen"], 0.001, turn)
    tube(part, at + Vector((0, -0.01, -0.01)), Vector((0, 1.05, steer_z(1.05) + 0.02)), 0.010, frame_, 8)
    # Farol com carenagem, matrícula branca sem inscrições e piscas.
    lamp = Vector((0, 0.945, 0.535))
    cowl = []
    for dz, w, h0, h1 in ((-0.050, 0.064, -0.070, 0.085), (0.005, 0.082, -0.092, 0.118), (0.040, 0.070, -0.080, 0.098)):
        cowl.append([lamp + Vector((x, y, dz)) for x, y in ((-w * 0.6, h0), (w * 0.6, h0), (w, h0 * 0.4), (w, h1 * 0.45),
                                                            (w * 0.5, h1), (-w * 0.5, h1), (-w, h1 * 0.45), (-w, h0 * 0.4))])
    loft(part, cowl, m["shell"])
    panel(part, [lamp + Vector((x, y, 0.043 - 0.06 * max(0.0, y - 0.05))) for x, y in
                 ((-0.040, 0.050), (0.040, 0.050), (0.028, 0.092), (-0.028, 0.092))], 0.008, m["plate"])
    disc(part, lamp + Vector((0, -0.012, 0.040)), Z, 0.050, 0.016, frame_, 28, 0.004)
    disc(part, lamp + Vector((0, -0.012, 0.049)), Z, 0.040, 0.006, m["chrome"], 28, 0.001)
    lathe(part, [(0, 0.0), (0.030, 0.001), (0.022, 0.009), (0, 0.012)], m["lamp"], 24,
          frame(lamp + Vector((0, -0.012, 0.051)), Z) @ rot(X, 90))
    ring(part, lamp + Vector((0, -0.012, 0.050)), Z, 0.046, 0.004, m["alu"], 28, 6)
    for side in (-1, 1):
        for y in (0.875, 1.000):
            sweep(part, [fork_at(y, side * 0.098), lamp + Vector((side * 0.062, y - lamp.y, -0.040))], 0.007, frame_, 8)
            ring(part, fork_at(y, side * 0.098), AXIS, 0.024, 0.005, frame_, 20, 6)
        stem = lamp + Vector((side * 0.070, -0.060, -0.010))
        sweep(part, [stem, stem + Vector((side * 0.055, -0.004, 0.0))], 0.006, rubber, 8)
        lathe(part, [(0, -0.022), (0.014, -0.016), (0.018, 0.004), (0.010, 0.020), (0, 0.022)], m["amber"], 12,
              frame(stem + Vector((side * 0.066, -0.004, 0.0)), Z) @ rot(X, 90))
    # Guarda-lamas alto, preso à mesa inferior.
    rows = []
    for a, r, w, drop in ((130, 0.432, 0.050, 0.014), (122, 0.434, 0.062, 0.018), (112, 0.437, 0.072, 0.022),
                          (95, 0.439, 0.075, 0.024), (75, 0.441, 0.068, 0.022), (58, 0.445, 0.054, 0.016),
                          (50, 0.447, 0.034, 0.010), (44, 0.449, 0.012, 0.002)):
        a = math.radians(a)
        c = [polar(HALF_BASE, WHEEL_R, r - drop, a, -w), polar(HALF_BASE, WHEEL_R, r - drop * 0.25, a, -w * 0.62),
             polar(HALF_BASE, WHEEL_R, r + 0.010, a, 0), polar(HALF_BASE, WHEEL_R, r - drop * 0.25, a, w * 0.62),
             polar(HALF_BASE, WHEEL_R, r - drop, a, w)]
        d = polar(0, 0, 0.007, a)
        rows.append(c + [p - d for p in reversed(c)])
    loft(part, rows, m["shell"])
    box(part, (0.060, 0.040, 0.070), (0, 0.774, steer_z(0.774) + 0.070), m["shell_dark"], 0.012)
    for side in (-1, 1):
        sweep(part, [fork_at(0.70, side * 0.070), polar(HALF_BASE, WHEEL_R, 0.426, math.radians(112), side * 0.045)],
              0.006, frame_, 8)
    # Pinça dianteira (lado esquerdo) e tubo do travão.
    a = math.radians(155)
    at = polar(HALF_BASE, WHEEL_R, 0.118, a, 0.064)
    box(part, (0.042, 0.082, 0.052), at, m["bronze"], 0.016, rot(X, 65))
    for k in (-1, 1):
        disc(part, at + Vector((0.022, 0.020 * k, 0.006 * k)), X, 0.011, 0.008, m["chrome"], 10, 0.002)
    bar(part, at, fork_at(0.44, 0.092), 0.020, 0.026, cast, 0.006, X)
    hose = [Vector((0.230, bar_y + 0.040, bar_z - 0.016)), Vector((0.120, 1.075, 0.420)), Vector((0.040, 0.900, 0.458)),
            Vector((0.058, 0.800, 0.548)), Vector((0.142, 0.600, 0.622)), Vector((0.122, 0.440, 0.665)),
            at + Vector((0.018, 0.036, 0.000))]
    sweep(part, spline3(hose, 7), 0.0050, m["cable"], 6)
    cable2 = [Vector((-0.230, bar_y + 0.040, bar_z - 0.016)), Vector((-0.085, 1.050, 0.440)),
              Vector((-0.050, 0.900, 0.430)), Vector((-0.040, 0.800, 0.405))]
    sweep(part, spline3(cable2, 7), 0.0045, m["cable"], 6)
    return part


def cabra_swingarm(m):
    part = Part()
    frame_, alu, steel = m["frame"], m["alu"], m["steel"]

    def arm(side):
        x = 0.112 * side
        rows = []
        for z, y, h, w in ((-0.090, 0.400, 0.072, 0.030), (-0.300, 0.385, 0.084, 0.028), (-0.560, 0.352, 0.058, 0.026),
                           (-0.760, 0.330, 0.046, 0.026)):
            rows.append([Vector((x + dx, y + dy, z)) for dx, dy in
                         ((-w / 2, -h / 2 + 0.006), (-w / 2 + 0.006, -h / 2), (w / 2 - 0.006, -h / 2), (w / 2, -h / 2 + 0.006),
                          (w / 2, h / 2 - 0.006), (w / 2 - 0.006, h / 2), (-w / 2 + 0.006, h / 2), (-w / 2, h / 2 - 0.006))])
        loft(part, rows, alu)
        disc(part, (x + 0.020 * side, 0.40, -0.11), X, 0.030, 0.016, steel, 6, 0.002)
        disc(part, (x, 0.40, -0.11), X, 0.042, 0.036, alu, 20, 0.005)
        # Esticador de corrente e porca do eixo.
        box(part, (0.014, 0.040, 0.050), (x + 0.018 * side, 0.330, -0.725), m["bronze"], 0.005)
        disc(part, (x + 0.031 * side, 0.330, -0.725), X, 0.017, 0.014, steel, 6, 0.002)
        tube(part, (x + 0.020 * side, 0.330, -0.752), (x + 0.020 * side, 0.330, -0.782), 0.0045, steel, 8)

    arm(1)
    arm(-1)
    # Travessa e reforço.
    box(part, (0.200, 0.060, 0.042), (0, 0.412, -0.235), alu, 0.012)
    tube(part, (-0.112, 0.352, -0.190), (0.112, 0.352, -0.190), 0.012, steel, 10)
    chain(part, m)
    # Guia e resguardo da corrente.
    box(part, (0.022, 0.014, 0.170), (CHAIN_X, 0.446, -0.215), m["rubber"], 0.005, rot(X, -4))
    bar(part, (CHAIN_X, 0.438, -0.230), (0.112, 0.412, -0.235), 0.012, 0.014, m["case"], 0.003)
    box(part, (0.030, 0.038, 0.090), (CHAIN_X + 0.004, 0.228, -0.690), m["case"], 0.012)
    sweep(part, [(0.110, 0.325, -0.640), (CHAIN_X + 0.004, 0.232, -0.680)], 0.008, frame_, 8)
    # Pinça traseira (lado direito) e tubo.
    at = Vector((-0.074, 0.405, -0.668))
    box(part, (0.040, 0.050, 0.075), at, m["bronze"], 0.014, rot(X, -38))
    disc(part, at + Vector((-0.022, 0, 0)), X, 0.012, 0.008, m["chrome"], 10, 0.002)
    bar(part, at, (-0.100, 0.335, -0.700), 0.012, 0.026, m["cast"], 0.004, X)
    hose = [Vector((-0.096, 0.420, -0.165)), Vector((-0.132, 0.432, -0.320)), Vector((-0.130, 0.418, -0.520)),
            at + Vector((-0.010, 0.012, 0.022))]
    sweep(part, spline3(hose, 8), 0.0048, m["cable"], 6)
    # Ligação ao balanceiro do amortecedor.
    for side in (-1, 1):
        bar(part, (side * 0.040, 0.352, -0.189), (side * 0.040, 0.455, -0.189), 0.008, 0.024, m["bronze"], 0.003, X)
    return part


def cabra_chassis(m):
    part = Part()
    frame_, case, cast, alu, steel, shell, rubber = (m[k] for k in
                                                     ("frame", "case", "cast", "alu", "steel", "shell", "rubber"))
    head = HEAD_PIVOT
    tube(part, head - AXIS * 0.095, head + AXIS * 0.086, 0.037, frame_, 24)
    for k in (-0.099, 0.090):
        tube(part, head + AXIS * k, head + AXIS * (k + 0.009), 0.041, alu, 24)

    def rails(side):
        s = side
        x = 0.105
        h_top, h_low = head + AXIS * 0.055, head - AXIS * 0.060
        # Trave superior até à coluna do assento, berço e subquadro.
        sweep(s, [h_top + Vector((0.020, 0, -0.012)), (x, 0.860, 0.180), (x + 0.004, 0.800, -0.020), (x, 0.740, -0.130),
                  (0.112, 0.560, -0.135), (0.128, 0.415, -0.036), (0.118, 0.280, -0.075)], 0.0185, frame_, 12, 0.055)
        sweep(s, [h_low + Vector((0.020, 0, -0.012)), (0.072, 0.600, 0.375), (0.108, 0.300, 0.265),
                  (0.118, 0.248, 0.120), (0.118, 0.280, -0.075)], 0.0165, frame_, 12, 0.070)
        sweep(s, [(x + 0.004, 0.800, -0.020), (0.078, 0.822, -0.300), (0.062, 0.830, -0.660), (0.040, 0.838, -0.800)],
              0.0135, frame_, 10, 0.05)
        sweep(s, [(0.108, 0.640, -0.135), (0.080, 0.742, -0.380), (0.064, 0.826, -0.580)], 0.0120, frame_, 10, 0.05)
        tube(s, (0.104, 0.838, 0.150), (0.090, 0.700, 0.318), 0.011, frame_, 8)
        for p in ((x + 0.02, 0.740, -0.130), (0.140, 0.405, -0.115), (0.126, 0.265, 0.140), (0.120, 0.470, 0.318)):
            disc(s, p, X, 0.010, 0.012, steel, 6, 0.0015)
        side_plate(s, [(-0.200, 0.300), (-0.080, 0.255), (-0.020, 0.300), (-0.060, 0.470), (-0.160, 0.500)],
                   0.130, 0.142, frame_, [circle(-0.11, 0.40, 0.028, 14), circle(-0.070, 0.315, 0.015, 10)])

    both(part, rails)
    for p, r in (((0.740, -0.130), 0.016), ((0.830, -0.660), 0.010), ((0.250, 0.100), 0.014), ((0.300, -0.075), 0.014)):
        w = 0.118 if p[0] < 0.4 else (0.060 if p[1] < -0.5 else 0.105)
        tube(part, (-w, p[0], p[1]), (w, p[0], p[1]), r, frame_, 10)
    # Bloco da bateria: caixa facetada com alhetas laterais e tampa.
    outline = [(-0.070, 0.515), (-0.070, 0.730), (0.000, 0.790), (0.215, 0.822), (0.290, 0.770), (0.308, 0.600),
               (0.255, 0.495), (0.060, 0.470)]
    side_plate(part, outline, -0.078, 0.078, case)
    inner = [(-0.050, 0.530), (-0.050, 0.715), (0.010, 0.766), (0.205, 0.795), (0.265, 0.755), (0.282, 0.610),
             (0.240, 0.515), (0.070, 0.492)]
    side_plate(part, inner, -0.086, 0.086, frame_)
    for k in range(11):
        y = 0.524 + 0.0245 * k
        z0 = -0.052 if y < 0.715 else -0.052 + (y - 0.715) * 1.15
        z1 = 0.284 if 0.60 < y < 0.745 else (0.245 + (y - 0.52) * 0.45 if y <= 0.60 else 0.284 - (y - 0.745) * 1.6)
        box(part, (0.196, 0.0070, z1 - z0), (0, y, (z0 + z1) / 2), cast, 0.002)
    box(part, (0.150, 0.020, 0.200), (0, 0.818, 0.095), m["shell_dark"], 0.008, rot(X, -7))
    disc(part, (0, 0.834, 0.150), Y, 0.034, 0.016, rubber, 20, 0.004)
    disc(part, (0, 0.845, 0.150), Y, 0.022, 0.008, m["power"], 16, 0.002)
    # Grelha dianteira do controlador.
    box(part, (0.130, 0.130, 0.040), (0, 0.640, 0.318), cast, 0.012, rot(X, -6))
    for k in range(7):
        box(part, (0.118, 0.006, 0.022), (0, 0.592 + 0.016 * k, 0.344 - 0.0018 * k), frame_, 0.0015)
    # Motor: cilindro alhetado transversal e redutor até ao carreto de ataque.
    at = (0.0, 0.358, 0.070)
    turned_x(part, [(-0.108, 0.0), (-0.108, 0.078), (-0.100, 0.090), (0.040, 0.090), (0.048, 0.078), (0.048, 0.0)],
             case, 32, at)
    for k in range(9):
        turned_x(part, [(-0.096 + 0.0150 * k, 0.086), (-0.096 + 0.0150 * k, 0.104), (-0.091 + 0.0150 * k, 0.104),
                        (-0.091 + 0.0150 * k, 0.086), (-0.096 + 0.0150 * k, 0.086)], cast, 36, at)
    turned_x(part, [(-0.128, 0.0), (-0.128, 0.040), (-0.120, 0.062), (-0.106, 0.066), (-0.106, 0.0)], alu, 32, at)
    bolts(part, (-0.126, at[1], at[2]), -X, 0.048, 6, 0.0065, steel)
    disc(part, (-0.131, at[1], at[2]), X, 0.016, 0.008, m["bronze"], 16, 0.002)
    gear = [(z, y) for z, y in [(0.070 + 0.088 * math.cos(a), 0.358 + 0.088 * math.sin(a)) for a in
                                (math.radians(v) for v in range(-110, 111, 20))]]
    gear += [(z, y) for z, y in [(-0.110 + 0.062 * math.cos(a), 0.400 + 0.062 * math.sin(a)) for a in
                                 (math.radians(v) for v in range(80, 281, 20))]]
    side_plate(part, gear, 0.030, 0.062, case)
    for p, r in (((0.070, 0.358), 0.058), ((-0.110, 0.400), 0.040)):
        ring(part, (0.063, p[1], p[0]), X, r, 0.004, cast, 32, 6)
    for p in ((0.125, 0.300), (0.085, 0.432), (-0.040, 0.445), (-0.045, 0.335), (-0.145, 0.355), (-0.145, 0.445)):
        disc(part, (0.063, p[1], p[0]), X, 0.0068, 0.007, steel, 8, 0.001)
    disc(part, (0.070, 0.40, -0.11), X, 0.024, 0.016, steel, 16, 0.002)
    sprocket_teeth(part, m, CHAIN_X, CHAIN_DRIVE, SPROCKET_DRIVE, (SWING_PIVOT.z, SWING_PIVOT.y))
    # Proteção inferior.
    rows = []
    for z, y, w in ((0.305, 0.320, 0.080), (0.230, 0.226, 0.112), (0.020, 0.218, 0.116), (-0.080, 0.258, 0.096)):
        rows.append([Vector((x, y + dy, z)) for x, dy in ((-w, 0.040), (-w * 0.7, 0.0), (w * 0.7, 0.0), (w, 0.040),
                                                          (w * 0.7, 0.012), (-w * 0.7, 0.012))])
    loft(part, rows, alu)
    # Cabos de potência.
    for k, x in enumerate((-0.052, -0.026)):
        path = [Vector((x, 0.505, 0.180 + 0.03 * k)), Vector((x - 0.035, 0.470, 0.230 + 0.02 * k)),
                Vector((x - 0.060, 0.440, 0.190)), Vector((-0.100, 0.395 + 0.02 * k, 0.130))]
        sweep(part, spline3(path, 6), 0.0095, m["power"], 8)
        disc(part, path[0], Y, 0.014, 0.018, rubber, 10, 0.002)
    # Painéis laterais da bateria em forma de depósito, com entradas de ar.
    def shroud(s):
        outline_ = [(-0.045, 0.760), (0.020, 0.868), (0.200, 0.903), (0.300, 0.874), (0.375, 0.742), (0.340, 0.625),
                    (0.265, 0.700), (0.160, 0.740), (0.050, 0.718)]
        side_plate(s, outline_, 0.123, 0.137, shell)
        bar(s, (0.139, 0.838, 0.020), (0.139, 0.766, 0.300), 0.008, 0.022, m["shell_dark"], 0.002, X)
        for k in range(3):
            bar(s, (0.139, 0.784 - 0.030 * k, 0.298 + 0.012 * k), (0.139, 0.732 - 0.030 * k, 0.330 + 0.006 * k),
                0.006, 0.010, frame_, 0.002, X)
        for p in ((0.838, 0.050), (0.866, 0.240), (0.665, 0.322)):
            disc(s, (0.140, p[0], p[1]), X, 0.008, 0.008, steel, 6, 0.001)
        tube(s, (0.104, p[0] + 0.11, 0.17), (0.125, p[0] + 0.11, 0.17), 0.008, frame_, 8)
        # Painel lateral sob o assento.
        side_plate(s, [(-0.520, 0.800), (-0.155, 0.806), (-0.080, 0.720), (-0.150, 0.565), (-0.250, 0.610),
                       (-0.400, 0.735)], 0.104, 0.116, shell)
        side_plate(s, [(-0.385, 0.770), (-0.180, 0.775), (-0.150, 0.690), (-0.250, 0.665)], 0.116, 0.119, m["shell_dark"])

    both(part, shroud)
    # Tampa entre os dois painéis, à frente do assento.
    rows = []
    for z, y, w in ((0.035, 0.868, 0.090), (0.215, 0.902, 0.118), (0.300, 0.884, 0.100), (0.330, 0.866, 0.060)):
        rows.append([Vector((x, y + dy, z)) for x, dy in ((-w, -0.020), (-w * 0.55, 0.004), (w * 0.55, 0.004), (w, -0.020),
                                                          (w * 0.55, -0.026), (-w * 0.55, -0.026))])
    loft(part, rows, shell)
    # Assento corrido a 0,90 m, com costura e nervuras.
    seat = [(-0.625, 0.892, 0.052, 0.038), (-0.560, 0.904, 0.082, 0.056), (-0.420, 0.900, 0.090, 0.062),
            (-0.250, 0.899, 0.078, 0.062), (-0.100, 0.901, 0.064, 0.058), (0.010, 0.910, 0.056, 0.050),
            (0.070, 0.900, 0.040, 0.030)]
    rows = []
    for z, top, w, h in seat:
        rows.append([Vector((x, y, z)) for x, y in
                     ((-w * 0.9, top - h), (w * 0.9, top - h), (w, top - h * 0.45), (w * 0.82, top - 0.008), (w * 0.45, top),
                      (-w * 0.45, top), (-w * 0.82, top - 0.008), (-w, top - h * 0.45))])
    loft(part, rows, m["seat"])
    for side in (-1, 1):
        sweep(part, [(side * w * 1.01, top - h * 0.45, z) for z, top, w, h in seat], 0.0030, m["stitch"], 6)
    for z in (-0.50, -0.44, -0.38, -0.32, -0.26):
        box(part, (0.094, 0.004, 0.010), (0, 0.9005, z), rubber, 0.001)
    # Guarda-lamas traseiro, farolim, piscas e suporte da chapa.
    rows = []
    for z, y, w, drop in ((-0.480, 0.838, 0.098, 0.040), (-0.650, 0.868, 0.092, 0.042), (-0.800, 0.878, 0.080, 0.040),
                          (-0.930, 0.866, 0.062, 0.032), (-1.035, 0.835, 0.036, 0.018)):
        c = [Vector((-w, y - drop, z)), Vector((-w * 0.6, y - 0.006, z)), Vector((0, y + 0.008, z)),
             Vector((w * 0.6, y - 0.006, z)), Vector((w, y - drop, z))]
        rows.append(c + [p - Y * 0.008 for p in reversed(c)])
    loft(part, rows, shell)
    box(part, (0.090, 0.040, 0.045), (0, 0.790, -0.945), case, 0.012)
    box(part, (0.068, 0.028, 0.012), (0, 0.790, -0.972), m["tail"], 0.006)
    for side in (-1, 1):
        sweep(part, [(side * 0.040, 0.820, -0.860), (side * 0.115, 0.812, -0.872)], 0.0060, rubber, 8)
        lathe(part, [(0, -0.022), (0.014, -0.016), (0.018, 0.004), (0.010, 0.020), (0, 0.022)], m["amber"], 12,
              frame((side * 0.126, 0.812, -0.874), Z) @ rot(X, 90))
    bar(part, (0, 0.830, -0.890), (0, 0.724, -0.990), 0.050, 0.014, case, 0.004)
    panel(part, [Vector(p) for p in ((-0.070, 0.752, -0.984), (0.070, 0.752, -0.984), (0.070, 0.674, -1.040),
                                     (-0.070, 0.674, -1.040))], 0.006, m["plate"])
    # Pegas traseiras.
    sweep(part, [(0.095, 0.800, -0.560), (0.112, 0.882, -0.640), (0.092, 0.888, -0.780), (0.000, 0.888, -0.815),
                 (-0.092, 0.888, -0.780), (-0.112, 0.882, -0.640), (-0.095, 0.800, -0.560)], 0.0095, alu, 10, 0.05)
    # Balanceiro e amortecedor traseiro com mola.
    rocker = Vector((0, 0.500, -0.150))
    for side in (-1, 1):
        side_plate(part, [(-0.195, 0.462), (-0.165, 0.440), (-0.115, 0.490), (-0.120, 0.525), (-0.165, 0.535),
                          (-0.200, 0.490)], side * 0.026 - 0.004, side * 0.026 + 0.004, m["bronze"],
                   [circle(-0.150, 0.500, 0.008, 8)])
    tube(part, (-0.125, rocker.y, rocker.z), (0.125, rocker.y, rocker.z), 0.009, steel, 10)
    low, high = Vector((0, 0.515, -0.185)), Vector((0, 0.775, -0.165))
    d = (high - low).normalized()
    tube(part, low, low + d * 0.10, 0.019, m["chrome"], 16)
    tube(part, low + d * 0.085, high, 0.029, case, 20)
    coil(part, low + d * 0.028, high - d * 0.050, 0.041, 0.0072, 7, m["spring"], 7, 14)
    for p, r in ((low + d * 0.022, 0.049), (high - d * 0.044, 0.049)):
        disc(part, p, d, r, 0.012, steel, 20, 0.002)
    for p in (low, high):
        disc(part, p, X, 0.017, 0.060, cast, 14, 0.003)
    tube(part, (-0.105, high.y, high.z), (0.105, high.y, high.z), 0.010, frame_, 10)
    tube(part, high + Vector((0, -0.03, -0.028)), high + Vector((0, -0.13, -0.050)), 0.018, m["bronze"], 16)
    # Poisa-pés dentados e pedal do travão.
    for side in (-1, 1):
        root = Vector((side * 0.140, 0.305, -0.075))
        tube(part, root, root + Vector((side * 0.030, 0.0, 0.010)), 0.014, steel, 12)
        for dz in (-0.020, 0.020):
            box(part, (0.085, 0.014, 0.007), (side * 0.205, 0.318, -0.062 + dz), steel, 0.002)
        for k in range(5):
            x = side * (0.166 + 0.019 * k)
            box(part, (0.006, 0.016, 0.048), (x, 0.316, -0.062), steel, 0.001)
            for dz in (-0.020, 0.0, 0.020):
                box(part, (0.006, 0.006, 0.006), (x, 0.327, -0.062 + dz), alu, 0.001)
    sweep(part, [(-0.150, 0.270, -0.060), (-0.160, 0.268, 0.060), (-0.175, 0.300, 0.110)], 0.0085, alu, 8, 0.02)
    box(part, (0.030, 0.014, 0.036), (-0.175, 0.306, 0.114), steel, 0.003)
    # Descanso lateral recolhido.
    pivot = Vector((0.152, 0.270, -0.140))
    disc(part, pivot, X, 0.022, 0.030, cast, 14, 0.003)
    bar(part, pivot + Vector((0.008, -0.004, -0.010)), (0.168, 0.232, -0.520), 0.018, 0.026, frame_, 0.006, X)
    box(part, (0.036, 0.014, 0.072), (0.172, 0.226, -0.540), frame_, 0.004, rot(X, -6))
    coil(part, pivot + Vector((0.020, -0.020, -0.150)), pivot + Vector((0.004, 0.028, -0.020)), 0.007, 0.0018, 16, steel, 5, 8)
    # Tomada de carga e interruptor geral.
    disc(part, (-0.141, 0.792, 0.200), X, 0.022, 0.012, rubber, 18, 0.003)
    disc(part, (-0.148, 0.792, 0.200), X, 0.014, 0.004, m["power"], 14, 0.001)
    return part


def cabra(out):
    reset()
    m = cabra_materials()
    finish("Chassis", (0, 0, 0), cabra_chassis(m), 34, 0.8)
    finish("Fork", HEAD_PIVOT, cabra_fork(m), 36, 0.6)
    finish("Swingarm", SWING_PIVOT, cabra_swingarm(m), 34, 0.6)
    for index, (axle, rear) in enumerate(((FRONT_AXLE, False), (REAR_AXLE, True))):
        part = Part()
        bike_wheel(part, m, rear)
        finish("Wheel_%d" % index, axle, placed(part, axle), 34, 0.6)
    export(out / "cabra.glb")
    return out / "cabra.glb"


# ================================================================ marmota

TRACK_X, TRACK_W = 1.075, 0.75
BELT, CAP = 0.025, 0.070            # espessura da correia e topo da garra, a partir da linha primitiva
ROAD_R, ROAD_Y = 0.36, 0.43         # ROAD_Y = ROAD_R + CAP: as garras assentam em y = 0
ROAD_Z = (1.70, 0.85, 0.0, -0.85, -1.70)
SPROCKET_R, TEETH = 0.33, 14
PITCH = 2 * math.pi * SPROCKET_R / TEETH
SPROCKET = (-2.32, 0.58)            # (z, y)
IDLER_R, IDLER_Y = 0.30, 0.55


def tangent(c0, r0, c1, r1, near):
    """Ângulo da normal exterior da tangente comum a dois círculos, na solução mais próxima de `near`."""
    dz, dy = c1[0] - c0[0], c1[1] - c0[1]
    base = math.atan2(dy, dz)
    spread = math.acos((r0 - r1) / math.hypot(dz, dy))
    options = [base + spread, base - spread]
    return min(options, key=lambda a: abs(math.remainder(a - near, 2 * math.pi)))


def track_path(idler_z):
    """Linha primitiva (face interior da correia): troços ('arc', centro, r, a0, a1) ou ('line', p, q, normal).

    Começa no apoio da roda da frente e anda para trás pelo solo, sobe ao carreto, volta por cima.
    """
    first, last, idler = (ROAD_Z[0], ROAD_Y), (ROAD_Z[-1], ROAD_Y), (idler_z, IDLER_Y)
    down = -math.pi / 2
    n1 = math.remainder(tangent(last, ROAD_R, SPROCKET, SPROCKET_R, -math.pi * 0.6), 2 * math.pi)
    n2 = math.remainder(tangent(SPROCKET, SPROCKET_R, idler, IDLER_R, math.pi / 2), 2 * math.pi)
    n3 = math.remainder(tangent(idler, IDLER_R, first, ROAD_R, -math.pi * 0.4), 2 * math.pi)

    def at(c, r, a):
        return (c[0] + r * math.cos(a), c[1] + r * math.sin(a))

    def arc_(c, r, a0, a1):
        sweep_ = (a0 - a1) % (2 * math.pi)  # sentido horário no plano (z, y)
        return ("arc", c, r, a0, a0 - sweep_)

    def line(c0, r0, c1, r1, a):
        return ("line", at(c0, r0, a), at(c1, r1, a), a)

    return [line(first, ROAD_R, last, ROAD_R, down), arc_(last, ROAD_R, down, n1),
            line(last, ROAD_R, SPROCKET, SPROCKET_R, n1), arc_(SPROCKET, SPROCKET_R, n1, n2),
            line(SPROCKET, SPROCKET_R, idler, IDLER_R, n2), arc_(idler, IDLER_R, n2, n3),
            line(idler, IDLER_R, first, ROAD_R, n3), arc_(first, ROAD_R, n3, down)]


def length_of(seg):
    if seg[0] == "arc":
        return seg[2] * (seg[3] - seg[4])
    return math.dist(seg[1], seg[2])


def solve_idler():
    """Posição da roda guia que faz a volta medir um número inteiro de elos."""
    def total(z):
        return sum(length_of(s) for s in track_path(z))

    links = round(total(2.30) / PITCH) + 1  # o elo a mais afasta a roda guia do primeiro apoio
    low, high = 2.05, 2.55
    assert total(low) < links * PITCH < total(high), (total(low), links * PITCH, total(high))
    for _ in range(80):
        mid = (low + high) / 2
        low, high = (mid, high) if total(mid) < links * PITCH else (low, mid)
    assert abs(total(low) - links * PITCH) < 1e-6
    assert math.dist((low, IDLER_Y), (ROAD_Z[0], ROAD_Y)) > IDLER_R + ROAD_R + 0.01
    return low, links


IDLER_Z, LINKS = solve_idler()
IDLER = (IDLER_Z, IDLER_Y)


def track_samples():
    """[(s, z, y, nz, ny)] ao longo da volta; o último repete o primeiro. A costura fica no troço do solo."""
    out, s = [], 0.0
    for seg in track_path(IDLER_Z):
        length = length_of(seg)
        if seg[0] == "line":
            n = (math.cos(seg[3]), math.sin(seg[3]))
            out.append((s, seg[1][0], seg[1][1], *n))
        else:
            steps = max(1, int(math.ceil((seg[3] - seg[4]) / math.radians(9))))
            for i in range(steps):
                a = seg[3] + (seg[4] - seg[3]) * i / steps
                out.append((s + length * i / steps, seg[1][0] + seg[2] * math.cos(a), seg[1][1] + seg[2] * math.sin(a),
                            math.cos(a), math.sin(a)))
        s += length
    first = out[0]
    out.append((s, *first[1:]))
    return out


# -------- textura da lagarta: um elo por repetição em V; em U um atlas de quatro faixas

ATLAS_W, ATLAS_H = 1024, 256
# (u0, u1) de cada faixa do atlas
U_BELT, U_TIP, U_SIDE, U_IN = (0.004, 0.371), (0.379, 0.496), (0.629, 0.746), (0.754, 0.996)
U_FLANGE = (0.504, 0.621)
# Larguras da barra ao longo do passo (fração de V, centrada em 0,5).
W_FLANGE, W_BAR, W_CORE = 0.66, 0.30, 0.52


def srgb_image(name, rgba, data=False):
    h, w, _ = rgba.shape
    img = bpy.data.images.new(name, w, h, alpha=True)
    if data:
        img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(rgba.astype(np.float32).ravel())
    img.pack()
    return img


def track_images():
    rng = np.random.default_rng(37)
    cols = (np.arange(ATLAS_W) + 0.5) / ATLAS_W
    v = (np.arange(ATLAS_H) + 0.5) / ATLAS_H
    color = np.zeros((ATLAS_H, ATLAS_W, 4))
    color[..., 3] = 1.0
    height = np.zeros((ATLAS_H, ATLAS_W))
    rough = np.zeros((ATLAS_H, ATLAS_W))
    metal = np.zeros((ATLAS_H, ATLAS_W))
    grain = rng.random((ATLAS_H, ATLAS_W))

    def srgb(c):
        return np.array([x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055 for x in c])

    rubber, steel, polish, dark = (srgb(c) for c in ((0.018, 0.018, 0.020), (0.23, 0.24, 0.25), (0.55, 0.56, 0.57),
                                                     (0.050, 0.052, 0.056)))

    def fill(mask, base, r, met, h=0.0):
        color[..., :3][mask] = base
        rough[mask] = r
        metal[mask] = met
        height[mask] = h

    def band_(u_range):
        inside = (cols >= u_range[0] - 0.004) & (cols < u_range[1] + 0.004)
        local = np.clip((cols - u_range[0]) / (u_range[1] - u_range[0]), 0, 1)
        return np.broadcast_to(inside, (ATLAS_H, ATLAS_W)), np.broadcast_to(local, (ATLAS_H, ATLAS_W))

    dist = np.broadcast_to(np.abs(v - 0.5)[:, None], (ATLAS_H, ATLAS_W))  # distância ao centro da barra
    # Face exterior: borracha com cordões longitudinais e a base aparafusada da barra.
    inside, t = band_(U_BELT)
    fill(inside, rubber, 0.86, 0.0)
    across = (t - 0.5) * TRACK_W
    cords = inside & (np.abs(((across / 0.045) % 1.0) - 0.5) < 0.16)
    height[cords] = 1.2
    rough[cords] = 0.74
    flange = inside & (dist < W_FLANGE / 2)
    fill(flange, dark, 0.52, 0.75, 2.6)
    for centre in (0.075, 0.180, 0.285):
        for sign in (-1, 1):
            d = np.hypot((across - sign * centre) / 0.0125, (np.broadcast_to(v[:, None], across.shape) - 0.22) * PITCH / 0.0125)
            fill(inside & (d < 1.0), polish, 0.34, 0.95, 4.2)
    fill(inside & (dist < W_BAR / 2), steel, 0.44, 0.85, 5.0)
    # Topo da garra: só a barra, polida pelo uso, com a aresta escura.
    inside, t = band_(U_TIP)
    color[..., 3][inside] = 0.0
    bar_ = inside & (dist < W_BAR / 2)
    color[..., 3][bar_] = 1.0
    fill(bar_, polish, 0.30, 0.95, 2.0)
    fill(inside & (dist >= W_BAR / 2 - 0.035) & (dist < W_BAR / 2), steel, 0.45, 0.85, 0.5)
    color[..., :3][~bar_ & inside] = steel
    # Só a base aparafusada: camada ao nível do rebordo da barra.
    inside, t = band_(U_FLANGE)
    color[..., 3][inside] = 0.0
    base_ = inside & (dist < W_FLANGE / 2)
    color[..., 3][base_] = 1.0
    color[..., :3][inside] = dark
    fill(base_, dark, 0.52, 0.75, 1.0)
    # Perfil lateral da barra: U é a altura acima da linha primitiva.
    inside, t = band_(U_SIDE)
    h = t * CAP
    half = np.where(h < BELT, W_CORE / 2, np.where(h < 0.038, W_FLANGE / 2, W_BAR / 2))
    color[..., 3][inside] = 0.0
    solid = inside & (dist < half)
    color[..., 3][solid] = 1.0
    color[..., :3][inside] = steel
    rough[inside] = 0.44
    metal[inside] = 0.85
    fill(solid & (h < 0.038), dark, 0.52, 0.75)
    fill(solid & (h > CAP - 0.008), polish, 0.32, 0.95)
    # Face interior: a barra por dentro, entre as duas correias.
    inside, t = band_(U_IN)
    color[..., 3][inside] = 0.0
    core = inside & (dist < W_CORE / 2)
    color[..., 3][core] = 1.0
    color[..., :3][inside] = dark
    fill(core, dark, 0.55, 0.75, 1.0)

    wear = (grain - 0.5)
    color[..., :3] = np.clip(color[..., :3] * (1.0 + 0.16 * wear[..., None]), 0, 1)
    rough = np.clip(rough + 0.14 * wear, 0.05, 1.0)
    orm = np.ones((ATLAS_H, ATLAS_W, 4))
    orm[..., 1] = rough
    orm[..., 2] = metal
    soft = height.copy()
    for axis in (0, 1):
        for shift in (-2, -1, 1, 2):
            soft += np.roll(height, shift, axis)
    soft /= 9.0
    nx = -(np.roll(soft, -1, 1) - np.roll(soft, 1, 1)) * 0.35
    ny = -(np.roll(soft, -1, 0) - np.roll(soft, 1, 0)) * 0.35
    normal = np.ones((ATLAS_H, ATLAS_W, 4))
    normal[..., :3] = encode_normal(nx, ny)
    return (srgb_image("track_color", color), srgb_image("track_orm", orm, True),
            srgb_image("track_normal", normal, True))


def track_material(name, images):
    color, orm, normal = images
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = False
    tree = m.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")

    def tex(img):
        item = tree.nodes.new("ShaderNodeTexImage")
        item.image = img
        return item

    base = tex(color)
    tree.links.new(base.outputs["Color"], shader.inputs["Base Color"])
    cut = tree.nodes.new("ShaderNodeMath")
    cut.operation = "GREATER_THAN"
    cut.inputs[1].default_value = 0.5
    tree.links.new(base.outputs["Alpha"], cut.inputs[0])
    tree.links.new(cut.outputs[0], shader.inputs["Alpha"])
    split = tree.nodes.new("ShaderNodeSeparateColor")
    tree.links.new(tex(orm).outputs["Color"], split.inputs["Color"])
    tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
    tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
    bump = tree.nodes.new("ShaderNodeNormalMap")
    tree.links.new(tex(normal).outputs["Color"], bump.inputs["Color"])
    tree.links.new(bump.outputs["Normal"], shader.inputs["Normal"])
    return m


def track(name, x, mat):
    """Lagarta em torno de `x`: duas correias sólidas, barras em lâminas recortadas e tiras de topo."""
    samples = track_samples()
    verts, faces, uvs = [], [], []

    def strip(a, b):
        """Faixa entre os pontos de secção a e b: (desvio em x, altura, u). A normal é (b - a) x percurso."""
        base = len(verts)
        for s, z, y, nz, ny in samples:
            for dx, h, u in (a, b):
                verts.append(Vector((x + dx, y + ny * h, z + nz * h)))
                uvs.append((u, s / PITCH))
        for i in range(len(samples) - 1):
            p = base + 2 * i
            faces.append([p, p + 1, p + 3, p + 2])

    def u_of(band_, t):
        return band_[0] + (band_[1] - band_[0]) * t

    def across(dx):
        return dx / TRACK_W + 0.5

    half = TRACK_W / 2
    # Duas correias de borracha (secção constante fechada), com o carreto a passar entre elas.
    for x0, x1 in ((-0.340, -0.068), (0.068, 0.340)):
        outer0, outer1 = (x0, BELT, u_of(U_BELT, across(x0))), (x1, BELT, u_of(U_BELT, across(x1)))
        strip(outer1, outer0)
        dull = u_of(U_BELT, across(0.0) - 0.0285)  # borracha lisa
        inner0, inner1 = (x0, 0.0, dull), (x1, 0.0, dull)
        strip(inner0, inner1)
        strip((x0, BELT, dull), (x0, 0.0, dull))
        strip((x1, 0.0, dull), (x1, BELT, dull))
    # Lâminas do perfil da barra.
    slices = 33
    for i in range(slices):
        dx = -half + TRACK_W * i / (slices - 1)
        strip((dx, 0.0, u_of(U_SIDE, 0.0)), (dx, CAP, u_of(U_SIDE, 1.0)))
    # Base aparafusada e topo da garra, a toda a largura; face interior entre as correias.
    for x0, x1 in ((-half, -0.340), (0.340, half), (-0.068, 0.068)):
        strip((x1, BELT + 0.001, u_of(U_IN, across(x1))), (x0, BELT + 0.001, u_of(U_IN, across(x0))))
    # Camadas intermédias: dão corpo à garra vista de cima ou em escorço.
    strip((half, 0.038, u_of(U_FLANGE, 1.0)), (-half, 0.038, u_of(U_FLANGE, 0.0)))
    for h in (0.043, 0.049, 0.054, 0.059, 0.0645, CAP):
        strip((half, h, u_of(U_TIP, 1.0)), (-half, h, u_of(U_TIP, 0.0)))
    strip((-0.068, 0.0015, u_of(U_IN, 0.3)), (0.068, 0.0015, u_of(U_IN, 0.7)))

    part = Part()
    part.add(verts, faces, mat, orient=False)
    item = node(name, (0, 0, 0), part, 30)
    layer = item.data.uv_layers.new(name="UVMap")
    for loop in item.data.loops:
        u, rows = uvs[loop.vertex_index]
        layer.data[loop.index].uv = (u, 1.0 - rows)  # o exportador volta a inverter: V do glTF = elos
    return item


def marmota_materials():
    return {
        "red": worn("marmota_red", (0.48, 0.018, 0.012), 0.25, 0.34, 201),
        "red_dark": worn("marmota_red_dark", (0.20, 0.010, 0.008), 0.25, 0.46, 203),
        "white": worn("marmota_white", (0.68, 0.69, 0.66), 0.05, 0.40, 205),
        "frame": worn("marmota_frame", (0.030, 0.033, 0.040), 0.55, 0.50, 207),
        "steel": worn("marmota_steel", (0.30, 0.31, 0.32), 0.90, 0.44, 209),
        "alu": worn("marmota_alu", (0.60, 0.61, 0.63), 0.90, 0.38, 211),
        "chrome": material("marmota_chrome", (0.80, 0.81, 0.83), 1.0, 0.12),
        "tyre": worn("marmota_tyre", (0.016, 0.016, 0.017), 0.0, 0.84, 213),
        "rim": worn("marmota_rim", (0.55, 0.56, 0.54), 0.60, 0.42, 215),
        "rubber": material("marmota_rubber", (0.012, 0.012, 0.013), 0.0, 0.78),
        "floor": worn("marmota_floor", (0.085, 0.090, 0.095), 0.50, 0.66, 217),
        "seat": worn("marmota_seat", (0.040, 0.046, 0.058), 0.0, 0.86, 219),
        "trim": material("marmota_trim", (0.28, 0.29, 0.29), 0.0, 0.70),
        "glass": glazing("marmota_glass", (0.060, 0.120, 0.150), 0.24),
        "canvas": worn("marmota_canvas", (0.30, 0.24, 0.13), 0.0, 0.88, 221),
        "yellow": worn("marmota_yellow", (0.86, 0.50, 0.008), 0.15, 0.46, 223),
        "lens": material("marmota_lens", (0.012, 0.018, 0.030), 0.4, 0.06),
        "lamp": material("lamp", (0.90, 0.92, 0.95), 0.1, 0.12, emit=(0.55, 0.55, 0.50)),
        "tail": material("tail_lamp", (0.45, 0.01, 0.005), 0.1, 0.18, emit=(0.18, 0.0, 0.0)),
        "beacon": material("marmota_beacon", (0.90, 0.34, 0.004), 0.1, 0.18, emit=(0.60, 0.20, 0.0)),
        "screen": material("marmota_screen", (0.005, 0.040, 0.050), 0.1, 0.12, emit=(0.01, 0.22, 0.25)),
    }


def tyre_wheel(part, m, radius, width, x, lugs=True):
    """Pneu com jante funda, em torno da origem, centrado em `x`."""
    w = width / 2
    carcass = [(-w * 0.80, radius * 0.66), (-w, radius * 0.76), (-w, radius * 0.90), (-w * 0.82, radius - 0.012),
               (-w * 0.55, radius), (w * 0.55, radius), (w * 0.82, radius - 0.012), (w, radius * 0.90),
               (w, radius * 0.76), (w * 0.80, radius * 0.66), (-w * 0.80, radius * 0.66)]
    turned_x(part, carcass, m["tyre"], 32, (x, 0, 0))
    for side in (-1, 1):
        ring(part, (x + side * w, 0, 0), X, radius * 0.83, 0.005, m["tyre"], 32, 4)
    turned_x(part, [(-w * 0.82, radius * 0.66), (-w * 0.82, radius * 0.69), (-w * 0.62, radius * 0.64),
                    (-0.012, radius * 0.42), (0.012, radius * 0.42), (w * 0.62, radius * 0.64), (w * 0.82, radius * 0.69),
                    (w * 0.82, radius * 0.66), (w * 0.55, radius * 0.60), (0.012, radius * 0.30), (-0.012, radius * 0.30),
                    (-w * 0.55, radius * 0.60), (-w * 0.82, radius * 0.66)], m["rim"], 24, (x, 0, 0))


def road_wheel(part, m, radius):
    """Roda dupla com o cubo virado para fora (+x); o intervalo ao meio dá passagem ao carreto."""
    for x in (-0.195, 0.195):
        tyre_wheel(part, m, radius, 0.170, x)
    turned_x(part, [(-0.240, 0.0), (-0.240, 0.062), (-0.200, 0.085), (0.200, 0.085), (0.215, 0.070), (0.215, 0.0)],
             m["frame"], 24)
    turned_x(part, [(0.200, 0.0), (0.200, radius * 0.34), (0.228, radius * 0.30), (0.236, radius * 0.16),
                    (0.262, radius * 0.14), (0.268, 0.0)], m["rim"], 24)
    bolts(part, (0.227, 0, 0), X, radius * 0.24, 8, 0.011, m["steel"], 0.014)
    for k in range(6):
        a = 2 * math.pi * k / 6
        disc(part, polar(0, 0, radius * 0.47, a, 0.232), X, radius * 0.085, 0.012, m["rubber"], 12, 0.002)


def sprocket_part(m):
    """Carreto central de 14 dentes, com a fase certa para os vãos da lagarta, mais aros laterais."""
    part = Part()
    # Arco do carreto: comprimento de arco no ponto de entrada, para os dentes caírem em s = k * PITCH.
    s = 0.0
    for seg in track_path(IDLER_Z):
        if seg[0] == "arc" and seg[1] == SPROCKET:
            entry = seg[3]
            break
        s += length_of(seg)
    phase = entry - (math.ceil(s / PITCH - 1e-9) * PITCH - s) / SPROCKET_R
    step = 2 * math.pi / TEETH
    outline = []
    for k in range(TEETH):
        a = phase - step * k
        for f, r in ((0.30, SPROCKET_R - 0.034), (0.14, SPROCKET_R + 0.028), (0.06, SPROCKET_R + 0.040),
                     (-0.06, SPROCKET_R + 0.040), (-0.14, SPROCKET_R + 0.028), (-0.30, SPROCKET_R - 0.034),
                     (-0.50, SPROCKET_R - 0.040)):
            outline.append((r * math.cos(a + step * f), r * math.sin(a + step * f)))
    holes = [circle(0.175 * math.cos(2 * math.pi * k / 6), 0.175 * math.sin(2 * math.pi * k / 6), 0.058, 16)
             for k in range(6)]
    side_plate(part, outline, -0.030, 0.030, m["steel"], holes)
    turned_x(part, [(-0.110, 0.0), (-0.110, 0.095), (-0.060, 0.120), (0.060, 0.120), (0.110, 0.095), (0.110, 0.0)],
             m["frame"], 28)
    turned_x(part, [(0.100, 0.0), (0.100, 0.080), (0.170, 0.062), (0.205, 0.040), (0.210, 0.0)], m["red"], 24)
    bolts(part, (0.109, 0, 0), X, 0.092, 10, 0.009, m["alu"], 0.012)
    bolts(part, (0.029, 0, 0), X, 0.248, 12, 0.012, m["alu"], 0.012)
    return part


def seat(part, at, m, width=0.48):
    x, y, z = at
    frame_, seat_ = m["frame"], m["seat"]
    box(part, (width, 0.11, 0.46), (x, y, z), seat_, 0.040, rot(X, -4))
    lean = rot(X, -10)
    base = move((x, y + 0.04, z - 0.23)) @ lean
    box(part, (width, 0.56, 0.10), base @ Vector((0, 0.30, 0)), seat_, 0.040, lean)
    box(part, (width * 0.55, 0.15, 0.09), base @ Vector((0, 0.68, 0.01)), seat_, 0.040, lean)
    for side in (-1, 1):
        box(part, (0.075, 0.46, 0.14), base @ Vector((side * (width / 2 - 0.035), 0.31, 0.040)), m["trim"], 0.030, lean)
        box(part, (0.070, 0.13, 0.40), (x + side * (width / 2 - 0.035), y + 0.035, z + 0.01), m["trim"], 0.028)
        tube(part, base @ Vector((side * 0.07, 0.56, 0)), base @ Vector((side * 0.07, 0.66, 0.01)), 0.012, m["alu"], 8)
    box(part, (width * 0.7, y - 1.20, 0.32), (x, (y - 0.04 + 1.18) / 2, z), frame_, 0.02)


# cabina: perfil lateral (z) e meias larguras
FLOOR, SILL, HEAD = 1.19, 1.74, 2.46
BACK_Z, FRONT_LOW, FRONT_TOP, MID_Z = -0.22, 2.22, 1.92, 0.93
HW_LOW, HW_SILL, HW_HEAD = 1.14, 1.14, 1.03


def pane(part, m, corners, inset=0.030):
    """Vidro translúcido com vedante de borracha, dentro do vão definido por quatro cantos."""
    pts = [Vector(p) for p in corners]
    centre = sum(pts, Vector()) / 4
    normal = (pts[1] - pts[0]).cross(pts[3] - pts[0]).normalized()
    inner = [p + (centre - p).normalized() * inset for p in pts]
    loft(part, [[p - normal * 0.004 for p in inner], [p + normal * 0.004 for p in inner]], m["glass"])
    sweep(part, inner, 0.020, m["rubber"], 8, closed=True)


def cab(part, m):
    red, white, frame_, alu, rubber = m["red"], m["white"], m["frame"], m["alu"], m["rubber"]
    # Piso, antepara dianteira e traseira baixas, painéis laterais com espessura.
    box(part, (2 * HW_LOW - 0.02, 0.06, FRONT_LOW - BACK_Z), (0, FLOOR - 0.03, (FRONT_LOW + BACK_Z) / 2), m["floor"], 0.012)

    def low_side(s):
        x = HW_LOW - 0.025
        box(s, (0.05, SILL - FLOOR + 0.04, FRONT_LOW - BACK_Z), (x, (FLOOR + SILL) / 2, (FRONT_LOW + BACK_Z) / 2), red, 0.015)
        box(s, (0.016, SILL - FLOOR - 0.06, FRONT_LOW - BACK_Z - 0.08), (x - 0.033, (FLOOR + SILL) / 2,
            (FRONT_LOW + BACK_Z) / 2), m["trim"], 0.004)
        # Portas: recorte, puxador, dobradiças e pega de apoio; friso branco.
        sweep(s, [(HW_LOW + 0.002, FLOOR + 0.07, MID_Z + 0.09), (HW_LOW + 0.002, SILL - 0.02, MID_Z + 0.09),
                  (HW_LOW + 0.002, SILL - 0.02, 2.08), (HW_LOW + 0.002, FLOOR + 0.07, 2.08)], 0.007, rubber, 6, 0.06, True)
        box(s, (0.030, 0.040, 0.150), (HW_LOW + 0.012, 1.60, MID_Z + 0.24), frame_, 0.012)
        box(s, (0.010, 0.022, 0.100), (HW_LOW + 0.030, 1.60, MID_Z + 0.24), alu, 0.004)
        for y in (1.34, 1.64):
            disc(s, (HW_LOW + 0.008, y, 2.09), Y, 0.018, 0.10, frame_, 10, 0.003)
        for z0, z1 in ((BACK_Z + 0.04, MID_Z), (MID_Z + 0.12, 2.04)):
            box(s, (0.008, 0.11, z1 - z0), (HW_LOW + 0.002, 1.40, (z0 + z1) / 2), white, 0.002)
        sweep(s, [(HW_LOW + 0.000, 1.76, MID_Z - 0.03), (HW_LOW + 0.075, 1.78, MID_Z - 0.03),
                  (HW_SILL + 0.030, 2.30, MID_Z - 0.03), (HW_HEAD - 0.005, 2.34, MID_Z - 0.03)], 0.016, alu, 10, 0.04)
        # Montantes A, B e C, com o peitoril e a cimalha.
        a_low, a_top = Vector((HW_SILL - 0.045, SILL, FRONT_LOW - 0.04)), Vector((HW_HEAD - 0.045, HEAD, FRONT_TOP - 0.02))
        b_low, b_top = Vector((HW_SILL - 0.045, SILL, MID_Z)), Vector((HW_HEAD - 0.045, HEAD, MID_Z))
        c_low, c_top = Vector((HW_SILL - 0.045, SILL, BACK_Z + 0.05)), Vector((HW_HEAD - 0.045, HEAD, BACK_Z + 0.05))
        for low, top, w in ((a_low, a_top, 0.075), (b_low, b_top, 0.095), (c_low, c_top, 0.095)):
            bar(s, low - Y * 0.02, top + Y * 0.02, w, w, frame_, 0.022, Z)
        bar(s, a_low, c_low, 0.085, 0.055, red, 0.018)
        bar(s, a_top + Y * 0.01, c_top + Y * 0.01, 0.085, 0.070, frame_, 0.022)
        out = Vector((0.028, 0, 0))
        for front_low, front_top, rear_low, rear_top in ((a_low, a_top, b_low, b_top), (b_low, b_top, c_low, c_top)):
            pane(s, m, [rear_low + out + Vector((0, 0.03, 0.05)), front_low + out + Vector((0, 0.03, -0.05)),
                        front_top + out + Vector((0, -0.03, -0.05)), rear_top + out + Vector((0, -0.03, 0.05))])
        # Espelho retrovisor em braço tubular.
        root = Vector((HW_SILL - 0.01, 1.82, 2.19))
        head_ = Vector((1.375, 2.02, 2.42))
        sweep(s, [root, root + Vector((0.20, 0.03, 0.20)), head_ + Vector((0, -0.10, 0.0))], 0.015, frame_, 10, 0.08)
        sweep(s, [root + Vector((-0.05, 0.34, -0.11)), root + Vector((0.20, 0.31, 0.19)), head_ + Vector((0, 0.11, 0.0))],
              0.012, frame_, 10, 0.08)
        box(s, (0.135, 0.300, 0.060), head_, frame_, 0.028)
        box(s, (0.112, 0.270, 0.008), head_ + Vector((0, 0, -0.033)), m["chrome"], 0.003)

    both(part, low_side)
    box(part, (2 * HW_LOW - 0.05, SILL - FLOOR + 0.04, 0.055), (0, (FLOOR + SILL) / 2, FRONT_LOW - 0.028), red, 0.016)
    box(part, (2 * HW_LOW - 0.05, SILL - FLOOR + 0.04, 0.055), (0, (FLOOR + SILL) / 2, BACK_Z + 0.028), red, 0.016)
    sweep(part, [(-HW_SILL + 0.05, SILL, FRONT_LOW - 0.04), (HW_SILL - 0.05, SILL, FRONT_LOW - 0.04)], 0.030, red, 10)
    sweep(part, [(-HW_SILL + 0.05, SILL, BACK_Z + 0.05), (HW_SILL - 0.05, SILL, BACK_Z + 0.05)], 0.030, red, 10)
    for z in (FRONT_TOP - 0.02, BACK_Z + 0.05):
        bar(part, (-HW_HEAD + 0.05, HEAD + 0.005, z), (HW_HEAD - 0.05, HEAD + 0.005, z), 0.070, 0.070, frame_, 0.022)
    # Para-brisas em duas folhas e óculo traseiro.
    for x0, x1 in ((0.025, 1.0), (-1.0, -0.025)):
        def corner(x, top):
            hw = HW_HEAD if top else HW_SILL
            return Vector((x * (hw - 0.08), HEAD - 0.035 if top else SILL + 0.035,
                           (FRONT_TOP - 0.02 if top else FRONT_LOW - 0.045)))
        pane(part, m, [corner(x0, False), corner(x1, False), corner(x1, True), corner(x0, True)], 0.022)
    bar(part, (0, SILL, FRONT_LOW - 0.045), (0, HEAD, FRONT_TOP - 0.02), 0.055, 0.045, frame_, 0.012, Z)
    pane(part, m, [(-0.92, SILL + 0.07, BACK_Z + 0.035), (0.92, SILL + 0.07, BACK_Z + 0.035),
                   (0.86, HEAD - 0.07, BACK_Z + 0.035), (-0.86, HEAD - 0.07, BACK_Z + 0.035)])
    # Limpa-para-brisas.
    slope = Vector((0, HEAD - SILL, FRONT_TOP - FRONT_LOW)).normalized()
    out = Vector((0, -slope.z, slope.y))
    for x in (-0.55, 0.50):
        foot = Vector((x, SILL + 0.01, FRONT_LOW - 0.028)) + out * 0.030
        tip = foot + slope * 0.46 + X * 0.22
        disc(part, foot, out, 0.026, 0.030, frame_, 14, 0.004)
        tube(part, foot + out * 0.012, tip + out * 0.022, 0.0070, frame_, 8)
        bar(part, tip + out * 0.012 - slope * 0.20 - X * 0.05, tip + out * 0.012 + slope * 0.15 + X * 0.04, 0.016, 0.018,
            rubber, 0.004, out)
    # Tejadilho branco abaulado, com friso e goteira.
    rows = []
    for z, hw, top in ((BACK_Z - 0.06, 1.02, 2.555), (BACK_Z + 0.06, 1.09, 2.60), (1.60, 1.09, 2.60),
                       (FRONT_TOP + 0.04, 1.075, 2.585), (FRONT_TOP + 0.16, 1.02, 2.535)):
        rows.append([Vector((x, y, z)) for x, y in ((-hw, HEAD + 0.03), (hw, HEAD + 0.03), (hw, HEAD + 0.075),
                                                    (hw - 0.10, top - 0.015), (hw * 0.45, top), (-hw * 0.45, top),
                                                    (-hw + 0.10, top - 0.015), (-hw, HEAD + 0.075))])
    loft(part, rows, white)
    both(part, lambda s: sweep(s, [(1.093, HEAD + 0.050, BACK_Z + 0.06), (1.093, HEAD + 0.050, 1.95)], 0.016, red, 8))
    # Barra de luzes no tejadilho.
    for side in (-1, 1):
        bar(part, (side * 0.82, 2.575, 1.72), (side * 0.82, 2.645, 1.76), 0.045, 0.060, frame_, 0.008, Z)
    box(part, (1.82, 0.060, 0.080), (0, 2.655, 1.75), frame_, 0.018)
    for k in range(8):
        x = -0.77 + 0.22 * k
        box(part, (0.165, 0.092, 0.075), (x, 2.668, 1.815), frame_, 0.022)
        box(part, (0.138, 0.066, 0.008), (x, 2.668, 1.855), m["lamp"], 0.003)
    # Farol rotativo, antenas e faróis de trabalho traseiros.
    disc(part, (0.62, 2.615, 0.20), Y, 0.085, 0.036, frame_, 20, 0.006)
    lathe(part, [(0, 0), (0.068, 0), (0.062, 0.075), (0.045, 0.108), (0, 0.118)], m["beacon"], 20, move((0.62, 2.632, 0.20)))
    for x, h in ((-0.70, 0.138), (-0.84, 0.115)):
        disc(part, (x, 2.605, 0.05), Y, 0.026, 0.028, frame_, 12, 0.004)
        tube(part, (x, 2.61, 0.05), (x, 2.61 + h, 0.02), 0.0055, frame_, 8)
    for side in (-1, 1):
        box(part, (0.17, 0.10, 0.075), (side * 0.72, 2.505, BACK_Z - 0.070), frame_, 0.025)
        box(part, (0.135, 0.070, 0.008), (side * 0.72, 2.505, BACK_Z - 0.110), m["lamp"], 0.003)
    # Interior: duas filas de bancos, tablier, volante, alavancas, ecrã e extintor.
    for x in (0.52, -0.52):
        seat(part, (x, 1.52, 1.36), m)
    for x in (0.66, 0.0, -0.66):
        seat(part, (x, 1.52, 0.30), m, 0.54)
    box(part, (2.06, 0.20, 0.34), (0, 1.66, 2.00), m["trim"], 0.060)
    box(part, (2.06, 0.07, 0.40), (0, 1.775, 2.00), frame_, 0.028)
    box(part, (0.52, 0.46, 0.60), (0, 1.42, 1.88), m["trim"], 0.060)
    box(part, (0.34, 0.16, 0.050), (0.52, 1.875, 1.95), frame_, 0.018, rot(X, 16))
    box(part, (0.29, 0.12, 0.006), (0.52, 1.878, 1.920), m["screen"], 0.002, rot(X, 16))
    box(part, (0.24, 0.15, 0.030), (0.0, 1.885, 2.00), frame_, 0.012, rot(Y, 20))
    box(part, (0.20, 0.11, 0.006), (-0.006, 1.885, 1.982), m["screen"], 0.002, rot(Y, 20))
    wheel_at = Vector((0.52, 1.83, 1.76))
    axis = Vector((0, 0.55, -0.83)).normalized()
    ring(part, wheel_at, axis, 0.175, 0.019, rubber, 32, 8)
    for a in (0, 120, 240):
        d = frame(wheel_at, axis).to_3x3() @ Vector((math.sin(math.radians(a)), math.cos(math.radians(a)), 0))
        tube(part, wheel_at, wheel_at + d * 0.17, 0.011, frame_, 8)
    disc(part, wheel_at, axis, 0.048, 0.040, frame_, 18, 0.008)
    tube(part, wheel_at - axis * 0.01, (0.52, 1.60, 2.00), 0.022, frame_, 10)
    for x, z in ((0.08, 1.52), (-0.07, 1.56)):
        tube(part, (x, 1.33, z), (x, 1.68, z - 0.10), 0.012, m["alu"], 8)
        lathe(part, [(0, -0.032), (0.026, -0.022), (0.032, 0.004), (0.020, 0.030), (0, 0.034)], rubber, 14,
              move((x, 1.70, z - 0.106)))
    box(part, (0.30, 0.20, 0.46), (0, 1.29, 1.45), m["trim"], 0.040)
    tube(part, (-0.98, 1.20, 2.06), (-0.98, 1.62, 2.06), 0.070, m["red"], 16)
    tube(part, (-0.98, 1.62, 2.06), (-0.98, 1.68, 2.06), 0.028, frame_, 10)


def marmota_chassis(m):
    part = Part()
    red, red_dark, frame_, steel, alu, white, rubber = (m[k] for k in
                                                        ("red", "red_dark", "frame", "steel", "alu", "white", "rubber"))
    # Cuba entre as lagartas, com proteção inferior, e braços dos eixos.
    side_plate(part, [(-2.36, 0.56), (-2.48, 0.90), (-2.48, 1.10), (2.50, 1.10), (2.54, 0.78), (2.34, 0.48),
                      (-2.20, 0.46)], -0.60, 0.60, red_dark)
    side_plate(part, [(2.30, 0.455), (-2.18, 0.435), (-2.18, 0.465), (2.30, 0.485)], -0.52, 0.52, steel)

    def running(s):
        for z in ROAD_Z:
            bar(s, (0.585, 0.56, z + 0.20), (0.660, ROAD_Y, z), 0.090, 0.120, frame_, 0.030, X)
            tube(s, (0.55, ROAD_Y, z), (TRACK_X - 0.20, ROAD_Y, z), 0.052, steel, 16)
            disc(s, (0.62, 0.56, z + 0.20), X, 0.072, 0.060, frame_, 16, 0.010)
            coil(s, (0.640, 0.93, z + 0.05), (0.655, 0.54, z + 0.03), 0.040, 0.009, 5, steel, 6, 10)
            tube(s, (0.640, 0.95, z + 0.05), (0.655, 0.52, z + 0.03), 0.018, m["chrome"], 10)
        for (z, y) in (SPROCKET, IDLER):
            tube(s, (0.52, y, z), (TRACK_X - 0.10, y, z), 0.070, steel, 18)
            disc(s, (0.625, y, z), X, 0.130, 0.055, frame_, 24, 0.012)
            bolts(s, (0.65, y, z), X, 0.098, 8, 0.012, steel)
        bar(s, (0.63, 0.55, SPROCKET[0]), (0.63, 0.62, ROAD_Z[-1]), 0.050, 0.100, frame_, 0.012)
        bar(s, (0.63, 0.55, IDLER_Z), (0.63, 0.62, ROAD_Z[0]), 0.050, 0.100, frame_, 0.012)
        # Guarda-lamas/estribo corrido sobre a lagarta, com chapa antiderrapante e resguardo.
        box(s, (0.80, 0.060, 4.95), (1.03, 1.105, -0.015), frame_, 0.018)
        box(s, (0.045, 0.110, 4.95), (1.432, 1.082, -0.015), red, 0.014)
        for k in range(20):
            z = -0.10 + 0.115 * k
            for dx in (-0.06, 0.06):
                box(s, (0.070, 0.008, 0.028), (1.30 + dx * 0.9, 1.138, z + dx * 0.5), alu, 0.002, rot(Y, 28 if dx > 0 else -28))
        rows = []
        for z, y in ((2.44, 1.105), (2.60, 1.075), (2.72, 0.99), (2.75, 0.90)):
            rows.append([Vector((x, y + dy, z)) for x, dy in ((0.66, -0.020), (1.45, -0.020), (1.45, 0.020), (0.66, 0.020))])
        loft(s, rows, rubber)
        box(s, (0.79, 0.125, 0.022), (1.055, 1.028, -2.505), rubber, 0.006)
        # Degraus de acesso pendurados por fora da lagarta.
        for y, x in ((0.80, 1.500), (0.52, 1.520)):
            box(s, (0.100, 0.028, 0.42), (x, y, 1.52), alu, 0.008)
            for k in range(6):
                box(s, (0.090, 0.008, 0.018), (x, y + 0.017, 1.35 + 0.068 * k), steel, 0.002)
        for z in (1.33, 1.71):
            sweep(s, [(1.40, 1.09, z), (1.497, 1.00, z), (1.497, 0.80, z), (1.517, 0.52, z)], 0.016, frame_, 8, 0.05)
        # Luzes de presença laterais.
        for z in (-2.20, 0.40, 2.30):
            box(s, (0.016, 0.045, 0.095), (1.458, 1.095, z), m["beacon"], 0.006)

    both(part, running)
    for z in ROAD_Z:
        tube(part, (-0.60, ROAD_Y + 0.13, z + 0.20), (0.60, ROAD_Y + 0.13, z + 0.20), 0.040, frame_, 12)
    cab(part, m)
    # Nariz do compartimento técnico, grelha, faróis e para-choques.
    rows = []
    for z, hw, low, high in ((FRONT_LOW, 1.14, 1.10, 1.70), (2.50, 1.06, 1.10, 1.58), (2.72, 0.94, 1.12, 1.42),
                             (2.78, 0.88, 1.15, 1.36)):
        rows.append([Vector((x, y, z)) for x, y in ((-hw, low), (hw, low), (hw, high - 0.08), (hw - 0.10, high),
                                                    (-hw + 0.10, high), (-hw, high - 0.08))])
    loft(part, rows, red)
    box(part, (0.86, 0.200, 0.030), (0, 1.26, 2.785), frame_, 0.010)
    for k in range(7):
        box(part, (0.82, 0.012, 0.014), (0, 1.185 + 0.026 * k, 2.803), alu, 0.003)
    for k in range(9):
        box(part, (0.70, 0.010, 0.030), (0, 1.70 - 0.27 * 0.05 * k, 2.25 + 0.028 * k * 1.0), frame_, 0.003)
    for side in (-1, 1):
        box(part, (0.265, 0.170, 0.050), (side * 0.66, 1.275, 2.775), frame_, 0.020)
        for dx in (-0.062, 0.062):
            disc(part, (side * 0.66 + dx, 1.275, 2.804), Z, 0.052, 0.020, m["chrome"], 20, 0.004)
            lathe(part, [(0, 0), (0.038, 0.0), (0.028, 0.012), (0, 0.016)], m["lamp"], 18,
                  frame((side * 0.66 + dx, 1.275, 2.812), Z) @ rot(X, 90))
        box(part, (0.085, 0.085, 0.040), (side * 0.92, 1.265, 2.72), m["beacon"], 0.016)
        sweep(part, [(side * 0.34, 1.10, 2.62), (side * 0.34, 1.01, 2.74), (side * 0.34, 0.94, 2.62)], 0.022, m["yellow"], 8, 0.06)
    # Charneira da lâmina e camisa do cilindro de elevação.
    for side in (-1, 1):
        for dx in (-0.075, 0.075):
            side_plate(part, [(2.30, 0.50), (2.44, 0.52), (2.49, 0.60), (2.44, 0.68), (2.30, 0.72)],
                       side * 0.50 + dx - 0.015, side * 0.50 + dx + 0.015, frame_)
        disc(part, (side * 0.50, HINGE.y, HINGE.z), X, 0.026, 0.200, m["chrome"], 14, 0.003)
    mid = RAM_TOP.lerp(RAM_FOOT, 0.55)
    tube(part, RAM_TOP, mid, 0.050, frame_, 18)
    tube(part, mid - (RAM_FOOT - RAM_TOP).normalized() * 0.040, mid, 0.058, steel, 18)
    disc(part, RAM_TOP, X, 0.048, 0.085, steel, 16, 0.006)
    for side in (-1, 1):
        box(part, (0.030, 0.12, 0.14), (side * 0.065, RAM_TOP.y, RAM_TOP.z - 0.025), frame_, 0.010)
    # Caixa de carga: piso estriado, taipais baixos, varandim e resguardo da cabina.
    box(part, (2.56, 0.085, 2.50), (0, 1.175, -1.52), frame_, 0.020)
    for k in range(12):
        box(part, (0.075, 0.016, 2.36), (-1.10 + 0.20 * k, 1.224, -1.52), m["floor"], 0.005)

    def sides(s):
        box(s, (0.060, 0.230, 2.46), (1.285, 1.325, -1.52), red, 0.018)
        box(s, (0.012, 0.060, 2.30), (1.320, 1.325, -1.52), white, 0.003)
        for z in (-0.36, -1.14, -1.92, -2.74):
            tube(s, (1.280, 1.40, z), (1.280, 1.80, z), 0.026, frame_, 12)
            box(s, (0.075, 0.035, 0.075), (1.285, 1.455, z), frame_, 0.008)
        sweep(s, [(1.280, 1.80, -0.36), (1.280, 1.80, -2.74)], 0.026, alu, 12)
        sweep(s, [(1.280, 1.61, -0.36), (1.280, 1.61, -2.74)], 0.017, alu, 10)
        for z in (-0.80, -1.55, -2.30):
            sweep(s, [(1.322, 1.34, z - 0.05), (1.350, 1.29, z - 0.05), (1.350, 1.29, z + 0.05), (1.322, 1.34, z + 0.05)],
                  0.009, steel, 6, 0.02)
        # Farolins traseiros.
        box(s, (0.22, 0.13, 0.050), (1.10, 1.165, -2.78), frame_, 0.018)
        box(s, (0.095, 0.085, 0.012), (1.14, 1.165, -2.808), m["tail"], 0.005)
        box(s, (0.070, 0.085, 0.012), (1.045, 1.165, -2.808), m["beacon"], 0.005)
        # Montante do arco de proteção atrás da cabina.
        sweep(s, [(1.20, 1.22, -0.33), (1.20, 2.20, -0.33), (1.00, 2.34, -0.33), (0.0, 2.34, -0.33)], 0.032, frame_, 12, 0.08)

    both(part, sides)
    for y in (1.62, 1.95):
        tube(part, (-1.20, y, -0.33), (1.20, y, -0.33), 0.018, frame_, 10)
    box(part, (2.56, 0.230, 0.055), (0, 1.325, -2.752), red, 0.018)
    box(part, (0.60, 0.070, 0.012), (0, 1.325, -2.786), white, 0.004)
    for x in (-0.95, 0.95):
        disc(part, (x, 1.415, -2.752), X, 0.018, 0.14, steel, 10, 0.003)
    sweep(part, [(-0.20, 1.14, -2.74), (-0.20, 0.96, -2.77), (0.20, 0.96, -2.77), (0.20, 1.14, -2.74)], 0.026, frame_, 10, 0.05)
    box(part, (0.11, 0.075, 0.13), (0, 0.96, -2.73), steel, 0.018)
    # Carga: arca de bateria, saco enrolado com cintas, pá e jerricãs de água.
    box(part, (1.05, 0.40, 0.55), (0.55, 1.435, -0.72), white, 0.045)
    box(part, (1.07, 0.030, 0.57), (0.55, 1.565, -0.72), frame_, 0.008)
    for dx in (-0.36, 0.36):
        box(part, (0.070, 0.050, 0.030), (0.55 + dx, 1.56, -1.01), steel, 0.008)
    for x in (-0.82, -0.56):
        box(part, (0.20, 0.42, 0.40), (x, 1.44, -0.70), m["yellow"], 0.055)
        sweep(part, [(x, 1.64, -0.80), (x, 1.70, -0.77), (x, 1.70, -0.63), (x, 1.64, -0.60)], 0.016, frame_, 8, 0.03)
        disc(part, (x, 1.665, -0.56), Y, 0.034, 0.05, frame_, 12, 0.006)
    roll_at = Vector((0.0, 1.45, -2.30))
    turned_x(part, [(-0.95, 0.0), (-0.95, 0.15), (-0.88, 0.215), (0.88, 0.215), (0.95, 0.15), (0.95, 0.0)],
             m["canvas"], 24, roll_at)
    for x in (-0.60, 0.0, 0.60):
        turned_x(part, [(x - 0.030, 0.212), (x - 0.030, 0.222), (x + 0.030, 0.222), (x + 0.030, 0.212),
                        (x - 0.030, 0.212)], frame_, 28, roll_at)
        box(part, (0.075, 0.030, 0.050), (x, 1.675, -2.30), steel, 0.008)
    tube(part, (-1.10, 1.265, -1.90), (-0.18, 1.265, -1.30), 0.022, m["canvas"], 10)
    box(part, (0.30, 0.035, 0.26), (-0.09, 1.26, -1.24), steel, 0.012, rot(Y, 57))
    sweep(part, [(-1.10, 1.265, -1.90), (-1.17, 1.265, -1.86), (-1.20, 1.265, -1.96), (-1.13, 1.265, -2.00)], 0.015, frame_, 8,
          0.02, True)
    # Escape atrás da cabina, com resguardo térmico.
    sweep(part, [(-0.55, 1.02, -0.50), (-1.02, 1.08, -0.47), (-1.08, 1.30, -0.46), (-1.08, 2.46, -0.46),
                 (-1.08, 2.56, -0.56)], 0.052, steel, 14, 0.08)
    tube(part, (-1.08, 1.60, -0.46), (-1.08, 2.16, -0.46), 0.078, frame_, 18)
    for k in range(7):
        ring(part, (-1.08, 1.66 + 0.072 * k, -0.46), Y, 0.079, 0.006, alu, 20, 5)
    return part


HINGE = Vector((0.0, 0.60, 2.40))
RAM_TOP = Vector((0.0, 1.085, 2.82))
RAM_FOOT = Vector((0.0, 0.78, 3.07))


def marmota_blade(m):
    part = Part()
    red, frame_, steel, chrome, white = m["red"], m["frame"], m["steel"], m["chrome"], m["white"]
    profile = [(3.27, 0.29), (3.19, 0.40), (3.14, 0.56), (3.14, 0.74), (3.19, 0.90), (3.28, 1.02), (3.35, 1.07)]

    def shell(x0, x1, shift0, shift1):
        rows = []
        for x, shift in ((x0, shift0), (x1, shift1)):
            front = [Vector((x, y, z + shift)) for z, y in profile]
            back = [p + Vector((0, 0, -0.035)) for p in front]
            rows.append(front + back[::-1])
        start = len(part.mats)
        loft(part, rows, red)
        count = len(rows[0])
        for i in range(len(profile) - 1):
            part.mats[start + i] = red
            part.mats[start + count - 2 - i] = m["red_dark"]

    shell(-1.20, 1.20, 0.0, 0.0)
    shell(1.202, 1.56, 0.0, 0.17)
    shell(-1.56, -1.202, 0.17, 0.0)

    def fittings(s):
        # Cunhos laterais, aresta de corte aparafusada, friso de topo e haste de sinalização.
        side_plate(s, [(3.33, 0.25), (3.44, 0.27), (3.52, 1.04), (3.50, 1.11), (3.30, 1.07), (3.24, 0.42)], 1.555, 1.590, frame_)
        for x0, x1, a, b in ((0.0, 1.20, 0.0, 0.0), (1.20, 1.575, 0.0, 0.176)):
            rows = []
            for x, shift in ((x0, a), (x1, b)):
                rows.append([Vector((x, y, z + shift)) for z, y in ((3.262, 0.350), (3.310, 0.250), (3.338, 0.262),
                                                                    (3.290, 0.362))])
            loft(s, rows, steel)
            sweep(s, [(x0, 1.078, 3.345 + a), (x1, 1.078, 3.345 + b)], 0.020, frame_, 10)
        for k in range(8):
            x = 0.09 + 0.19 * k
            shift = max(0.0, x - 1.20) * 0.47
            disc(s, (x, 0.314, 3.314 + shift), Vector((0, 0.45, 0.89)), 0.015, 0.016, frame_, 8, 0.002)
        tube(s, (1.50, 1.08, 3.47), (1.50, 1.62, 3.47), 0.010, frame_, 8)
        box(s, (0.020, 0.14, 0.11), (1.50, 1.56, 3.47), m["yellow"], 0.006)
        # Nervuras e travessas do dorso.
        for x in (0.20, 0.72, 1.16):
            side_plate(s, [(3.225, 0.32), (3.10, 0.45), (3.06, 0.68), (3.11, 0.92), (3.25, 1.04), (3.165, 0.90),
                           (3.115, 0.74), (3.115, 0.56), (3.165, 0.40)], x - 0.018, x + 0.018, frame_)
        # Braços de empurre desde a charneira, com olhais.
        disc(s, (0.50, HINGE.y, HINGE.z), X, 0.072, 0.115, frame_, 20, 0.012)
        bar(s, (0.50, HINGE.y, HINGE.z), (0.50, 0.55, 3.08), 0.100, 0.130, frame_, 0.028)
        disc(s, (0.50, 0.55, 3.06), X, 0.062, 0.150, steel, 18, 0.010)
        # Cilindros de inclinação entre o braço e a ponta da lâmina.
        a, b = Vector((0.56, 0.66, 2.76)), Vector((1.12, 0.66, 3.08))
        d = (b - a).normalized()
        tube(s, a, a.lerp(b, 0.60), 0.042, frame_, 16)
        tube(s, a.lerp(b, 0.55), a.lerp(b, 0.62), 0.050, steel, 16)
        tube(s, a.lerp(b, 0.58), b, 0.024, chrome, 14)
        for p in (a, b):
            disc(s, p, Y, 0.036, 0.085, steel, 14, 0.005)
        bar(s, (0.52, 0.62, 2.76), a, 0.080, 0.050, frame_, 0.012)
        box(s, (0.14, 0.14, 0.050), b + Vector((0, 0, 0.035)), frame_, 0.012)
        sweep(s, spline3([(0.44, 0.67, 2.50), (0.40, 0.76, 2.80), (0.60, 0.74, 2.90), (0.74, 0.72, 2.92)], 6),
              0.012, m["rubber"], 8)

    both(part, fittings)
    for y, z in ((0.55, 3.06), (0.90, 3.11)):
        tube(part, (-1.18, y, z), (1.18, y, z), 0.045, frame_, 12)
    for x in (-0.95, 0.95):
        box(part, (0.34, 0.060, 0.010), (x, 0.92, 3.205), white, 0.003, rot(X, 48))
    # Haste do cilindro de elevação.
    d = (RAM_TOP - RAM_FOOT).normalized()
    tube(part, RAM_FOOT, RAM_FOOT + d * ((RAM_TOP - RAM_FOOT).length * 0.62), 0.030, chrome, 16)
    disc(part, RAM_FOOT, X, 0.046, 0.085, steel, 16, 0.006)
    for side in (-1, 1):
        side_plate(part, [(3.04, 0.70), (3.13, 0.74), (3.13, 0.84), (3.05, 0.84), (3.00, 0.78)], side * 0.062 - 0.016,
                   side * 0.062 + 0.016, frame_)
    return part


def marmota(out):
    reset()
    m = marmota_materials()
    finish("Chassis", (0, 0, 0), marmota_chassis(m), 34, 1.6)
    blade = marmota_blade(m)
    finish("Blade", HINGE, blade, 34, 1.4)
    wheel, idler, sprocket = Part(), Part(), sprocket_part(m)
    road_wheel(wheel, m, ROAD_R)
    road_wheel(idler, m, IDLER_R)
    images = track_images()
    for tag, sx in (("L", 1), ("R", -1)):
        sided = {}
        for kind, part in (("Wheel", wheel), ("Idler", idler), ("Sprocket", sprocket)):
            # O lado direito é o esquerdo rodado meia volta em y, para o cubo continuar por fora.
            out_ = Part()
            out_.merge(part, Matrix.Identity(4) if sx > 0 else Matrix.Scale(-1, 4, X))
            sided[kind] = out_
        shared = None
        for i, z in enumerate(ROAD_Z):
            at = Vector((sx * TRACK_X, ROAD_Y, z))
            if shared is None:
                shared = finish("Wheel_%s%d" % (tag, i), at, placed(sided["Wheel"], at), 34, 0.9).data
                shared.name = "Wheel_" + tag
            else:
                finish("Wheel_%s%d" % (tag, i), at, None, parent_data=shared)
        for kind, (z, y) in (("Idler", IDLER), ("Sprocket", SPROCKET)):
            at = Vector((sx * TRACK_X, y, z))
            finish("%s_%s" % (kind, tag), at, placed(sided[kind], at), 34, 0.9)
        track("Track_" + tag, sx * TRACK_X, track_material("track_" + tag.lower(), images))
    export(out / "marmota.glb")
    print("TRACK pitch=%.6f links=%d length=%.6f idler_z=%.6f sprocket_z=%.3f"
          % (PITCH, LINKS, PITCH * LINKS, IDLER_Z, SPROCKET[0]))
    low, high = 0.0, math.radians(40)
    for _ in range(50):
        mid = (low + high) / 2
        clear = min(HINGE.y + (v.y - HINGE.y) * math.cos(mid) - (v.z - HINGE.z) * math.sin(mid) for v in blade.verts) > 0
        low, high = (mid, high) if clear else (low, mid)
    print("BLADE lower_angle_deg=%.2f" % math.degrees(low))
    return out / "marmota.glb"


MODELS = {"cabra": cabra, "marmota": marmota}


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    out, wanted = Path(args[0]), args[1:] or list(MODELS)
    out.mkdir(parents=True, exist_ok=True)
    made = [MODELS[name](out) for name in wanted]
    for path in made:
        report(path)
    print("CABRA rake_deg=%.1f steer_axis=%s offset=%.4f trail=%.3f"
          % (math.degrees(RAKE), tuple(round(v, 5) for v in AXIS), OFFSET, TRAIL))


if __name__ == "__main__":
    main()
