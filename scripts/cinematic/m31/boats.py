"""Duas embarcações originais em GLB: roaz (semirrígida de salvamento) e garajau (veleiro pequeno).

    blender --factory-startup --disable-autoexec --background --python-exit-code 1 \
        --python boats.py -- <pasta_saida> [roaz garajau]

Proveniência: geometria, materiais e texturas gerados integralmente por este guião, sem modelos ou
marcas de terceiros. Não reproduzem produtos reais. Usa os auxiliares de ../m28 sem os alterar.

Eixos como em vehicles.py: x = bombordo, y = cima, z = proa, em metros. A origem está na linha de
água, a meio do comprimento do casco. Todos os nós são irmãos na raiz e têm rotação nula em repouso.
"""
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m28"))

import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402
import numpy as np  # noqa: E402

from vehicles import (X, Y, Z, Part, box, coil, disc, encode_normal, export, image, lathe, loft,  # noqa: E402
                      material, move, node, panel, report, reset, ring, rot, sweep, textured_uv, tube)
from vehicles28 import ball, paints, skin, spline  # noqa: E402


# ---------------------------------------------------------------- materiais

def noise(size, seed, cells):
    """Ruído de valor repetível, em [0, 1]."""
    rng = np.random.default_rng(seed)
    grid = rng.random((cells, cells))
    at = np.arange(size) * cells / size
    i = at.astype(int)
    f = at - i
    f = f * f * (3 - 2 * f)
    j = (i + 1) % cells
    rows = grid[i] * (1 - f)[:, None] + grid[j] * f[:, None]
    return rows[:, i] * (1 - f)[None, :] + rows[:, j] * f[None, :]


def worn(name, color, rough, spread=0.14, seed=5, metal=0.0, grain=0.0):
    """Material com desgaste na rugosidade e, se pedido, grão no mapa de normais."""
    found = bpy.data.materials.get(name)
    if found:
        return found
    normal = None
    if grain:
        height = noise(256, seed + 1, 96)
        nx = -(np.roll(height, -1, 1) - np.roll(height, 1, 1))
        ny = -(np.roll(height, -1, 0) - np.roll(height, 1, 0))
        normal = image(name + "_grain", encode_normal(nx, ny).astype(np.float32))
    m = material(name, color, metal, rough, normal, grain or 1.0)
    value = rough + spread * (0.65 * noise(256, seed, 7) + 0.35 * noise(256, seed + 2, 41) - 0.5)
    pixels = np.stack([value, value, np.full_like(value, metal)], axis=-1)
    tree = m.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = image(name + "_wear", np.clip(pixels, 0, 1).astype(np.float32))
    split = tree.nodes.new("ShaderNodeSeparateColor")
    tree.links.new(tex.outputs["Color"], split.inputs["Color"])
    tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
    return m


def glazing(name, color, alpha):
    found = bpy.data.materials.get(name)
    if found:
        return found
    m = material(name, color, 0.0, 0.06)
    shader = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Alpha"].default_value = alpha
    m.surface_render_method = "BLENDED"
    return m


def palette():
    fleet = paints()
    m = {k: fleet[k] for k in ("plain", "amber", "graphite", "alu", "steel", "dark", "rubber", "lens", "lamp",
                               "tail", "red", "green", "strobe", "carbon")}
    m.update({
        "tube": worn("tube_orange", (0.83, 0.115, 0.008), 0.56, 0.22, 11, grain=0.25),
        "tube_seam": worn("tube_seam", (0.50, 0.062, 0.006), 0.66, 0.12, 13),
        "chafe": worn("chafe_grey", (0.035, 0.038, 0.043), 0.74, 0.18, 17, grain=0.4),
        "reflect": material("reflective_tape", (0.62, 0.65, 0.66), 0.35, 0.24),
        "gelcoat": worn("gelcoat_white", (0.72, 0.72, 0.69), 0.26, 0.18, 19),
        "hullgrey": worn("hull_grey", (0.19, 0.21, 0.23), 0.34, 0.20, 23),
        "bottom": worn("antifoul_dark", (0.020, 0.032, 0.045), 0.62, 0.22, 29),
        "nonskid": worn("deck_nonskid", (0.135, 0.150, 0.162), 0.80, 0.10, 31, grain=0.8),
        "vinyl": worn("seat_vinyl", (0.022, 0.024, 0.028), 0.46, 0.20, 37, grain=0.3),
        "rope": material("rope_white", (0.55, 0.55, 0.50), 0.0, 0.85),
        "line": material("rope_dark", (0.03, 0.05, 0.09), 0.0, 0.85),
        "throw": material("throw_bag", (0.62, 0.02, 0.012), 0.0, 0.7),
        "screen": material("screen_glass", (0.004, 0.012, 0.018), 0.2, 0.08, emit=(0.004, 0.030, 0.042)),
        "chart": material("screen_chart", (0.02, 0.25, 0.22), 0.0, 0.3, emit=(0.03, 0.55, 0.45)),
        "route": material("screen_route", (0.45, 0.22, 0.01), 0.0, 0.3, emit=(0.90, 0.45, 0.02)),
        "screen_clear": glazing("windscreen", (0.10, 0.17, 0.20), 0.30),
        "window": glazing("cabin_window", (0.040, 0.085, 0.110), 0.24),
        "navy": worn("hull_navy", (0.007, 0.052, 0.098), 0.20, 0.20, 41),
        "antifoul": worn("antifoul_red", (0.115, 0.018, 0.012), 0.70, 0.22, 43),
        "boot": material("boot_stripe", (0.74, 0.74, 0.70), 0.0, 0.3),
        "teak": worn("teak", (0.230, 0.105, 0.035), 0.62, 0.24, 47, grain=0.35),
        "teak_dark": worn("teak_dark", (0.150, 0.062, 0.020), 0.55, 0.20, 53, grain=0.3),
        "caulk": material("caulk", (0.012, 0.011, 0.010), 0.0, 0.8),
        "cushion": material("cabin_cushion", (0.70, 0.27, 0.035), 0.0, 0.9),
        "sail": worn("sail_cloth", (0.77, 0.75, 0.68), 0.60, 0.20, 59, grain=0.15),
        "sail_seam": material("sail_seam", (0.50, 0.48, 0.42), 0.0, 0.66),
        "sail_patch": material("sail_patch", (0.62, 0.60, 0.53), 0.0, 0.62),
        "uv_strip": material("sail_uv_strip", (0.009, 0.060, 0.105), 0.0, 0.8),
        "spar": worn("spar_alu", (0.50, 0.52, 0.55), 0.36, 0.20, 61, metal=0.9),
        "lead": worn("keel_lead", (0.055, 0.060, 0.068), 0.55, 0.25, 67, metal=0.5),
    })
    return m


# ---------------------------------------------------------------- auxiliares

def pitched(z, length, height):
    """Referencial pousado numa superfície de altura `height(z)`, inclinado entre as duas pontas."""
    a, b = height(z - length / 2), height(z + length / 2)
    return move((0, (a + b) / 2, z)) @ rot(X, -math.degrees(math.atan2(b - a, length)))


def finish(name, origin, part, sharp=38, tile=1.6):
    item = node(name, origin, part, sharp)
    textured_uv(item, tile)
    return item


def mirrored_x(part, build):
    """Constrói o lado de bombordo (+x) e a sua imagem a estibordo."""
    side = Part()
    build(side)
    part.merge(side)
    part.merge(side.mirrored())


def cleat(part, at, mat, turn=None, size=1.0):
    m = move(at) @ (turn if turn is not None else Matrix.Identity(4))
    piece = Part()
    for z in (-0.045, 0.045):
        tube(piece, (0, -0.005, z), (0, 0.045, z), 0.014, mat, 10)
    sweep(piece, [(0, 0.043, -0.115), (0, 0.055, -0.06), (0, 0.055, 0.06), (0, 0.043, 0.115)], 0.015, mat, 10)
    box(piece, (0.055, 0.012, 0.15), (0, 0.002, 0), mat, 0.005)
    part.merge(piece, m @ Matrix.Scale(size, 4))


def bolts(part, points, axis, mat, radius=0.009):
    for p in points:
        disc(part, p, axis, radius, 0.008, mat, 8, 0.002)


def fair(part, sections, mat, count=24, matrix=None, pick=None):
    """Corpo carenado por secções horizontais (y, z_centro, semi_x, semi_z, expoente)."""
    rings = []
    for y, z, a, b, power in sections:
        ring_ = []
        for i in range(count):
            t = 2 * math.pi * (i + 0.5) / count
            s, c = math.sin(t), math.cos(t)
            ring_.append(Vector((a * math.copysign(abs(s) ** (2 / power), s), y,
                                 z + b * math.copysign(abs(c) ** (2 / power), c))))
        rings.append(ring_)
    if pick is None:
        loft(part, rings, mat, matrix=matrix)
        return
    local = Part()
    skin(local, rings, pick, mat)
    part.merge(local, matrix)


def plate(part, outline, x, thick, mat):
    """Chapa vertical num plano x, a partir de um contorno (z, y)."""
    panel(part, [(x, y, z) for z, y in outline], thick, mat)


# ================================================================ roaz

TUBE_X, TUBE_Y, TUBE_R = 1.175, 0.42, 0.275
BOW_START, BOW_END = 0.8, 3.945


def tube_path():
    """Eixo do flutuador de bombordo, da popa à proa: (ponto, raio)."""
    path = [(Vector((TUBE_X, TUBE_Y, -4.20)), 0.130), (Vector((TUBE_X, TUBE_Y, -4.17)), 0.145),
            (Vector((TUBE_X, TUBE_Y, -3.72)), TUBE_R)]
    path += [(Vector((TUBE_X, TUBE_Y, z)), TUBE_R) for z in np.linspace(-3.2, BOW_START, 9).tolist()]
    for i in range(1, 25):
        a = math.pi / 2 * i / 24
        t = math.sin(a) ** (2 / 2.2)
        x = TUBE_X * max(math.cos(a), 0.0) ** (2 / 2.2)
        path.append((Vector((x if i < 24 else 0.0, TUBE_Y + 0.17 * t * t, BOW_START + (BOW_END - BOW_START) * t)),
                     TUBE_R - 0.02 * t))
    return path


class Arc:
    """Percurso completo dos flutuadores (bombordo, proa, estibordo) parametrizado por comprimento."""

    def __init__(self):
        half = tube_path()
        other = [(Vector((-p.x, p.y, p.z)), r) for p, r in reversed(half[:-1])]
        self.points = half + other
        self.length = [0.0]
        for (a, _), (b, _) in zip(self.points, self.points[1:]):
            self.length.append(self.length[-1] + (b - a).length)
        self.total = self.length[-1]

    def at(self, s):
        """Ponto, raio, tangente, direção para fora e para cima na abcissa `s`."""
        s = min(max(s, 0.0), self.total)
        k = 0
        while k < len(self.points) - 2 and self.length[k + 1] < s:
            k += 1
        (a, ra), (b, rb) = self.points[k], self.points[k + 1]
        t = (s - self.length[k]) / (self.length[k + 1] - self.length[k])
        step = 0.06
        before, after = self._raw(s - step), self._raw(s + step)
        tangent = (after - before).normalized()
        up = (Y - tangent * tangent.dot(Y)).normalized()
        out = up.cross(tangent).normalized()
        return a.lerp(b, t), ra + (rb - ra) * t, tangent, out, up

    def _raw(self, s):
        s = min(max(s, 0.0), self.total)
        k = 0
        while k < len(self.points) - 2 and self.length[k + 1] < s:
            k += 1
        a, b = self.points[k][0], self.points[k + 1][0]
        return a.lerp(b, (s - self.length[k]) / (self.length[k + 1] - self.length[k]))

    def surface(self, s, angle, lift=0.0):
        p, r, _, out, up = self.at(s)
        a = math.radians(angle)
        return p + (out * math.cos(a) + up * math.sin(a)) * (r + lift)


