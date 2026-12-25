"""Seis veículos originais em GLB: mula, quad, garca, dirigivel, gannet e lontra.

    blender --factory-startup --disable-autoexec --background --python-exit-code 1 \
        --python vehicles28.py -- <pasta_saida> [mula quad garca dirigivel gannet lontra]

Proveniência: geometria e materiais gerados integralmente por este guião, sem modelos, texturas ou
marcas de terceiros e sem aleatoriedade. Não reproduzem produtos reais. Usa os auxiliares de vehicles.py.

Toda a geometria é escrita como em vehicles.py: x = esquerda, y = cima, z = frente, em metros.
A mula sai assim (m28_buggy.gd roda o chassis). Os três veículos de voo saem rodados 180 graus, com o
nariz em -z, que é a frente da cena.
"""
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vehicles import (X, Y, Z, Part, box, corners, coil, disc, encode_normal, export, frame, image, lathe,  # noqa: E402
                      loft, material, move, node, panel, report, reset, revolve_point, ring, rot, strap, sweep,
                      textured_uv, tube)

TURN = Matrix.Rotation(math.pi, 4, "Y")


# ---------------------------------------------------------------- materiais comuns à frota

def seam_map(size=512):
    """Juntas de painéis e rebites sem ruído: um ladrilho de 2 x 2 painéis."""
    yy, xx = np.mgrid[0:size, 0:size]
    half = size // 2
    height = np.zeros((size, size))
    for coordinate in (xx, yy):
        offset = np.minimum(coordinate % half, half - coordinate % half)
        height -= np.clip(1.0 - offset / 3.0, 0, 1) * 1.6
    step = size // 16
    for gx in range(step // 2, size, step):
        for base in range(0, size + 1, half):
            for px, py in ((gx, base + 11), (gx, base - 11), (base + 11, gx), (base - 11, gx)):
                d = np.hypot((xx - px + half) % size - half, (yy - py + half) % size - half)
                height += np.sqrt(np.clip(1.0 - (d / 3.4) ** 2, 0, 1)) * 1.3
    nx = -(np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.45
    ny = -(np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.45
    return image("seams", encode_normal(nx, ny).astype(np.float32))


def paints():
    seams = bpy.data.images.get("seams") or seam_map()
    return {
        "white": material("white_shell", (0.70, 0.69, 0.64), 0.08, 0.40, seams, 0.6),
        "plain": material("white_paint", (0.70, 0.69, 0.64), 0.08, 0.40),
        "teal": material("teal_paint", (0.012, 0.115, 0.125), 0.45, 0.32, seams, 0.6),
        "amber": material("amber_accent", (0.82, 0.27, 0.02), 0.2, 0.42),
        "graphite": material("graphite", (0.055, 0.058, 0.064), 0.45, 0.45),
        "carbon": material("blade_carbon", (0.030, 0.032, 0.036), 0.35, 0.34),
        "alu": material("alu", (0.62, 0.63, 0.65), 0.9, 0.34),
        "steel": material("steel", (0.46, 0.47, 0.49), 0.95, 0.30),
        "dark": material("black", (0.016, 0.016, 0.018), 0.1, 0.55),
        "rubber": material("rubber", (0.016, 0.016, 0.017), 0.0, 0.88),
        "lens": material("lens", (0.01, 0.015, 0.03), 0.4, 0.05),
        "glass": material("cabin_glass", (0.018, 0.035, 0.050), 0.55, 0.07),
        "lamp": material("lamp", (0.90, 0.92, 0.95), 0.1, 0.12, emit=(0.55, 0.55, 0.50)),
        "tail": material("tail_lamp", (0.45, 0.01, 0.005), 0.1, 0.18, emit=(0.18, 0.0, 0.0)),
        "red": material("nav_red", (0.60, 0.015, 0.01), 0.0, 0.2, emit=(1.0, 0.02, 0.01)),
        "green": material("nav_green", (0.01, 0.55, 0.12), 0.0, 0.2, emit=(0.02, 1.0, 0.18)),
        "strobe": material("nav_white", (0.85, 0.87, 0.90), 0.0, 0.2, emit=(0.9, 0.92, 1.0)),
        "envelope_a": material("envelope_a", (0.66, 0.66, 0.63), 0.35, 0.42),
        "envelope_b": material("envelope_b", (0.56, 0.575, 0.56), 0.35, 0.46),
        "cargo_a": material("container_teal", (0.020, 0.14, 0.15), 0.35, 0.46, seams, 0.4),
        "cargo_b": material("container_sand", (0.50, 0.36, 0.16), 0.15, 0.55, seams, 0.4),
        "strap": material("webbing_amber", (0.70, 0.22, 0.015), 0.0, 0.85),
    }


# ---------------------------------------------------------------- auxiliares

def skin(part, rings, pick, fallback, cap=True):
    """Casco por anéis; `pick(k, i, centro)` escolhe o material de cada face."""
    start = len(part.mats)
    loft(part, rings, fallback, cap)
    n = len(rings[0])
    for k in range(len(rings) - 1):
        for i in range(n):
            j = (i + 1) % n
            centre = (rings[k][i] + rings[k][j] + rings[k + 1][i] + rings[k + 1][j]) / 4
            part.mats[start + k * n + i] = pick(k, i, centre) or fallback


def spline(knots, at):
    """Catmull-Rom monótono em x sobre [(x, v1, v2, ...)], com x crescente."""
    k = 0
    while k < len(knots) - 2 and at > knots[k + 1][0]:
        k += 1
    a, b = knots[k], knots[k + 1]
    before, after = knots[max(k - 1, 0)], knots[min(k + 2, len(knots) - 1)]
    span = b[0] - a[0]
    t = min(max((at - a[0]) / span, 0.0), 1.0)
    out = []
    for i in range(1, len(a)):
        slope = (b[i] - a[i]) / span
        m = []
        for low, mid, high in ((before, a, b), (a, b, after)):
            if high[0] == low[0] or mid is low or mid is high:
                value = slope
            else:
                left = (mid[i] - low[i]) / (mid[0] - low[0])
                right = (high[i] - mid[i]) / (high[0] - mid[0])
                value = 0.0 if left * right <= 0 else 2 * left * right / (left + right)
            m.append(value * span)
        u, v = t * t, t * t * t
        out.append((2 * v - 3 * u + 1) * a[i] + (v - 2 * u + t) * m[0] + (3 * u - 2 * v) * b[i] + (v - u) * m[1])
    return out


FRACTIONS = (0.0, 0.015, 0.05, 0.11, 0.19, 0.27, 0.31, 0.40, 0.50, 0.60, 0.70, 0.76, 0.84, 0.91, 0.96, 1.0)


def section(z, half_w, low, high, power=2.6, floor=0.45, fractions=FRACTIONS):
    """Secção arredondada com alturas em frações fixas, para as faixas e janelas seguirem linhas retas.

    Devolve os pontos do lado +x de baixo para cima e depois os do lado -x de cima para baixo.
    """
    side = []
    for f in fractions:
        lift = abs(2 * f - 1) ** power
        wide = max(0.0, 1.0 - lift) ** (1.0 / power)
        if f < 0.5:
            wide = max(wide, floor * (0.82 + 0.36 * f))
        else:
            wide = max(wide, 0.16)
        side.append((half_w * wide, low + (high - low) * f))
    return [Vector((x, y, z)) for x, y in side] + [Vector((-x, y, z)) for x, y in reversed(side)]


def band(i, fractions=FRACTIONS):
    """Índice da faixa de altura (0 = junto ao fundo) e lado (+1, -1, ou 0 no teto e no fundo)."""
    n = len(fractions)
    if i < n - 1:
        return i, 1
    if i == n - 1:
        return n - 1, 0
    if i < 2 * n - 1:
        return 2 * n - 2 - i, -1
    return -1, 0


FOIL = ((0.0, 0.0), (0.025, 0.30), (0.09, 0.46), (0.22, 0.56), (0.42, 0.52), (0.62, 0.38), (0.70, 0.30), (0.73, 0.27),
        (0.87, 0.15), (1.0, 0.012), (0.87, -0.07), (0.73, -0.14), (0.70, -0.15), (0.50, -0.24), (0.28, -0.28),
        (0.10, -0.24), (0.025, -0.16))


def foil(lead, chord, thick, chordwise=Vector((0, 0, -1)), up=Y):
    """Perfil alar: `lead` é o bordo de ataque, `chordwise` aponta para o bordo de fuga."""
    lead = Vector(lead)
    return [lead + chordwise * (u * chord) + up * (v * thick) for u, v in FOIL]


def wing(part, stations, mat, gap=None, chordwise=Vector((0, 0, -1)), up=Y):
    """Asa por estações [(bordo de ataque, corda, espessura)]; `gap` pinta a folga da superfície móvel."""
    rings = [foil(lead, chord, thick, chordwise, up) for lead, chord, thick in stations]
    skin(part, rings, lambda k, i, c: gap[0] if gap and i in (6, 11) and gap[1](c) else mat, mat)


def strut(part, a, b, chord, thick, mat, chordwise=Vector((0, 0, -1))):
    """Montante carenado entre dois pontos, com a corda segundo `chordwise`."""
    a, b = Vector(a), Vector(b)
    along = (b - a).normalized()
    c = (chordwise - along * chordwise.dot(along)).normalized()
    side = along.cross(c).normalized()
    rings = [[p + c * (chord * u) + side * (thick * v) for u, v in
              (((math.cos(t) * 0.5) - 0.0, math.sin(t) * 0.5 * (1.0 - 0.45 * max(0.0, math.cos(t))))
               for t in (2 * math.pi * i / 16 for i in range(16)))] for p in (a, b)]
    loft(part, rings, mat)


def ball(part, at, radius, mat, sides=12, steps=8):
    profile = [(radius * math.sin(math.pi * i / steps), -radius * math.cos(math.pi * i / steps)) for i in range(steps + 1)]
    lathe(part, profile, mat, sides, move(at))


def blade_set(part, radius, count, stations, mats, mirror=False, hub=1.0):
    """Rotor com `count` pás torcidas em torno de y. Estações: (fração do raio, corda/raio, torção em graus)."""
    carbon, tip = mats
    foil_ = ((0.00, 0.00), (0.06, 0.34), (0.20, 0.52), (0.45, 0.48), (0.72, 0.28), (1.00, 0.02), (0.72, -0.06),
             (0.45, -0.16), (0.20, -0.24), (0.06, -0.20))
    blade = Part()
    for k in range(count):
        inner, outer = [], []
        for share, chord, twist in stations:
            r, c, t = share * radius, chord * radius, math.radians(twist)
            ring_ = []
            for u, v in foil_:
                along, up = (0.34 - u) * c, v * c * 0.15
                ring_.append(Vector((r, up * math.cos(t) + along * math.sin(t), along * math.cos(t) - up * math.sin(t))))
            (outer if share >= 0.93 else inner).append(ring_)
        turn = rot(Y, 360 / count * k)
        loft(blade, inner + outer[:1], carbon, matrix=turn)
        loft(blade, outer, tip, matrix=turn)
        tube(blade, turn @ Vector((0.02 * radius, 0, 0)), turn @ Vector((stations[1][0] * radius, 0, 0)),
             0.026 * radius * hub, carbon, 10)
    part.merge(blade.mirrored() if mirror else blade)


BLADE = ((0.10, 0.085, 24), (0.20, 0.165, 23), (0.34, 0.200, 19), (0.48, 0.185, 14), (0.64, 0.155, 11),
         (0.80, 0.125, 9), (0.90, 0.105, 8), (0.93, 0.095, 8), (0.975, 0.068, 7.5), (1.0, 0.018, 7.5))


def north(name, origin, part, sharp=38, parent=None):
    """Nó de um veículo de voo: roda a geometria para o nariz ficar em -z e mantém o pivô."""
    placed = Part()
    placed.merge(part, TURN)
    item = node(name, TURN @ Vector(origin), placed, sharp)
    textured_uv(item, 1.2)
    if parent:
        item.parent = parent
        item.location = item.location - parent.location
    return item


# Ordem do motor, já na cena: nordeste, noroeste, sudoeste, sudeste, com o norte em -z.
QUADRANTS = (("NE", 1, -1), ("NW", -1, -1), ("SW", -1, 1), ("SE", 1, 1))


def legs(foot, drop, piston, pad, make_pad=None):
    """Nós Leg_* (haste móvel) e Shoe_* (sapata), com a origem na sola do pé em repouso."""
    reach = foot / math.sqrt(2)
    shared = {}
    for tag, sx, sz in QUADRANTS:
        at = Vector((sx * reach, -drop, sz * reach))
        for kind, build in (("Leg", piston), ("Shoe", pad if make_pad is None else make_pad)):
            placed = Part()
            placed.merge(build(), move(at))
            if kind not in shared:
                item = node("%s_%s" % (kind, tag), at, placed)
                shared[kind] = item.data
            else:
                item = node("%s_%s" % (kind, tag), at, None, mesh=shared[kind])
            if kind == "Shoe":
                parent = bpy.data.objects["Leg_" + tag]
                item.parent = parent
                item.location = item.location - parent.location


# ---------------------------------------------------------------- quadricóptero de levantamento

QUAD_M, QUAD_R, QUAD_HUB = 0.297, 0.230, 0.190


def quad_body():
    m = paints()
    white, graphite, amber, alu, dark = (m[k] for k in ("plain", "graphite", "amber", "alu", "dark"))
    part = Part()
    knots = ((-0.175, 0.040, 0.030, 0.075), (-0.150, 0.075, 0.008, 0.100), (-0.060, 0.102, 0.000, 0.115),
             (0.070, 0.102, 0.000, 0.115), (0.140, 0.085, 0.012, 0.108), (0.185, 0.050, 0.040, 0.092),
             (0.198, 0.022, 0.055, 0.078))
    stations = [-0.175, -0.168, -0.150, -0.11, -0.06, -0.04, 0.02, 0.07, 0.10, 0.14, 0.165, 0.185, 0.198]
    rings = [section(z, *spline(knots, z), power=3.0) for z in stations]

    def shell(k, i, c):
        height, _ = band(i)
        if height < 0 or height <= 3:
            return graphite
        return amber if height == 5 else white

    skin(part, rings, shell, white)
    # Bateria encaixada por trás, com patilhas e quatro luzes de carga.
    box(part, (0.128, 0.052, 0.180), (0, 0.138, -0.078), graphite, 0.014)
    box(part, (0.110, 0.006, 0.150), (0, 0.166, -0.074), white, 0.002)
    for sx in (-1, 1):
        box(part, (0.012, 0.030, 0.050), (sx * 0.068, 0.132, -0.060), amber, 0.004)
    box(part, (0.094, 0.022, 0.008), (0, 0.140, -0.170), dark, 0.002)
    for i in range(4):
        box(part, (0.012, 0.008, 0.005), (-0.030 + 0.020 * i, 0.140, -0.175), m["green"], 0.0015)
    for i in range(3):
        box(part, (0.070, 0.004, 0.006), (0, 0.1705, -0.110 + 0.030 * i), dark, 0.001)
    # Antena RTK num mastro curto, com duas antenas de rádio inclinadas.
    disc(part, (0, 0.118, 0.072), Y, 0.024, 0.014, graphite, 20, 0.003)
    tube(part, (0, 0.118, 0.072), (0, 0.342, 0.072), 0.0075, alu, 10)
    lathe(part, [(0, 0.340), (0.050, 0.340), (0.058, 0.352), (0.056, 0.366), (0.040, 0.384), (0.018, 0.394), (0, 0.397)],
          white, 32, move((0, 0, 0.072)))
    lathe(part, [(0.050, 0.349), (0.060, 0.352), (0.060, 0.356), (0.050, 0.359), (0.050, 0.349)], amber, 32, move((0, 0, 0.072)))
    for sx in (-1, 1):
        tube(part, (sx * 0.062, 0.095, -0.140), (sx * 0.100, 0.215, -0.190), 0.0042, dark, 8)
        ball(part, (sx * 0.100, 0.215, -0.190), 0.006, dark, 8, 6)
    # Sensores de obstáculos e grelhas de ventilação.
    for sx in (-1, 1):
        disc(part, (sx * 0.034, 0.078, 0.190), Z, 0.014, 0.020, graphite, 20, 0.003)
        disc(part, (sx * 0.034, 0.078, 0.2005), Z, 0.0085, 0.004, m["lens"], 20, 0.001)
        for i in range(5):
            box(part, (0.004, 0.034, 0.006), (sx * 0.1015, 0.048, -0.020 + 0.014 * i), dark, 0.001)
    box(part, (0.070, 0.008, 0.080), (0, -0.002, -0.060), dark, 0.002)
    for sx in (-1, 1):
        disc(part, (sx * 0.020, -0.006, -0.060), Y, 0.011, 0.006, m["lens"], 20, 0.001)
    # Suporte amortecido da câmara, na queixada.
    box(part, (0.070, 0.008, 0.050), (0, 0.010, 0.168), graphite, 0.003)
    for sx in (-1, 1):
        ball(part, (sx * 0.028, 0.004, 0.150), 0.0075, amber, 10, 6)

    for sx in (-1, 1):
        for sz in (-1, 1):
            tip = Vector((sx * QUAD_M, 0.086, sz * QUAD_M))
            root = Vector((sx * 0.090, 0.072, sz * 0.105))
            along = (tip - root).normalized()
            # Dobradiça vertical com anel de bloqueio.
            tube(part, (root.x, 0.040, root.z), (root.x, 0.104, root.z), 0.024, graphite, 20)
            for y in (0.0395, 0.1045):
                disc(part, (root.x, y, root.z), Y, 0.012, 0.006, alu, 16, 0.0015)
            tube(part, root, tip, 0.0165, m["carbon"], 16)
            tube(part, root + along * 0.020, root + along * 0.052, 0.022, graphite, 20)
            tube(part, root + along * 0.052, root + along * 0.062, 0.0205, amber, 20)
            tube(part, tip - along * 0.070, tip - along * 0.030, 0.0195, graphite, 20)
            pod = move((tip.x, 0, tip.z))
            lathe(part, [(0, 0.052), (0.026, 0.052), (0.038, 0.064), (0.040, 0.100), (0.034, 0.116), (0, 0.116)], white, 28, pod)
            lathe(part, [(0, 0.115), (0.036, 0.115), (0.038, 0.119), (0.038, 0.148), (0.031, 0.155), (0, 0.155)], graphite, 28, pod)
            lathe(part, [(0.0378, 0.124), (0.0398, 0.126), (0.0398, 0.130), (0.0378, 0.132), (0.0378, 0.124)], alu, 28, pod)
            tube(part, (tip.x, 0.154, tip.z), (tip.x, QUAD_HUB - 0.006, tip.z), 0.007, alu, 10)
            # Manga da perna, fixa; a haste desliza dentro dela.
            lathe(part, [(0.0150, -0.030), (0.0195, -0.030), (0.0195, 0.058), (0.0150, 0.058), (0.0150, -0.030)], graphite, 20, pod)
            lathe(part, [(0.0150, -0.038), (0.0215, -0.038), (0.0215, -0.028), (0.0150, -0.028), (0.0150, -0.038)], alu, 20, pod)
            # Luz de navegação por fora do motor: vermelha à frente, verde atrás.
            out = Vector((sx, 0, sz)).normalized()
            ball(part, Vector((tip.x, 0.080, tip.z)) + out * 0.040, 0.011, m["red"] if sz > 0 else m["green"], 12, 6)
    return part


def quad_gimbal():
    """Câmara estabilizada; o nó roda em torno de x para ficar nivelada."""
    m = paints()
    graphite, dark, alu = m["graphite"], m["dark"], m["alu"]
    part = Part()
    at = Vector((0, 0.000, 0.216))
    sweep(part, [(0, 0.008, 0.170), (0.047, 0.004, 0.186), (0.047, 0.000, 0.214)], 0.0065, graphite, 10, 0.012)
    sweep(part, [(0, 0.008, 0.170), (-0.047, 0.004, 0.186), (-0.047, 0.000, 0.214)], 0.0065, graphite, 10, 0.012)
    for sx in (-1, 1):
        disc(part, (sx * 0.045, 0.000, 0.216), X, 0.013, 0.012, alu, 20, 0.002)
    box(part, (0.072, 0.056, 0.048), at, graphite, 0.012)
    disc(part, at + Vector((0.010, 0.002, 0.031)), Z, 0.021, 0.018, dark, 28, 0.003)
    disc(part, at + Vector((0.010, 0.002, 0.0405)), Z, 0.0145, 0.004, m["lens"], 28, 0.001)
    disc(part, at + Vector((-0.021, 0.008, 0.025)), Z, 0.0095, 0.008, dark, 20, 0.0015)
    disc(part, at + Vector((-0.021, 0.008, 0.030)), Z, 0.0065, 0.003, m["lens"], 20, 0.001)
    return part


def quad_rotor(mirror):
    m = paints()
    part = Part()
    blade_set(part, QUAD_R, 2, BLADE, (m["carbon"], m["amber"]), mirror, 1.2)
    lathe(part, [(0, -0.008), (0.020, -0.008), (0.022, 0.004), (0.016, 0.010), (0, 0.010)], m["graphite"], 20)
    lathe(part, [(0, 0.008), (0.012, 0.008), (0.007, 0.020), (0, 0.023)], m["alu"], 20)
    return part


def quad(out):
    reset()
    m = paints()
    body = quad_body()
    north("Body", (0, 0, 0), body)
    north("Gimbal", (0, 0.000, 0.216), quad_gimbal())
    shared, index = {}, 0
    # Rotor_0..3 pela ordem das pernas; pares opostos rodam no mesmo sentido.
    for _, sx, sz in QUADRANTS:
        at = Vector((sx * QUAD_M, QUAD_HUB, sz * QUAD_M))
        mirror = sx * sz < 0
        name = "Rotor_%d" % index
        if mirror not in shared:
            placed = Part()
            placed.merge(quad_rotor(mirror), move(at))
            shared[mirror] = node(name, at, placed).data
        else:
            node(name, at, None, mesh=shared[mirror])
        index += 1

    def piston():
        part = Part()
        tube(part, (0, 0.014, 0), (0, 0.200, 0), 0.0105, m["alu"], 14)
        tube(part, (0, 0.012, 0), (0, 0.046, 0), 0.0130, m["graphite"], 14)
        tube(part, (0, 0.046, 0), (0, 0.054, 0), 0.0134, m["amber"], 14)
        return part

    def pad():
        part = Part()
        lathe(part, [(0, 0.0), (0.024, 0.0), (0.029, 0.005), (0.027, 0.012), (0.013, 0.020), (0, 0.022)], m["rubber"], 20)
        return part

    legs(0.42, 0.16, piston, pad)
    export(out / "quad.glb")
    return out / "quad.glb"


# ---------------------------------------------------------------- tiltrotor «garça»

PIVOT = Vector((4.6, 1.92, 0.0))
ARM = 0.86  # do eixo de inclinação ao plano do rotor
BLADE_R = 2.4

HERON = ((-4.60, 0.030, 1.200, 1.300), (-4.40, 0.135, 1.080, 1.420), (-3.60, 0.250, 0.920, 1.500),
         (-2.60, 0.430, 0.560, 1.575), (-1.60, 0.680, 0.150, 1.690), (-0.80, 0.780, 0.010, 1.745),
         (0.50, 0.800, 0.000, 1.760), (1.80, 0.800, 0.000, 1.740), (2.60, 0.765, 0.040, 1.670),
         (3.30, 0.660, 0.140, 1.440), (3.85, 0.490, 0.300, 1.180), (4.20, 0.300, 0.480, 0.990),
         (4.40, 0.050, 0.700, 0.800))
HERON_Z = (-4.60, -4.52, -4.40, -4.00, -3.60, -3.10, -2.60, -2.10, -1.60, -1.20, -0.80, -0.25, 0.20, 0.27, 0.80, 0.87,
           1.40, 1.47, 1.95, 2.02, 2.30, 2.55, 2.63, 2.95, 3.25, 3.33, 3.55, 3.80, 3.86, 4.05, 4.20, 4.32, 4.40)


def heron_at(z):
    return spline(HERON, z)


def heron_side(z, y):
    """Meia largura da fuselagem à altura y."""
    half_w, low, high = heron_at(z)
    points = section(z, half_w, low, high)[:len(FRACTIONS)]
    for a, b in zip(points, points[1:]):
        if a.y <= y <= b.y:
            return a.x + (b.x - a.x) * (y - a.y) / max(b.y - a.y, 1e-6)
    return points[-1].x


def heron_body():
    m = paints()
    white, teal, amber, graphite, alu, dark, glass = (m[k] for k in ("white", "teal", "amber", "graphite", "alu", "dark", "glass"))
    part = Part()
    rings = [section(z, *heron_at(z)) for z in HERON_Z]
    n = len(FRACTIONS)

    def shell(k, i, c):
        height, side = band(i)
        z = (HERON_Z[k] + HERON_Z[k + 1]) / 2
        top = height >= n - 1
        # Para-brisas envidraçado, com pilar central e moldura.
        if 2.55 < z < 3.86 and height >= 8:
            if top and 3.25 < z < 3.33:
                return graphite
            if z < 2.63 or 3.80 < z:
                return graphite
            if 3.25 < z < 3.33 or height == 12:
                return graphite
            return glass
        # Janelas da cabina com molduras entre si.
        if side and 8 <= height <= 9 and 0.20 < z < 2.02:
            return graphite if (0.20 < z < 0.27 or 0.80 < z < 0.87 or 1.40 < z < 1.47 or 1.95 < z) else glass
        if height < 0 or height <= 3:
            return teal
        if height == 4:
            return amber
        return white

    skin(part, rings, shell, white)
    # Porta lateral de correr e calhas.
    for side in (-1, 1):
        for z in (0.12, 1.54):
            sweep(part, [(side * (heron_side(z, y) + 0.004), y, z) for y in (0.45, 0.65, 0.85, 1.02, 1.20, 1.38, 1.50)],
                  0.011, graphite, 6)
        for y in (0.45, 1.50):
            sweep(part, [(side * (heron_side(z, y) + 0.006), y, z) for z in (-0.55, 0.12, 0.83, 1.54)], 0.012, graphite, 6)
        box(part, (0.035, 0.04, 0.17), (side * (heron_side(1.38, 0.92) + 0.016), 0.92, 1.38), alu, 0.008)
    # Carenagem da asa sobre o teto e a própria asa, com a folga dos flaperões.
    fair = ((-1.45, 0.20, 1.55, 1.80), (-1.05, 0.55, 1.55, 1.98), (-0.30, 0.66, 1.55, 2.06), (0.35, 0.58, 1.55, 2.02),
            (0.80, 0.30, 1.55, 1.84))
    skin(part, [section(z, w, lo, hi, 2.4) for z, w, lo, hi in fair], lambda k, i, c: white, white)
    stations = []
    for x in (-4.24, -3.0, -1.6, -0.6, 0.6, 1.6, 3.0, 4.24):
        t = abs(x) / 4.24
        stations.append(((x, 1.90 + 0.03 * t, 0.48 - 0.10 * t), 1.52 - 0.36 * t, 0.235 - 0.05 * t))
    wing(part, stations, white, (graphite, lambda c: 0.75 < abs(c.x) < 4.3))
    for sx in (-1, 1):
        # Veio de inclinação, atravessa a nacela e suporta a ponta de asa exterior.
        disc(part, (sx * 4.22, PIVOT.y, 0), X, 0.20, 0.07, graphite, 32, 0.015)
        tube(part, (sx * 4.20, PIVOT.y, 0), (sx * 5.04, PIVOT.y, 0), 0.095, alu, 24)
        disc(part, (sx * 4.98, PIVOT.y, 0), X, 0.19, 0.07, graphite, 32, 0.015)
        tip = [((sx * 4.99, PIVOT.y, 0.30), 0.86, 0.14), ((sx * 5.20, PIVOT.y, 0.22), 0.66, 0.11),
               ((sx * 5.46, PIVOT.y, 0.08), 0.42, 0.065)]
        wing(part, tip, white)
        ball(part, (sx * 5.47, PIVOT.y, 0.06), 0.045, m["red"] if sx > 0 else m["green"], 16, 8)
        disc(part, (sx * 5.45, PIVOT.y, -0.25), X, 0.025, 0.04, m["strobe"], 12, 0.004)
    # Cauda em V, com a folga dos lemes.
    for sx in (-1, 1):
        up = Vector((-sx * 0.64, 0.77, 0)).normalized()
        tail = [((sx * 0.14, 1.34, -3.45), 1.15, 0.13), ((sx * 0.80, 1.89, -3.72), 0.92, 0.10),
                ((sx * 1.50, 2.48, -4.00), 0.68, 0.07), ((sx * 1.60, 2.565, -4.12), 0.46, 0.045)]
        wing(part, tail, white, (graphite, lambda c: abs(c.x) > 0.35), up=up)
        sweep(part, [(sx * 1.48, 2.47, -3.99), (sx * 1.61, 2.575, -4.11), (sx * 1.61, 2.575, -4.57)], 0.028, amber, 10, 0.05)
    disc(part, (0, 1.30, -4.62), Z, 0.045, 0.05, graphite, 20, 0.008)
    ball(part, (0, 1.30, -4.66), 0.034, m["strobe"], 16, 8)
    # Trem curto e fixo: patins laterais, mangas verticais e escoras.
    reach = 2.1 / math.sqrt(2)
    for sx in (-1, 1):
        for sz in (-1, 1):
            x, z = sx * reach, sz * reach
            zr = sz * 1.20
            strut(part, (sx * (heron_side(zr, 0.55) - 0.12), 0.58, zr), (x, 0.50, z), 0.30, 0.09, white, Vector((0, 0, 1)))
            tube(part, (sx * (heron_side(zr, 0.20) - 0.12), 0.22, zr), (x, 0.06, z), 0.038, graphite, 14)
            pod = move((x, 0, z))
            lathe(part, [(0.060, -0.115), (0.092, -0.115), (0.092, -0.080), (0.104, 0.02), (0.104, 0.50), (0.080, 0.62),
                         (0.040, 0.665), (0, 0.670)], white, 28, pod)
            lathe(part, [(0.060, -0.135), (0.098, -0.135), (0.098, -0.112), (0.060, -0.112), (0.060, -0.135)], graphite, 28, pod)
            lathe(part, [(0.101, 0.30), (0.111, 0.31), (0.111, 0.36), (0.101, 0.37), (0.101, 0.30)], amber, 28, pod)
    # Nariz: torreta, farol, sonda e antenas.
    lathe(part, [(0, 0), (0.15, 0), (0.15, 0.09), (0, 0.09)], graphite, 32, move((0, 0.20, 3.40)))
    ball(part, (0, 0.17, 3.42), 0.135, white, 32, 16)
    disc(part, (0, 0.15, 3.545), Z, 0.062, 0.035, graphite, 28, 0.008)
    disc(part, (0, 0.15, 3.567), Z, 0.042, 0.01, m["lens"], 28, 0.002)
    disc(part, (0, 0.44, 4.19), Vector((0, -0.55, 1)), 0.085, 0.05, graphite, 32, 0.01)
    disc(part, (0, 0.422, 4.213), Vector((0, -0.55, 1)), 0.064, 0.012, m["lamp"], 32, 0.002)
    tube(part, (0.12, 0.76, 4.34), (0.12, 0.76, 4.72), 0.011, alu, 10)
    for z, h in ((-2.2, 0.30), (2.2, 0.16)):
        base = heron_at(z)[2]
        wing(part, [((0, base - 0.03, z + 0.14), 0.30, 0.035), ((0, base + h, z + 0.02), 0.14, 0.02)], graphite, up=X)
    disc(part, (0, 2.085, -0.55), Y, 0.075, 0.035, graphite, 24, 0.006)
    ball(part, (0, 2.115, -0.55), 0.048, m["red"], 16, 8)
    # Escapes e registos no ventre.
    for x, z, w, d in ((0, 0.6, 0.62, 1.30), (0, -0.55, 0.40, 0.45), (0, 2.25, 0.36, 0.42)):
        box(part, (w, 0.016, d), (x, heron_at(z)[1] + 0.001, z), graphite, 0.006)
        for i in range(int(d / 0.16)):
            box(part, (w * 0.8, 0.006, 0.02), (x, heron_at(z)[1] - 0.009, z - d / 2 + 0.11 + 0.16 * i), dark, 0.002)
    return part


def heron_nacelle(sx):
    """Nacela em torno do eixo de inclinação (origem local), com o eixo do rotor em +y."""
    m = paints()
    white, teal, amber, graphite, alu, dark = (m[k] for k in ("plain", "teal", "amber", "graphite", "alu", "dark"))
    part = Part()
    profile = [(0.0, -0.66), (0.155, -0.66), (0.20, -0.62), (0.25, -0.50), (0.315, -0.30), (0.35, -0.08), (0.362, 0.14),
               (0.355, 0.36), (0.32, 0.54), (0.26, 0.66), (0.20, 0.72), (0.0, 0.72)]
    rings = [[Vector((r * math.sin(a), y, r * 1.08 * math.cos(a))) for a in (2 * math.pi * (i + 0.5) / 40 for i in range(40))]
             for r, y in profile if r > 0]
    skin(part, rings, lambda k, i, c: teal if c.y < -0.30 else (amber if 0.36 < c.y < 0.54 else white), white)
    # Escape com garganta escura.
    lathe(part, [(0.10, -0.64), (0.155, -0.64), (0.175, -0.76), (0.145, -0.76), (0.125, -0.66), (0.10, -0.66), (0.10, -0.64)],
          graphite, 40)
    lathe(part, [(0, -0.655), (0.115, -0.655)], dark, 40)
    # Entrada de ar à frente (em voo pairado, aponta para a proa).
    scoop = [(0.0, -0.02), (0.085, -0.02), (0.11, 0.02), (0.11, 0.05), (0.085, 0.05), (0.06, 0.02), (0.0, 0.02)]
    lathe(part, scoop, graphite, 28, move((0, 0.30, 0.375)) @ rot(X, 18))
    tube(part, (0, -0.06, 0.34), (0, 0.29, 0.372), 0.075, white, 16, 0.088)
    # Cubos do veio nas duas faces e linhas de painel.
    for side in (-1, 1):
        disc(part, (side * 0.355, 0, 0), X, 0.17, 0.035, graphite, 32, 0.008)
        for k in range(8):
            a = math.pi * k / 4
            disc(part, (side * 0.375, 0.125 * math.sin(a), 0.125 * math.cos(a)), X, 0.012, 0.012, alu, 10, 0.002)
        for i in range(5):
            box(part, (0.014, 0.022, 0.13), (side * 0.338, -0.34 - 0.042 * i, 0), dark, 0.003)
    for y, r in ((-0.30, 0.316), (0.54, 0.321)):
        sweep(part, [(r * math.sin(a), y, r * 1.08 * math.cos(a)) for a in (2 * math.pi * i / 40 for i in range(40))],
              0.006, graphite, 6, closed=True)
    tube(part, (0, 0.70, 0), (0, ARM - 0.04, 0), 0.075, alu, 24)
    lathe(part, [(0, 0.715), (0.13, 0.715), (0.14, 0.74), (0.0, 0.74)], graphite, 32)
    return part


def heron_rotor(mirror):
    m = paints()
    part = Part()
    wide = ((0.10, 0.075, 30), (0.19, 0.145, 28), (0.32, 0.170, 22), (0.46, 0.160, 16), (0.62, 0.140, 12),
            (0.80, 0.115, 8), (0.90, 0.100, 6), (0.93, 0.092, 6), (0.975, 0.070, 5), (1.0, 0.028, 5))
    blade_set(part, BLADE_R, 3, wide, (m["carbon"], m["amber"]), mirror, 1.1)
    lathe(part, [(0, -0.075), (0.15, -0.075), (0.18, -0.045), (0.18, 0.035), (0.0, 0.035)], m["graphite"], 36)
    lathe(part, [(0.165, 0.030), (0.15, 0.085), (0.11, 0.140), (0.055, 0.175), (0.0, 0.185)], m["plain"], 36)
    lathe(part, [(0.163, 0.034), (0.170, 0.040), (0.162, 0.052), (0.155, 0.046), (0.163, 0.034)], m["amber"], 36)
    for k in range(3):
        a = 2 * math.pi * k / 3
        turn = rot(Y, 120 * k)
        tube(part, turn @ Vector((0.14, -0.01, 0)), turn @ Vector((0.30, 0, 0)), 0.055, m["graphite"], 14)
        tube(part, turn @ Vector((0.28, 0, 0)), turn @ Vector((0.33, 0, 0)), 0.060, m["alu"], 14)
    return part


def garca(out):
    reset()
    m = paints()
    north("Body", (0, 0, 0), heron_body())
    # Nacelle_L e Rotor_0 ficam à esquerda (+x antes da rotação); Nacelle_R e Rotor_1 à direita.
    for tag, index, sx in (("L", 0, 1), ("R", 1, -1)):
        pivot = Vector((sx * PIVOT.x, PIVOT.y, PIVOT.z))
        placed = Part()
        placed.merge(heron_nacelle(sx), move(pivot))
        pod = north("Nacelle_" + tag, pivot, placed)
        hub = pivot + Y * ARM
        rotor = Part()
        rotor.merge(heron_rotor(sx < 0), move(hub))
        north("Rotor_%d" % index, hub, rotor, parent=pod)

    def piston():
        part = Part()
        tube(part, (0, 0.07, 0), (0, 0.84, 0), 0.056, m["alu"], 18)
        tube(part, (0, 0.06, 0), (0, 0.17, 0), 0.068, m["graphite"], 18)
        ball(part, (0, 0.085, 0), 0.070, m["steel"], 18, 8)
        return part

    def pad():
        part = Part()
        lathe(part, [(0, 0.0), (0.150, 0.0), (0.172, 0.014), (0.172, 0.030), (0.085, 0.058), (0.055, 0.075), (0, 0.078)],
              m["graphite"], 28)
        lathe(part, [(0.150, 0.0005), (0.176, 0.014), (0.150, 0.010), (0.150, 0.0005)], m["rubber"], 28)
        return part

    legs(2.1, 0.55, piston, pad)
    export(out / "garca.glb")
    return out / "garca.glb"


# ---------------------------------------------------------------- dirigível «cirro»

AXIS_Y, HALF, FAT = 4.9, 12.0, 3.5
GORES, PER = 16, 8
FANS = ((2.9, 0.90, 3.2), (-2.9, 0.90, 3.2), (2.9, 0.90, -2.4), (-2.9, 0.90, -2.4))


def envelope_radius(z):
    t = min(abs(z) / HALF, 1.0)
    if z >= 0:
        return FAT * max(0.0, 1.0 - t ** 2.2) ** 0.55
    return FAT * max(0.0, 1.0 - t ** 1.9) ** 0.75


def envelope_point(z, angle, lift=0.0):
    """Ângulo medido a partir de cima. Cada gomo arqueia entre duas costuras."""
    u = (angle / (2 * math.pi) * GORES) % 1.0
    r = envelope_radius(z) * (1.0 - 0.018 * (1.0 - math.sin(math.pi * u) ** 0.7)) + lift
    return Vector((r * math.sin(angle), AXIS_Y + r * math.cos(angle), z))


ENVELOPE_Z = [HALF * math.sin(math.pi / 2 * (i / 34)) for i in range(-34, 35)]


def envelope():
    m = paints()
    part = Part()
    sides = GORES * PER
    rings = [[envelope_point(z, 2 * math.pi * i / sides) for i in range(sides)] for z in ENVELOPE_Z[1:-1]]

    def shell(k, i, c):
        gore = i // PER
        z = c.z
        side = gore in (4, 11)
        if z > 11.8:
            return m["graphite"]
        if z > 11.25:
            return m["envelope_b"]
        if side and (i % PER) in (3, 4) and -8.6 < z < 9.6:
            return m["amber"]
        if gore in (6, 7, 8, 9) and -9.6 < z < 10.4:
            return m["teal"]
        return m["envelope_b"] if gore % 2 else m["envelope_a"]

    skin(part, rings, shell, m["envelope_a"], cap=False)
    # Pontas fechadas em leque.
    for end, z, ring_ in ((0, -HALF, rings[0]), (1, HALF, rings[-1])):
        verts = [Vector((0, AXIS_Y, z))] + ring_
        faces = [[0, 1 + i, 1 + (i + 1) % sides] for i in range(sides)]
        if end == 0:
            faces = [f[::-1] for f in faces]
        part.add(verts, faces, m["graphite" if end else "envelope_a"], orient=False)
    # Fitas de costura em relevo e nervuras.
    for g in range(GORES):
        a = 2 * math.pi * g / GORES
        sweep(part, [envelope_point(z, a, 0.004) for z in ENVELOPE_Z if -11.5 < z < 11.3], 0.017, m["envelope_b"], 4, cap=False)
    for z in (-8.0, -4.0, 0.0, 4.0, 8.0):
        sweep(part, [envelope_point(z, 2 * math.pi * i / 96, 0.002) for i in range(96)], 0.014, m["envelope_b"], 4,
              closed=True)
    # Cone de amarração.
    lathe(part, [(0, -0.05), (0.34, -0.05), (0.30, 0.10), (0.12, 0.30), (0.05, 0.42), (0, 0.44)], m["alu"], 32,
          move((0, AXIS_Y, HALF - 0.05)) @ rot(X, 90))
    ball(part, (0, AXIS_Y, -HALF - 0.04), 0.11, m["strobe"], 16, 8)
    for sx in (-1, 1):
        r = envelope_radius(1.0)
        box(part, (0.16, 0.14, 0.34), (sx * (r - 0.01), AXIS_Y, 1.0), m["graphite"], 0.04)
        ball(part, (sx * (r + 0.09), AXIS_Y, 1.0), 0.085, m["red"] if sx > 0 else m["green"], 16, 8)
    disc(part, (0, AXIS_Y + envelope_radius(-1.0) - 0.02, -1.0), Y, 0.14, 0.08, m["graphite"], 24, 0.012)
    ball(part, (0, AXIS_Y + envelope_radius(-1.0) + 0.03, -1.0), 0.07, m["red"], 16, 8)
    return part


def fins():
    """Quatro empenagens em X, com leme separado por uma folga."""
    m = paints()
    part = Part()
    for k in range(4):
        a = math.radians(45 + 90 * k)
        out = Vector((math.sin(a), math.cos(a), 0))
        across = Vector((math.cos(a), -math.sin(a), 0))

        def point(z, r, t, out=out, across=across):
            return Vector((0, AXIS_Y, z)) + out * r + across * t

        def plate(leading, trailing, mat, thick):
            # Cada fatia liga o bordo de ataque ao de fuga ao mesmo raio relativo.
            rings = []
            for (z0, r0), (z1, r1) in zip(leading, trailing):
                ring_ = []
                for u, v in ((0.0, 0.0), (0.06, 0.6), (0.25, 1.0), (0.65, 0.7), (1.0, 0.12), (1.0, -0.12), (0.65, -0.7),
                             (0.25, -1.0), (0.06, -0.6)):
                    ring_.append(point(z0 + (z1 - z0) * u, r0 + (r1 - r0) * u, v * thick / 2))
                rings.append(ring_)
            loft(part, rings, mat)

        root0, root1 = -7.0, -9.90
        plate([(root0, envelope_radius(root0) - 0.25), (-8.2, 3.05), (-9.3, 3.95), (-9.55, 4.08)],
              [(root1, envelope_radius(root1) - 0.12), (-10.12, 3.05), (-10.34, 3.95), (-10.38, 4.08)], m["plain"], 0.20)
        plate([(-9.98, envelope_radius(-9.98) - 0.10), (-10.20, 3.05), (-10.42, 3.95), (-10.46, 4.02)],
              [(-11.15, envelope_radius(-11.15) - 0.08), (-11.22, 3.05), (-11.28, 3.95), (-11.25, 4.02)], m["teal"], 0.14)
        for z, r in ((-10.05, 1.9), (-10.3, 3.3)):
            tube(part, point(z + 0.14, r, 0), point(z - 0.12, r, 0), 0.035, m["graphite"], 10)
        sweep(part, [point(z, r, 0) for z, r in ((root0, envelope_radius(root0) - 0.1), (-8.2, 3.05), (-9.3, 3.95),
                                                 (-9.55, 4.09), (-10.36, 4.09))], 0.055, m["amber"], 10, 0.12)
    return part


def gondola():
    m = paints()
    white, teal, amber, graphite, alu, dark, glass = (m[k] for k in ("white", "teal", "amber", "graphite", "alu", "dark", "glass"))
    part = Part()
    knots = ((-3.0, 0.14, 0.60, 1.45), (-2.7, 0.62, 0.24, 1.66), (-2.0, 0.93, 0.04, 1.68), (-1.0, 1.05, 0.00, 1.60),
             (1.0, 1.06, 0.00, 1.58), (2.4, 1.05, 0.00, 1.64), (3.3, 0.96, 0.04, 1.74), (3.95, 0.72, 0.16, 1.72),
             (4.30, 0.40, 0.34, 1.52), (4.45, 0.07, 0.62, 0.98))
    stations = [-3.0, -2.88, -2.7, -2.35, -2.0, -1.88, -1.2, -1.08, -0.4, -0.28, 0.4, 0.52, 1.2, 1.32, 2.0, 2.12, 2.75,
                2.87, 3.3, 3.62, 3.70, 3.95, 4.15, 4.30, 4.45]
    frames = {-2.0, -1.2, -0.4, 0.4, 1.2, 2.0, 2.75, 3.62}
    rings = [section(z, *spline(knots, z), power=4.0, floor=0.62) for z in stations]

    def shell(k, i, c):
        height, side = band(i)
        z0 = stations[k]
        if side and 7 <= height <= 9 and -2.0 <= z0 < 4.30:
            return graphite if round(z0, 2) in frames else glass
        if height < 0 or height <= 2:
            return teal
        if height == 4:
            return amber
        return white

    skin(part, rings, shell, white)
    # Quilha que liga a gôndola ao invólucro.
    keel = [(z, AXIS_Y - envelope_radius(z) + 0.12) for z in (-3.6, -2.5, -1.0, 0.5, 2.0, 3.2, 4.3)]
    loft(part, [[Vector((w, y - 0.34, z)), Vector((w * 1.5, y + 0.05, z)), Vector((-w * 1.5, y + 0.05, z)), Vector((-w, y - 0.34, z))]
                for (z, y), w in zip(keel, (0.06, 0.30, 0.46, 0.46, 0.46, 0.34, 0.06))], graphite)
    # Cabos de suspensão em V.
    for sx in (-1, 1):
        for z in (-4.6, -2.0, 1.5, 4.8):
            a = math.radians(180 - sx * 38)
            end = envelope_point(z, a)
            tube(part, (sx * 0.86, 1.28, max(-2.3, min(3.5, z * 0.62))), end, 0.016, dark, 6)
            disc(part, end, end - Vector((0, AXIS_Y, z)), 0.11, 0.05, graphite, 16, 0.008)
    # Suportes dos ventiladores: braço carenado, escora ao invólucro e chumaceira.
    for x, y, z in FANS:
        sx = 1 if x > 0 else -1
        strut(part, (sx * 0.92, y, z), (sx * 1.90, y, z), 0.46, 0.15, white, Vector((0, 0, 1)))
        top = envelope_point(z * 0.95, math.radians(180 - sx * 44))
        tube(part, (sx * 1.82, y, z), top, 0.045, alu, 12)
        disc(part, top, top - Vector((0, AXIS_Y, top.z)), 0.16, 0.07, graphite, 20, 0.01)
        tube(part, (sx * 1.0, 0.30, z), (sx * 1.70, y - 0.05, z), 0.035, graphite, 12)
        disc(part, (sx * 1.93, y, z), X, 0.135, 0.12, graphite, 28, 0.015)
        tube(part, (sx * 1.95, y, z), (sx * 2.09, y, z), 0.062, alu, 18)
    # Trem: mangas verticais nos braços e escoras.
    reach = 2.4 / math.sqrt(2)
    for sx in (-1, 1):
        for sz in (-1, 1):
            x, z = sx * reach, sz * reach
            strut(part, (sx * 0.92, 0.74, z * 0.85), (x, 0.70, z), 0.26, 0.10, white, Vector((0, 0, 1)))
            tube(part, (sx * 0.95, 0.16, z * 0.8), (x, 0.04, z), 0.045, graphite, 14)
            pod = move((x, 0, z))
            lathe(part, [(0.075, -0.13), (0.110, -0.13), (0.125, 0.0), (0.125, 0.72), (0.095, 0.86), (0.045, 0.92),
                         (0, 0.925)], white, 28, pod)
            lathe(part, [(0.075, -0.155), (0.118, -0.155), (0.118, -0.128), (0.075, -0.128), (0.075, -0.155)], graphite, 28, pod)
            lathe(part, [(0.123, 0.42), (0.134, 0.43), (0.134, 0.49), (0.123, 0.50), (0.123, 0.42)], amber, 28, pod)
    # Proa: farol e sensores. Popa: escape térmico. Ventre: escotilha, lastro e amarras.
    disc(part, (0, 0.50, 4.36), Vector((0, -0.35, 1)), 0.13, 0.07, graphite, 32, 0.012)
    disc(part, (0, 0.487, 4.398), Vector((0, -0.35, 1)), 0.098, 0.014, m["lamp"], 32, 0.002)
    ball(part, (0, 0.03, 3.35), 0.16, graphite, 28, 14)
    disc(part, (0, -0.02, 3.49), Vector((0, -0.3, 1)), 0.065, 0.02, m["lens"], 24, 0.004)
    for i in range(5):
        box(part, (0.62, 0.035, 0.02), (0, 0.62 + 0.11 * i, -2.90 - 0.012 * (2 - abs(i - 2))), dark, 0.004)
    box(part, (0.90, 0.02, 1.10), (0, 0.0, 0.20), graphite, 0.008)
    for z in (-1.35, -0.95):
        for sx in (-1, 1):
            tube(part, (sx * 0.42, -0.02, z - 0.14), (sx * 0.42, -0.02, z + 0.14), 0.075, alu, 20)
            for dz in (-0.15, 0.15):
                disc(part, (sx * 0.42, -0.02, z + dz), Z, 0.083, 0.03, graphite, 20, 0.008)
    for x, z in ((0, 2.2), (0.35, -2.1)):
        lathe(part, [(0, -0.07), (0.055, -0.055), (0.075, 0.01), (0, 0.01)], graphite, 24, move((x, 0, z)))
    for sx in (-1, 1):
        sweep(part, [(sx * 1.07, 1.34, z) for z in (-1.6, 0.0, 1.6, 2.6)], 0.022, alu, 8)
    return part


def fan_pod():
    """Conduta, apoios e motor em torno do eixo de inclinação (origem local), com o fluxo em y."""
    m = paints()
    white, amber, graphite, alu, dark = (m[k] for k in ("plain", "amber", "graphite", "alu", "dark"))
    part = Part()
    wall = [(0.740, -0.22), (0.760, -0.262), (0.820, -0.235), (0.860, -0.06), (0.858, 0.12), (0.838, 0.235),
            (0.795, 0.285), (0.755, 0.262), (0.740, 0.20), (0.740, -0.22)]
    lathe(part, wall, white, 56)
    lathe(part, [(0.800, 0.282), (0.828, 0.262), (0.842, 0.236), (0.846, 0.246), (0.830, 0.280), (0.800, 0.297),
                 (0.800, 0.282)], amber, 56)
    lathe(part, [(0.857, -0.04), (0.870, -0.025), (0.870, 0.035), (0.857, 0.05), (0.857, -0.04)], graphite, 56)
    lathe(part, [(0, -0.30), (0.075, -0.26), (0.150, -0.16), (0.165, -0.045), (0.11, -0.03), (0, -0.03)], graphite, 32)
    for k in range(3):
        a = 2 * math.pi * k / 3 + math.pi / 6
        strut(part, (0.14 * math.sin(a), -0.14, 0.14 * math.cos(a)), (0.75 * math.sin(a), -0.14, 0.75 * math.cos(a)),
              0.13, 0.035, graphite, Vector((0, 1, 0)))
    for side in (-1, 1):
        disc(part, (side * 0.868, 0, 0), X, 0.125, 0.05, graphite, 28, 0.01)
        for k in range(6):
            a = math.pi * k / 3
            disc(part, (side * 0.896, 0.085 * math.sin(a), 0.085 * math.cos(a)), X, 0.011, 0.012, alu, 10, 0.002)
    return part


def fan_rotor(mirror):
    m = paints()
    part = Part()
    stations = ((0.20, 0.17, 40), (0.34, 0.23, 34), (0.50, 0.24, 26), (0.66, 0.24, 21), (0.82, 0.23, 17),
                (0.93, 0.22, 15), (0.975, 0.20, 15), (1.0, 0.16, 15))
    blade_set(part, 0.715, 7, stations, (m["carbon"], m["amber"]), mirror, 1.3)
    lathe(part, [(0, -0.06), (0.15, -0.06), (0.155, 0.05), (0.0, 0.05)], m["graphite"], 32)
    lathe(part, [(0.14, 0.045), (0.11, 0.12), (0.055, 0.17), (0.0, 0.185)], m["alu"], 32)
    return part


def dirigivel(out):
    reset()
    m = paints()
    body = Part()
    for piece in (envelope(), fins(), gondola()):
        body.merge(piece)
    north("Body", (0, 0, 0), body)
    shared = {}
    # Fan_0..3: frente esquerda, frente direita, trás esquerda, trás direita.
    for index, (x, y, z) in enumerate(FANS):
        pivot = Vector((x, y, z))
        placed = Part()
        placed.merge(fan_pod(), move(pivot))
        pod = north("Fan_%d" % index, pivot, placed)
        hub = pivot + Y * 0.035
        rotor = Part()
        rotor.merge(fan_rotor(x < 0), move(hub))
        north("Rotor_%d" % index, hub, rotor, parent=pod)

    def piston():
        part = Part()
        tube(part, (0, 0.09, 0), (0, 1.05, 0), 0.068, m["alu"], 18)
        tube(part, (0, 0.08, 0), (0, 0.22, 0), 0.084, m["graphite"], 18)
        ball(part, (0, 0.11, 0), 0.090, m["steel"], 18, 8)
        return part

    def pad():
        part = Part()
        lathe(part, [(0, 0.0), (0.205, 0.0), (0.238, 0.020), (0.238, 0.044), (0.115, 0.082), (0.075, 0.10), (0, 0.104)],
              m["graphite"], 32)
        lathe(part, [(0.205, 0.0005), (0.244, 0.020), (0.205, 0.014), (0.205, 0.0005)], m["rubber"], 32)
        return part

    legs(2.4, 0.70, piston, pad)
    export(out / "dirigivel.glb")
    return out / "dirigivel.glb"


# ---------------------------------------------------------------- camião «mula»

WHEEL_R, WHEEL_W, TRACK, BASE = 0.80, 0.62, 2.6, 3.6
ARM_PIVOT, ARM_JOINT = 0.16, 0.44
LIFT = 0.12  # cabina e carga acima do curso total das rodas (wheels.rs: 0,55)


def mula_wheel():
    m = paints()
    rubber, graphite, steel, amber = m["rubber"], m["graphite"], m["steel"], m["amber"]
    part = Part()
    carcass = [(-0.225, 0.505), (-0.272, 0.535), (-0.300, 0.600), (-0.298, 0.680), (-0.265, 0.728), (-0.200, 0.744),
               (0.0, 0.748), (0.200, 0.744), (0.265, 0.728), (0.298, 0.680), (0.300, 0.600), (0.272, 0.535), (0.225, 0.505)]
    lathe(part, [(r, x) for x, r in carcass] + [(0.47, 0.18), (0.47, -0.18), (carcass[0][1], carcass[0][0])], rubber, 56, rot(Z, -90))
    for x in (-0.296, 0.296):
        ring(part, (x, 0, 0), X, 0.640, 0.011, rubber, 56, 6)

    def lug(a, x0, x1, skew, half, top0, top1):
        rows = []
        for i in range(4):
            t = i / 3
            x = x0 + (x1 - x0) * t
            top = top0 + (top1 - top0) * t * t
            angle = a + skew * t
            rows.append([revolve_point(top - 0.070, angle - half, x), revolve_point(top - 0.006, angle - half * 0.80, x),
                         revolve_point(top, angle - half * 0.55, x), revolve_point(top, angle + half * 0.55, x),
                         revolve_point(top - 0.006, angle + half * 0.80, x), revolve_point(top - 0.070, angle + half, x)])
        loft(part, rows, rubber)

    count = 19
    for k in range(count):
        a = 2 * math.pi * k / count
        for side in (-1, 1):
            shift = 0 if side < 0 else math.pi / count
            lug(a + shift, side * 0.012, side * 0.190, -0.17, 0.066, WHEEL_R, WHEEL_R - 0.002)
            lug(a + shift - 0.235, side * 0.168, side * 0.309, -0.06, 0.070, WHEEL_R - 0.003, WHEEL_R - 0.065)
    # Jante funda com aro de fixação e redutor planetário no cubo.
    lathe(part, [(0.47, -0.205), (0.515, -0.205), (0.515, -0.17), (0.455, -0.145), (0.44, 0.03), (0.475, 0.19),
                 (0.520, 0.215), (0.520, 0.262), (0.475, 0.262), (0.395, 0.07), (0.395, -0.17), (0.47, -0.205)],
          graphite, 56, rot(Z, -90))
    lathe(part, [(0, -0.12), (0.40, -0.12), (0.40, -0.08), (0, -0.08)], graphite, 48, rot(Z, -90))
    ring(part, (0.262, 0, 0), X, 0.497, 0.014, amber, 64, 8)
    for k in range(24):
        a = 2 * math.pi * k / 24
        disc(part, revolve_point(0.458, a, 0.262), X, 0.015, 0.030, steel, 8, 0.003)
    for k in range(8):
        a = 2 * math.pi * k / 8
        rows = []
        for r, x, w, d in ((0.13, 0.13, 0.055, 0.09), (0.26, 0.055, 0.038, 0.07), (0.41, 0.135, 0.046, 0.06)):
            c = revolve_point(r, a, x)
            t = Vector((0, math.cos(a), -math.sin(a)))
            rows.append([c - t * w - X * d, c + t * w - X * d, c + t * w * 0.6, c - t * w * 0.6])
        loft(part, rows, steel)
    disc(part, (0.10, 0, 0), X, 0.185, 0.14, graphite, 40, 0.025)
    disc(part, (0.205, 0, 0), X, 0.135, 0.085, steel, 36, 0.02)
    disc(part, (0.268, 0, 0), X, 0.072, 0.052, amber, 32, 0.012)
    for k in range(10):
        disc(part, revolve_point(0.108, 2 * math.pi * (k + 0.5) / 10, 0.252), X, 0.012, 0.028, graphite, 8, 0.003)
    return part


def mula_knuckle(sz):
    """Motor de cubo, travão e montante; os braços apoiam-se no montante a ARM_JOINT do centro da roda."""
    m = paints()
    graphite, steel, alu, amber = m["graphite"], m["steel"], m["alu"], m["amber"]
    part = Part()
    disc(part, (-0.235, 0, 0), X, 0.285, 0.14, graphite, 40, 0.03)
    for k in range(4):
        ring(part, (-0.200 - 0.022 * k, 0, 0), X, 0.287, 0.007, steel, 40, 5)
    disc(part, (-0.325, 0, 0), X, 0.215, 0.07, alu, 36, 0.015)
    for k in range(8):
        a = 2 * math.pi * k / 8
        disc(part, revolve_point(0.16, a, -0.365), X, 0.016, 0.022, graphite, 8, 0.003)
    box(part, (0.11, 0.17, 0.24), (-0.262, 0.265, -0.13), amber, 0.035, rot(X, -26))
    box(part, (0.13, 0.82, 0.20), (-ARM_JOINT, 0.02, 0), graphite, 0.035)
    for y in (-0.22, 0.22):
        disc(part, (-ARM_JOINT, y, 0), Y, 0.070, 0.12, steel, 24, 0.012)
    box(part, (0.10, 0.22, 0.16), (-0.39, 0, 0), graphite, 0.03)
    tube(part, (-0.40, 0.14, -0.05 * sz), (-0.41, 0.15, -0.30 * sz), 0.030, alu, 12)
    ball(part, (-0.41, 0.15, -0.30 * sz), 0.048, graphite, 14, 8)
    return part


def mula_arm(sz):
    """Triângulos sobrepostos do pivô (origem) até ao montante, ao longo de +x, com o semieixo."""
    m = paints()
    graphite, steel, dark, amber = m["graphite"], m["steel"], m["dark"], m["amber"]
    part = Part()
    reach = TRACK / 2 - ARM_PIVOT - ARM_JOINT
    for y, rad in ((-0.22, 0.062), (0.22, 0.050)):
        tip = Vector((reach, y, 0))
        for z in (-0.34, 0.34):
            tube(part, (0.0, y, z), tip, rad, graphite, 14)
            disc(part, (0.0, y, z), Z, rad * 1.45, 0.13, dark, 18, 0.012)
        tube(part, (0.24, y, -0.21), (0.24, y, 0.21), rad * 0.7, graphite, 10)
        disc(part, tip, Y, 0.085, 0.135, amber, 20, 0.015)
    panel(part, [(0.06, -0.265, -0.29), (0.46, -0.265, -0.08), (0.46, -0.265, 0.08), (0.06, -0.265, 0.29)], 0.018, graphite)
    # Travessa onde assenta a haste do amortecedor.
    tube(part, (0.56, -0.215, -0.39), (0.56, -0.215, 0.39), 0.034, graphite, 12)
    tube(part, (0.02, 0, 0), (reach + 0.04, 0, 0), 0.048, steel, 16)
    for x in (0.08, reach - 0.08):
        for i in range(5):
            disc(part, (x + 0.028 * (i - 2), 0, 0), X, 0.098 - 0.012 * abs(i - 2), 0.022, dark, 18, 0.006)
    return part


def cab_section(y, back, front, half, cut=0.14):
    """Secção horizontal da cabina: cantos chanfrados e cortes para pilares e janelas."""
    across = (-1.0, -0.90, -0.06, 0.06, 0.90, 1.0)
    depth = front - back - 2 * cut
    along = (0.0, 0.10, 0.44, 0.54, 0.92, 1.0)
    pts = [Vector((f * (half - cut), y, front)) for f in across]
    pts += [Vector((half, y, front - cut - depth * f)) for f in along]
    pts += [Vector((-f * (half - cut), y, back)) for f in across]
    pts += [Vector((-half, y, back + cut + depth * f)) for f in along]
    return pts


def mula_cab(part):
    m = paints()
    white, teal, amber, graphite, alu, dark, glass = (m[k] for k in ("white", "teal", "amber", "graphite", "alu", "dark", "glass"))
    levels = ((1.98, 1.72, 3.16, 1.24), (2.06, 1.66, 3.22, 1.29), (2.30, 1.66, 3.21, 1.29), (2.38, 1.66, 3.20, 1.29),
              (2.46, 1.66, 3.18, 1.28), (3.04, 1.68, 2.93, 1.21), (3.14, 1.70, 2.87, 1.19), (3.27, 1.84, 2.70, 1.06))
    rings = [cab_section(*level) for level in levels]

    def shell(k, i, c):
        front, right, left = i < 5, 6 <= i < 11, 18 <= i < 23
        if k == 4 and front and i != 2:
            return glass
        # Os lados são simétricos: a janela ocupa os mesmos troços.
        along = i - 6 if right else (22 - i if left else None)
        if k == 4 and along in (1, 3):
            return glass
        if k == 4:
            return graphite
        if k == 0:
            return graphite
        if k == 2:
            return amber
        if k == 1:
            return teal
        return white

    skin(part, rings, shell, white)
    # Teto: barra de luzes, pirilampos e antena.
    box(part, (1.60, 0.10, 0.16), (0, 3.33, 2.55), graphite, 0.035)
    for i in range(6):
        x = -0.62 + 0.248 * i
        disc(part, (x, 3.335, 2.64), Z, 0.062, 0.05, dark, 20, 0.01)
        disc(part, (x, 3.335, 2.668), Z, 0.048, 0.012, m["lamp"], 20, 0.002)
    for sx in (-1, 1):
        lathe(part, [(0, 3.27), (0.075, 3.27), (0.075, 3.31), (0.05, 3.36), (0, 3.37)], amber, 20, move((sx * 0.86, 0, 2.02)))
        box(part, (0.12, 0.035, 0.06), (sx * 0.55, 3.262, 2.76), amber, 0.01)
    tube(part, (-0.62, 3.26, 1.90), (-0.62, 3.95, 1.80), 0.012, alu, 8)
    disc(part, (0.35, 3.29, 2.00), Y, 0.19, 0.06, white, 32, 0.02)
    # Espelhos, puxadores, escovas.
    for sx in (-1, 1):
        sweep(part, [(sx * 1.22, 3.02, 2.84), (sx * 1.46, 3.00, 3.02), (sx * 1.48, 2.62, 3.04), (sx * 1.27, 2.55, 3.00)], 0.022, graphite, 10, 0.09)
        box(part, (0.14, 0.34, 0.07), (sx * 1.50, 2.80, 3.03), graphite, 0.028)
        box(part, (0.11, 0.30, 0.008), (sx * 1.50, 2.80, 2.99), glass, 0.003)
        box(part, (0.035, 0.05, 0.18), (sx * 1.30, 2.34, 2.05), alu, 0.01)
        tube(part, (sx * 1.33, 2.02, 1.80), (sx * 1.33, 2.02, 2.98), 0.022, alu, 10)
        for z in (1.85, 2.40, 2.93):
            tube(part, (sx * 1.27, 2.05, z), (sx * 1.33, 2.02, z), 0.014, alu, 8)
        tube(part, (sx * 0.62, 2.49, 3.205), (sx * 0.14, 2.62, 3.18), 0.010, dark, 8)
    # Frente baixa: grelha, para-choques, faróis e degraus.
    box(part, (2.16, 0.74, 0.26), (0, 1.62, 3.02), graphite, 0.07)
    for i in range(7):
        box(part, (1.10, 0.035, 0.035), (0, 1.40 + 0.085 * i, 3.165), alu, 0.008)
    box(part, (2.62, 0.28, 0.34), (0, 1.14, 3.05), dark, 0.075)
    box(part, (2.30, 0.07, 0.06), (0, 1.14, 3.215), amber, 0.015)
    for sx in (-1, 1):
        box(part, (0.40, 0.30, 0.20), (sx * 0.84, 1.62, 3.10), dark, 0.05)
        for dx in (-0.09, 0.09):
            disc(part, (sx * 0.84 + dx, 1.62, 3.20), Z, 0.078, 0.035, alu, 24, 0.008)
            disc(part, (sx * 0.84 + dx, 1.62, 3.222), Z, 0.060, 0.012, m["lamp"], 24, 0.002)
        box(part, (0.11, 0.09, 0.05), (sx * 1.03, 1.86, 3.14), amber, 0.015)
        ring(part, (sx * 0.62, 1.00, 3.23), X, 0.075, 0.022, amber, 24, 8)
        for y, z in ((0.82, 3.12), (0.58, 3.16)):
            box(part, (0.40, 0.045, 0.17), (sx * 1.02, y, z), graphite, 0.012)
        for dx in (-0.19, 0.19):
            sweep(part, [(sx * 1.02 + dx, 1.05, 3.05), (sx * 1.02 + dx, 0.82, 3.12), (sx * 1.02 + dx, 0.58, 3.16)], 0.014, alu, 8, 0.05)


def mula_chassis():
    m = paints()
    white, teal, amber, graphite, alu, steel, dark = (m[k] for k in ("white", "teal", "amber", "graphite", "alu", "steel", "dark"))
    part, high = Part(), Part()
    mula_cab(high)
    # Longarinas e travessas, sempre dentro de |x| < 0,56 junto às rodas.
    for sx in (-1, 1):
        box(part, (0.15, 0.34, 5.95), (sx * 0.45, 1.12, -0.05), graphite, 0.03)
        for i in range(13):
            disc(part, (sx * 0.53, 1.12, -2.70 + 0.45 * i), X, 0.030, 0.012, steel, 10, 0.003)
        box(part, (0.11, 0.86, 0.14), (sx * 0.44, 1.70, 2.02), graphite, 0.02)
        box(part, (0.11, 0.86, 0.14), (sx * 0.44, 1.70, 2.86), graphite, 0.02)
    # Bloco de potência sob a cabina e caixa hidráulica à ré, entre as rodas (|x| < 0,56).
    for size, at in (((1.06, 0.74, 0.96), (0, 1.70, 2.42)), ((0.80, 0.54, 0.80), (0, 1.56, -1.66))):
        box(part, size, at, graphite, 0.09)
        for sx in (-1, 1):
            for i in range(6):
                box(part, (0.016, 0.030, size[2] * 0.70), (sx * (size[0] / 2 + 0.003), at[1] - 0.17 + 0.068 * i, at[2]), dark, 0.005)
            disc(part, (sx * (size[0] / 2 + 0.01), at[1] + size[1] * 0.34, at[2] - size[2] * 0.3), X, 0.05, 0.03, amber, 20, 0.008)
    for z in (-2.95, -2.3, -0.62, 0.62, 2.35, 2.90):
        box(part, (0.80, 0.14, 0.14), (0, 1.12, z), graphite, 0.025)
    for sz in (-1, 1):
        zc = sz * BASE / 2
        # Diferencial, apoios dos braços e torres dos amortecedores.
        disc(part, (0, 0.80, zc), Z, 0.23, 0.42, graphite, 32, 0.06)
        disc(part, (0, 0.80, zc + 0.23 * sz), Z, 0.15, 0.07, alu, 32, 0.015)
        for dz in (-0.34, 0.34):
            box(part, (0.66, 0.60, 0.09), (0, 0.80, zc + dz), graphite, 0.025)
            box(part, (0.11, 0.20, 0.09), (0.45, 1.04, zc + dz), graphite, 0.02)
            box(part, (0.11, 0.20, 0.09), (-0.45, 1.04, zc + dz), graphite, 0.02)
        for sx in (-1, 1):
            sweep(part, [(sx * 0.45, 1.25, zc - sz * 0.36), (sx * 0.60, 1.90, zc - sz * 0.36), (sx * 0.70, 1.93, zc - sz * 0.36)],
                  0.050, amber, 14, 0.10)
            disc(part, (sx * 0.68, 1.93, zc - sz * 0.36), Z, 0.070, 0.13, graphite, 24, 0.012)
    # Veio central e proteção do ventre.
    tube(part, (0, 0.80, -1.55), (0, 0.80, 1.55), 0.065, steel, 18)
    for z in (-0.9, 0.9):
        disc(part, (0, 0.80, z), Z, 0.11, 0.09, graphite, 24, 0.015)
    box(part, (0.86, 0.06, 1.20), (0, 0.66, 0), graphite, 0.02)
    for i in range(5):
        box(part, (0.55, 0.014, 0.06), (0, 0.622, -0.42 + 0.21 * i), dark, 0.004)
    # Depósitos e caixas entre eixos (|z| < 0,78).
    for sx in (-1, 1):
        tube(part, (sx * 0.98, 1.22, -0.70), (sx * 0.98, 1.22, 0.70), 0.34, alu if sx < 0 else white, 40)
        for z in (-0.72, 0.72):
            disc(part, (sx * 0.98, 1.22, z), Z, 0.345, 0.06, graphite, 40, 0.015)
        for z in (-0.40, 0.40):
            ring(part, (sx * 0.98, 1.22, z), Z, 0.343, 0.022, graphite, 40, 6)
            box(part, (0.50, 0.07, 0.08), (sx * 0.62, 1.22, z), graphite, 0.015)
        disc(part, (sx * 1.04, 1.57, 0.14), Y, 0.070, 0.07, amber, 24, 0.012)
        box(part, (0.50, 0.035, 1.30), (sx * 1.02, 1.64, 0), graphite, 0.01)
        for z in (-0.6, 0.6):
            box(part, (0.06, 0.40, 0.06), (sx * 0.62, 1.82, z), graphite, 0.012)
    # Radiador e coluna técnica atrás da cabina.
    box(high, (1.90, 1.00, 0.18), (0, 2.66, 1.55), graphite, 0.05)
    for i in range(12):
        box(high, (1.66, 0.028, 0.03), (0, 2.26 + 0.072 * i, 1.445), dark, 0.006)
    for sx in (-1, 1):
        tube(high, (sx * 1.10, 2.10, 1.56), (sx * 1.10, 3.45, 1.56), 0.085, alu, 24)
        for y in (2.5, 3.0):
            ring(high, (sx * 1.10, y, 1.56), Y, 0.087, 0.016, graphite, 24, 6)
        lathe(high, [(0, 3.44), (0.10, 3.44), (0.11, 3.50), (0.06, 3.53), (0, 3.53)], graphite, 24, move((sx * 1.10, 0, 1.56)))
    # Estrado de carga: chapa, abas, tábuas e travessas visíveis por baixo.
    box(high, (3.00, 0.10, 4.62), (0, 2.02, -0.88), graphite, 0.02)
    for i in range(12):
        box(high, (0.232, 0.018, 4.40), (-1.375 + 0.25 * i, 2.078, -0.88), steel, 0.004)
    for sx in (-1, 1):
        box(high, (0.12, 0.24, 4.72), (sx * 1.53, 2.04, -0.88), teal, 0.035)
        box(high, (0.135, 0.045, 4.50), (sx * 1.53, 2.03, -0.88), amber, 0.01)
        box(high, (0.12, 0.20, 4.50), (sx * 0.45, 1.88, -0.88), graphite, 0.02)
        for z in (-2.85, -2.0, -1.1, -0.2, 0.7, 1.25):
            ring(high, (sx * 1.60, 2.00, z), X, 0.055, 0.014, alu, 20, 6)
            disc(high, (sx * 1.56, 2.19, z), Y, 0.028, 0.07, amber, 12, 0.006)
    for z in (-3.05, -2.55, -1.8, -1.05, -0.35, 0.35, 1.05, 1.35):
        box(high, (2.96, 0.09, 0.10), (0, 1.935, z), graphite, 0.015)
    for z in (-2.95, -0.62, 0.62):
        for sx in (-1, 1):
            box(part, (0.10, 0.78, 0.10), (sx * 0.45, 1.62, z), graphite, 0.018)
    box(high, (3.10, 0.26, 0.11), (0, 2.02, -3.22), teal, 0.035)
    box(high, (3.02, 0.34, 0.12), (0, 2.24, 1.42), graphite, 0.03)
    # Contentor comprido à ré e caixa menor, com nervuras, cantoneiras e cintas.
    for size, at, mat in (((2.36, 1.20, 1.90), (0, 2.705, -2.10), m["cargo_a"]), ((2.20, 0.96, 1.20), (0, 2.585, -0.30), m["cargo_b"])):
        box(high, size, at, mat, 0.04)
        w, h, d = size
        count = int(d / 0.19)
        for sx in (-1, 1):
            for i in range(count):
                box(high, (0.035, h - 0.20, 0.075), (sx * (w / 2 + 0.006), at[1], at[2] - d / 2 + 0.14 + (d - 0.28) / (count - 1) * i), mat, 0.012)
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    box(high, (0.17, 0.17, 0.17), (sx * (w / 2 - 0.05), at[1] + sy * (h / 2 - 0.05), at[2] + sz * (d / 2 - 0.05)), graphite, 0.035)
        for dz in (-d * 0.26, d * 0.26):
            strap(high, (w + 0.07, h + 0.03, d), (at[0], at[1] + 0.012, at[2]), 0.04, 2, dz, 0.085, m["strap"])
            for sx in (-1, 1):
                box(high, (0.055, 0.17, 0.11), (sx * (w / 2 + 0.065), at[1] - h / 2 + 0.20, at[2] + dz), alu, 0.015)
    # Portas e sinalização do contentor.
    for x in (-0.60, 0.60):
        box(high, (1.06, 1.00, 0.025), (x, 2.70, -3.062), graphite, 0.008)
        box(high, (1.00, 0.94, 0.03), (x, 2.70, -3.070), m["cargo_a"], 0.008)
        tube(high, (x * 0.45, 2.24, -3.095), (x * 0.45, 3.16, -3.095), 0.016, alu, 10)
        box(high, (0.20, 0.035, 0.035), (x * 0.60, 2.62, -3.10), alu, 0.008)
    # Depósito cilíndrico transversal junto à cabina.
    tube(high, (-1.00, 2.46, 0.86), (1.00, 2.46, 0.86), 0.34, white, 40)
    for x in (-1.02, 1.02):
        disc(high, (x, 2.46, 0.86), X, 0.30, 0.08, white, 40, 0.035)
    for x in (-0.66, 0.66):
        box(high, (0.11, 0.20, 0.62), (x, 2.17, 0.86), graphite, 0.025)
        ring(high, (x, 2.46, 0.86), X, 0.345, 0.028, m["strap"], 40, 6)
    disc(high, (0, 2.82, 0.86), Y, 0.085, 0.07, alu, 24, 0.012)
    # Ré: barra anti-encastre, faróis e palas atrás das rodas.
    for sx in (-1, 1):
        sweep(part, [(sx * 0.45, 1.20, -2.92), (sx * 0.62, 1.00, -3.12), (sx * 0.62, 1.00, -3.16)], 0.055, graphite, 14, 0.10)
    box(part, (2.90, 0.20, 0.16), (0, 1.02, -3.14), dark, 0.05)
    for sx in (-1, 1):
        box(part, (0.46, 0.14, 0.04), (sx * 1.14, 1.02, -3.225), graphite, 0.012)
        box(part, (0.24, 0.09, 0.02), (sx * 1.20, 1.02, -3.248), m["tail"], 0.006)
        box(part, (0.11, 0.09, 0.02), (sx * 0.99, 1.02, -3.248), amber, 0.006)
        box(part, (0.66, 0.78, 0.035), (sx * 1.30, 1.50, -2.90), dark, 0.012)
        for dx in (-0.26, 0.26):
            tube(part, (sx * 1.30 + dx, 1.86, -2.90), (sx * 1.30 + dx, 2.06, -2.90), 0.016, alu, 8)
    part.merge(high, move((0, LIFT, 0)))
    return part


def mula_shock():
    """Corpo do amortecedor e mola: da fixação superior (origem) para baixo."""
    m = paints()
    part = Part()
    tube(part, (0, 0, 0), (0, -0.62, 0), 0.062, m["graphite"], 18)
    tube(part, (0, -0.05, 0), (0, -0.14, 0), 0.105, m["steel"], 24)
    coil(part, (0, -0.12, 0), (0, -0.90, 0), 0.095, 0.022, 7, m["amber"], 8, 14)
    ball(part, (0, 0, 0), 0.062, m["dark"], 14, 8)
    return part


def mula_rod():
    """Haste do amortecedor: da fixação inferior (origem) para cima."""
    m = paints()
    part = Part()
    tube(part, (0, 0, 0), (0, 0.80, 0), 0.036, m["alu"], 16)
    tube(part, (0, 0.14, 0), (0, 0.23, 0), 0.105, m["steel"], 24)
    ball(part, (0, 0, 0), 0.060, m["dark"], 14, 8)
    return part


def mula(out):
    reset()
    textured_uv(node("Chassis", (0, 0, 0), mula_chassis(), sharp=30), 1.2)
    corners(TRACK, BASE, WHEEL_R, ARM_PIVOT, mula_wheel, mula_knuckle, mula_arm)
    for name in list(o.name for o in bpy.context.scene.objects):
        if name.startswith("Knuckle_") or name.startswith("Arm_"):
            textured_uv(bpy.data.objects[name], 1.2)
    # Amortecedores: a cena aponta o corpo e a haste um ao outro.
    shared = {}
    for tag, sx, sz in (("FL", 1, 1), ("FR", -1, 1), ("RL", 1, -1), ("RR", -1, -1)):
        zc = sz * BASE / 2 - sz * 0.36
        for kind, at, build in (("Shock", Vector((sx * 0.68, 1.93, zc)), mula_shock),
                                ("Rod", Vector((sx * 0.72, 0.59, zc)), mula_rod)):
            name = "%s_%s" % (kind, tag)
            if kind not in shared:
                placed = Part()
                placed.merge(build(), move(at))
                shared[kind] = node(name, at, placed).data
            else:
                node(name, at, None, mesh=shared[kind])
    export(out / "mula.glb")
    return out / "mula.glb"


# ---------------------------------------------------------------- nave «gannet»

# Perfil do casco (raio, altura): saia dos motores, cilindro e nariz em ogiva. 24 m no total.
HULL = ((1.90, 1.10), (2.16, 1.30), (2.20, 1.70), (2.20, 4.0), (2.20, 7.0), (2.20, 10.0), (2.20, 13.0), (2.20, 15.3),
        (2.20, 15.9), (2.19, 16.6), (2.09, 18.2), (1.86, 19.8), (1.50, 21.3), (1.05, 22.6), (0.55, 23.5), (0.12, 23.97))


def gannet(out):
    reset()
    m = paints()
    body = Part()
    rings = [[Vector((r * math.sin(t), y, r * math.cos(t))) for t in (2 * math.pi * i / 48 for i in range(48))]
             for r, y in HULL]
    # Azulejos térmicos na barriga (-z aqui, motor -y) e anel laranja junto ao nariz.
    skin(body, rings, lambda k, i, c: m["carbon"] if c.z < -0.25 else m["amber"] if 15.3 < c.y < 15.9 else None,
         m["white"])
    for y in (4.0, 10.0, 15.3):
        lathe(body, [(2.19, y - 0.05), (2.235, y), (2.19, y + 0.05)], m["alu"], 48)
    for angle in (90, 210, 330):
        at = Vector((1.05 * math.sin(math.radians(angle)), 0.0, 1.05 * math.cos(math.radians(angle))))
        lathe(body, [(0.62, 0.02), (0.50, 0.40), (0.34, 0.80), (0.22, 1.05), (0.30, 1.25)], m["graphite"], 24, move(at))
        lathe(body, [(0.58, 0.04), (0.46, 0.42), (0.20, 0.95)], m["dark"], 24, move(at))
    for x in (-0.45, 0.45):
        box(body, (0.42, 0.55, 0.14), (x, 19.0, 1.95), m["glass"], 0.06)
    # Calhas laterais que escondem as tubagens.
    for side in (-1, 1):
        box(body, (0.16, 9.0, 0.5), (side * 2.2, 11.0, 0.35), m["graphite"], 0.07)
    north("Body", (0, 0, 0), body)

    # Flape: nome, lado, altura da base e do topo, envergadura, raio do casco.
    for index, (side, low, high, span, hull) in enumerate(
            ((1, 2.2, 7.4, 2.3, 2.2), (-1, 2.2, 7.4, 2.3, 2.2), (1, 16.8, 20.2, 1.5, 2.0), (-1, 16.8, 20.2, 1.5, 2.0))):
        flap = Part()
        root, tip = side * hull, side * (hull + span)
        outline = ((root, low), (tip, low + 0.25), (tip, high - 1.5), (root, high))
        panel(flap, [(x, y, 0.045) for x, y in outline], 0.10, m["white"])
        panel(flap, [(x, y, -0.055) for x, y in outline], 0.10, m["carbon"])
        tube(flap, (root, low, 0), (root, high, 0), 0.14, m["graphite"], 14)
        north("Flap_%d" % index, (root, (low + high) / 2, 0), flap)
    export(out / "gannet.glb")
    return out / "gannet.glb"


# ---------------------------------------------------------------- hovercraft «lontra»

def outline(half_w, half_l, y, taper=0.22, count=48):
    """Contorno arredondado no plano horizontal, um pouco mais estreito à proa (+z)."""
    ring_ = []
    for i in range(count):
        t = 2 * math.pi * i / count
        c, s = math.sin(t), math.cos(t)
        x = half_w * math.copysign(abs(c) ** 0.5, c)
        z = half_l * math.copysign(abs(s) ** 0.5, s)
        ring_.append(Vector((x * (1.0 - taper * max(z / half_l, 0.0) ** 3), y, z)))
    return ring_


def lontra(out):
    reset()
    m = paints()
    hull = Part()
    loft(hull, [outline(1.38, 2.70, 0.0), outline(1.46, 2.82, 0.22), outline(1.42, 2.78, 0.40)], m["teal"])
    loft(hull, [outline(1.43, 2.79, 0.40), outline(1.43, 2.79, 0.48)], m["amber"])
    loft(hull, [outline(1.28, 2.62, 0.48), outline(1.22, 2.55, 0.54)], m["graphite"])
    # Cabina: casco branco, faixa de vidro e tejadilho.
    for half_w, half_l, low, high, mat in ((0.92, 1.10, 0.52, 0.98, m["white"]), (0.90, 1.06, 0.98, 1.50, m["glass"]),
                                           (0.82, 0.96, 1.50, 1.66, m["white"])):
        rings = [[p + Vector((0, 0, 0.55)) for p in outline(half_w * k, half_l * k, y, 0.3, 32)]
                 for y, k in ((low, 1.0), (high, 0.93 if mat != m["white"] else 0.98))]
        loft(hull, rings, mat)
    for x in (-0.82, 0.82):
        for z in (-0.32, 0.55, 1.35):
            tube(hull, (x * 0.99, 0.95, z), (x * 0.9, 1.52, z), 0.035, m["white"], 8)
    # Condutas das duas ventoinhas, apoios e lemes.
    for x in (-0.72, 0.72):
        duct = [(0.66, -0.24), (0.76, -0.14), (0.76, 0.16), (0.68, 0.26), (0.64, 0.10), (0.62, -0.14), (0.66, -0.24)]
        lathe(hull, duct, m["white"], 40, move((x, 1.34, -2.05)) @ rot(X, 90))
        lathe(hull, [(0.762, -0.02), (0.775, 0.02), (0.762, 0.06)], m["amber"], 40, move((x, 1.34, -2.05)) @ rot(X, 90))
        strut(hull, (x * 0.8, 0.52, -1.85), (x, 0.62, -2.05), 0.34, 0.08, m["graphite"])
        for angle in (-30, 90, 210):
            end = Vector((x + 0.66 * math.cos(math.radians(angle)), 1.34 + 0.66 * math.sin(math.radians(angle)), -1.93))
            tube(hull, (x, 1.34, -1.93), end, 0.028, m["graphite"], 8)
        box(hull, (0.05, 1.20, 0.34), (x, 1.34, -2.62), m["teal"], 0.02)
        tube(hull, (x, 0.54, -2.55), (x, 0.80, -2.62), 0.035, m["graphite"], 8)
    for x, mat in ((-1.30, m["red"]), (1.30, m["green"])):
        ball(hull, (x, 0.60, 0.9), 0.07, mat)
    for x in (-0.8, 0.8):
        ball(hull, (x, 0.56, 2.35), 0.065, m["lamp"])
    ball(hull, (0.0, 1.70, 0.2), 0.05, m["strobe"])
    tube(hull, (0.0, 1.64, -0.3), (0.0, 2.35, -0.45), 0.018, m["alu"], 6)
    textured_uv(node("Chassis", (0, 0, 0), hull, sharp=38), 1.2)

    # A saia pende do bordo; a cena encolhe-a ou enche-a a partir de y = 0.
    skirt = Part()
    loft(skirt, [outline(1.36, 2.68, 0.02), outline(1.56, 2.92, -0.10), outline(1.55, 2.91, -0.22),
                 outline(1.34, 2.66, -0.34)], m["rubber"])
    for k in (-0.09, -0.23):
        sweep(skirt, outline(1.565, 2.93, k), 0.018, m["graphite"], 6, closed=True)
    node("Skirt", (0, 0, 0), skirt, sharp=60)

    for index, x in enumerate((-0.72, 0.72)):
        fan = Part()
        spin = Part()
        blade_set(spin, 0.60, 5, ((0.18, 0.20, 38), (0.42, 0.26, 30), (0.70, 0.25, 23), (0.93, 0.22, 18), (1.0, 0.15, 18)),
                  (m["carbon"], m["amber"]), index == 0, 1.0)
        lathe(spin, [(0, -0.05), (0.13, -0.05), (0.13, 0.05), (0.07, 0.14), (0, 0.16)], m["graphite"], 24)
        fan.merge(spin, move((x, 1.34, -2.05)) @ rot(X, -90))
        node("Fan_%d" % index, (x, 1.34, -2.05), fan)
    export(out / "lontra.glb")
    return out / "lontra.glb"


# ---------------------------------------------------------------- principal

MODELS = {"mula": mula, "quad": quad, "garca": garca, "dirigivel": dirigivel, "gannet": gannet, "lontra": lontra}


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    out, wanted = Path(args[0]), args[1:] or list(MODELS)
    out.mkdir(parents=True, exist_ok=True)
    made = [MODELS[name](out) for name in wanted]
    for path in made:
        report(path)


if __name__ == "__main__":
    main()