def roaz_tubes(part, m):
    arc = Arc()
    half = arc.total / 2
    seams = [0.50, 1.95, 3.40, 4.85, 6.20, 7.55]
    seams += [arc.total - s for s in seams]
    stations = {round(float(s), 4) for s in np.linspace(0, arc.total, 150)}
    stations |= {round(arc.length[k], 4) for k in (1, 2)} | {round(arc.total - arc.length[k], 4) for k in (1, 2)}
    stations = sorted(s for s in stations if all(abs(s - q) > 0.05 for q in seams))
    for q in seams:
        stations += [q - 0.030, q - 0.028, q + 0.028, q + 0.030]
    stations.sort()
    sides = 36
    rings = []
    for s in stations:
        raised = 0.0045 if any(abs(s - q) < 0.029 for q in seams) else 0.0
        rings.append([arc.surface(s, 360 * i / sides, raised) for i in range(sides)])

    def pick(k, i, c):
        mid = (stations[k] + stations[k + 1]) / 2
        angle = (360 * (i + 0.5) / sides) % 360
        if mid < arc.length[1] + 0.02 or mid > arc.total - arc.length[1] - 0.02:
            return m["chafe"]
        if 215 < angle < 320:
            return m["chafe"]
        if 20 < angle < 30:
            return m["reflect"]
        if any(abs(mid - q) < 0.029 for q in seams):
            return m["tube_seam"]
        return m["tube"]

    skin(part, rings, pick, m["tube"])
    # Tampas dos cones e válvulas.
    for s, way in ((0.0, -1), (arc.total, 1)):
        p, r, tangent, _, _ = arc.at(s)
        disc(part, p + tangent * 0.008 * way, tangent, r * 0.82, 0.03, m["rubber"], 28, 0.008)
    for s in (0.85, half - 1.55, half + 1.55, arc.total - 0.85):
        _, _, _, out, up = arc.at(s)
        a = math.radians(115)
        axis = out * math.cos(a) + up * math.sin(a)
        disc(part, arc.surface(s, 115, 0.006), axis, 0.045, 0.02, m["graphite"], 16, 0.004)
        disc(part, arc.surface(s, 115, 0.018), axis, 0.022, 0.012, m["dark"], 12, 0.002)
    # Verdugo principal, com juntas, e reforço superior da proa.
    strake = [arc.surface(s, -12, 0.012) for s in np.linspace(0.55, arc.total - 0.55, 130).tolist()]
    sweep(part, strake, 0.036, m["rubber"], 10)
    for s in np.linspace(1.2, arc.total - 1.2, 14).tolist():
        p = arc.surface(s, -12, 0.012)
        _, _, tangent, _, _ = arc.at(s)
        disc(part, p, tangent, 0.040, 0.018, m["chafe"], 14, 0.003)
    bow = [arc.surface(s, 4, 0.004) for s in np.linspace(half - 0.75, half + 0.75, 30).tolist()]
    sweep(part, bow, 0.022, m["chafe"], 8)

    # Cabo de salvamento: argolas coladas ao flutuador e cabo com seio entre elas.
    marks = np.linspace(1.0, arc.total - 1.0, 19).tolist()
    for s in marks:
        _, _, tangent, out, up = arc.at(s)
        a = math.radians(48)
        normal = out * math.cos(a) + up * math.sin(a)
        turn = Matrix((tangent.cross(normal).normalized(), normal, tangent)).transposed().to_4x4()
        box(part, (0.11, 0.016, 0.15), arc.surface(s, 48, 0.005), m["chafe"], 0.006, turn)
        ring(part, arc.surface(s, 48, 0.028), tangent, 0.022, 0.0065, m["steel"], 14, 6)
    path = []
    for a, b in zip(marks, marks[1:]):
        for i in range(8):
            u = i / 8
            path.append(arc.surface(a + (b - a) * u, 48 - 17 * math.sin(math.pi * u), 0.030))
    path.append(arc.surface(marks[-1], 48, 0.030))
    sweep(part, path, 0.0125, m["rope"], 6)
    # Pegas interiores de tecido.
    for s in (2.2, 3.5, 4.8, 6.1):
        for q in (s, arc.total - s):
            handle = [arc.surface(q - 0.14, 122, 0.004), arc.surface(q - 0.08, 122, 0.045),
                      arc.surface(q + 0.08, 122, 0.045), arc.surface(q + 0.14, 122, 0.004)]
            sweep(part, handle, 0.016, m["chafe"], 8)
            for end in (-0.14, 0.14):
                _, _, tangent, out, up = arc.at(q + end)
                a = math.radians(122)
                disc(part, arc.surface(q + end, 122, 0.003), out * math.cos(a) + up * math.sin(a), 0.045, 0.012,
                     m["tube_seam"], 16, 0.003)


def tube_x(z):
    if z <= BOW_START:
        return TUBE_X
    t = min((z - BOW_START) / (BOW_END - BOW_START), 1.0)
    a = math.asin(min(t ** 1.1, 1.0))
    return TUBE_X * max(math.cos(a), 0.0) ** (2 / 2.2)


#       z,     quilha, quina,  convés
LINES = ((-3.45, -0.450, -0.075, 0.150), (-2.00, -0.450, -0.065, 0.150), (0.00, -0.450, -0.055, 0.150),
         (1.20, -0.430, -0.005, 0.150), (2.20, -0.340, 0.085, 0.155), (2.90, -0.175, 0.185, 0.250),
         (3.40, 0.060, 0.285, 0.350), (3.75, 0.330, 0.430, 0.480), (3.88, 0.470, 0.510, 0.555))


def hull_line(z):
    """Quilha, meia boca e altura da quina, bordo e convés na estação `z`."""
    keel, chine, deck = spline(LINES, z)
    gunwale = max(min(TUBE_X - 0.055, tube_x(z) - 0.060), 0.030)
    t = min(max((z - BOW_START) / (BOW_END - BOW_START), 0.0), 1.0)
    top = TUBE_Y + 0.17 * t * t + 0.020
    return keel, gunwale * 0.885, chine, gunwale, top, deck


def hull_stations():
    return [-3.45, -3.0, -2.4, -1.8, -1.2, -0.6, 0.0, 0.5, 0.9, 1.3, 1.7, 2.0, 2.3, 2.55, 2.8, 3.0, 3.2, 3.4, 3.55,
            3.68, 3.78, 3.85]


def roaz_hull(part, m):
    rings = []
    for z in hull_stations():
        keel, cx, cy, gx, top, deck = hull_line(z)
        flat = min(0.050, gx * 0.1)
        inner = max(gx - 0.085, gx * 0.6)
        side = [(0.0, keel), (cx, cy), (cx + flat, cy + 0.006), (gx, top), (inner, top), (inner - min(0.03, inner * 0.1), deck),
                (0.0, deck)]
        rings.append([Vector((x, y, z)) for x, y in side] + [Vector((-x, y, z)) for x, y in reversed(side[1:-1])])
    paint = (m["bottom"], m["chafe"], m["hullgrey"], m["hullgrey"], m["gelcoat"], m["nonskid"])
    skin(part, rings, lambda k, i, c: paint[i if i < 6 else 11 - i], m["gelcoat"])

    # Longarinas do fundo (duas por bordo) e friso de quilha.
    def bottom_point(z, share):
        keel, cx, cy, *_ = hull_line(z)
        a, b = Vector((0, keel, z)), Vector((cx, cy, z))
        along = (b - a).normalized()
        return a.lerp(b, share), along, Vector((along.y, -along.x, 0))

    def strakes(side):
        for share, end in ((0.36, 3.10), (0.68, 2.55)):
            rows = []
            for z in np.linspace(-3.44, end, 34).tolist():
                p, along, normal = bottom_point(z, share)
                fade = min(1.0, (end - z) / 0.7)
                w, h = 0.040 * (0.25 + 0.75 * fade), 0.030 * fade + 0.003
                rows.append([p - along * w - normal * 0.006, p - along * w * 0.55 + normal * h,
                             p + along * w * 0.75 + normal * h * 0.85, p + along * w - normal * 0.006])
            loft(side, rows, m["hullgrey"])

    mirrored_x(part, strakes)
    keel = [(0, hull_line(z)[0] - 0.004, z) for z in np.linspace(-3.44, 3.83, 46).tolist()]
    sweep(part, keel, 0.022, m["steel"], 10)
    stem = [keel[-1], (0, 0.56, 3.90), (0, 0.66, 3.945)]
    sweep(part, stem, 0.022, m["steel"], 10)
    ring(part, (0, 0.30, 3.74), X, 0.050, 0.014, m["steel"], 20, 8)
    tube(part, (0, 0.33, 3.66), (0, 0.305, 3.73), 0.018, m["steel"], 10)
    # Painel de popa, bujões, flapes e poleia de drenagem.
    box(part, (1.82, 0.30, 0.10), (0, 0.270, -3.405), m["gelcoat"], 0.025)
    box(part, (1.86, 0.035, 0.125), (0, 0.432, -3.405), m["graphite"], 0.012)
    for sx in (-1, 1):
        disc(part, (sx * 0.74, 0.19, -3.452), Z, 0.055, 0.016, m["steel"], 20, 0.003)
        disc(part, (sx * 0.74, 0.19, -3.462), Z, 0.036, 0.010, m["dark"], 16, 0.002)
        keel_y, cx, cy, *_ = hull_line(-3.45)
        slope = math.degrees(math.atan2(cy - keel_y, cx))
        x = sx * 0.66
        y = keel_y + (cy - keel_y) * 0.66 / cx
        turn = rot(Z, sx * slope)
        box(part, (0.34, 0.016, 0.17), (x, y - 0.004, -3.52), m["steel"], 0.005, turn)
        tube(part, (x, y + 0.01, -3.54), (x, y + 0.20, -3.455), 0.016, m["alu"], 10)
        tube(part, (x, y + 0.10, -3.50), (x, y + 0.20, -3.455), 0.024, m["graphite"], 10)


def roaz_deck(part, m):
    deck = 0.150
    # Tampas de porão com juntas, dobradiças e fechos.
    stations = hull_stations()
    heights = [hull_line(q)[5] for q in stations]
    for z, width, length in ((2.55, 0.62, 0.55), (-2.35, 0.86, 0.55), (1.0, 1.30, 0.04)):
        lid, y = Part(), 0.0
        box(lid, (width, 0.018, length), (0, y + 0.006, z - z), m["hullgrey"], 0.005)
        if length > 0.2:
            box(lid, (width - 0.08, 0.012, length - 0.08), (0, y + 0.018, 0), m["nonskid"], 0.004)
            for sx in (-1, 1):
                tube(lid, (sx * width * 0.34, y + 0.022, length / 2 - 0.02),
                     (sx * width * 0.18, y + 0.022, length / 2 - 0.02), 0.011, m["steel"], 8)
                disc(lid, (sx * width * 0.3, y + 0.022, 0.07 - length / 2), Y, 0.028, 0.012, m["steel"], 14, 0.002)
        part.merge(lid, pitched(z, length, lambda q: float(np.interp(q, stations, heights))))
    # Abita de reboque à proa e cabeços.
    y = hull_line(3.05)[5]
    lathe(part, [(0, -0.01), (0.075, -0.01), (0.075, 0.02), (0.042, 0.035), (0.042, 0.30), (0.062, 0.32),
                 (0.062, 0.345), (0, 0.35)], m["steel"], 20, move((0, y, 3.05)))
    tube(part, (-0.12, y + 0.23, 3.05), (0.12, y + 0.23, 3.05), 0.018, m["steel"], 10)
    for k in range(5):
        ring(part, (0, y + 0.07 + 0.028 * k, 3.05), Y, 0.055, 0.014, m["line"], 20, 6)
    for sx in (-1, 1):
        cleat(part, (sx * 0.74, deck + 0.004, -3.18), m["steel"])
    # Maca de salvamento presa no convés de proa.
    frame_y = deck + 0.11
    half = 0.25
    outline = [(-half, frame_y, 1.22), (half, frame_y, 1.22), (half, frame_y, 2.12), (half * 0.6, frame_y, 2.30),
               (-half * 0.6, frame_y, 2.30), (-half, frame_y, 2.12)]
    sweep(part, outline, 0.022, m["amber"], 10, closed=True)
    sweep(part, [(p[0] * 0.88, deck + 0.028, p[2] - (0.02 if p[2] > 2 else -0.02)) for p in outline], 0.016,
          m["amber"], 8, closed=True)
    for p in outline:
        tube(part, p, (p[0] * 0.88, deck + 0.028, p[2]), 0.012, m["amber"], 8)
    box(part, (0.40, 0.035, 0.90), (0, deck + 0.055, 1.70), m["vinyl"], 0.012)
    box(part, (0.24, 0.05, 0.16), (0, deck + 0.085, 2.06), m["amber"], 0.02)
    for z in (1.38, 1.70, 2.00):
        box(part, (0.52, 0.012, 0.055), (0, deck + 0.080, z), m["line"], 0.003)
        box(part, (0.055, 0.020, 0.075), (0.12, deck + 0.090, z), m["steel"], 0.004)
    # Vara com gancho junto ao bordo de estibordo e saco de retenida.
    tube(part, (-0.82, deck + 0.05, -1.95), (-0.82, deck + 0.05, 0.85), 0.018, m["alu"], 10)
    sweep(part, [(-0.82, deck + 0.05, 0.85), (-0.82, deck + 0.05, 0.98), (-0.74, deck + 0.05, 1.00),
                 (-0.735, deck + 0.05, 0.93)], 0.014, m["graphite"], 8)
    for z in (-1.4, 0.3):
        box(part, (0.07, 0.07, 0.04), (-0.82, deck + 0.035, z), m["graphite"], 0.012)
    lathe(part, [(0, 0), (0.085, 0.0), (0.095, 0.05), (0.09, 0.26), (0.05, 0.30), (0, 0.31)], m["throw"], 20,
          move((0.78, deck, 0.95)))
    ring(part, (0.78, deck + 0.29, 0.95), Y, 0.035, 0.010, m["line"], 16, 6)
    # Baús de popa.
    for sx in (-1, 1):
        box(part, (0.36, 0.30, 0.34), (sx * 0.34, deck + 0.145, -3.12), m["gelcoat"], 0.04)
        box(part, (0.38, 0.045, 0.36), (sx * 0.34, deck + 0.305, -3.12), m["graphite"], 0.015)
        for dx in (-0.09, 0.09):
            box(part, (0.04, 0.07, 0.014), (sx * 0.34 + dx, deck + 0.26, -2.945), m["steel"], 0.004)


def octagon(y, back, front, half, cut):
    return [Vector(p) for p in ((half - cut, y, front), (half, y, front - cut), (half, y, back + cut), (half - cut, y, back),
                                (-half + cut, y, back), (-half, y, back + cut), (-half, y, front - cut),
                                (-half + cut, y, front))]


def roaz_console(part, m):
    levels = ((0.14, -0.20, 0.74, 0.445, 0.09), (0.21, -0.19, 0.73, 0.430, 0.09), (0.72, -0.19, 0.66, 0.420, 0.09),
              (0.86, -0.17, 0.62, 0.415, 0.09), (1.14, 0.09, 0.50, 0.400, 0.07), (1.17, 0.13, 0.46, 0.375, 0.05))
    rings = [octagon(*level) for level in levels]

    def pick(k, i, c):
        if k == 0:
            return m["graphite"]
        if k == 3 and i in (2, 3, 4):
            return m["graphite"]
        return m["gelcoat"]

    skin(part, rings, pick, m["gelcoat"])
    # Painel inclinado: u para os lados, v a subir, n para fora.
    low, high = Vector((0, 0.86, -0.17)), Vector((0, 1.14, 0.09))
    v = (high - low).normalized()
    n = Vector((0, v.z, -v.y))
    centre = (low + high) / 2
    turn = Matrix((-X, v, n)).transposed().to_4x4()

    def on(u, w, h=0.0):
        return centre + X * u + v * w + n * h

    for u in (-0.165, 0.165):
        box(part, (0.29, 0.20, 0.030), on(u, 0.055, 0.010), m["dark"], 0.010, turn)
        box(part, (0.255, 0.165, 0.008), on(u, 0.055, 0.027), m["screen"], 0.002, turn)
    # Carta no ecrã de bombordo e radar no de estibordo.
    coast = [on(0.06, 0.00, 0.033), on(0.10, 0.06, 0.033), on(0.15, 0.04, 0.033), on(0.19, 0.11, 0.033),
             on(0.27, 0.09, 0.033)]
    sweep(part, coast, 0.0035, m["chart"], 4)
    sweep(part, [on(0.08, 0.11, 0.033), on(0.14, 0.085, 0.033), on(0.22, 0.02, 0.033)], 0.0035, m["route"], 4)
    for radius in (0.030, 0.065):
        ring(part, on(-0.165, 0.055, 0.031), n, radius, 0.0022, m["chart"], 32, 4)
    tube(part, on(-0.165, 0.055, 0.033), on(-0.215, 0.105, 0.033), 0.0025, m["route"], 4)
    for u in (-0.25, -0.17, -0.09, 0.09, 0.17, 0.25):
        disc(part, on(u, -0.085, 0.008), n, 0.020, 0.018, m["alu"], 14, 0.003)
    for u in (-0.33, 0.33):
        bolts(part, [on(u, -0.14, 0.001), on(u, 0.14, 0.001)], n, m["steel"])
    # Coluna e roda do leme.
    axis = Vector((0, 0.45, -0.89)).normalized()
    hub = Vector((0, 0.905, -0.315))
    tube(part, hub - axis * 0.22, hub - axis * 0.02, 0.034, m["graphite"], 14)
    disc(part, hub, axis, 0.052, 0.045, m["alu"], 20, 0.008)
    ring(part, hub + axis * 0.012, axis, 0.185, 0.019, m["vinyl"], 48, 10)
    across = X
    other = axis.cross(across).normalized()
    for angle in (90, 210, 330):
        a = math.radians(angle)
        tube(part, hub, hub + axis * 0.012 + (across * math.cos(a) + other * math.sin(a)) * 0.180, 0.012, m["alu"], 8)
    # Comandos dos dois motores, a estibordo.
    box(part, (0.085, 0.14, 0.20), (-0.455, 0.90, -0.04), m["graphite"], 0.025)
    for dz, lean in ((-0.035, -0.07), (0.035, -0.03)):
        tube(part, (-0.485, 0.93, dz - 0.03), (-0.49, 1.11, dz - 0.03 + lean), 0.012, m["alu"], 8)
        ball(part, (-0.49, 1.115, dz - 0.03 + lean), 0.024, m["dark"], 12, 8)
    # Rádio portátil com cabo em espiral, a bombordo.
    box(part, (0.035, 0.15, 0.08), (0.432, 0.86, -0.04), m["graphite"], 0.012)
    box(part, (0.030, 0.11, 0.06), (0.462, 0.87, -0.04), m["dark"], 0.012)
    coil(part, (0.462, 0.815, -0.04), (0.445, 0.62, 0.02), 0.016, 0.004, 14, m["dark"], 5, 8)
    # Extintor e porta de acesso.
    lathe(part, [(0, 0.20), (0.062, 0.21), (0.062, 0.50), (0.030, 0.54), (0.018, 0.56), (0, 0.56)], m["throw"], 20,
          move((0.485, 0, 0.30)))
    box(part, (0.035, 0.05, 0.05), (0.485, 0.575, 0.30), m["dark"], 0.008)
    for y in (0.28, 0.44):
        ring(part, (0.485, y, 0.30), Y, 0.066, 0.007, m["steel"], 20, 6)
    box(part, (0.012, 0.44, 0.40), (-0.424, 0.45, 0.30), m["hullgrey"], 0.004)
    disc(part, (-0.434, 0.45, 0.14), X, 0.022, 0.014, m["steel"], 14, 0.003)
    # Banco encostado à frente da consola.
    box(part, (0.70, 0.30, 0.24), (0, 0.295, 0.84), m["gelcoat"], 0.04)
    box(part, (0.72, 0.09, 0.27), (0, 0.485, 0.845), m["vinyl"], 0.035)
    box(part, (0.60, 0.22, 0.07), (0, 0.80, 0.685), m["vinyl"], 0.028, rot(X, -7))
    # Para-brisas curvo e a sua moldura.
    top, base = [], []
    for i in range(17):
        a = -1.0 + 2.0 * i / 16
        base.append(Vector((0.375 * a, 1.165, 0.455 - 0.15 * a * a)))
        top.append(Vector((0.335 * a, 1.53 - 0.07 * a ** 4, 0.345 - 0.16 * a * a)))
    rows = []
    for a, b in zip(base, top):
        rows.append([a + Vector((0, 0, -0.004)), a + Vector((0, 0, 0.004)), b + Vector((0, 0, 0.004)),
                     b + Vector((0, 0, -0.004))])
    loft(part, rows, m["screen_clear"])
    sweep(part, base + list(reversed(top)), 0.012, m["graphite"], 8, closed=True)
    # Corrimão em volta da consola.
    mirrored_x(part, lambda side: sweep(side, [(0.37, 0.95, -0.03), (0.475, 1.06, -0.04), (0.475, 1.25, 0.12),
                                                (0.445, 1.27, 0.34), (0.355, 1.05, 0.49)], 0.019, m["steel"], 10, 0.10))
    # Agulha e farol de mão no topo.
    lathe(part, [(0, 1.16), (0.075, 1.16), (0.070, 1.20), (0, 1.20)], m["graphite"], 24, move((0.0, 0, 0.27)))
    lathe(part, [(0.060, 1.20), (0.050, 1.235), (0.028, 1.255), (0, 1.262)], m["screen_clear"], 24, move((0, 0, 0.27)))
    disc(part, (0, 1.212, 0.27), Y, 0.040, 0.010, m["route"], 20, 0.002)
    tube(part, (0, 1.19, 0.27), (0, 1.210, 0.27), 0.006, m["graphite"], 8)


def roaz_seat(part, m, x, z):
    """Banco de montar: pedestal, assento em sela, pega e apoios de pés."""
    fair(part, [(0.14, z, 0.135, 0.27, 6), (0.19, z, 0.115, 0.25, 6), (0.56, z - 0.01, 0.105, 0.245, 6)], m["gelcoat"],
         32, move((x, 0, 0)))
    rows = []
    for dz, w, h in ((-0.305, 0.105, 0.745), (-0.29, 0.135, 0.80), (-0.22, 0.140, 0.805), (-0.13, 0.132, 0.735),
                     (0.02, 0.122, 0.715), (0.16, 0.110, 0.73), (0.25, 0.085, 0.775), (0.275, 0.060, 0.755)):
        rows.append([Vector((x + a * w, b, z + dz)) for a, b in
                     ((-0.86, 0.555), (0.86, 0.555), (1.0, 0.63), (0.86, h - 0.025), (0.45, h), (-0.45, h),
                      (-0.86, h - 0.025), (-1.0, 0.63))])
    loft(part, rows, m["vinyl"])
    for side in (-1, 1):
        sweep(part, [(x + side * (a * 0.99 + 0.004), b, z + dz) for dz, a, b in
                     ((-0.27, 0.133, 0.63), (-0.13, 0.132, 0.63), (0.02, 0.122, 0.63), (0.16, 0.110, 0.63))], 0.004,
              m["amber"], 6)
        box(part, (0.055, 0.022, 0.30), (x + side * 0.15, 0.20, z + 0.02), m["graphite"], 0.008)
        for dz in (-0.09, 0.13):
            tube(part, (x + side * 0.09, 0.20, z + dz), (x + side * 0.15, 0.20, z + dz), 0.012, m["graphite"], 8)
    sweep(part, [(x - 0.095, 0.50, z + 0.235), (x - 0.095, 0.93, z + 0.30), (x + 0.095, 0.93, z + 0.30),
                 (x + 0.095, 0.50, z + 0.235)], 0.019, m["steel"], 10, 0.07)


def roaz_arch(part, m):
    def legs(side):
        sweep(side, [(0.855, 0.15, -3.02), (0.835, 1.35, -3.05), (0.74, 2.18, -2.98), (0.55, 2.27, -2.95)], 0.036,
              m["gelcoat"], 14, 0.20)
        sweep(side, [(0.855, 0.15, -2.42), (0.835, 1.20, -2.64), (0.772, 1.82, -2.93)], 0.030, m["gelcoat"], 12, 0.25)
        tube(side, (0.838, 0.90, -3.04), (0.842, 0.90, -2.578), 0.020, m["gelcoat"], 10)
        for z in (-3.02, -2.42):
            box(side, (0.11, 0.022, 0.13), (0.845, 0.158, z), m["steel"], 0.006)
            bolts(side, [(0.845 + dx, 0.172, z + dz) for dx in (-0.035, 0.035) for dz in (-0.045, 0.045)], Y, m["steel"])

    mirrored_x(part, legs)
    tube(part, (-0.55, 2.27, -2.95), (0.55, 2.27, -2.95), 0.036, m["gelcoat"], 14)
    tube(part, (-0.77, 1.82, -2.93), (0.77, 1.82, -2.93), 0.022, m["gelcoat"], 10)
    box(part, (1.36, 0.030, 0.40), (0, 2.315, -2.93), m["gelcoat"], 0.012)
    # Radar.
    lathe(part, [(0, 2.33), (0.24, 2.33), (0.30, 2.37), (0.31, 2.43), (0.28, 2.50), (0.17, 2.545), (0, 2.56)],
          m["plain"], 40, move((0, 0, -2.94)))
    ring(part, (0, 2.40, -2.94), Y, 0.309, 0.006, m["graphite"], 40, 6)
    # Luzes de navegação: vermelha a bombordo (+x), verde a estibordo.
    for sx, mat in ((1, m["red"]), (-1, m["green"])):
        box(part, (0.085, 0.085, 0.11), (sx * 0.60, 2.372, -2.80), m["graphite"], 0.022)
        box(part, (0.055, 0.055, 0.030), (sx * 0.61, 2.375, -2.737), mat, 0.012)
        # Pirilampos âmbar e antenas.
        lathe(part, [(0, 2.33), (0.058, 2.33), (0.058, 2.36), (0, 2.36)], m["graphite"], 20, move((sx * 0.46, 0, -3.04)))
        lathe(part, [(0.048, 2.36), (0.043, 2.41), (0.025, 2.435), (0, 2.44)], m["route"], 20, move((sx * 0.46, 0, -3.04)))
        tube(part, (sx * 0.64, 2.33, -3.02), (sx * 0.64, 2.43, -3.02), 0.018, m["graphite"], 10)
        tube(part, (sx * 0.64, 2.43, -3.02), (sx * 0.66, 3.30, -3.16), 0.007, m["plain"], 8)
    tube(part, (0, 2.25, -3.11), (0, 2.82, -3.11), 0.016, m["alu"], 10)
    box(part, (0.06, 0.04, 0.16), (0, 2.27, -3.04), m["graphite"], 0.01)
    disc(part, (0, 2.845, -3.11), Y, 0.040, 0.06, m["strobe"], 20, 0.008)
    disc(part, (0, 2.882, -3.11), Y, 0.046, 0.014, m["graphite"], 20, 0.003)
    # Projetor orientável e buzina.
    tube(part, (0.28, 2.33, -2.76), (0.28, 2.39, -2.76), 0.018, m["graphite"], 10)
    disc(part, (0.28, 2.445, -2.76), Z, 0.078, 0.10, m["graphite"], 28, 0.020)
    disc(part, (0.28, 2.445, -2.707), Z, 0.062, 0.012, m["lamp"], 28, 0.002)
    lathe(part, [(0, 0), (0.026, 0), (0.030, 0.06), (0.062, 0.13), (0.050, 0.13), (0.022, 0.06), (0, 0.05)], m["steel"],
          24, move((-0.28, 2.375, -2.80)) @ rot(X, 90))
    box(part, (0.05, 0.05, 0.08), (-0.28, 2.345, -2.79), m["graphite"], 0.01)
    # Boia de salvação suspensa na travessa de ré.
    centre = Vector((0, 1.47, -3.075))
    for i in range(8):
        points = [centre + Vector((math.cos(a) * 0.29, math.sin(a) * 0.29, 0)) for a in
                  (2 * math.pi * (i + j / 6) / 8 for j in range(7))]
        sweep(part, points, 0.052, m["reflect"] if i % 4 == 0 else m["tube"], 14)
    box(part, (0.07, 0.11, 0.03), (0, 1.79, -3.04), m["graphite"], 0.008)
    tube(part, (0, 1.82, -2.95), (0, 1.79, -3.04), 0.014, m["graphite"], 8)


def outboard_fixed(part, m, x):
    """Suporte de popa: chapas, tubo de basculamento, caixa da direção e cilindro de inclinação."""
    for dx in (-0.092, 0.092):
        plate(part, ((-3.450, 0.44), (-3.450, -0.02), (-3.520, -0.02), (-3.655, 0.22), (-3.660, 0.34), (-3.555, 0.47),
                     (-3.470, 0.475)), x + dx, 0.024, m["graphite"])
        plate(part, ((-3.345, 0.48), (-3.345, 0.30), (-3.362, 0.30), (-3.362, 0.45), (-3.470, 0.45), (-3.470, 0.48)),
              x + dx, 0.040, m["graphite"])
        disc(part, (x + dx * 1.22, 0.425, -3.525), X, 0.036, 0.022, m["steel"], 18, 0.004)
        disc(part, (x + dx, 0.385, -3.338), Z, 0.020, 0.030, m["steel"], 12, 0.003)
        bolts(part, [(x + dx * 1.14, y, -3.49) for y in (0.06, 0.20)], X, m["steel"], 0.013)
    tube(part, (x - 0.105, 0.425, -3.525), (x + 0.105, 0.425, -3.525), 0.027, m["steel"], 16)
    disc(part, (x, 0.19, -3.66), Y, 0.052, 0.31, m["graphite"], 24, 0.010)
    box(part, (0.16, 0.07, 0.10), (x, 0.24, -3.60), m["graphite"], 0.02)
    tube(part, (x, 0.02, -3.49), (x, 0.13, -3.57), 0.028, m["alu"], 14)
    tube(part, (x, 0.13, -3.57), (x, 0.22, -3.625), 0.017, m["steel"], 12)
    # Mangueira de combustível e cabo de direção até ao painel de popa.
    sweep(part, [(x + 0.06, 0.30, -3.60), (x + 0.20, 0.52, -3.50), (x + 0.22, 0.50, -3.38), (x + 0.22, 0.36, -3.33),
                 (x + 0.22, 0.20, -3.33)], 0.018, m["rubber"], 8, 0.08)


def outboard(part, m, x):
    """Parte que vira com a direção, escrita em torno do eixo vertical em z = -3,66."""
    for y in (0.385, -0.010):
        disc(part, (x, y, -3.66), Y, 0.046, 0.040, m["alu"], 20, 0.006)
        box(part, (0.075, 0.036, 0.13), (x, y, -3.715), m["alu"], 0.012)
        disc(part, (x, y + 0.026, -3.66), Y, 0.020, 0.014, m["steel"], 12, 0.003)
    tube(part, (x, -0.012, -3.66), (x, 0.387, -3.66), 0.021, m["steel"], 14)
    # Coluna carenada.
    fair(part, [(-0.445, -3.875, 0.042, 0.115, 2.4), (-0.20, -3.875, 0.055, 0.125, 2.4),
                (0.10, -3.875, 0.068, 0.130, 2.6), (0.36, -3.880, 0.085, 0.140, 3.0),
                (0.49, -3.920, 0.125, 0.190, 3.2)], m["graphite"], 28, move((x, 0, 0)))
    # Capot: bandeja, junta, corpo branco, faixa e tampa.
    levels = [(0.475, -3.930, 0.150, 0.225, 3.0), (0.50, -3.945, 0.185, 0.270, 3.4), (0.575, -3.960, 0.200, 0.300, 3.6),
              (0.590, -3.960, 0.193, 0.292, 3.6), (0.605, -3.960, 0.210, 0.308, 3.6), (0.70, -3.965, 0.214, 0.308, 3.4),
              (0.745, -3.968, 0.213, 0.305, 3.4), (0.90, -3.975, 0.200, 0.285, 3.0), (1.00, -3.985, 0.170, 0.245, 2.8),
              (1.055, -3.995, 0.115, 0.175, 2.6), (1.072, -4.000, 0.050, 0.085, 2.4)]
    paint = (m["graphite"], m["graphite"], m["dark"], m["dark"], m["plain"], m["amber"], m["plain"], m["plain"],
             m["graphite"], m["graphite"])
    fair(part, levels, m["graphite"], 36, move((x, 0, 0)), lambda k, i, c: paint[k])
    for k in range(5):
        y = 0.80 + 0.030 * k
        zc, a, b, power = (float(np.interp(y, [v[0] for v in levels], [v[i] for v in levels])) for i in range(1, 5))
        sweep(part, [(x + dx, y, zc - b * (1.0 - abs(dx / a) ** power) ** (1.0 / power))
                     for dx in np.linspace(-0.095, 0.095, 9).tolist()], 0.006, m["dark"], 6)
    for sx in (-1, 1):
        box(part, (0.018, 0.075, 0.035), (x + sx * 0.202, 0.555, -3.88), m["steel"], 0.006)
        box(part, (0.010, 0.022, 0.20), (x + sx * 0.213, 0.660, -4.0), m["dark"], 0.003)
    disc(part, (x, 0.53, -4.240), Z, 0.022, 0.018, m["steel"], 14, 0.003)
    # Placa antiventilação, patilhão de compensação, caixa de engrenagens e quilha.
    shape = ((0.0, -3.730), (0.050, -3.760), (0.085, -3.860), (0.125, -4.040), (0.130, -4.150), (0.080, -4.185),
             (-0.080, -4.185), (-0.130, -4.150), (-0.125, -4.040), (-0.085, -3.860), (-0.050, -3.760))
    panel(part, [(x + dx, -0.438, z) for dx, z in shape], 0.018, m["graphite"])
    plate(part, ((-3.975, -0.447), (-4.050, -0.447), (-4.052, -0.478), (-4.000, -0.482)), x, 0.010, m["steel"])
    fair(part, [(-0.57, -3.885, 0.022, 0.095, 2.0), (-0.447, -3.875, 0.040, 0.112, 2.2)], m["graphite"], 24,
         move((x, 0, 0)))
    lathe(part, [(0, -0.20), (0.030, -0.185), (0.056, -0.13), (0.068, -0.04), (0.068, 0.08), (0.058, 0.16),
                 (0.048, 0.185), (0, 0.185)], m["graphite"], 28, move((x, -0.62, -3.88)) @ rot(X, -90))
    plate(part, ((-3.80, -0.67), (-4.03, -0.67), (-3.99, -0.825), (-3.92, -0.83)), x, 0.018, m["graphite"])
    for sx in (-1, 1):
        for k in range(3):
            y = -0.585 - 0.032 * k
            out = math.sqrt(0.068 ** 2 - (y + 0.62) ** 2)
            disc(part, (x + sx * (out - 0.002), y, -3.86), X, 0.010, 0.012, m["dark"], 10, 0.002)


def propeller(part, m, x, hand):
    at = Vector((x, -0.62, -4.115))
    lathe(part, [(0, -0.047), (0.050, -0.047), (0.052, 0.035), (0.040, 0.050), (0.030, 0.080), (0, 0.092)], m["steel"],
          24, move(at) @ rot(X, -90))
    ring(part, at + Vector((0, 0, -0.085)), Z, 0.020, 0.006, m["dark"], 16, 6)
    for k in range(3):
        rows = []
        for r, chord, lean, sweep_ in ((0.040, 0.055, 56, 0.000), (0.072, 0.095, 46, 0.004), (0.110, 0.122, 37, 0.012),
                                       (0.142, 0.112, 31, 0.022), (0.160, 0.082, 28, 0.030), (0.168, 0.036, 26, 0.036)):
            a = math.radians(lean)
            along = Vector((math.cos(a), 0, math.sin(a) * hand))
            normal = Vector((-math.sin(a), 0, math.cos(a) * hand))
            centre = Vector((-sweep_ * hand, r, 0))
            rows.append([centre - along * chord * 0.5, centre - along * chord * 0.2 + normal * 0.0055,
                         centre + along * chord * 0.3 + normal * 0.0045, centre + along * chord * 0.5,
                         centre + along * chord * 0.2 - normal * 0.0025, centre - along * chord * 0.3 - normal * 0.0025])
        loft(part, rows, m["steel"], matrix=move(at) @ rot(Z, 120 * k))


def roaz(out):
    reset()
    m = palette()
    hull = Part()
    roaz_hull(hull, m)
    roaz_tubes(hull, m)
    roaz_deck(hull, m)
    roaz_console(hull, m)
    for z in (-0.82, -1.68):
        for x in (-0.31, 0.31):
            roaz_seat(hull, m, x, z)
    roaz_arch(hull, m)
    motors = (0.41, -0.41)  # 0 = bombordo, 1 = estibordo
    for x in motors:
        outboard_fixed(hull, m, x)
    finish("Chassis", (0, 0, 0), hull)
    for index, x in enumerate(motors):
        engine, prop = Part(), Part()
        outboard(engine, m, x)
        propeller(prop, m, x, 1 if index == 0 else -1)
        finish("Outboard_%d" % index, (x, 0.40, -3.66), engine)
        finish("Fan_%d" % index, (x, -0.62, -4.115), prop, 50)
    export(out / "roaz.glb")
    return out / "roaz.glb"


# ================================================================ garajau

#        z,    meia boca, borda, quilha
YACHT = ((-3.80, 0.860, 0.780, 0.100), (-3.20, 1.015, 0.740, -0.045), (-2.20, 1.170, 0.700, -0.255),
         (-1.00, 1.250, 0.690, -0.370), (0.00, 1.240, 0.700, -0.400), (1.20, 1.100, 0.740, -0.365),
         (2.20, 0.800, 0.810, -0.265), (3.00, 0.430, 0.890, -0.125), (3.45, 0.190, 0.940, 0.020),
         (3.66, 0.070, 0.965, 0.450), (3.80, 0.018, 0.980, 0.880))
COCKPIT = (-3.40, -1.22)  # ré e vante do poço
WELL, SOLE = 0.735, 0.240
MAST_Z, MAST_TOP = 0.35, 10.40
AXIS_Z = 0.262  # charneira da retranca, logo a ré do mastro
FORESTAY = (Vector((0, 1.06, 3.69)), Vector((0, 10.30, 0.43)))
BACKSTAY = (Vector((0, 0.86, -3.74)), Vector((0, 10.38, 0.02)))
CHAIN = (1.045, 0.35)  # fixação das enxárcias: x, z
SPREADER = (0.665, 5.45)


def yacht_line(z):
    beam, sheer, keel = spline(YACHT, z)
    return beam, sheer, keel


def deck_y(z, x=0.0):
    beam, sheer, _ = yacht_line(z)
    return sheer + 0.075 * max(0.0, 1.0 - (x / max(beam, 0.02)) ** 2)


def topside_x(beam, sheer, keel, y):
    t = min(max((sheer - y) / (sheer - keel), 0.0), 1.0)
    return beam * max(0.0, 1.0 - t ** 2.3) ** 0.52


def yacht_section(z, well):
    beam, sheer, keel = yacht_line(z)
    water = max(0.015, keel + 0.006)
    boot = max(0.100, water + 0.006)
    cove0 = max(sheer - 0.135, boot + 0.006)
    cove1 = max(sheer - 0.095, cove0 + 0.006)
    levels = [keel + (water - keel) * f for f in (0.0, 0.015, 0.06, 0.15, 0.30, 0.50, 0.74, 1.0)]
    levels += [boot] + [boot + (cove0 - boot) * f for f in (0.18, 0.40, 0.70, 1.0)] + [cove1, sheer]
    side = [(topside_x(beam, sheer, keel, min(y, sheer)), min(y, sheer)) for y in levels]
    side[0] = (0.0, keel)
    side.append((max(beam - 0.045, beam * 0.6), sheer + 0.012))
    if well:
        side += [(WELL, deck_y(z, WELL)), (WELL - 0.025, SOLE), (0.0, SOLE)]
    else:
        inner = min(WELL, beam * 0.70)
        side += [(inner, deck_y(z, inner)), (inner * 0.55, deck_y(z, inner * 0.55)), (0.0, deck_y(z))]
    return [Vector((x, y, z)) for x, y in side] + [Vector((-x, y, z)) for x, y in reversed(side[1:-1])]


def keel_crossing(height, a, b):
    """Estação em [a, b] onde a quilha passa na cota `height`."""
    rising = yacht_line(b)[2] > yacht_line(a)[2]
    for _ in range(40):
        mid = (a + b) / 2
        if (yacht_line(mid)[2] < height) == rising:
            a = mid
        else:
            b = mid
    return (a + b) / 2


def yacht_hull(part, m):
    aft, fore = COCKPIT
    zs = HULL_Z
    rings = [yacht_section(z, aft < z < fore) for z in zs]
    side = [m["antifoul"]] * 7 + [m["boot"]] + [m["navy"]] * 4 + [m["amber"], m["navy"], m["gelcoat"], m["nonskid"],
                                                                m["gelcoat"], m["gelcoat"]]
    count = len(rings[0])

    def pick(k, i, c):
        band_ = i if i < len(side) else count - 1 - i
        # Abaixo da borda a tinta depende só da cota, para a linha de água fechar à popa e à proa.
        if band_ < 12:
            return m["antifoul"] if c.y < 0.015 else m["boot"] if c.y < 0.100 else m["navy"]
        return side[band_]

    skin(part, rings, pick, m["navy"])
    # Friso da borda e verdugo.
    stern = [(x, yacht_line(-3.80)[1] + 0.02, -3.79) for x in (0.83, 0.4, 0.0, -0.4, -0.83)]
    for sx in (-1, 1):
        rail = [(sx * max(yacht_line(z)[0] - 0.022, 0.012), yacht_line(z)[1] + 0.022, z)
                for z in np.linspace(-3.79, 3.78, 60).tolist()]
        sweep(part, rail, 0.022, m["teak_dark"], 8)
    sweep(part, stern, 0.022, m["teak_dark"], 8)
    # Saídas do poço e escada de popa.
    for sx in (-1, 1):
        disc(part, (sx * 0.34, 0.20, -3.802), Z, 0.038, 0.016, m["steel"], 18, 0.003)
        disc(part, (sx * 0.34, 0.20, -3.812), Z, 0.022, 0.008, m["dark"], 14, 0.002)
    for x in (0.055, 0.235):
        sweep(part, [(x, 0.78, -3.77), (x, 0.82, -3.85), (x, 0.22, -3.85), (x, 0.20, -3.79)], 0.016, m["steel"], 10, 0.04)
    for y in (0.30, 0.48, 0.66):
        tube(part, (0.055, y, -3.85), (0.235, y, -3.85), 0.014, m["steel"], 8)


HULL_Z = sorted([-3.80, -3.72, -3.62, -3.51, COCKPIT[0], COCKPIT[0] + 0.002, -3.2, -3.0, -2.6, -2.2, -1.75,
                 COCKPIT[1] - 0.002, COCKPIT[1], -0.8, -0.35, 0.1, 0.6, 1.2, 1.7, 2.2, 2.65, 3.0, 3.25, 3.45, 3.57, 3.66,
                 3.74, 3.80, keel_crossing(0.015, -3.8, -3.0), keel_crossing(0.015, 3.0, 3.8),
                 keel_crossing(0.100, 3.0, 3.8)])


def yacht_cockpit(part, m):
    aft, fore = COCKPIT
    length = fore - aft - 0.06
    middle = (aft + fore) / 2
    # Paneiro de teca: calafate escuro por baixo e réguas com junta.
    box(part, (0.84, 0.012, length), (0, SOLE + 0.001, middle), m["caulk"], 0.003)
    for i in range(8):
        x = -0.357 + 0.102 * i
        box(part, (0.090, 0.020, length - 0.02), (x, SOLE + 0.010, middle), m["teak"], 0.004)
    for sx in (-1, 1):
        x0, x1 = 0.425, WELL - 0.015
        box(part, (x1 - x0, 0.250, length - 0.10), (sx * (x0 + x1) / 2, SOLE + 0.115, middle - 0.05), m["gelcoat"], 0.012)
        box(part, (x1 - x0, 0.012, length - 0.10), (sx * (x0 + x1) / 2, 0.484, middle - 0.05), m["caulk"], 0.003)
        for i in range(4):
            x = x0 + 0.037 + 0.0745 * i
            box(part, (0.064, 0.024, length - 0.11), (sx * x, 0.496, middle - 0.05), m["teak"], 0.005)
        for z in (-3.05, -1.75):
            box(part, (0.014, 0.13, 0.34), (sx * (x0 - 0.002), 0.36, z), m["hullgrey"], 0.004)
            disc(part, (sx * (x0 - 0.012), 0.40, z - 0.12), X, 0.018, 0.012, m["steel"], 12, 0.002)
        # Braçolas com capa de teca.
        rows, cap = [], []
        for z in np.linspace(-3.34, -1.20, 14).tolist():
            base = deck_y(z, 0.80)
            ends = min(1.0, (z + 3.34) / 0.25 + 0.3)
            h = 0.150 * ends
            rows.append([Vector((sx * a, b, z)) for a, b in
                         ((0.745, base - 0.03), (0.875, base - 0.03), (0.855, base + h), (0.755, base + h))])
            cap.append([Vector((sx * a, b, z)) for a, b in
                        ((0.748, base + h - 0.004), (0.862, base + h - 0.004), (0.855, base + h + 0.022),
                         (0.755, base + h + 0.022))])
        loft(part, rows, m["gelcoat"])
        loft(part, cap, m["teak_dark"])
        winch(part, m, (sx * 0.806, deck_y(-2.05, 0.80) + 0.170, -2.05), 1.0, sx)
        # Escota da genoa enrolada.
        for k in range(4):
            ring(part, (sx * 0.58, 0.515 + 0.012 * k, -1.55), Y, 0.085 - 0.006 * k, 0.011, m["line"], 24, 6)
    # Degrau da entrada e calha da escota grande.
    box(part, (0.62, 0.17, 0.20), (0, SOLE + 0.085, fore - 0.12), m["gelcoat"], 0.02)
    box(part, (0.58, 0.022, 0.18), (0, SOLE + 0.180, fore - 0.12), m["teak"], 0.006)
    box(part, (1.44, 0.035, 0.055), (0, 0.525, -2.22), m["graphite"], 0.008)
    for sx in (-1, 1):
        box(part, (0.05, 0.06, 0.08), (sx * 0.68, 0.525, -2.22), m["steel"], 0.012)
    block(part, m, (0, 0.60, -2.22), 1.1)
    box(part, (0.11, 0.035, 0.09), (0, 0.552, -2.22), m["steel"], 0.01)
    # Agulha na antepara.
    disc(part, (-0.50, 0.66, fore - 0.012), Z, 0.085, 0.045, m["graphite"], 24, 0.008)
    lathe(part, [(0.064, 0.0), (0.050, 0.022), (0, 0.032)], m["screen_clear"], 24,
          move((-0.50, 0.66, fore - 0.035)) @ rot(X, -90))
    disc(part, (-0.50, 0.66, fore - 0.036), Z, 0.050, 0.006, m["chart"], 20, 0.001)
    # Passagem da madre do leme.
    lathe(part, [(0.037, SOLE), (0.110, SOLE + 0.004), (0.078, SOLE + 0.050), (0.070, 0.52), (0.078, 0.55),
                 (0.062, 0.575), (0.037, 0.575), (0.037, SOLE)], m["gelcoat"], 28, move((0, 0, -3.15)))
    ring(part, (0, 0.545, -3.15), Y, 0.079, 0.006, m["steel"], 28, 6)


def winch(part, m, at, size, side):
    """Guincho de tambor com base, coroa e manivela."""
    piece = Part()
    lathe(piece, [(0, 0), (0.078, 0), (0.078, 0.022), (0.052, 0.036), (0.046, 0.075), (0.050, 0.110), (0.064, 0.126),
                  (0.064, 0.142), (0.030, 0.150), (0, 0.152)], m["alu"], 28)
    for k in range(3):
        ring(piece, (0, 0.062 + 0.017 * k, 0), Y, 0.055, 0.0085, m["line"], 24, 6)
    disc(piece, (0, 0.152, 0), Y, 0.022, 0.012, m["dark"], 8, 0.002)
    bolts(piece, [(0.064 * math.cos(a), 0.024, 0.064 * math.sin(a)) for a in (i * math.pi / 3 for i in range(6))], Y,
          m["steel"], 0.007)
    part.merge(piece, move(at) @ Matrix.Scale(size, 4))


def block(part, m, at, size=1.0):
    """Moitão: duas faces, roldana e argola."""
    piece = Part()
    for dx in (-0.020, 0.020):
        disc(piece, (dx, 0, 0), X, 0.042, 0.010, m["graphite"], 18, 0.003)
    disc(piece, (0, 0, 0), X, 0.034, 0.024, m["alu"], 18, 0.004)
    disc(piece, (0, 0, 0), X, 0.009, 0.064, m["steel"], 10, 0.002)
    ring(piece, (0, 0.052, 0), Z, 0.014, 0.005, m["steel"], 14, 6)
    part.merge(piece, move(at) @ Matrix.Scale(size, 4))


#         z,   meia largura, altura
HOUSE = ((-1.22, 0.700, 0.460), (-0.40, 0.690, 0.450), (0.45, 0.635, 0.405), (1.05, 0.530, 0.340), (1.45, 0.400, 0.215))


def house(z):
    """Meia largura na base, altura do convés, do peitoril, da verga e do teto da cabina."""
    half, height = spline(HOUSE, z)
    base = deck_y(z, half) - 0.02
    deck = deck_y(z)
    top = deck + height
    sill = base + (top - base) * 0.36
    head = base + (top - base) * 0.76
    return half, base, sill, head, top


def house_x(z, y):
    half, base, *_ = house(z)
    return half - (y - base) * 0.26


def yacht_house(part, m):
    zs = [-1.22, -0.80, -0.40, 0.0, 0.45, 0.75, 1.05, 1.25, 1.45]
    lower, roof = [], []
    for z in zs:
        half, base, sill, head, top = house(z)
        lower.append([Vector(p) for p in ((-half, base, z), (half, base, z), (house_x(z, sill), sill, z),
                                          (-house_x(z, sill), sill, z))])
        x = house_x(z, head)
        roof.append([Vector(p) for p in ((-x, head, z), (x, head, z), (x - 0.018, top - 0.045, z), (x - 0.11, top - 0.004, z),
                                         (0, top + 0.022, z), (-x + 0.11, top - 0.004, z), (-x + 0.018, top - 0.045, z))])
    skin(part, lower, lambda k, i, c: m["teak_dark"] if i == 2 else m["gelcoat"], m["gelcoat"])
    loft(part, roof, m["gelcoat"])

    def band(z0, z1, inset, thick, mat, target):
        rows = []
        for z in np.linspace(z0, z1, 6).tolist():
            _, _, sill, head, _ = house(z)
            a, b = house_x(z, sill) - inset, house_x(z, head) - inset
            rows.append([Vector(p) for p in ((a - thick, sill - 0.004, z), (a, sill - 0.004, z), (b, head + 0.004, z),
                                             (b - thick, head + 0.004, z))])
        loft(target, rows, mat)

    windows = ((-0.98, -0.34), (-0.24, 0.42), (0.52, 1.02))

    def side(target):
        edges = [-1.22] + [z for w in windows for z in w] + [1.45]
        for z0, z1 in zip(edges[::2], edges[1::2]):
            band(z0, z1, 0.0, 0.060, m["gelcoat"], target)
        for z0, z1 in windows:
            band(z0, z1, 0.014, 0.008, m["window"], target)
            outline = []
            for z, edge in ((z0, 2), (z1, 2), (z1, 3), (z0, 3)):
                values = house(z)
                y = values[edge] + (0.004 if edge == 2 else -0.004)
                outline.append((house_x(z, y) + 0.001, y, z + (0.012 if z == z0 else -0.012)))
            sweep(target, outline, 0.012, m["graphite"], 8, closed=True)

    mirrored_x(part, side)
    # Anteparas de vante e de ré.
    for z, way, thick in ((-1.22, 1, 0.045), (1.45, -1, 0.045)):
        _, _, sill, head, _ = house(z)
        a, b = house_x(z, sill), house_x(z, head)
        loft(part, [[Vector(p) for p in ((-a, sill - 0.004, z + d), (a, sill - 0.004, z + d), (b, head + 0.004, z + d),
                                         (-b, head + 0.004, z + d))] for d in (0.0, way * thick)], m["gelcoat"])
    # Interior visível pelas janelas: beliches, almofadas, mesa e candeeiro.
    for sx in (-1, 1):
        for z, length in ((-0.66, 0.55), (0.10, 0.62)):
            sill = house(z)[2]
            box(part, (0.18, 0.060, length), (sx * 0.45, sill + 0.026, z), m["cushion"], 0.020)
            box(part, (0.075, 0.130, length * 0.8), (sx * 0.38, sill + 0.095, z), m["cushion"], 0.028, rot(Z, sx * 14))
        for z in (-0.82, 0.28):
            box(part, (0.11, 0.085, 0.14), (sx * 0.47, house(z)[2] + 0.095, z), m["rope"], 0.035, rot(Z, sx * 10))
    sill = house(-0.3)[2]
    box(part, (0.24, 0.018, 0.55), (0, sill + 0.075, -0.30), m["teak"], 0.006)
    tube(part, (0, sill - 0.01, -0.30), (0, sill + 0.075, -0.30), 0.022, m["steel"], 10)
    disc(part, (0.10, sill + 0.108, -0.45), Y, 0.035, 0.05, m["lamp"], 14, 0.008)
    # Porta de entrada em tábuas e corrediça no teto.
    z = -1.235
    _, _, _, _, top = house(-1.22)
    for k in range(6):
        y = SOLE + 0.30 + 0.105 * k
        if y + 0.05 < top - 0.06:
            box(part, (0.50 - 0.012 * k, 0.098, 0.032), (0, y, z), m["teak"], 0.008)
    for sx in (-1, 1):
        box(part, (0.045, 0.66, 0.050), (sx * 0.272, SOLE + 0.57, z), m["teak_dark"], 0.012)
    disc(part, (0.09, SOLE + 0.72, z - 0.022), Z, 0.024, 0.014, m["steel"], 14, 0.003)
    for sx in (-1, 1):
        rows = []
        for q in (-1.19, -0.90, -0.62):
            rows.append([Vector((sx * a, house(q)[4] + b, q)) for a, b in
                         ((0.285, -0.012), (0.330, -0.012), (0.320, 0.048), (0.290, 0.048))])
        loft(part, rows, m["teak_dark"])
    loft(part, [[Vector((a, house(q)[4] + b, q)) for a, b in
                 ((-0.284, 0.018), (0.284, 0.018), (0.284, 0.040), (0, 0.055), (-0.284, 0.040))]
                for q in (-1.21, -0.92, -0.66)], m["hullgrey"])
    sweep(part, [(-0.12, house(-1.12)[4] + 0.05, -1.12), (-0.12, house(-1.12)[4] + 0.09, -1.12),
                 (0.12, house(-1.12)[4] + 0.09, -1.12), (0.12, house(-1.12)[4] + 0.05, -1.12)], 0.011, m["steel"], 8)

    # Corrimãos, adriças, mordedores, guinchos e albói no teto.
    def fittings(target):
        x = 0.40
        points = []
        for z in (-0.50, -0.05, 0.40, 0.82):
            top = house(z)[4]
            tube(target, (x, top - 0.02, z), (x, top + 0.070, z), 0.015, m["teak_dark"], 8)
            points.append((x, top + 0.078, z))
        sweep(target, points, 0.020, m["teak_dark"], 10)

    mirrored_x(part, fittings)
    for sx in (-1, 1):
        top = house(-0.85)[4]
        box(part, (0.11, 0.050, 0.10), (sx * 0.475, top - 0.000, -0.80), m["graphite"], 0.014)
        for dx in (-0.028, 0.028):
            box(part, (0.020, 0.030, 0.085), (sx * 0.475 + dx, top + 0.040, -0.80), m["alu"], 0.006, rot(X, 12))
        winch(part, m, (sx * 0.47, house(-1.04)[4] - 0.008, -1.05), 0.72, sx)
        halyard = [(sx * 0.07, house(MAST_Z)[4] + 0.05, MAST_Z - 0.05), (sx * 0.20, house(0.20)[4] + 0.045, 0.18),
                   (sx * 0.475, house(-0.30)[4] + 0.040, -0.30), (sx * 0.475, house(-1.03)[4] + 0.060, -1.01)]
        sweep(part, halyard, 0.009, m["line"] if sx > 0 else m["rope"], 6)
        block(part, m, (sx * 0.20, house(0.20)[4] + 0.035, 0.18), 0.7)
    # Perfil do teto tal como é facetado entre as secções.
    tops = [house(q)[4] for q in zs]

    def roof_line(q):
        return float(np.interp(q, zs, tops))

    hatch = Part()
    box(hatch, (0.46, 0.045, 0.44), (0, 0.030, 0), m["graphite"], 0.016)
    box(hatch, (0.38, 0.018, 0.36), (0, 0.056, 0), m["lens"], 0.006)
    for sx in (-1, 1):
        disc(hatch, (sx * 0.14, 0.055, -0.22), X, 0.014, 0.07, m["steel"], 10, 0.003)
    part.merge(hatch, pitched(0.92, 0.44, roof_line))
    # Painel solar pequeno e ventilador.
    for sx in (-1, 1):
        panel_ = Part()
        box(panel_, (0.20, 0.016, 0.36), (sx * 0.23, 0.013, 0), m["alu"], 0.004, rot(Z, -sx * 3))
        box(panel_, (0.175, 0.010, 0.33), (sx * 0.23, 0.023, 0), m["screen"], 0.002, rot(Z, -sx * 3))
        part.merge(panel_, pitched(-0.08, 0.36, roof_line))


def yacht_deck(part, m):
    # Escotilha de proa, poço da âncora, rolete e cabeços.
    heights = [deck_y(q) for q in HULL_Z]

    def deck_line(q):
        return float(np.interp(q, HULL_Z, heights))

    hatch = Part()
    box(hatch, (0.48, 0.040, 0.46), (0, 0.012, 0), m["gelcoat"], 0.016)
    box(hatch, (0.38, 0.016, 0.36), (0, 0.036, 0), m["lens"], 0.005)
    part.merge(hatch, pitched(2.0, 0.46, deck_line))
    locker = Part()
    box(locker, (0.34, 0.040, 0.50), (0, 0.0, 0), m["gelcoat"], 0.008)
    box(locker, (0.30, 0.012, 0.46), (0, 0.022, 0), m["nonskid"], 0.004)
    disc(locker, (0, 0.029, -0.17), Y, 0.026, 0.012, m["steel"], 14, 0.003)
    part.merge(locker, pitched(2.92, 0.50, deck_line))
    for sx in (-1, 1):
        plate(part, ((3.56, 0.985), (3.96, 1.000), (3.98, 1.060), (3.92, 1.075), (3.60, 1.040)), sx * 0.040, 0.012, m["steel"])
        cleat(part, (sx * 0.29, deck_y(3.02, 0.29) + 0.002, 3.02), m["steel"], size=0.9)
        cleat(part, (sx * 0.90, deck_y(-3.45, 0.90) + 0.012, -3.52), m["steel"], size=0.9)
        cleat(part, (sx * 1.09, deck_y(-0.35, 1.09) + 0.010, -0.35), m["steel"], size=0.8)
    disc(part, (0, 1.015, 3.91), X, 0.028, 0.055, m["graphite"], 18, 0.005)
    # Âncora no rolete.
    sweep(part, [(0, 1.075, 3.48), (0, 1.055, 3.90), (0, 0.98, 4.00)], 0.022, m["steel"], 8)
    panel(part, [(0.0, 0.985, 4.02), (0.14, 0.90, 3.89), (0.0, 0.78, 3.93)], 0.014, m["steel"])
    panel(part, [(0.0, 0.985, 4.02), (0.0, 0.78, 3.93), (-0.14, 0.90, 3.89)], 0.014, m["steel"])
    # Calhas e carros da genoa.
    for sx in (-1, 1):
        points = [(sx * 0.86, deck_y(z, 0.86) + 0.008, z) for z in (0.55, 0.9, 1.25, 1.55)]
        sweep(part, points, 0.016, m["graphite"], 8)
        for k in range(9):
            z = 0.60 + 0.11 * k
            disc(part, (sx * 0.86, deck_y(z, 0.86) + 0.024, z), Y, 0.007, 0.006, m["steel"], 8, 0.001)
        box(part, (0.065, 0.045, 0.12), (sx * 0.86, deck_y(0.92, 0.86) + 0.038, 0.92), m["steel"], 0.012)
        block(part, m, (sx * 0.86, deck_y(0.92, 0.86) + 0.105, 0.92))


def edge(z, inset=0.075):
    beam, sheer, _ = yacht_line(z)
    return max(beam - inset, 0.03), sheer + 0.012


def yacht_rails(part, m):
    def side(target):
        posts = (-2.50, -1.45, -0.55, 1.15, 2.05)
        for z in posts:
            x, y = edge(z)
            disc(target, (x, y + 0.012, z), Y, 0.030, 0.030, m["steel"], 14, 0.004)
            tube(target, (x, y, z), (x, y + 0.60, z), 0.013, m["steel"], 10)
            ball(target, (x, y + 0.605, z), 0.017, m["steel"], 10, 6)
        for height in (0.32, 0.585):
            line = [(edge(-3.10)[0], edge(-3.10)[1] + height, -3.10)]
            line += [(edge(z)[0], edge(z)[1] + height, z) for z in posts]
            end = min(height, 0.43)
            line.append((edge(2.80)[0], edge(2.80)[1] + end, 2.80 + 0.03 * end / 0.54))
            sweep(target, line, 0.005, m["steel"], 5)
        # Púlpito.
        x0, y0 = edge(2.80)
        x1, y1 = edge(3.45, 0.06)
        sweep(target, [(x0, y0, 2.80), (x0, y0 + 0.54, 2.83), (x1 + 0.01, y1 + 0.55, 3.46), (0.085, 1.515, 3.76),
                       (0.0, 1.515, 3.77)], 0.015, m["steel"], 10, 0.09)
        tube(target, (x1, y1, 3.42), (x1 + 0.01, y1 + 0.55, 3.45), 0.013, m["steel"], 10)
        sweep(target, [(x0, y0 + 0.30, 2.815), (x1 + 0.005, y1 + 0.30, 3.44), (0.09, 1.27, 3.72),
                       (0.0, 1.27, 3.745)], 0.011, m["steel"], 8, 0.08)
        # Balcão de popa.
        xa, ya = edge(-3.10)
        xb, yb = edge(-3.72)
        for height, radius in ((0.60, 0.015), (0.32, 0.011)):
            sweep(target, [(xa, ya + height, -3.10), (xb, yb + height, -3.70), (xb - 0.10, yb + height, -3.76),
                           (0.30, yb + height, -3.77)], radius, m["steel"], 10, 0.12)
        for x, y, z in ((xa, ya, -3.10), (xb, yb, -3.70), (0.30, yb, -3.77)):
            disc(target, (x, y + 0.012, z), Y, 0.028, 0.028, m["steel"], 14, 0.004)
            tube(target, (x, y, z), (x, y + 0.60, z), 0.014, m["steel"], 10)

    mirrored_x(part, side)
    # Luzes de navegação no púlpito e de popa, boia e antena de GPS no balcão.
    for sx, mat in ((1, m["red"]), (-1, m["green"])):
        x, y = edge(3.45, 0.06)
        box(part, (0.050, 0.065, 0.085), (sx * (x + 0.035), y + 0.47, 3.45), m["graphite"], 0.014)
        box(part, (0.020, 0.045, 0.060), (sx * (x + 0.066), y + 0.47, 3.455), mat, 0.008)
    x, y = edge(-3.72)
    disc(part, (-0.55, y + 0.56, -3.79), Z, 0.030, 0.045, m["graphite"], 16, 0.006)
    disc(part, (-0.55, y + 0.56, -3.818), Z, 0.020, 0.012, m["strobe"], 14, 0.002)
    centre = Vector((x - 0.02, y + 0.40, -3.45))
    points = [centre + Vector((0.015, math.sin(a) * 0.19, math.cos(a) * 0.19)) for a in
              (math.radians(-60 + 300 * i / 24) for i in range(25))]
    sweep(part, points, 0.048, m["tube"], 12)
    tube(part, (0.55, y + 0.60, -3.77), (0.55, y + 0.72, -3.77), 0.012, m["steel"], 8)
    lathe(part, [(0, 0), (0.055, 0.0), (0.050, 0.030), (0.028, 0.050), (0, 0.055)], m["plain"], 20,
          move((0.55, y + 0.71, -3.77)))


def yacht_appendages(part, m):
    """Patilhão com bolbo de chumbo."""
    rows = []
    for y, lead, chord, thick in ((-0.31, 0.82, 1.34, 0.15), (-0.45, 0.70, 1.15, 0.12), (-0.90, 0.52, 0.93, 0.095),
                                  (-1.21, 0.40, 0.80, 0.088)):
        profile = ((0.0, 0.0), (0.03, 0.30), (0.12, 0.47), (0.30, 0.52), (0.55, 0.38), (0.80, 0.17), (1.0, 0.015))
        ring_ = [Vector((t * thick, y, lead - u * chord)) for u, t in profile]
        ring_ += [Vector((-t * thick, y, lead - u * chord)) for u, t in reversed(profile[1:])]
        rows.append(ring_)
    loft(part, rows, m["lead"])
    bulb = [(0, -0.82), (0.030, -0.76), (0.062, -0.60), (0.098, -0.35), (0.125, -0.05), (0.132, 0.25), (0.118, 0.48),
            (0.078, 0.64), (0.038, 0.71), (0, 0.73)]
    lathe(part, bulb, m["lead"], 40, move((0, -1.268, -0.06)) @ rot(X, 90))


def lerp(a, b, t):
    return a + (b - a) * t


def wire(part, m, a, b, radius=0.0075, screw=True):
    """Cabo de aço com esticador e terminal junto ao ponto de baixo."""
    a, b = Vector(a), Vector(b)
    tube(part, a, b, radius, m["steel"], 6)
    if screw:
        d = (b - a).normalized()
        tube(part, a + d * 0.04, a + d * 0.22, 0.016, m["alu"], 10)
        for k in (0.04, 0.22):
            disc(part, a + d * k, d, 0.019, 0.016, m["steel"], 10, 0.003)
        disc(part, a + d * 0.30, d, 0.012, 0.05, m["steel"], 8, 0.002)


def yacht_rig(part, m):
    foot = house(MAST_Z)[4] + 0.015
    z = MAST_Z

    def section_(y, a, b):
        return [Vector((a * math.sin(t), y, z + b * math.cos(t))) for t in (2 * math.pi * i / 24 for i in range(24))]

    loft(part, [section_(foot, 0.052, 0.076), section_(7.8, 0.050, 0.072), section_(MAST_TOP, 0.036, 0.052)], m["spar"])
    # Calha da vela, pé, carlinga e ferragens.
    box(part, (0.020, MAST_TOP - 2.0, 0.012), (0, (MAST_TOP + 1.9) / 2, z - 0.060), m["graphite"], 0.003)
    box(part, (0.20, 0.050, 0.26), (0, foot - 0.020, z), m["alu"], 0.014)
    bolts(part, [(sx * 0.075, foot + 0.008, z + dz) for sx in (-1, 1) for dz in (-0.10, 0.10)], Y, m["steel"], 0.012)
    for y in (1.42, 1.85):
        box(part, (0.050, 0.070, 0.028), (0, y, AXIS_Z + 0.017), m["steel"], 0.008)
    disc(part, (0, 1.85, AXIS_Z), Y, 0.016, 0.13, m["steel"], 12, 0.003)
    for side, y in ((-1, 1.55), (1, 1.70)):
        cleat(part, (side * 0.058, y, z + 0.01), m["graphite"], rot(Z, -side * 90), 0.8)
        for k in range(3):
            ring(part, (side * 0.085, y - 0.04 - 0.012 * k, z + 0.012 * k), X, 0.085, 0.008, m["line"], 24, 6)
    # Vaus, sem abatimento para ré, com ponteiras.
    sx_, sy = SPREADER
    for side in (-1, 1):
        rows = []
        for t, half_y, half_z in ((0.0, 0.022, 0.048), (1.0, 0.012, 0.028)):
            x = side * lerp(0.035, sx_, t)
            y = lerp(sy - 0.035, sy, t)
            rows.append([Vector((x, y + half_y * math.sin(a), z + half_z * math.cos(a)))
                         for a in (2 * math.pi * i / 12 for i in range(12))])
        loft(part, rows, m["spar"])
        disc(part, (side * sx_, sy, z), Y, 0.022, 0.055, m["plain"], 12, 0.008)
        box(part, (0.030, 0.10, 0.13), (side * 0.055, sy - 0.035, z), m["steel"], 0.008)
        # Enxárcias: brandais pelos vaus e ovéns baixos.
        base = (side * CHAIN[0], deck_y(CHAIN[1], CHAIN[0]) + 0.02, CHAIN[1])
        wire(part, m, base, (side * sx_, sy, z))
        wire(part, m, (side * sx_, sy, z), (side * 0.035, 10.15, z), screw=False)
        wire(part, m, (side * (CHAIN[0] - 0.075), base[1], CHAIN[1]), (side * 0.048, sy - 0.12, z))
        box(part, (0.17, 0.018, 0.075), (side * (CHAIN[0] - 0.035), base[1] - 0.012, CHAIN[1]), m["steel"], 0.005)
        bolts(part, [(side * (CHAIN[0] - 0.035) + dx, base[1], CHAIN[1] + dz) for dx in (-0.065, 0.02)
                     for dz in (-0.024, 0.024)], Y, m["steel"], 0.007)
    # Estai de proa com enrolador, e contra-estai na grua do topo.
    low, high = FORESTAY
    wire(part, m, low, high, 0.008, screw=False)
    d = (high - low).normalized()
    disc(part, low + d * 0.20, d, 0.095, 0.022, m["graphite"], 28, 0.004)
    disc(part, low + d * 0.31, d, 0.095, 0.022, m["graphite"], 28, 0.004)
    disc(part, low + d * 0.255, d, 0.060, 0.10, m["line"], 24, 0.006)
    tube(part, low - d * 0.04, low + d * 0.20, 0.016, m["steel"], 10)
    tube(part, low + d * 0.31, low + d * 0.44, 0.030, m["alu"], 12)
    box(part, (0.030, 0.085, 0.060), (0, high.y - 0.01, high.z - 0.025), m["steel"], 0.008)
    for side in (-1, 1):
        box(part, (0.022, 0.080, 0.045), (side * 0.040, 10.15, z), m["steel"], 0.007)
    wire(part, m, BACKSTAY[0], BACKSTAY[1])
    # Topo do mastro.
    box(part, (0.085, 0.045, 0.46), (0, MAST_TOP + 0.008, 0.245), m["spar"], 0.012)
    for dz in (0.02, 0.43):
        disc(part, (0, MAST_TOP - 0.02, dz), X, 0.030, 0.035, m["graphite"], 16, 0.004)
    disc(part, (0, MAST_TOP + 0.050, z), Y, 0.028, 0.045, m["strobe"], 16, 0.006)
    disc(part, (0, MAST_TOP + 0.084, z), Y, 0.034, 0.024, m["graphite"], 16, 0.004)
    tube(part, (0, MAST_TOP + 0.02, 0.10), (0, MAST_TOP + 0.085, 0.10), 0.006, m["steel"], 8)
    panel(part, [(0, MAST_TOP + 0.085, 0.14), (0.07, MAST_TOP + 0.085, -0.02), (0, MAST_TOP + 0.085, 0.01),
                 (-0.07, MAST_TOP + 0.085, -0.02)], 0.006, m["dark"])
    # Luz de fundear/motor a meia altura.
    disc(part, (0, 6.6, z + 0.092), Y, 0.026, 0.055, m["lamp"], 14, 0.006)
    box(part, (0.04, 0.02, 0.05), (0, 6.565, z + 0.078), m["graphite"], 0.004)


# ---------------------------------------------------------------- velas

def sail_surface(part, rows, mats, thick=0.008):
    """Vela como sólido fino fechado. `rows[k][i]` é a superfície média; `mats(k, i)` pinta as duas faces."""
    nk, ni = len(rows), len(rows[0])
    verts = [p + Vector((thick / 2, 0, 0)) for row in rows for p in row]
    back = len(verts)
    verts += [p - Vector((thick / 2, 0, 0)) for row in rows for p in row]
    faces, colours = [], []
    for k in range(nk - 1):
        for i in range(ni - 1):
            a, b, c, d = k * ni + i, k * ni + i + 1, (k + 1) * ni + i + 1, (k + 1) * ni + i
            colour = mats(k, i)
            # O pano vai da testa (i = 0) para ré (-z): nesta ordem a normal aponta a bombordo (+x).
            faces += [[a, b, c, d], [back + d, back + c, back + b, back + a]]
            colours += [colour, colour]
    border = ([i for i in range(ni)] + [k * ni + ni - 1 for k in range(1, nk)] +
              [(nk - 1) * ni + i for i in range(ni - 2, -1, -1)] + [k * ni for k in range(nk - 2, 0, -1)])
    for a, b in zip(border, border[1:] + border[:1]):
        faces.append([b, a, back + a, back + b])
        colours.append(mats(0, 0))
    for colour in dict.fromkeys(colours):
        part.add(verts, [f for f, c in zip(faces, colours) if c is colour], colour, orient=False)


def camber(s, depth):
    """Flecha do pano: nula na testa e na valuma, máxima perto de 40 por cento da corda."""
    return depth * (s ** 0.75 * (1.0 - s) ** 1.15) / 0.269


def rows_between(count, seams, width):
    """Alturas relativas, com pares apertados nas costuras. Devolve também quais os panos de costura."""
    plain = [i / count for i in range(count + 1)]
    levels = sorted([u for u in plain if all(abs(u - q) > width * 2 for q in seams)] +
                    [u for q in seams for u in (q - width, q + width)])
    marked = [any(abs((a + b) / 2 - q) < width for q in seams) for a, b in zip(levels, levels[1:])]
    return levels, marked


MAIN = {"tack": 1.97, "head": 9.98, "clew_y": 2.02, "clew_z": -2.46, "top": 0.13, "roach": 0.21}


def main_point(u, s, lift=0.0):
    """Ponto da vela grande: `u` sobe da esteira ao tope, `s` vai da testa à valuma."""
    g = MAIN
    y_lead = lerp(g["tack"], g["head"], u)
    y_leech = lerp(g["clew_y"], g["head"], u)
    z_leech = lerp(g["clew_z"], AXIS_Z - g["top"], u) - g["roach"] * math.sin(math.pi * u) ** 0.9
    chord = AXIS_Z - z_leech
    depth = chord * 0.095 * (0.30 + 0.70 * min(1.0, u / 0.22)) * (1.0 - 0.35 * u)
    return Vector((camber(s, depth) + lift, lerp(y_lead, y_leech, s), lerp(AXIS_Z - 0.008, z_leech, s)))


def mainsail(part, m):
    seams = [0.125, 0.25, 0.375, 0.50, 0.625, 0.75, 0.875]
    levels, marked = rows_between(40, seams, 0.0022)
    across = [0.0, 0.012, 0.05, 0.10, 0.17, 0.25, 0.34, 0.43, 0.53, 0.63, 0.73, 0.82, 0.90, 0.965, 1.0]
    rows = [[main_point(u, s) for s in across] for u in levels]

    def paint(k, i):
        u, s = (levels[k] + levels[k + 1]) / 2, (across[i] + across[i + 1]) / 2
        if marked[k]:
            return m["sail_seam"]
        if (u < 0.07 and (s < 0.17 or s > 0.83)) or (u > 0.93):
            return m["sail_patch"]
        return m["sail"]

    sail_surface(part, rows, paint)
    # Talas com bolsa, dos dois lados.
    for u in (0.19, 0.44, 0.69, 0.86):
        start = 0.58 if u < 0.8 else 0.02
        for lift in (-0.008, 0.008):
            sweep(part, [main_point(u + 0.012 * (1 - s), s, lift) for s in np.linspace(start, 0.995, 12).tolist()], 0.0085,
                  m["sail_patch"], 6)
    # Rizes: olhais e tarefas de cada lado.
    for u in (0.135, 0.265):
        for s in (0.14, 0.34, 0.54, 0.74, 0.92):
            p = main_point(u, s)
            for lift in (-0.0065, 0.0065):
                disc(part, p + X * lift, X, 0.022, 0.005, m["sail_patch"], 10, 0.001)
                tube(part, p + X * lift * 1.4, p + Vector((lift * 2.6, -0.17, 0)), 0.005, m["line"], 5)
    # Tralha, garrunchos e prancha do tope.
    sweep(part, [main_point(u, 0.0) for u in np.linspace(0, 1, 24).tolist()], 0.010, m["sail_seam"], 6)
    sweep(part, [main_point(0.0, s) for s in np.linspace(0, 1, 16).tolist()], 0.010, m["sail_seam"], 6)
    sweep(part, [main_point(u, 1.0) for u in np.linspace(0, 1, 30).tolist()], 0.007, m["sail_patch"], 6)
    for u in np.linspace(0.02, 0.98, 15).tolist():
        p = main_point(u, 0.0)
        box(part, (0.022, 0.045, 0.026), (0, p.y, p.z - 0.004), m["dark"], 0.006)
    head = [[main_point(u, s) for s in (0.0, 0.25, 0.5, 0.75, 0.92)] for u in (0.962, 0.981, 1.0)]
    sail_surface(part, head, lambda k, i: m["spar"], 0.018)


def yacht_boom(part, m):
    mainsail(part, m)
    y = 1.885
    rows = []
    for z, a, b in ((0.195, 0.030, 0.042), (0.12, 0.042, 0.062), (-2.46, 0.042, 0.062), (-2.56, 0.034, 0.050)):
        rows.append([Vector((a * math.copysign(abs(math.sin(t)) ** 0.6, math.sin(t)),
                             y + b * math.copysign(abs(math.cos(t)) ** 0.6, math.cos(t)), z))
                     for t in (2 * math.pi * i / 24 for i in range(24))])
    loft(part, rows, m["spar"])
    # Peça fundida de topo e ferragem da charneira, sobre o eixo.
    loft(part, [[Vector((a, b, c)) for a, b in ((-0.022, low_), (0.022, low_), (0.022, 1.912), (-0.022, 1.912))]
                for c, low_ in ((0.085, 1.835), (0.150, 1.792), (0.198, 1.792))], m["steel"])
    for dy in (-0.052, 0.052):
        box(part, (0.050, 0.016, 0.10), (0, y - 0.035 + dy, AXIS_Z - 0.040), m["steel"], 0.004)
        disc(part, (0, y - 0.035 + dy, AXIS_Z), Y, 0.026, 0.016, m["steel"], 14, 0.003)
    box(part, (0.096, 0.135, 0.05), (0, y, -2.575), m["graphite"], 0.012)
    for dy in (-0.028, 0.028):
        disc(part, (0, y + dy, -2.605), X, 0.024, 0.022, m["alu"], 14, 0.003)
    # Cunho do punho da escota e amarrilhos.
    tube(part, (0, MAIN["clew_y"], MAIN["clew_z"]), (0, y + 0.06, -2.55), 0.007, m["line"], 6)
    for u in np.linspace(0.06, 0.80, 5).tolist():
        p = main_point(0.0, u)
        box(part, (0.030, p.y - y - 0.052, 0.030), (0, (p.y + y + 0.055) / 2, p.z), m["sail_patch"], 0.006)
    # Cabos de rizo ao longo da retranca.
    for sx, mat in ((-1, m["throw"]), (1, m["line"])):
        tube(part, (sx * 0.046, y - 0.015, 0.08), (sx * 0.046, y - 0.015, -2.50), 0.007, mat, 6)
        cleat(part, (sx * 0.044, y + 0.004, -0.30), m["graphite"], rot(Z, -sx * 90), 0.6)
    # Contra-escota rígida: a ponta de baixo fica sobre o eixo de rotação.
    low = Vector((0, 1.385, AXIS_Z))
    high = Vector((0, y - 0.066, -0.52))
    d = (high - low).normalized()
    disc(part, low, Y, 0.0115, 0.05, m["steel"], 12, 0.003)
    tube(part, low, low.lerp(high, 0.55), 0.024, m["spar"], 12)
    tube(part, low.lerp(high, 0.55), high - d * 0.02, 0.016, m["steel"], 10)
    block(part, m, high + Vector((0, -0.01, 0)), 0.8)
    block(part, m, low + d * 0.14 + Vector((0, -0.035, 0)), 0.7)
    for z in (-1.80, -2.22):
        box(part, (0.035, 0.028, 0.08), (0, y - 0.072, z), m["steel"], 0.006)
    block(part, m, (0, y - 0.130, -2.22), 1.1)
    block(part, m, (0, y - 0.120, -1.80), 0.9)


def stay_z(y):
    low, high = FORESTAY
    return lerp(low.z, high.z, (y - low.y) / (high.y - low.y))


JIB = {"tack": 1.64, "head": 8.85, "clew": (1.02, 1.98)}


def jib_point(u, s, lift=0.0):
    """Ponto da genoa: `u` sobe da esteira ao tope, `s` vai da testa (no estai) à valuma."""
    g = JIB
    luff_y = lerp(g["tack"], g["head"], u)
    luff = Vector((0, luff_y, stay_z(luff_y) - 0.004))
    head_y = g["head"] - 0.03
    leech = Vector((0, lerp(g["clew"][1], head_y, u), lerp(g["clew"][0], stay_z(head_y) - 0.085, u)))
    leech.z += 0.05 * math.sin(math.pi * u)
    p = luff.lerp(leech, s)
    chord = (leech - luff).length
    p.x = camber(s, chord * 0.10 * (0.45 + 0.55 * min(1.0, u / 0.2))) + lift
    return p


def yacht_jib(part, m):
    seams = [1 / 7, 2 / 7, 3 / 7, 4 / 7, 5 / 7, 6 / 7]
    levels, marked = rows_between(34, seams, 0.0024)
    across = [0.0, 0.03, 0.08, 0.15, 0.23, 0.32, 0.42, 0.52, 0.62, 0.72, 0.81, 0.89, 0.945, 1.0]
    rows = [[jib_point(u, s) for s in across] for u in levels]

    def paint(k, i):
        u, s = (levels[k] + levels[k + 1]) / 2, (across[i] + across[i + 1]) / 2
        if i == len(across) - 2 or (k == 0):
            return m["uv_strip"]
        if marked[k]:
            return m["sail_seam"]
        if (u < 0.08 and (s < 0.15 or s > 0.80)) or u > 0.93:
            return m["sail_patch"]
        return m["sail"]

    sail_surface(part, rows, paint)
    # Manga da testa sobre o estai, do tambor do enrolador ao tope.
    low, high = FORESTAY
    d = (high - low).normalized()
    top = (JIB["head"] + 0.12 - low.y) / d.y
    tube(part, low + d * 0.62, low + d * top, 0.021, m["spar"], 10)
    for k in (0.635, top - 0.01):
        disc(part, low + d * k, d, 0.030, 0.04, m["graphite"], 14, 0.004)
    sweep(part, [jib_point(u, 1.0) for u in np.linspace(0, 1, 28).tolist()], 0.007, m["uv_strip"], 6)
    sweep(part, [jib_point(0.0, s) for s in np.linspace(0, 1, 16).tolist()], 0.007, m["uv_strip"], 6)
    clew = jib_point(0.0, 1.0)
    for lift in (-0.008, 0.008):
        disc(part, jib_point(0.015, 0.975) + X * lift, X, 0.040, 0.006, m["steel"], 16, 0.001)
    ring(part, clew + Vector((0, -0.02, -0.03)), X, 0.028, 0.008, m["steel"], 16, 6)
    # Pontas curtas das escotas, presas ao punho.
    for sx in (-1, 1):
        sweep(part, [clew + Vector((0, -0.03, -0.03)), clew + Vector((sx * 0.05, -0.14, -0.05)),
                     clew + Vector((sx * 0.08, -0.34, -0.06))], 0.010, m["line"], 6)
    # Indicadores de escoamento.
    for u in (0.25, 0.50, 0.72):
        for lift, mat in ((0.0075, m["red"]), (-0.0075, m["green"])):
            p = jib_point(u, 0.16, lift)
            tube(part, p, jib_point(u, 0.24, lift) + Vector((0, -0.01, 0)), 0.0035, mat, 4)


def yacht_rudder(part, m):
    """Leme de pá suspensa, madre vertical e cana."""
    z = -3.15
    rows = []
    for y, lead, chord, thick in ((-0.135, 0.110, 0.440, 0.064), (-0.35, 0.120, 0.450, 0.060), (-0.75, 0.100, 0.380, 0.048),
                                  (-0.98, 0.075, 0.300, 0.034), (-1.03, 0.040, 0.220, 0.016)):
        profile = ((0.0, 0.0), (0.04, 0.34), (0.16, 0.50), (0.34, 0.52), (0.60, 0.33), (0.82, 0.14), (1.0, 0.02))
        ring_ = [Vector((t * thick, y, z + lead - u * chord)) for u, t in profile]
        ring_ += [Vector((-t * thick, y, z + lead - u * chord)) for u, t in reversed(profile[1:])]
        rows.append(ring_)
    loft(part, rows, m["antifoul"])
    tube(part, (0, -0.16, z), (0, 0.80, z), 0.034, m["steel"], 18)
    box(part, (0.090, 0.17, 0.13), (0, 0.845, z), m["alu"], 0.024)
    disc(part, (0, 0.938, z), Y, 0.030, 0.022, m["steel"], 16, 0.004)
    bolts(part, [(sx * 0.047, 0.845 + dy, z) for sx in (-1, 1) for dy in (-0.04, 0.04)], X, m["steel"], 0.012)
    # Cana em madeira laminada, com extensor.
    rows = []
    for dz, y, a, b in ((0.04, 0.860, 0.030, 0.042), (0.30, 0.885, 0.027, 0.034), (0.75, 0.925, 0.022, 0.026),
                        (1.02, 0.945, 0.019, 0.022), (1.10, 0.950, 0.024, 0.027), (1.14, 0.952, 0.012, 0.014)):
        rows.append([Vector((a * math.sin(t), y + b * math.cos(t), z + dz)) for t in (2 * math.pi * i / 16 for i in range(16))])
    loft(part, rows, m["teak"])
    tube(part, (0.0, 0.972, z + 0.98), (0.17, 0.955, z + 0.55), 0.012, m["graphite"], 10)
    ball(part, (0.17, 0.955, z + 0.55), 0.022, m["dark"], 10, 8)
    disc(part, (0, 0.966, z + 0.98), Y, 0.014, 0.024, m["steel"], 10, 0.003)


def garajau(out):
    reset()
    m = palette()
    hull = Part()
    yacht_hull(hull, m)
    yacht_cockpit(hull, m)
    yacht_house(hull, m)
    yacht_deck(hull, m)
    yacht_rails(hull, m)
    yacht_appendages(hull, m)
    yacht_rig(hull, m)
    finish("Chassis", (0, 0, 0), hull)
    boom = Part()
    yacht_boom(boom, m)
    finish("Boom", (0, 1.85, AXIS_Z), boom, 40)
    jib = Part()
    yacht_jib(jib, m)
    finish("Jib", FORESTAY[0], jib, 40)
    rudder = Part()
    yacht_rudder(rudder, m)
    finish("Rudder", (0, 0, -3.15), rudder)
    export(out / "garajau.glb")
    return out / "garajau.glb"


# ---------------------------------------------------------------- principal

MODELS = {"roaz": roaz, "garajau": garajau}


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    out, wanted = Path(args[0]), args[1:] or list(MODELS)
    out.mkdir(parents=True, exist_ok=True)
    made = [MODELS[name](out) for name in wanted]
    for path in made:
        report(path)


if __name__ == "__main__":
    main()
