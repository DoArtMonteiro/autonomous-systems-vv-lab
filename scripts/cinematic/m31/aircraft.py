"""Duas aeronaves fictícias em GLB: pelicano (hidroavião de asa alta com motor em estrela) e libelinha
(helicóptero ligeiro de turbina).

    blender --factory-startup --disable-autoexec --background --python-exit-code 1 \
        --python aircraft.py -- <pasta_saida> [pelicano libelinha]

Geometria, materiais e texturas gerados integralmente por este guião, sem aleatoriedade sem semente. Não
reproduzem produtos reais. Usa os auxiliares de ../m28.

Toda a geometria é escrita como em vehicles.py (x = esquerda, y = cima, z = frente, em metros) e sai rodada
180 graus, com o nariz em -z. A origem fica na linha de centro, por baixo do centro de massa: na linha de
água dos flutuadores (pelicano) ou no plano inferior dos patins (libelinha).
"""
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m28"))
from vehicles import (X, Y, Z, Part, box, disc, export, frame, image, lathe, loft, material, move,  # noqa: E402
                      panel, report, reset, ring, rot, sweep, tube)
from vehicles28 import TURN, ball, band, north, seam_map, section, skin, spline, strut  # noqa: E402


# ---------------------------------------------------------------- materiais

def wear_map(size=512, seed=11):
    """Desgaste de rugosidade: manchas em três escalas e escorrimentos, repetível."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size] / size
    value = np.zeros((size, size))
    for cells, weight in ((4, 0.5), (12, 0.3), (48, 0.2)):
        grid = rng.random((cells, cells))
        gx, gy = xx * cells, yy * cells
        i, j = gx.astype(int) % cells, gy.astype(int) % cells
        fx, fy = gx % 1.0, gy % 1.0
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        i1, j1 = (i + 1) % cells, (j + 1) % cells
        value += weight * ((grid[j, i] * (1 - fx) + grid[j, i1] * fx) * (1 - fy)
                           + (grid[j1, i] * (1 - fx) + grid[j1, i1] * fx) * fy)
    streak = np.repeat(rng.random((1, size // 4)), 4, axis=1)
    value = 0.82 * value + 0.18 * streak
    value = (value - value.min()) / (value.max() - value.min())
    out = np.ones((size, size, 3), np.float32)
    out[..., 1] = 0.62 + 0.38 * value
    return image("wear", out)


def worn(name, color, metal=0.0, rough=0.4, seams=0.55):
    """Tinta com juntas de painéis (mapa de normais) e desgaste na rugosidade (canal G)."""
    found = bpy.data.materials.get(name)
    if found:
        return found
    normal = (bpy.data.images.get("seams") or seam_map()) if seams else None
    m = material(name, color, metal, rough, normal, seams)
    wear = bpy.data.images.get("wear") or wear_map()
    tree = m.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = wear
    split = tree.nodes.new("ShaderNodeSeparateColor")
    scale = tree.nodes.new("ShaderNodeMath")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = min(1.0, rough / 0.81)
    tree.links.new(tex.outputs["Color"], split.inputs["Color"])
    tree.links.new(split.outputs["Green"], scale.inputs[0])
    tree.links.new(scale.outputs[0], shader.inputs["Roughness"])
    return m


def glazing(name, color, alpha):
    m = material(name, color, 0.0, 0.04)
    shader = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Alpha"].default_value = alpha
    m.surface_render_method = "BLENDED"
    return m


def common():
    return {
        "glass": glazing("air_glass", (0.14, 0.26, 0.32), 0.30),
        "lamp_glass": glazing("air_lamp_glass", (0.60, 0.70, 0.75), 0.30),
        "alu": material("air_alu", (0.60, 0.61, 0.63), 0.92, 0.36),
        "steel": material("air_steel", (0.38, 0.39, 0.41), 0.95, 0.30),
        "iron": material("air_engine", (0.085, 0.088, 0.095), 0.75, 0.44),
        "case": material("air_crankcase", (0.20, 0.22, 0.24), 0.7, 0.40),
        "burnt": material("air_exhaust", (0.16, 0.085, 0.045), 0.85, 0.52),
        "graphite": material("air_graphite", (0.050, 0.053, 0.060), 0.35, 0.46),
        "dark": material("air_black", (0.010, 0.010, 0.012), 0.05, 0.62),
        "rubber": material("air_rubber", (0.016, 0.016, 0.017), 0.0, 0.90),
        "dial": material("air_dial", (0.004, 0.004, 0.005), 0.0, 0.25),
        "mark": material("air_marking", (0.72, 0.72, 0.68), 0.0, 0.55),
        "lamp": material("air_landing_lamp", (0.92, 0.93, 0.95), 0.2, 0.10, emit=(0.75, 0.74, 0.68)),
        "paint_red": material("air_red_paint", (0.30, 0.008, 0.006), 0.1, 0.45),
        "red": material("air_nav_red", (0.55, 0.012, 0.008), 0.0, 0.2, emit=(1.0, 0.02, 0.01)),
        "green": material("air_nav_green", (0.008, 0.50, 0.12), 0.0, 0.2, emit=(0.02, 1.0, 0.18)),
        "white_light": material("air_nav_white", (0.85, 0.87, 0.90), 0.0, 0.2, emit=(0.9, 0.92, 1.0)),
    }


# ---------------------------------------------------------------- auxiliares

LIGHTS = {}


def light(model, name, at):
    """Regista a posição de um farol em coordenadas exportadas."""
    p = TURN @ Vector(at)
    LIGHTS.setdefault(model, []).append((name, tuple(round(v, 3) + 0.0 for v in p)))


def repaint(part, start, pick):
    """Muda o material das faces acrescentadas desde `start`: pick(centro) -> material ou None."""
    for f in range(start, len(part.faces)):
        face = part.faces[f]
        mat = pick(sum((part.verts[i] for i in face), Vector()) / len(face))
        if mat:
            part.mats[f] = mat


def inset(ring_, depth):
    """Desloca um anel (plano xy, anti-horário visto de +z) para dentro."""
    n = len(ring_)
    out = []
    for i, p in enumerate(ring_):
        normals = []
        for a, b in ((ring_[i - 1], p), (p, ring_[(i + 1) % n])):
            d = Vector((b.x - a.x, b.y - a.y, 0))
            if d.length > 1e-6:
                d.normalize()
                normals.append(Vector((d.y, -d.x, 0)))
        normal = sum(normals, Vector())
        if normal.length < 1e-6:
            out.append(p.copy())
            continue
        normal.normalize()
        out.append(p - normal * depth / max(0.5, normal.dot(normals[0])))
    return out


def glazed(part, rings, kind, liner, glass, seal, thick=0.032):
    """Casco com parede: pele exterior, forro interior, aberturas com aro e vidros separados.

    `rings` por ordem crescente de z; `kind(k, i, centro)` devolve o material exterior ou None numa janela.
    """
    n, count = len(rings[0]), len(rings)
    inner = [inset(r, thick) for r in rings]
    for r, shift in ((inner[0], thick), (inner[-1], -thick)):
        for p in r:
            p.z += shift
    pane = [inset(r, thick * 0.3) for r in rings]
    cells = {}
    for k in range(count - 1):
        for i in range(n):
            j = (i + 1) % n
            centre = (rings[k][i] + rings[k][j] + rings[k + 1][i] + rings[k + 1][j]) / 4
            cells[k, i] = kind(k, i, centre)
    verts = [v for r in rings for v in r] + [v for r in inner for v in r] + [v for r in pane for v in r]
    skin_at, liner_at, pane_at = 0, count * n, 2 * count * n

    def quad(base, k, i):
        j = (i + 1) % n
        return [base + k * n + i, base + k * n + j, base + (k + 1) * n + j, base + (k + 1) * n + i]

    faces, mats = [], []
    for (k, i), mat in cells.items():
        if mat is not None:
            faces.append(quad(skin_at, k, i))
            mats.append(mat)
            faces.append(quad(liner_at, k, i)[::-1])
            mats.append(liner)
            continue
        faces.append(quad(pane_at, k, i))
        mats.append(glass)
        out, into = quad(skin_at, k, i), quad(liner_at, k, i)
        neighbours = ((k - 1, i), (k, (i + 1) % n), (k + 1, i), (k, (i - 1) % n))
        for e, other in enumerate(neighbours):
            if other in cells and cells[other] is None:
                continue
            a, b = e, (e + 1) % 4
            faces.append([out[a], out[b], into[b], into[a]])
            mats.append(seal)
    nose = [skin_at + (count - 1) * n + i for i in range(n)]
    tail = [skin_at + i for i in range(n)][::-1]
    faces += [nose, tail, [liner_at + (count - 1) * n + i for i in range(n)][::-1], [liner_at + i for i in range(n)]]
    mats += [kind(count - 2, 0, rings[-1][0]) or seal, kind(0, 0, rings[0][0]) or seal, liner, liner]
    used = sorted({i for f in faces for i in f})
    index = {old: new for new, old in enumerate(used)}
    base = len(part.verts)
    part.verts += [Vector(verts[i]) for i in used]
    part.faces += [[base + index[i] for i in f] for f in faces]
    part.mats += mats


def side_x(ring_, y):
    """Meia largura do lado +x de um anel à altura y."""
    half = ring_[:len(ring_) // 2]
    if y <= half[0].y:
        return half[0].x
    for a, b in zip(half, half[1:]):
        if a.y <= y <= b.y:
            return a.x + (b.x - a.x) * (y - a.y) / max(b.y - a.y, 1e-6)
    return half[-1].x


def outline(part, ring_at, side, z0, z1, y0, y1, mat, radius=0.007, lift=0.003):
    """Junta de porta assente na superfície, com cantos arredondados."""
    corner = 0.08
    path = []
    for zc, yc, a0 in ((z1 - corner, y1 - corner, 0), (z0 + corner, y1 - corner, 90), (z0 + corner, y0 + corner, 180),
                       (z1 - corner, y0 + corner, 270)):
        for i in range(4):
            a = math.radians(a0 + 30 * i)
            path.append((zc + corner * math.cos(a), yc + corner * math.sin(a)))
    dense = []
    for i, (za, ya) in enumerate(path):
        zb, yb = path[(i + 1) % len(path)]
        steps = max(1, int(math.hypot(zb - za, yb - ya) / 0.09))
        dense += [(za + (zb - za) * s / steps, ya + (yb - ya) * s / steps) for s in range(steps)]
    sweep(part, [(side * (side_x(ring_at(z), y) + lift), y, z) for z, y in dense], radius, mat, 5, closed=True)


def naca(u, thick, camber):
    """Semiespessura e linha média de um perfil, em frações da corda."""
    u = min(max(u, 0.0), 1.0)
    half = 5 * thick * (0.2969 * math.sqrt(u) - 0.1260 * u - 0.3516 * u**2 + 0.2843 * u**3 - 0.1036 * u**4)
    p = 0.4
    if not camber:
        return half, 0.0
    mean = camber / p**2 * (2 * p * u - u * u) if u < p else camber / (1 - p)**2 * (1 - 2 * p + 2 * p * u - u * u)
    return half, mean


COVE_STEPS = 7


def section_fixed(le, te, thick, camber, hinge=None):
    """Contorno [(z, v)] de um perfil; com `hinge` (z) termina num rebaixo côncavo à frente da charneira."""
    chord = le - te
    if hinge is None:
        us = [1.0, 0.86, 0.7, 0.52, 0.35, 0.22, 0.12, 0.055, 0.018]
        upper = [(le - u * chord, (naca(u, thick, camber)[1] + naca(u, thick, camber)[0]) * chord) for u in us]
        lower = [(le - u * chord, (naca(u, thick, camber)[1] - naca(u, thick, camber)[0]) * chord) for u in us[::-1]]
        return upper + [(le, 0.0)] + lower
    uh = (le - hinge) / chord
    half, mean = naca(uh, thick, camber)
    radius = half * chord + 0.014
    ue = uh - radius * 0.57 / chord
    us = [ue * f for f in (1.0, 0.86, 0.7, 0.52, 0.35, 0.22, 0.12, 0.055, 0.018)]
    upper = [(le - u * chord, (naca(u, thick, camber)[1] + naca(u, thick, camber)[0]) * chord) for u in us]
    lower = [(le - u * chord, (naca(u, thick, camber)[1] - naca(u, thick, camber)[0]) * chord) for u in us[::-1]]
    cove = [(hinge + radius * math.cos(a), mean * chord + radius * math.sin(a))
            for a in (math.radians(-55 + 110 * i / COVE_STEPS) for i in range(1, COVE_STEPS))]
    return upper + [(le, 0.0)] + lower + cove


def section_flap(le, te, thick, camber, hinge):
    """Superfície móvel: nariz redondo centrado na charneira e bordo de fuga afiado."""
    chord = le - te
    uh = (le - hinge) / chord
    half, mean = naca(uh, thick, camber)
    radius = half * chord
    nose = [(hinge + radius * math.cos(a), mean * chord + radius * math.sin(a))
            for a in (math.radians(90 - 22.5 * i) for i in range(9))]
    us = [uh + (1 - uh) * f for f in (0.22, 0.5, 0.78, 1.0)]
    lower = [(le - u * chord, (naca(u, thick, camber)[1] - naca(u, thick, camber)[0]) * chord) for u in us]
    upper = [(le - u * chord, (naca(u, thick, camber)[1] + naca(u, thick, camber)[0]) * chord) for u in us[::-1]]
    return nose + lower + upper


def hinge_line(le, te, thick, camber, hinge):
    """Altura da charneira acima da corda."""
    chord = le - te
    return naca((le - hinge) / chord, thick, camber)[1] * chord


def span_loft(part, outlines, mat, pick=None, vertical=False):
    """Liga perfis [(posição na envergadura, altura base, contorno)] numa asa (x) ou numa deriva (y)."""
    rings = []
    for s, base, points in outlines:
        rings.append([Vector((v, s, z)) if vertical else Vector((s, base + v, z)) for z, v in points])
    skin(part, rings, pick or (lambda k, i, c: mat), mat)
    if pick:
        for face in (-2, -1):
            corners_ = part.faces[face]
            part.mats[face] = pick(0, 0, sum((part.verts[i] for i in corners_), Vector()) / len(corners_)) or mat


def blade(part, along, motion, thrust, stations, pick, cone=0.0, centre=Vector()):
    """Pá com perfil: estações (raio, corda, espessura relativa, passo em graus)."""
    us = (1.0, 0.8, 0.6, 0.4, 0.24, 0.12, 0.05, 0.012, 0.0)
    rings = []
    for r, chord, thick, pitch in stations:
        t = math.radians(pitch)
        lead = motion * math.cos(t) + thrust * math.sin(t)
        up = thrust * math.cos(t) - motion * math.sin(t)
        points = [(u, naca(u, thick, 0)[0] + 0.001) for u in us] + [(u, -naca(u, thick, 0)[0] - 0.001) for u in us[-2::-1]]
        origin = centre + along * r + thrust * (r * math.tan(math.radians(cone)))
        rings.append([origin + lead * ((0.28 - u) * chord) + up * (v * chord) for u, v in points])
    skin(part, rings, lambda k, i, c: pick(stations[k][0], stations[k + 1][0], i), pick(0, 0, 0))


def hull(part, at, axis, radius, mat, sides=20):
    """Calote para luzes."""
    m = frame(at, axis) @ Matrix.Rotation(math.pi / 2, 4, "X")
    lathe(part, [(0, 0), (radius, 0), (radius * 0.85, radius * 0.5), (radius * 0.5, radius * 0.85), (0, radius)], mat, sides, m)


def gauge(part, at, radius, m, angle):
    """Instrumento virado para trás (-z), com aro, marcas e ponteiro."""
    at = Vector(at)
    disc(part, at, Z, radius, 0.022, m["alu"], 20, 0.004)
    disc(part, at - Z * 0.0115, Z, radius * 0.84, 0.004, m["dial"], 20, 0.001)
    for k in range(8):
        a = math.radians(45 * k)
        d = Vector((math.cos(a), math.sin(a), 0))
        box(part, (0.004, 0.012, 0.002), at + d * radius * 0.66 - Z * 0.0145, m["mark"], 0.0005,
            rot(Z, math.degrees(a) - 90))
    a = math.radians(angle)
    tip = at + Vector((math.cos(a), math.sin(a), 0)) * radius * 0.66 - Z * 0.016
    tube(part, at - Z * 0.016, tip, 0.0032, m["mark"], 5)


# ================================================================ PELICANO

WING_Y, WING_LE, CHORD = 2.765, 0.55, 1.60
WING_THICK, WING_CAMBER = 0.125, 0.028
FLAP_HINGE, AILERON_HINGE = WING_LE - 0.745 * CHORD, WING_LE - 0.755 * CHORD
FLAP_SPAN, AILERON_SPAN = (0.82, 4.00), (4.08, 6.74)
ENGINE_Y, PROP_Z = 1.70, 3.03
FLOAT_X = 1.45
WATER_HINGE = -4.37
ELEVATOR_HINGE, RUDDER_HINGE, TAIL_Y = -5.40, -5.56, 2.02

PEL_KNOTS = ((-5.50, 0.035, 1.80, 2.03), (-4.60, 0.14, 1.68, 2.13), (-3.40, 0.32, 1.45, 2.27),
             (-2.20, 0.52, 1.20, 2.46), (-1.40, 0.65, 1.07, 2.63), (-0.80, 0.70, 1.02, 2.70), (0.30, 0.70, 1.02, 2.71),
             (1.10, 0.69, 1.02, 2.69), (1.35, 0.68, 1.03, 2.49), (1.62, 0.66, 1.06, 2.25), (2.08, 0.60, 1.14, 2.27))
PEL_Z = (-5.50, -5.20, -4.70, -4.10, -3.40, -2.75, -2.20, -1.75, -1.42, -1.31, -1.00, -0.70, -0.57, -0.19, 0.20, 0.33,
         0.70, 1.08, 1.17, 1.28, 1.40, 1.52, 1.61, 1.76, 1.92, 2.08)
PEL_WINDOWS = ((-1.31, -0.70), (-0.57, 0.20), (0.33, 1.08))


def pel_ring(z):
    """Secção da fuselagem com níveis de altura absolutos, para a pintura e as janelas seguirem retas."""
    w, low, high = spline(PEL_KNOTS, z)
    levels = [low, low + 0.05, low + 0.18, 1.55, 1.615, 1.81, 2.12, 2.43]
    widths = [0.50, 0.84, 0.975, 1.0, 1.0, 1.0, 0.99, 0.95]
    for i in range(1, len(levels)):
        levels[i] = max(levels[i - 1] + 0.012, min(levels[i], high - (11 - i) * 0.014))
    head = levels[-1]
    levels += [head + (high - head) * 0.55, head + (high - head) * 0.86, high]
    widths += [0.84, 0.60, 0.06]
    points = [Vector((w * a, y, z)) for a, y in zip(widths, levels)]
    # Junto à parede de fogo a secção arredonda até caber na capota do motor.
    blend = min(max((z - 1.25) / 0.83, 0.0), 1.0)
    if blend:
        centre = Vector((0, ENGINE_Y, z))
        for i, p in enumerate(points):
            d = p - centre
            if d.length > 0.60:
                points[i] = p.lerp(centre + d.normalized() * 0.60, blend)
    return points + [Vector((-p.x, p.y, p.z)) for p in reversed(points)]


def pel_paints():
    return {
        "cream": worn("pel_cream", (0.76, 0.66, 0.43), 0.05, 0.36),
        "red": worn("pel_oxblood", (0.20, 0.010, 0.016), 0.30, 0.30),
        "gold": material("pel_gold", (0.70, 0.40, 0.045), 0.75, 0.32),
        "float": worn("pel_float_alloy", (0.50, 0.52, 0.53), 0.75, 0.42),
        "keel": worn("pel_float_keel", (0.070, 0.078, 0.085), 0.45, 0.55),
        "liner": material("pel_liner", (0.14, 0.17, 0.12), 0.0, 0.75),
        "leather": material("pel_leather", (0.30, 0.105, 0.030), 0.0, 0.55),
        "floor": material("pel_floor", (0.055, 0.045, 0.035), 0.0, 0.80),
        "panel": material("pel_panel", (0.025, 0.030, 0.026), 0.2, 0.50),
    }


def pel_seat(part, x, z, width, p, m):
    box(part, (width, 0.085, 0.42), (x, 1.53, z), p["leather"], 0.035)
    back = rot(X, -9)
    box(part, (width, 0.56, 0.085), (x, 1.86, z - 0.245), p["leather"], 0.035, back)
    box(part, (width * 0.55, 0.14, 0.07), (x, 2.20, z - 0.31), p["leather"], 0.03, back)
    for sx in (-1, 1):
        for dz in (-0.17, 0.17):
            tube(part, (x + sx * (width / 2 - 0.05), 1.24, z + dz), (x + sx * (width / 2 - 0.05), 1.50, z + dz * 0.8), 0.014,
                 m["alu"], 8)
        sweep(part, [(x + sx * width * 0.24, 2.12, z - 0.235), (x + sx * width * 0.24, 1.86, z - 0.19),
                     (x + sx * width * 0.20, 1.60, z - 0.13), (x + sx * width * 0.06, 1.585, z + 0.0)], 0.012, m["dark"], 6, 0.05)
    box(part, (0.07, 0.022, 0.05), (x, 1.590, z + 0.0), m["alu"], 0.006)


def pel_cabin(part, p, m):
    box(part, (1.20, 0.04, 2.95), (0, 1.22, 0.08), p["floor"], 0.008)
    for z in (-1.0, -0.5, 0.0, 0.5, 1.0):
        box(part, (1.00, 0.006, 0.018), (0, 1.243, z), m["alu"], 0.002)
    # Antepara traseira com porta de bagagem.
    box(part, (1.16, 1.20, 0.04), (0, 1.84, -1.50), p["liner"], 0.01)
    box(part, (0.50, 0.55, 0.012), (0, 1.78, -1.474), p["panel"], 0.004)
    disc(part, (0.17, 1.78, -1.462), Z, 0.022, 0.016, m["alu"], 12, 0.003)
    # Painel, pala e instrumentos.
    box(part, (1.18, 0.40, 0.06), (0, 1.88, 1.52), p["panel"], 0.02)
    box(part, (1.14, 0.035, 0.26), (0, 2.095, 1.58), m["dark"], 0.012)
    for x, y, r, a in ((0.46, 1.98, 0.052, 120), (0.33, 1.98, 0.052, 70), (0.20, 1.98, 0.052, 210), (0.46, 1.85, 0.052, 40),
                       (0.33, 1.85, 0.052, 95), (0.20, 1.85, 0.052, 160), (0.02, 1.99, 0.038, 30), (-0.09, 1.99, 0.038, 140),
                       (0.02, 1.90, 0.038, 250), (-0.09, 1.90, 0.038, 300), (-0.27, 1.96, 0.05, 110), (-0.40, 1.96, 0.05, 80)):
        gauge(part, (x, y, 1.482), r, m, a)
    for i in range(7):
        disc(part, (-0.24 - 0.055 * i, 1.765, 1.480), Z, 0.012, 0.028, m["alu"] if i % 3 else m["mark"], 10, 0.003)
    # Consola com manetes.
    box(part, (0.20, 0.30, 0.16), (0, 1.62, 1.42), p["panel"], 0.03)
    for x, mat in ((-0.055, m["dark"]), (0.0, m["paint_red"]), (0.055, m["mark"])):
        tube(part, (x, 1.70, 1.38), (x, 1.83, 1.28), 0.008, m["alu"], 8)
        ball(part, (x, 1.835, 1.275), 0.020, mat, 12, 8)
    # Volantes de comando nas colunas e pedais.
    for x in (0.30, -0.30):
        sweep(part, [(x, 1.25, 1.22), (x, 1.62, 1.20), (x, 1.80, 1.08)], 0.018, m["graphite"], 10, 0.06)
        sweep(part, [(x - 0.11, 1.90, 1.07), (x - 0.12, 1.80, 1.065), (x - 0.06, 1.765, 1.065), (x + 0.06, 1.765, 1.065),
                     (x + 0.12, 1.80, 1.065), (x + 0.11, 1.90, 1.07)], 0.015, m["dark"], 8, 0.035)
        tube(part, (x, 1.765, 1.065), (x, 1.80, 1.085), 0.022, m["graphite"], 10)
        for dx in (-0.09, 0.09):
            box(part, (0.07, 0.11, 0.02), (x + dx, 1.33, 1.55), m["alu"], 0.006, rot(X, 25))
    pel_seat(part, 0.31, 0.56, 0.44, p, m)
    pel_seat(part, -0.31, 0.56, 0.44, p, m)
    pel_seat(part, 0.0, -0.20, 1.02, p, m)
    pel_seat(part, 0.0, -0.95, 1.02, p, m)
    # Extintor e montantes da armação.
    tube(part, (-0.53, 1.24, 0.98), (-0.53, 1.50, 0.98), 0.045, m["paint_red"], 14)
    disc(part, (-0.53, 1.52, 0.98), Y, 0.022, 0.05, m["alu"], 10, 0.004)


def pel_fuselage(part, p, m):
    def kind(k, i, c):
        n = 22
        z = (PEL_Z[k] + PEL_Z[k + 1]) / 2
        row = i if i <= 10 else (20 - i if i <= 20 else -1)
        if 1.17 < z < 1.61 and 5 <= row <= 9:
            return None
        if row in (5, 6) and any(a < z < b for a, b in PEL_WINDOWS):
            return None
        if 1.08 < z < 1.17 and row >= 5:
            return p["red"]
        if 1.61 < z and row >= 8:
            return m["graphite"]  # pala antirreflexo
        if row < 0 or row <= 2:
            return p["red"]
        if row == 3:
            return p["gold"]
        return p["cream"]

    rings = [pel_ring(z) for z in PEL_Z]
    glazed(part, rings, kind, p["liner"], m["glass"], m["rubber"])
    # Carenagens entre o ombro do tejadilho e o intradorso da asa.
    for side in (-1, 1):
        rings = []
        for z in (0.50, 0.38, 0.15, -0.25, -0.65, -0.95):
            top = wing_bottom((WING_LE - z) / CHORD) + 0.025
            rings.append([Vector((side * x, y, z)) for x, y in
                          ((0.40, 2.58), (side_x(pel_ring(z), 2.47) - 0.004, 2.47), (0.735, top), (0.40, top))])
        loft(part, rings, p["cream"])
    # Moldura central do para-brisas e limpa-vidros.
    top = [pel_ring(z)[10] for z in (1.11, 1.28, 1.45, 1.62)]
    sweep(part, [(0, v.y + 0.004, v.z) for v in top], 0.017, p["red"], 8)
    def screen(x, z):
        upper = pel_ring(z)[6:11]
        for a, b in zip(upper, upper[1:]):
            if b.x <= x <= a.x:
                return Vector((x, a.y + (b.y - a.y) * (a.x - x) / max(a.x - b.x, 1e-6) + 0.006, z))
        return Vector((x, upper[-1].y + 0.006, z))

    for sx in (-1, 1):
        root, end = screen(0.14, 1.605), screen(0.34, 1.50)
        sweep(part, [(sx * v.x, v.y, v.z) for v in (root, screen(0.24, 1.553), end)], 0.007, m["dark"], 6)
        tube(part, (sx * root.x, root.y, root.z), (sx * root.x, root.y - 0.035, root.z + 0.012), 0.012, m["alu"], 8)
    # Portas: duas à frente e uma de carga atrás, à esquerda; puxadores, dobradiças e degraus.
    for side, z0, z1 in ((1, 0.27, 1.13), (-1, 0.27, 1.13), (1, -1.37, -0.63)):
        outline(part, pel_ring, side, z0, z1, 1.20, 2.47, m["graphite"])
        hx = side_x(pel_ring(z0 + 0.11), 1.76)
        box(part, (0.028, 0.035, 0.14), (side * (hx + 0.014), 1.76, z0 + 0.11), m["alu"], 0.008)
        for y in (1.38, 1.74):
            x = side_x(pel_ring(z1), y)
            box(part, (0.022, 0.085, 0.045), (side * (x + 0.008), y, z1), m["steel"], 0.007)
    # Tampas de inspeção com parafusos.
    for side in (-1, 1):
        for z, y, r in ((-1.85, 1.42, 0.09), (-3.55, 1.84, 0.08), (1.55, 1.40, 0.075)):
            x = side_x(pel_ring(z), y)
            slope = (side_x(pel_ring(z + 0.1), y) - side_x(pel_ring(z - 0.1), y)) / 0.2
            axis = Vector((side, 0, -slope)).normalized()
            at = Vector((side * x, y, z))
            disc(part, at, axis, r, 0.012, p["cream"] if y > 1.6 else p["red"], 24, 0.003)
            u = axis.cross(Y).normalized()
            for i in range(8):
                a = math.pi * i / 4
                disc(part, at + axis * 0.007 + (u * math.cos(a) + Y * math.sin(a)) * r * 0.8, axis, 0.007, 0.006,
                     m["alu"], 8, 0.001)
    # Antenas, tomada estática e farolim de cauda.
    for z, h in ((-2.3, 0.15), (-3.0, 0.09)):
        base = spline(PEL_KNOTS, z)[2]
        span_loft(part, [(base - 0.03, 0, section_fixed(z + 0.08, z - 0.07, 0.10, 0)),
                         (base + h, 0, section_fixed(z + 0.0, z - 0.06, 0.09, 0))], m["graphite"], vertical=True)
    sweep(part, [(0, 2.57, -2.33), (0, 3.66, -5.38)], 0.004, m["dark"], 4)
    disc(part, (0, 1.53, -5.400), Z, 0.028, 0.035, m["alu"], 16, 0.004)
    hull(part, (0, 1.53, -5.416), -Z, 0.022, m["white_light"])
    light("pelicano", "white_tail", (0, 1.53, -5.438))


def pel_engine(part, p, m):
    along = move((0, ENGINE_Y, 0)) @ rot(X, 90)
    start = len(part.mats)
    lathe(part, [(0.590, 2.055), (0.632, 2.10), (0.660, 2.34), (0.662, 2.52), (0.650, 2.72), (0.628, 2.80), (0.590, 2.865),
                 (0.545, 2.89), (0.505, 2.868), (0.500, 2.82), (0.530, 2.77), (0.575, 2.66), (0.585, 2.40), (0.565, 2.10),
                 (0.590, 2.055)], p["cream"], 56, along)
    repaint(part, start, lambda c: (m["dark"] if (Vector((c.x, c.y - ENGINE_Y)).length < 0.595 and c.z < 2.80)
                                    else p["red"] if c.z > 2.56 else None))
    lathe(part, [(0.655, 2.545), (0.668, 2.552), (0.668, 2.566), (0.655, 2.573), (0.655, 2.545)], p["gold"], 56, along)
    for z in (2.16, 2.34):
        ring(part, (0, ENGINE_Y, z), Z, 0.650 if z < 2.2 else 0.660, 0.005, m["graphite"], 56, 6)
    for k in range(16):
        a = 2 * math.pi * (k + 0.5) / 16
        d = Vector((math.sin(a), math.cos(a), 0))
        disc(part, Vector((0, ENGINE_Y, 2.16)) + d * 0.652, d, 0.014, 0.012, m["alu"], 10, 0.002)
    # Antepara interior escura, cárter e nariz do cárter.
    lathe(part, [(0, 2.075), (0.575, 2.075), (0.575, 2.10), (0, 2.10)], m["dark"], 48, along)
    lathe(part, [(0, 2.36), (0.17, 2.36), (0.205, 2.44), (0.205, 2.62), (0.17, 2.70), (0.12, 2.74), (0.095, 2.86),
                 (0.075, 2.89), (0.040, 2.90), (0.040, 3.00), (0, 3.00)], m["case"], 36, along)
    for k in range(18):
        a = 2 * math.pi * k / 18
        d = Vector((math.sin(a), math.cos(a), 0))
        disc(part, Vector((0, ENGINE_Y, 2.705)) + d * 0.150, Z, 0.012, 0.02, m["alu"], 8, 0.002)
    fins = [(0.0, 0.17), (0.070, 0.17), (0.070, 0.20)]
    for j in range(8):
        h = 0.205 + 0.024 * j
        fins += [(0.096, h), (0.096, h + 0.008), (0.064, h + 0.012), (0.064, h + 0.021)]
    fins += [(0.088, 0.40), (0.092, 0.455), (0.070, 0.485), (0, 0.49)]
    for k in range(9):
        a = 2 * math.pi * k / 9
        turn = move((0, ENGINE_Y, 2.52)) @ rot(Z, -math.degrees(a))
        lathe(part, fins, m["iron"], 18, turn)
        for sx in (-1, 1):
            box(part, (0.060, 0.050, 0.085), turn @ Vector((sx * 0.050, 0.465, 0.040)), m["case"], 0.016,
                rot(Z, -math.degrees(a) + sx * 18))
            sweep(part, [turn @ Vector((sx * 0.035, 0.165, 0.14)), turn @ Vector((sx * 0.055, 0.45, 0.085))], 0.0085,
                  m["alu"], 8)
        disc(part, turn @ Vector((0, 0.43, 0.095)), Z, 0.014, 0.035, m["mark"], 10, 0.003)
        sweep(part, [turn @ Vector((0.02, 0.20, 0.08)), turn @ Vector((0.085, 0.33, 0.12)),
                     turn @ Vector((0.012, 0.43, 0.11))], 0.0055, m["dark"], 6, 0.05)
        sweep(part, [turn @ Vector((0.0, 0.44, -0.06)), turn @ Vector((0.03, 0.45, -0.17)),
                     turn @ Vector((0.09, 0.43, -0.25))], 0.030, m["burnt"], 10, 0.06)
    ring(part, (0, ENGINE_Y, 2.25), Z, 0.435, 0.036, m["burnt"], 48, 10)
    # Escape por baixo, à direita, tomada de ar em cima e radiador de óleo em baixo.
    sweep(part, [(-0.22, 1.33, 2.25), (-0.32, 1.06, 2.14), (-0.42, 0.98, 1.92), (-0.48, 0.95, 1.55)], 0.062, m["burnt"], 16,
          0.12)
    ring(part, (-0.48, 0.95, 1.55), (-0.17, -0.09, -1), 0.054, 0.012, m["steel"], 20, 8)
    disc(part, (-0.4805, 0.9498, 1.545), (-0.17, -0.09, -1), 0.048, 0.006, m["dark"], 16, 0.001)
    box(part, (0.035, 0.11, 0.035), (-0.44, 1.05, 1.76), m["steel"], 0.008)
    for z0, z1, y0, y1, w in ((2.10, 2.66, 2.33, 2.415, 0.12),):
        rings = [[Vector((sx * w * s, y, z)) for sx, s, y in ((1, 1.25, y0 - 0.03), (1, 0.75, h), (-1, 0.75, h), (-1, 1.25, y0 - 0.03))]
                 for z, s, h in ((z0, 1, y0 + 0.02), (2.40, 1, y1), (z1, 1, y1 - 0.01))]
        loft(part, rings, p["cream"])
        box(part, (w * 1.3, 0.045, 0.012), (0, y1 - 0.038, z1 + 0.004), m["dark"], 0.004)
    lathe(part, [(0.075, 0), (0.105, 0), (0.095, 0.34), (0.068, 0.34), (0.075, 0)], p["red"], 24,
          move((0, 1.05, 2.06)) @ rot(X, 90))
    disc(part, (0, 1.05, 2.20), Z, 0.072, 0.01, m["dark"], 20, 0.002)


def pel_propeller(p, m):
    part = Part()
    centre = Vector((0, ENGINE_Y, PROP_Z))
    stations = ((0.14, 0.085, 0.55, 58), (0.24, 0.10, 0.28, 54), (0.38, 0.175, 0.13, 46), (0.55, 0.215, 0.10, 37),
                (0.75, 0.225, 0.085, 30), (0.95, 0.205, 0.075, 25), (1.08, 0.180, 0.07, 22), (1.12, 0.172, 0.07, 21.5),
                (1.18, 0.155, 0.065, 21), (1.22, 0.135, 0.06, 20), (1.27, 0.09, 0.055, 19), (1.29, 0.035, 0.05, 19))
    for k in range(3):
        turn = rot(Z, 120 * k + 14)
        along, motion = turn @ Y, turn @ -X

        def pick(r0, r1, i):
            if r0 >= 1.18:
                return p["gold"]
            if r0 >= 1.08 and r1 <= 1.12:
                return m["mark"]
            return m["graphite"]

        blade(part, along, motion, Z, stations, pick, centre=centre)
        tube(part, centre + along * 0.07, centre + along * 0.21, 0.052, m["alu"], 16)
        tube(part, centre + along * 0.185, centre + along * 0.215, 0.060, m["steel"], 16)
    spin = move((0, ENGINE_Y, 0)) @ rot(X, 90)
    lathe(part, [(0, 2.945), (0.168, 2.945), (0.172, 2.962), (0.172, 3.07), (0.152, 3.17), (0.112, 3.26), (0.060, 3.325),
                 (0, 3.35)], p["gold"], 40, spin)
    lathe(part, [(0.170, 2.968), (0.178, 2.972), (0.178, 2.99), (0.170, 2.994), (0.170, 2.968)], m["alu"], 40, spin)
    return part


# ---------------------------------------------------------------- asa

def wing_bottom(u):
    half, mean = naca(u, WING_THICK, WING_CAMBER)
    return WING_Y + (mean - half) * CHORD


def wing_top(u):
    half, mean = naca(u, WING_THICK, WING_CAMBER)
    return WING_Y + (mean + half) * CHORD


def pel_wing(part, p, m):
    te = WING_LE - CHORD
    full = section_fixed(WING_LE, te, WING_THICK, WING_CAMBER)
    flap_cut = section_fixed(WING_LE, te, WING_THICK, WING_CAMBER, FLAP_HINGE)
    aileron_cut = section_fixed(WING_LE, te, WING_THICK, WING_CAMBER, AILERON_HINGE)
    span_loft(part, [(x, WING_Y, full) for x in (-0.80, 0.80)], p["cream"])
    for side in (-1, 1):
        for (a, b), outline_ in (((0.80, FLAP_SPAN[0]), full), (FLAP_SPAN, flap_cut), ((FLAP_SPAN[1], AILERON_SPAN[0]), full),
                                 (AILERON_SPAN, aileron_cut)):
            x0, x1 = sorted((side * a, side * b))
            span_loft(part, [(x0, WING_Y, outline_), (x1, WING_Y, outline_)], p["cream"])
        # Ponta arredondada, pintada.
        tips = []
        for x, le, chord, share in ((AILERON_SPAN[1], WING_LE, CHORD, 1.0), (6.94, 0.545, 1.585, 0.98),
                                    (7.11, 0.49, 1.49, 0.86), (7.23, 0.38, 1.30, 0.62), (7.30, 0.18, 0.92, 0.28)):
            tips.append((side * x, WING_Y, section_fixed(le, le - chord, WING_THICK * share, WING_CAMBER)))
        span_loft(part, tips if side > 0 else tips[::-1], p["red"])
        points = section_fixed(WING_LE + 0.002, te, WING_THICK * 1.02, WING_CAMBER)
        sweep(part, [(side * 6.90, WING_Y + v, z) for z, v in points], 0.006, p["gold"], 5, closed=True)
        # Faixa oxblood na envergadura, em frisos sobre o extradorso.
        for u, radius in ((0.16, 0.011), (0.215, 0.006)):
            sweep(part, [(side * x, wing_top(u) - 0.001, WING_LE - u * CHORD) for x in (0.9, 6.7)], radius, p["red"], 6)
        # Luz de navegação na ponta.
        tip = Vector((side * 7.292, WING_Y + 0.02, -0.05))
        hull(part, tip, X * side, 0.042, m["red"] if side > 0 else m["green"], 18)
        light("pelicano", "nav_red_left" if side > 0 else "nav_green_right", tip + X * side * 0.042)
        # Farol de aterragem no bordo de ataque.
        at = Vector((side * 5.55, WING_Y - 0.004, WING_LE - 0.012))
        disc(part, at, Z, 0.088, 0.075, m["alu"], 24, 0.01)
        disc(part, at + Z * 0.040, Z, 0.066, 0.008, m["lamp"], 24, 0.002)
        hull(part, at + Z * 0.040, Z, 0.068, m["lamp_glass"], 24)
        light("pelicano", "landing_%s" % ("left" if side > 0 else "right"), at + Z * 0.11)
        # Charneiras: carenagens por baixo da asa até à linha de charneira.
        for hinge, span in ((FLAP_HINGE, FLAP_SPAN), (AILERON_HINGE, AILERON_SPAN)):
            hy = WING_Y + hinge_line(WING_LE, te, WING_THICK, WING_CAMBER, hinge)
            for f in (0.02, 0.5, 0.98):
                x = side * (span[0] + (span[1] - span[0]) * f)
                if f != 0.5:
                    x = side * (span[0] - 0.02 if f < 0.5 else span[1] + 0.02)
                uf = (WING_LE - hinge) / CHORD - 0.18
                sweep(part, [(x, wing_bottom(uf) + 0.012, hinge + 0.29), (x, hy - 0.085, hinge + 0.09),
                             (x, hy - 0.004, hinge)], 0.014, m["graphite"], 8, 0.05)
                disc(part, (x, hy, hinge), X, 0.020, 0.028, m["steel"], 12, 0.003)
        # Montante de sustentação, contraventamento e ferragens.
        low = Vector((side * 0.67, 1.17, 0.16))
        high = Vector((side * 3.55, wing_bottom(0.27) + 0.015, WING_LE - 0.27 * CHORD))
        strut(part, low, high, 0.17, 0.062, p["cream"])
        for at_, axis in ((low, high - low), (high, low - high)):
            disc(part, at_ + axis.normalized() * 0.045, axis, 0.048, 0.10, m["graphite"], 16, 0.01)
        middle = low.lerp(high, 0.56)
        strut(part, middle, (side * 2.28, wing_bottom(0.27) + 0.012, WING_LE - 0.27 * CHORD), 0.08, 0.035, p["cream"])
        # Tampão de combustível e passadeira junto à raiz.
        disc(part, (side * 1.35, wing_top(0.30) + 0.002, WING_LE - 0.30 * CHORD), Y, 0.065, 0.016, m["alu"], 24, 0.004)
        disc(part, (side * 1.35, wing_top(0.30) + 0.012, WING_LE - 0.30 * CHORD), Y, 0.040, 0.012, m["graphite"], 18, 0.003)
    # Tubo de Pitot na asa esquerda.
    sweep(part, [(4.6, wing_bottom(0.1) + 0.01, 0.39), (4.6, wing_bottom(0.1) - 0.13, 0.42),
                 (4.6, wing_bottom(0.1) - 0.13, 0.66)], 0.011, m["alu"], 8, 0.04)


def pel_surface(name, side, span, hinge, p, m):
    """Flap ou aileron como nó, com a origem na charneira a meio da envergadura."""
    te = WING_LE - CHORD
    hy = WING_Y + hinge_line(WING_LE, te, WING_THICK, WING_CAMBER, hinge)
    points = section_flap(WING_LE, te, WING_THICK, WING_CAMBER, hinge)
    part = Part()
    x0, x1 = sorted((side * (span[0] + 0.015), side * (span[1] - 0.015)))
    span_loft(part, [(x0, WING_Y, points), (x1, WING_Y, points)], p["cream"])
    for f in (0.12, 0.35, 0.62, 0.88):
        x = x0 + (x1 - x0) * f
        sweep(part, [(x, WING_Y + v, z) for z, v in points], 0.0042, p["cream"], 4, closed=True)
    x = side * (span[0] + 0.45)
    box(part, (0.016, 0.085, 0.07), (x, hy - 0.072, hinge - 0.07), m["steel"], 0.004)
    disc(part, (x, hy - 0.105, hinge - 0.07), X, 0.012, 0.03, m["alu"], 8, 0.002)
    at = Vector((side * (span[0] + span[1]) / 2, hy, hinge))
    north("%s_%s" % (name, "L" if side > 0 else "R"), at, part)


# ---------------------------------------------------------------- cauda

FIN = ((1.74, -3.80, -6.06), (1.95, -3.92, -6.17), (2.22, -4.28, -6.23), (2.60, -4.66, -6.27), (3.00, -4.96, -6.27),
       (3.40, -5.20, -6.22), (3.65, -5.34, -6.12), (3.80, -5.44, -6.00), (3.88, -5.50, -5.86))
FIN_Y = (1.95, 2.10, 2.22, 2.40, 2.60, 2.80, 2.98, 3.10, 3.25, 3.40, 3.55, 3.65, 3.74, 3.80, 3.85, 3.88)


def tail_band(y, p):
    return p["red"] if y > 3.10 else p["gold"] if y > 2.98 else p["cream"]


def pel_stab_stations(side):
    return ((0.0, -4.52, -5.86), (1.20, -4.66, -5.82), (2.00, -4.80, -5.77), (2.24, -4.93, -5.72), (2.36, -5.14, -5.62))


def pel_tail(part, p, m):
    thick = 0.085
    for side in (-1, 1):
        rings = []
        for x, le, te in pel_stab_stations(side):
            rings.append((side * x, TAIL_Y, section_fixed(le, te, thick, 0, ELEVATOR_HINGE)))
        rings = rings if side > 0 else rings[::-1]
        span_loft(part, rings, p["cream"], lambda k, i, c: p["red"] if abs(c.x) > 2.0 else p["cream"])
        # Montante do estabilizador.
        strut(part, (side * 0.10, 1.74, -4.95), (side * 1.25, TAIL_Y - 0.045, -5.02), 0.09, 0.032, p["cream"])
        for x in (0.62, 1.95):
            sweep(part, [(side * x, TAIL_Y - 0.055, ELEVATOR_HINGE + 0.17), (side * x, TAIL_Y - 0.052, ELEVATOR_HINGE + 0.05),
                         (side * x, TAIL_Y, ELEVATOR_HINGE)], 0.010, m["graphite"], 6)
            disc(part, (side * x, TAIL_Y, ELEVATOR_HINGE), X, 0.014, 0.024, m["steel"], 10, 0.002)
    # Deriva: perfis em altura, com o rebaixo do leme.
    rings = [(y, 0, section_fixed(*spline(FIN, y), 0.062, 0, RUDDER_HINGE)) for y in FIN_Y]
    span_loft(part, rings, p["cream"], lambda k, i, c: tail_band(c.y, p), vertical=True)
    panel(part, [(0, 2.20, -3.05), (0, 2.66, -4.74), (0, 2.04, -4.74)], 0.026, p["cream"])
    sweep(part, [(0, 2.262, -3.10), (0, 2.668, -4.73)], 0.018, p["cream"], 10)
    # Quilha ventral.
    rings = [(y, 0, section_fixed(le, te, 0.07, 0)) for y, le, te in ((1.38, -4.95, -5.36), (1.72, -4.40, -5.44))]
    span_loft(part, rings, p["red"], vertical=True)
    for y in (2.35, 3.25):
        box(part, (0.028, 0.05, 0.085), (0, y, RUDDER_HINGE + 0.035), m["graphite"], 0.006)
        disc(part, (0, y, RUDDER_HINGE), Y, 0.014, 0.06, m["steel"], 10, 0.002)
    # Farolim no topo da parte fixa da deriva, à frente do leme.
    disc(part, (0, 3.885, -5.508), Y, 0.022, 0.026, m["alu"], 16, 0.003)
    hull(part, (0, 3.897, -5.508), Y, 0.022, m["red"])
    light("pelicano", "beacon_red_fin", (0, 3.919, -5.508))


def pel_elevator(p, m):
    part = Part()
    thick = 0.085
    for side in (-1, 1):
        rings = []
        for x, le, te in ((0.085, -4.53, -5.53), (0.30, -4.56, -5.855), (1.20, -4.66, -5.82), (2.00, -4.80, -5.77),
                          (2.24, -4.93, -5.72), (2.34, -5.14, -5.63)):
            chord = le - te
            uh = (le - ELEVATOR_HINGE) / chord
            if x < 0.2:
                # Recorte junto ao leme.
                radius = naca((-4.56 - ELEVATOR_HINGE) / -(-4.56 + 5.855), thick, 0)[0] * 1.295
                points = [(ELEVATOR_HINGE + radius * math.cos(a), radius * math.sin(a))
                          for a in (math.radians(90 - 22.5 * i) for i in range(9))]
                tail = [ELEVATOR_HINGE + (te - ELEVATOR_HINGE) * f for f in (0.22, 0.5, 0.78, 1.0)]
                points += [(z, -0.035 * (1 - i / 4)) for i, z in enumerate(tail)]
                points += [(z, 0.035 * (1 - i / 4)) for i, z in reversed(list(enumerate(tail)))]
            else:
                points = section_flap(le, te, thick, 0, ELEVATOR_HINGE)
            rings.append((side * x, TAIL_Y, points))
        rings = rings if side > 0 else rings[::-1]
        span_loft(part, rings, p["cream"], lambda k, i, c: p["red"] if abs(c.x) > 2.0 else p["cream"])
        for x in (0.75, 1.35, 1.9):
            le, te = spline(((0.3, -4.56, -5.855), (1.2, -4.66, -5.82), (2.0, -4.80, -5.77)), x)
            sweep(part, [(side * x, TAIL_Y + v, z) for z, v in section_flap(le, te, thick, 0, ELEVATOR_HINGE)], 0.004,
                  p["cream"], 4, closed=True)
    tube(part, (-0.12, TAIL_Y, ELEVATOR_HINGE), (0.12, TAIL_Y, ELEVATOR_HINGE), 0.022, m["steel"], 12)
    return part


def pel_rudder(p, m):
    part = Part()
    rudder = [(y, *spline(FIN, y)) for y in (1.74, 1.86) + FIN_Y]
    rings = [(y, 0, section_flap(le, te, 0.062, 0, RUDDER_HINGE)) for y, le, te in rudder]
    span_loft(part, rings, p["cream"], lambda k, i, c: tail_band(c.y, p), vertical=True)
    for y, le, te in rudder[3:10:2]:
        sweep(part, [(v, y, z) for z, v in section_flap(le, te, 0.062, 0, RUDDER_HINGE)], 0.0042,
              tail_band(y, p), 4, closed=True)
    return part


# ---------------------------------------------------------------- flutuadores

FLOAT_FORE = ((-0.55, 0.390, -0.320, -0.185, 0.330), (0.20, 0.392, -0.320, -0.182, 0.338), (1.20, 0.390, -0.305, -0.160, 0.342),
              (2.00, 0.352, -0.245, -0.085, 0.343), (2.55, 0.270, -0.140, 0.040, 0.340), (2.90, 0.165, 0.000, 0.150, 0.330),
              (3.07, 0.055, 0.160, 0.225, 0.312))
FLOAT_AFT = ((-4.30, 0.115, 0.045, 0.095, 0.245), (-3.50, 0.225, -0.030, 0.030, 0.272), (-2.20, 0.330, -0.135, -0.070, 0.305),
             (-0.555, 0.388, -0.215, -0.130, 0.330))


def float_ring(x, z, knots):
    w, keel, chine, deck = spline(knots, z)
    half = [(0.001, keel), (w * 0.55, keel + (chine - keel) * 0.52), (w * 0.99, chine), (w * 1.03, chine + 0.022),
            (w * 0.985, chine + 0.04), (w * 0.965, deck - 0.085), (w * 0.90, deck - 0.022), (w * 0.62, deck + 0.004),
            (w * 0.20, deck + 0.016)]
    return ([Vector((x + a, y, z)) for a, y in half] + [Vector((x - a, y, z)) for a, y in reversed(half)])


def pel_floats(part, p, m):
    for side in (-1, 1):
        x = side * FLOAT_X
        stations = [-4.30, -3.90, -3.50, -2.85, -2.20, -1.40, -0.556]
        rings = [float_ring(x, z, FLOAT_AFT) for z in stations]
        stations_f = [-0.55, -0.10, 0.40, 1.20, 1.65, 2.00, 2.30, 2.55, 2.75, 2.90, 3.00, 3.07]
        rings += [float_ring(x, z, FLOAT_FORE) for z in stations_f]

        def pick(k, i, c):
            row = i if i <= 8 else (16 - i if i <= 16 else -1)
            if row < 0 or row <= 1:
                return p["keel"]
            if row in (2, 3):
                return m["alu"]
            if row == 4 and c.z > -3.9:
                return p["float"]
            if row >= 7 and -1.5 < c.z < 1.75:
                return m["rubber"]
            return p["float"]

        skin(part, rings, pick, p["float"])

        def deck(z):
            return spline(FLOAT_FORE if z > -0.55 else FLOAT_AFT, z)[3] + 0.016

        # Quilha, frisos de borrifo, pintura e proteção de proa.
        sweep(part, [(x, spline(FLOAT_FORE, z)[1] + 0.017, z) for z in (-0.53, 0.2, 1.2, 2.0, 2.55, 2.9, 3.05)], 0.017, m["alu"],
              8)
        sweep(part, [(x, spline(FLOAT_AFT, z)[1] + 0.015, z) for z in (-4.28, -3.5, -2.2, -0.58)], 0.014, m["alu"], 8)
        for s in (-1, 1):
            for knots, zs in ((FLOAT_FORE, (-0.55, 0.2, 1.2, 2.0, 2.55, 2.9, 3.05)), (FLOAT_AFT, (-4.3, -3.5, -2.2, -0.56))):
                sweep(part, [(x + s * spline(knots, z)[0] * 0.978, spline(knots, z)[3] - 0.10, z) for z in zs], 0.019, p["red"], 8)
        ball(part, (x, 0.268, 3.075), 0.062, m["rubber"], 16, 10)
        # Escotilhas, bombas, cunhos e olhais.
        for z in (2.25, -1.95, -2.85):
            y = deck(z) - (0.006 if z > 0 else 0.004)
            disc(part, (x, y, z), Y, 0.115, 0.024, m["alu"], 28, 0.006)
            disc(part, (x, y + 0.016, z), Y, 0.072, 0.012, m["graphite"], 20, 0.003)
            box(part, (0.10, 0.012, 0.018), (x, y + 0.026, z), m["alu"], 0.004)
        for z in (-1.30, -0.35, 0.55, 1.50):
            disc(part, (x + side * 0.24, deck(z) - 0.022, z), Y, 0.030, 0.030, m["alu"], 14, 0.005)
        for z in (2.70, 1.90, -3.65):
            y = deck(z) - 0.012
            for dz in (-0.035, 0.035):
                tube(part, (x, y - 0.01, z + dz), (x, y + 0.045, z + dz), 0.014, m["steel"], 10)
            tube(part, (x, y + 0.048, z - 0.095), (x, y + 0.048, z + 0.095), 0.016, m["steel"], 10)
        # Amarra enrolada junto ao cunho da proa.
        ring(part, (x - side * 0.10, deck(2.50) - 0.008, 2.50), Y, 0.085, 0.015, m["mark"], 28, 6)
        ring(part, (x - side * 0.10, deck(2.50) + 0.012, 2.50), Y, 0.065, 0.014, m["mark"], 24, 6)
        # Charneira e cabo do leme de água, presos ao painel de popa.
        for y in (0.205, 0.075):
            box(part, (0.05, 0.028, 0.085), (x, y, -4.325), m["graphite"], 0.006)
        sweep(part, [(x + side * 0.10, deck(z) - 0.012, z) for z in (-4.25, -3.2, -2.0, -1.2)], 0.0055, m["steel"], 4)
        # Montantes para a fuselagem.
        front = Vector((x, deck(1.22) - 0.01, 1.22))
        rear = Vector((x, deck(-0.85) - 0.01, -0.85))
        top_front = Vector((side * 0.50, 1.17, 1.18))
        top_rear = Vector((side * 0.55, 1.13, -0.62))
        strut(part, front, top_front, 0.17, 0.065, p["cream"])
        strut(part, rear, top_rear, 0.17, 0.065, p["cream"])
        strut(part, front, top_rear, 0.13, 0.050, p["cream"])
        for at, other in ((front, top_front), (rear, top_rear), (front, top_rear)):
            axis = (other - at).normalized()
            disc(part, at + axis * 0.035, axis, 0.052, 0.085, m["graphite"], 16, 0.01)
            disc(part, other - axis * 0.03, axis, 0.050, 0.09, m["graphite"], 16, 0.01)
        for z in (1.22, -0.85):
            box(part, (0.16, 0.026, 0.30), (x, deck(z) - 0.010, z), m["graphite"], 0.008)
            for dx in (-0.055, 0.055):
                for dz in (-0.11, 0.11):
                    disc(part, (x + dx, deck(z) + 0.004, z + dz), Y, 0.012, 0.012, m["alu"], 8, 0.002)
        # Degraus para a porta.
        sweep(part, [(side * 0.98, 0.755, 1.205), (side * 0.98, 0.755, 0.62), (side * 0.59, 1.15, 0.62)], 0.018, m["alu"], 8,
              0.06)
        box(part, (0.20, 0.022, 0.30), (side * 0.98, 0.778, 0.82), m["rubber"], 0.006)
    # Barras separadoras carenadas e cabos cruzados.
    for z in (1.22, -0.85):
        strut(part, (-FLOAT_X, 0.385, z), (FLOAT_X, 0.385, z), 0.16, 0.060, m["alu"])
        for side in (-1, 1):
            tube(part, (side * FLOAT_X, 0.33, z), (side * FLOAT_X, 0.40, z), 0.045, m["graphite"], 14)
    for side in (-1, 1):
        for z, zt in ((1.22, 1.14), (-0.85, -0.66)):
            sweep(part, [(side * 1.38, 0.39, z - 0.02 * side), (-side * 0.46, 1.10, zt - 0.02 * side)], 0.0075, m["steel"], 6)


def pel_water_rudder(side, p, m):
    part = Part()
    x = side * FLOAT_X
    tube(part, (x, -0.02, WATER_HINGE), (x, 0.285, WATER_HINGE), 0.017, m["steel"], 12)
    outline_ = ((-0.015, 0.045), (-0.015, -0.28), (-0.06, -0.335), (-0.27, -0.325), (-0.32, -0.26), (-0.30, -0.04),
                (-0.20, 0.045))
    loft(part, [[Vector((x + s * 0.009, y, WATER_HINGE + z)) for z, y in outline_] for s in (-1, 1)], m["alu"])
    box(part, (0.030, 0.030, 0.15), (x, 0.028, WATER_HINGE - 0.075), m["graphite"], 0.006)
    box(part, (0.19, 0.016, 0.040), (x, 0.290, WATER_HINGE), m["graphite"], 0.005)
    for s in (-1, 1):
        disc(part, (x + s * 0.082, 0.302, WATER_HINGE), Y, 0.012, 0.014, m["alu"], 8, 0.002)
    at = Vector((x, 0.14, WATER_HINGE))
    north("WaterRudder_%s" % ("L" if side > 0 else "R"), at, part)


def pelicano(out):
    reset()
    m, p = common(), pel_paints()
    body = Part()
    pel_fuselage(body, p, m)
    pel_cabin(body, p, m)
    pel_engine(body, p, m)
    pel_wing(body, p, m)
    pel_tail(body, p, m)
    pel_floats(body, p, m)
    north("Body", (0, 0, 0), body)
    north("Propeller", (0, ENGINE_Y, PROP_Z), pel_propeller(p, m))
    for side in (1, -1):
        pel_surface("Flap", side, FLAP_SPAN, FLAP_HINGE, p, m)
        pel_surface("Aileron", side, AILERON_SPAN, AILERON_HINGE, p, m)
        pel_water_rudder(side, p, m)
    north("Elevator", (0, TAIL_Y, ELEVATOR_HINGE), pel_elevator(p, m))
    north("Rudder", (0, 2.45, RUDDER_HINGE), pel_rudder(p, m))
    export(out / "pelicano.glb")
    return out / "pelicano.glb"


# ================================================================ LIBELINHA

HUB = Vector((0, 2.955, 0))
ROTOR_R, TAIL_R = 5.1, 0.80
TAIL_HUB = Vector((-0.36, 1.86, -6.05))

LIB_KNOTS = ((-2.10, 0.25, 1.45, 1.98), (-1.60, 0.42, 1.15, 2.06), (-1.00, 0.66, 0.85, 2.16), (-0.40, 0.81, 0.69, 2.24),
             (0.20, 0.85, 0.62, 2.28), (1.40, 0.865, 0.62, 2.29), (2.10, 0.83, 0.62, 2.22), (2.70, 0.74, 0.65, 2.04),
             (3.10, 0.61, 0.73, 1.83), (3.40, 0.44, 0.85, 1.61), (3.54, 0.28, 0.95, 1.43), (3.60, 0.10, 1.07, 1.27))
LIB_Z = (-2.10, -1.70, -1.30, -0.85, -0.40, -0.17, -0.07, 0.36, 0.79, 0.91, 1.35, 1.79, 1.91, 2.12, 2.36, 2.60, 2.66,
         2.88, 3.08, 3.26, 3.40, 3.50, 3.56, 3.60)
LIB_FRACTIONS = (0.0, 0.035, 0.10, 0.19, 0.29, 0.40, 0.435, 0.54, 0.66, 0.775, 0.81, 0.89, 0.955, 1.0)


def lib_ring(z):
    w, low, high = spline(LIB_KNOTS, z)
    return section(z, w, low, high, 2.55, 0.50, LIB_FRACTIONS)


def lib_paints():
    return {
        "blue": worn("lib_ultramarine", (0.010, 0.036, 0.26), 0.45, 0.28),
        "pearl": worn("lib_pearl", (0.58, 0.61, 0.66), 0.55, 0.32),
        "lime": material("lib_chartreuse", (0.36, 0.66, 0.012), 0.15, 0.34),
        "liner": material("lib_liner", (0.16, 0.17, 0.19), 0.0, 0.75),
        "seat": material("lib_seat", (0.52, 0.45, 0.34), 0.0, 0.70),
        "trim": material("lib_seat_trim", (0.035, 0.050, 0.11), 0.0, 0.65),
        "floor": material("lib_floor", (0.045, 0.047, 0.052), 0.0, 0.82),
        "blade": worn("lib_blade", (0.045, 0.050, 0.062), 0.35, 0.36, 0.0),
    }


def lib_rise(z):
    """Altura do friso, a subir para a cauda."""
    return 1.19 + 0.66 * max(0.0, min(1.0, (0.9 - z) / 2.9)) ** 1.6 - 0.10 * max(0.0, min(1.0, (z - 2.0) / 1.6))


def livery(part, start, p):
    """Corta as faces pintadas nas duas curvas do friso: azul em baixo, verde-lima e pérola em cima."""
    cuts = (-0.035, 0.045)
    mats = (p["blue"], p["lime"], p["pearl"])
    made = {}

    def cross(i, j, level):
        key = (min(i, j), max(i, j), level)
        if key not in made:
            a, b = part.verts[key[0]], part.verts[key[1]]
            fa, fb = (v.y - lib_rise(v.z) - level for v in (a, b))
            made[key] = len(part.verts)
            part.verts.append(a.lerp(b, fa / (fa - fb)))
        return made[key]

    def clip(face, level, keep):
        value = [(part.verts[i].y - lib_rise(part.verts[i].z) - level) * keep for i in face]
        out = []
        for n, i in enumerate(face):
            j = face[(n + 1) % len(face)]
            a, b = value[n], value[(n + 1) % len(face)]
            if a >= 0:
                out.append(i)
            if (a >= 0) != (b >= 0):
                out.append(cross(i, j, level))
        return out

    for f in range(start, len(part.faces)):
        if part.mats[f] not in mats:
            continue
        rest, pieces = part.faces[f], []
        for level, mat in zip(cuts, mats):
            below = clip(rest, level, -1)
            rest = clip(rest, level, 1)
            if len(below) > 2:
                pieces.append((below, mat))
            if len(rest) < 3:
                break
        if len(rest) > 2:
            pieces.append((rest, mats[-1]))
        part.faces[f], part.mats[f] = pieces[0]
        for face, mat in pieces[1:]:
            part.faces.append(face)
            part.mats.append(mat)


def lib_fuselage(part, p, m):
    def kind(k, i, c):
        row, side = band(i, LIB_FRACTIONS)
        z = (LIB_Z[k] + LIB_Z[k + 1]) / 2
        if side and 6 <= row <= 8 and (-0.07 < z < 0.79 or 0.91 < z < 1.79):
            return None
        # Bolha do nariz: para-brisas, vidros de queixo e teto verde.
        if row >= 12 and 1.91 < z < 3.50 and not 2.60 < z < 2.66 and i != len(LIB_FRACTIONS) * 2 - 1:
            return None
        if side and 1.91 < z < 3.50 and not 2.60 < z < 2.66:
            if 6 <= row <= 11:
                return None
            if row in (2, 3) and 2.66 < z < 3.40:
                return None
        if side and 1.91 < z < 2.60 and row == 5:
            return None
        if 1.79 < z < 3.56 and (row >= 6 and row <= 13):
            return m["graphite"]
        if side and -0.07 < z < 1.91 and row == 9:
            return m["graphite"]
        return p["pearl"]

    start = len(part.faces)
    glazed(part, [lib_ring(z) for z in LIB_Z], kind, p["liner"], m["glass"], m["graphite"], 0.03)
    livery(part, start, p)
    # Montante central do para-brisas.
    top = []
    for z in (1.91, 2.36, 2.66, 3.08, 3.40, 3.56, 3.60):
        w, low, high = spline(LIB_KNOTS, z)
        top.append((0, high + 0.004, z))
    sweep(part, top, 0.022, m["graphite"], 8)
    sweep(part, [(0, spline(LIB_KNOTS, z)[1] - 0.003, z) for z in (3.60, 3.40, 3.08, 2.66)], 0.018, m["graphite"], 8)
    # Portas, puxadores, dobradiças e calha da porta deslizante.
    for side in (-1, 1):
        outline(part, lib_ring, side, 0.90, 1.87, 0.82, 2.04, m["dark"], 0.008)
        outline(part, lib_ring, side, -0.13, 0.86, 0.82, 2.04, m["dark"], 0.008)
        for z in (1.04, 0.72):
            x = side_x(lib_ring(z), 1.27)
            box(part, (0.026, 0.035, 0.14), (side * (x + 0.012), 1.27, z), m["alu"], 0.008)
        for y in (1.02, 1.30):
            x = side_x(lib_ring(1.87), y)
            box(part, (0.024, 0.075, 0.045), (side * (x + 0.008), y, 1.87), m["steel"], 0.007)
        sweep(part, [(side * (side_x(lib_ring(z), 1.195) + 0.006), 1.195, z) for z in (-0.80 + 0.1 * i for i in range(17))],
              0.011, m["alu"], 8)
        # Degrau de embarque fixo aos tubos transversais.
        sweep(part, [(side * 0.93, 0.47, z) for z in (-0.47, 0.35, 1.23)], 0.022, m["graphite"], 10)
        for z in (-0.47, 1.23):
            tube(part, (side * 0.93, 0.47, z), (side * 0.72, 0.58, z), 0.018, m["graphite"], 8)
        # Grelha de ventilação e tampas.
        for i in range(5):
            z = -0.62 - 0.075 * i
            sweep(part, [(side * (side_x(lib_ring(z + dz), y) + 0.001), y, z + dz) for y, dz in
                         ((1.07, 0.0), (1.12, -0.012), (1.17, -0.024))], 0.009, m["dark"], 6)
    # Proa: farol de aterragem sob o nariz, sonda e antena.
    at = Vector((0, 0.690, 2.86))
    axis = Vector((0, -0.62, 0.78)).normalized()
    disc(part, at, axis, 0.125, 0.09, m["graphite"], 32, 0.015)
    disc(part, at + axis * 0.048, axis, 0.095, 0.008, m["lamp"], 28, 0.002)
    hull(part, at + axis * 0.048, axis, 0.098, m["lamp_glass"], 28)
    light("libelinha", "landing", at + axis * 0.16)
    tube(part, (0.20, 0.96, 3.42), (0.20, 0.96, 3.78), 0.010, m["alu"], 8)
    hull(part, (0, 0.625, -0.02), -Y, 0.055, m["red"])
    light("libelinha", "beacon_red_belly", (0, 0.56, -0.02))
    disc(part, (0, 0.625, 0.60), Y, 0.11, 0.03, m["graphite"], 24, 0.006)
    for z, h in ((-0.95, 0.22),):
        low = spline(LIB_KNOTS, z)[1]
        span_loft(part, [(low - h, 0, section_fixed(z - 0.04, z - 0.14, 0.14, 0)),
                         (low + 0.04, 0, section_fixed(z + 0.10, z - 0.16, 0.12, 0))], m["graphite"], vertical=True)


def lib_seat(part, x, z, p, m, width=0.46):
    box(part, (width, 0.10, 0.46), (x, 1.10, z), p["seat"], 0.04)
    back = rot(X, -11)
    box(part, (width, 0.66, 0.10), (x, 1.49, z - 0.27), p["seat"], 0.045, back)
    box(part, (width * 0.55, 0.17, 0.09), (x, 1.91, z - 0.35), p["seat"], 0.035, back)
    box(part, (width * 0.45, 0.50, 0.02), (x, 1.47, z - 0.205), p["trim"], 0.008, back)
    box(part, (width * 0.9, 0.26, 0.36), (x, 0.92, z - 0.02), p["floor"], 0.02)
    for sx in (-1, 1):
        sweep(part, [(x + sx * width * 0.30, 1.76, z - 0.27), (x + sx * width * 0.26, 1.45, z - 0.19),
                     (x + sx * width * 0.20, 1.18, z - 0.12), (x + sx * 0.03, 1.166, z + 0.02)], 0.013, m["dark"], 6, 0.06)
    box(part, (0.075, 0.025, 0.055), (x, 1.17, z + 0.02), m["alu"], 0.007)


def lib_cabin(part, p, m):
    stations = (-0.17, 0.3, 0.9, 1.5, 2.1, 2.55, 2.9, 3.12)
    widths = [side_x(lib_ring(z), 0.79) - 0.05 for z in stations]
    loft(part, [[Vector((-w, 0.765, z)), Vector((w, 0.765, z)), Vector((w, 0.805, z)), Vector((-w, 0.805, z))]
                for z, w in zip(stations, widths)], p["floor"])
    loft(part, [inset(lib_ring(z), 0.045) for z in (-0.21, -0.17)], p["liner"])
    for x in (-0.46, 0.0, 0.46):
        lib_seat(part, x, 0.36, p, m, 0.43)
    for x in (-0.40, 0.40):
        lib_seat(part, x, 1.50, p, m)
    # Painel central sobre pedestal, com pala, ecrãs e instrumentos.
    box(part, (0.30, 0.46, 0.22), (0, 1.03, 2.66), m["graphite"], 0.04)
    box(part, (0.80, 0.34, 0.12), (0, 1.38, 2.62), m["graphite"], 0.045, rot(X, 10))
    box(part, (0.86, 0.035, 0.24), (0, 1.575, 2.66), m["dark"], 0.015)
    for x in (-0.22, 0.045):
        box(part, (0.20, 0.20, 0.012), (x, 1.39, 2.553), m["dial"], 0.004, rot(X, 10))
        for i, w in enumerate((0.15, 0.09, 0.13)):
            box(part, (w, 0.008, 0.004), (x, 1.44 - 0.045 * i, 2.556 - 0.008 * i), m["green"] if i == 1 else m["mark"], 0.001)
    for x, y, a in ((0.27, 1.43, 120), (0.27, 1.33, 45), (-0.36, 1.33, 250)):
        gauge(part, (x, y, 2.545 - (1.40 - y) * 0.1), 0.036, m, a)
    box(part, (0.24, 0.20, 0.55), (0, 0.91, 2.12), m["graphite"], 0.04)
    for i in range(4):
        for j in range(3):
            disc(part, (-0.07 + 0.07 * j, 1.018, 1.96 + 0.09 * i), Y, 0.016, 0.022, m["alu"], 10, 0.003)
    # Cíclico, coletivo e pedais nos dois lugares da frente (o piloto senta-se à direita).
    for x in (-0.40, 0.40):
        sweep(part, [(x, 0.81, 1.88), (x, 1.10, 1.90), (x, 1.34, 1.79)], 0.018, m["alu"], 10, 0.09)
        tube(part, (x, 1.31, 1.805), (x, 1.43, 1.755), 0.028, m["dark"], 12)
        ball(part, (x, 1.435, 1.753), 0.022, m["graphite"], 10, 6)
        for dx in (-0.11, 0.11):
            sweep(part, [(x + dx, 0.81, 2.56), (x + dx, 0.94, 2.66)], 0.012, m["alu"], 8)
            box(part, (0.11, 0.07, 0.022), (x + dx, 0.955, 2.67), m["dark"], 0.008, rot(X, 25))
    for x in (-0.11, 0.69):
        sweep(part, [(x, 0.86, 1.18), (x, 1.02, 1.44), (x, 1.10, 1.74)], 0.019, m["graphite"], 10, 0.10)
        tube(part, (x, 1.095, 1.70), (x, 1.12, 1.82), 0.028, m["dark"], 12)
    tube(part, (0.55, 0.86, -0.11), (0.55, 1.16, -0.11), 0.048, m["paint_red"], 14)
    disc(part, (0.55, 1.18, -0.11), Y, 0.022, 0.05, m["alu"], 10, 0.004)


def lib_cowling(part, p, m):
    knots = ((-2.25, 0.20, 1.80, 2.10), (-1.75, 0.40, 1.84, 2.42), (-1.15, 0.50, 1.94, 2.60), (-0.10, 0.52, 2.02, 2.63),
             (0.55, 0.45, 2.10, 2.54), (1.05, 0.18, 2.18, 2.32))
    stations = (-2.25, -2.0, -1.75, -1.45, -1.15, -0.95, -0.55, -0.10, 0.25, 0.55, 0.85, 1.05)
    rings = [section(z, *spline(knots, z), power=3.2, floor=0.8, fractions=LIB_FRACTIONS) for z in stations]

    def pick(k, i, c):
        row, _ = band(i, LIB_FRACTIONS)
        if c.z < -1.75:
            return m["graphite"]
        if row == 5 or row == 6:
            return p["lime"] if -1.75 < c.z < 0.55 else p["blue"]
        return p["blue"] if 0 <= row < 5 else p["pearl"]

    skin(part, rings, pick, p["pearl"])
    def skin_x(y, z):
        return side_x(section(z, *spline(knots, z), power=3.2, floor=0.8, fractions=LIB_FRACTIONS), y)

    for side in (-1, 1):
        # Entradas de ar: fundo escuro assente na capota, rede e lábio.
        ys = (2.225, 2.29, 2.36, 2.445)
        loft(part, [[Vector((side * (skin_x(y, z) + 0.004), y, z)) for y in ys]
                    + [Vector((side * (skin_x(y, z) - 0.02), y, z)) for y in reversed(ys)]
                    for z in (-0.74, -0.55, -0.35, -0.20, -0.07)], m["dark"])
        for i in range(9):
            z = -0.14 - 0.07 * i
            sweep(part, [(side * (skin_x(y, z) + 0.012), y, z) for y in ys], 0.008, m["graphite"], 6)
        sweep(part, [(side * (spline(knots, z)[0] + 0.006), y, z) for z, y in
                     ((-0.06, 2.21), (-0.06, 2.46), (-0.75, 2.46), (-0.75, 2.21))], 0.018, m["alu"], 8, 0.05, closed=True)
        for y in (2.27, 2.335, 2.40):
            sweep(part, [(side * (spline(knots, z)[0] + 0.012), y, z) for z in (-0.07, -0.4, -0.74)], 0.006, m["steel"], 5)
        # Fechos e junta da capota.
        sweep(part, [(side * (spline(knots, z)[0] + 0.002), 2.16, z) for z in (-1.7, -1.15, -0.55, 0.2, 0.55)], 0.006,
              m["graphite"], 5)
        for z in (-1.45, -0.95, 0.15):
            box(part, (0.018, 0.05, 0.08), (side * (spline(knots, z)[0] + 0.004), 2.18, z), m["alu"], 0.005)
    # Escape da turbina, inclinado para trás e para cima.
    a, b = Vector((0, 2.27, -1.78)), Vector((0, 2.47, -2.30))
    axis = (b - a).normalized()
    m_ = frame(a, axis) @ Matrix.Rotation(math.pi / 2, 4, "X")
    length = (b - a).length
    lathe(part, [(0.150, 0.0), (0.205, 0.0), (0.190, length * 0.45), (0.160, length * 0.55), (0.150, length * 0.5),
                 (0.150, 0.0)], m["graphite"], 36, m_)
    lathe(part, [(0.128, length * 0.3), (0.146, length * 0.3), (0.146, length * 0.9), (0.128, length * 0.9),
                 (0.128, length * 0.3)], m["steel"], 36, m_)
    lathe(part, [(0.126, length * 0.88), (0.152, length * 0.88), (0.150, length), (0.128, length), (0.126, length * 0.88)],
          m["burnt"], 36, m_)
    lathe(part, [(0, length * 0.45), (0.130, length * 0.45), (0.130, length * 0.5), (0, length * 0.5)], m["dark"], 36, m_)
    # Carenagem do mastro, mastro fixo, prato oscilante fixo e servos.
    lathe(part, [(0, 2.55), (0.24, 2.55), (0.20, 2.64), (0.12, 2.68), (0.10, 2.70), (0, 2.70)], m["graphite"], 36)
    tube(part, (0, 2.60, 0), (0, 2.742, 0), 0.062, m["steel"], 24)
    lathe(part, [(0.085, 2.732), (0.215, 2.732), (0.222, 2.747), (0.215, 2.760), (0.085, 2.760), (0.085, 2.732)], m["case"], 36)
    for k in range(3):
        a_ = math.radians(60 + 120 * k)
        d = Vector((math.sin(a_), 0, math.cos(a_)))
        foot, head = d * 0.27 + Y * 2.54, d * 0.185 + Y * 2.738
        tube(part, foot, foot.lerp(head, 0.55), 0.028, m["graphite"], 12)
        tube(part, foot.lerp(head, 0.5), head, 0.014, m["alu"], 10)
        ball(part, head, 0.024, m["steel"], 10, 6)
    # Antena de VHF.
    sweep(part, [(0, 2.56, -1.20), (0, 2.76, -1.36)], 0.009, m["graphite"], 8)


def lib_boom(part, p, m):
    stations = ((-1.95, 1.70, 0.265), (-2.3, 1.72, 0.245), (-3.1, 1.755, 0.21), (-3.9, 1.79, 0.18), (-4.7, 1.82, 0.155),
                (-4.95, 1.83, 0.148), (-5.20, 1.84, 0.14), (-5.6, 1.85, 0.13), (-6.15, 1.86, 0.115), (-6.55, 1.865, 0.075),
                (-6.72, 1.87, 0.03))
    sides = 32
    rings = [[Vector((r * math.cos(a), y + r * math.sin(a), z)) for a in (2 * math.pi * (i + 0.5) / sides for i in range(sides))]
             for z, y, r in stations[::-1]]

    def pick(k, i, c):
        if -5.20 < c.z < -4.95:
            return p["lime"]
        y = next(s[1] for s in stations if s[0] <= c.z + 0.001)
        return p["blue"] if c.y < y - 0.02 else p["pearl"]

    skin(part, rings, pick, p["pearl"])
    for z, y, r in stations[1:-3:2]:
        ring(part, (0, y, z), Z, r, 0.004, m["graphite"], 32, 5)
    # Veio do rotor de cauda, carenado no dorso, com suportes.
    sweep(part, [(0, y + r + 0.016, z) for z, y, r in stations[0:9]], 0.026, m["graphite"], 10)
    for z, y, r in stations[1:9:2]:
        box(part, (0.11, 0.05, 0.09), (0, y + r + 0.008, z), m["case"], 0.012)
    # Estabilizador horizontal com placas nas pontas.
    for side in (-1, 1):
        rings_ = [(side * x, 1.80, section_fixed(le, te, 0.11, 0)) for x, le, te in
                  ((0.0, -4.30, -4.80), (0.6, -4.33, -4.78), (1.16, -4.38, -4.76))]
        span_loft(part, rings_ if side > 0 else rings_[::-1], p["pearl"])
        plate = [(y, 0, section_fixed(le, te, 0.09, 0)) for y, le, te in
                 ((1.47, -4.60, -4.86), (1.62, -4.40, -4.87), (1.80, -4.33, -4.83), (2.02, -4.52, -4.90), (2.22, -4.72, -4.95))]
        temp = Part()
        span_loft(temp, plate, p["blue"], lambda k, i, c: p["lime"] if c.y > 2.0 else p["blue"], vertical=True)
        part.merge(temp, move((side * 1.175, 0, 0)))
        at = Vector((side * 1.20, 1.80, -4.52))
        hull(part, at, X * side, 0.036, m["red"] if side > 0 else m["green"])
        light("libelinha", "nav_red_left" if side > 0 else "nav_green_right", at + X * side * 0.036)
    # Derivas superior e ventral.
    upper = ((1.86, -5.75, -6.72), (2.20, -6.08, -6.83), (2.55, -6.36, -6.93), (2.82, -6.55, -6.98), (2.90, -6.70, -6.96))
    span_loft(part, [(y, 0, section_fixed(le, te, 0.085, 0)) for y, le, te in upper], p["blue"],
              lambda k, i, c: p["lime"] if 2.42 < c.y < 2.55 else (p["pearl"] if c.y > 2.55 else p["blue"]), vertical=True)
    lower = ((1.16, -6.55, -6.83), (1.25, -6.38, -6.85), (1.55, -6.12, -6.80), (1.84, -5.82, -6.70))
    span_loft(part, [(y, 0, section_fixed(le, te, 0.085, 0)) for y, le, te in lower], p["blue"], vertical=True)
    # Patim de cauda.
    sweep(part, [(0, 1.22, -6.45), (0, 0.98, -6.62), (0, 0.97, -6.90)], 0.022, m["steel"], 10, 0.08)
    disc(part, (0, 2.915, -6.82), Y, 0.035, 0.035, m["alu"], 16, 0.004)
    hull(part, (0, 2.932, -6.82), Y, 0.030, m["red"])
    light("libelinha", "beacon_red_fin", (0, 2.962, -6.82))
    disc(part, (0, 2.25, -6.87), Z, 0.026, 0.05, m["alu"], 14, 0.004)
    hull(part, (0, 2.25, -6.895), -Z, 0.022, m["white_light"])
    light("libelinha", "white_tail", (0, 2.25, -6.92))
    # Caixa de engrenagens e veio do rotor de cauda.
    gear = Vector((0, TAIL_HUB.y, TAIL_HUB.z))
    disc(part, gear + Vector((-0.09, 0, 0)), X, 0.14, 0.13, m["case"], 28, 0.025)
    disc(part, gear + Vector((-0.165, 0, 0)), X, 0.095, 0.05, m["graphite"], 24, 0.01)
    tube(part, gear + Vector((-0.17, 0, 0)), gear + Vector((-0.31, 0, 0)), 0.030, m["steel"], 14)
    # Guarda: aro no plano do rotor, um pouco maior que as pás, com três escoras oblíquas.
    radius, gx = TAIL_R + 0.10, TAIL_HUB.x

    def on_ring(deg):
        a = math.radians(deg)
        return Vector((gx, TAIL_HUB.y + radius * math.sin(a), TAIL_HUB.z + radius * math.cos(a)))

    sweep(part, [on_ring(360 * i / 64) for i in range(64)], 0.021, m["alu"], 10, closed=True)
    for deg, start in ((-35, (-0.10, 1.75, -5.55)), (215, (-0.03, 1.55, -6.45)), (145, (-0.03, 2.22, -6.55))):
        tube(part, start, on_ring(deg), 0.015, m["alu"], 10)
        ball(part, on_ring(deg), 0.028, m["graphite"], 10, 6)


def lib_skids(part, p, m):
    for side in (-1, 1):
        x = side * 1.10
        path = [(x, 0.16, -1.62), (x, 0.058, -1.30), (x, 0.058, 1.90), (x, 0.11, 2.22), (x, 0.34, 2.46)]
        sweep(part, path, 0.046, m["graphite"], 16, 0.25)
        for end, direction in ((path[0], (0, 0.30, -1)), (path[-1], (0, 1, 0.55))):
            disc(part, end, direction, 0.052, 0.03, m["rubber"], 16, 0.006)
        # Sapatas de desgaste sob o patim.
        for z in (-0.85, 0.40, 1.60):
            box(part, (0.085, 0.022, 0.42), (x, 0.011, z), m["steel"], 0.006)
            for dz in (-0.19, 0.19):
                ring(part, (x, 0.058, z + dz), Z, 0.049, 0.006, m["steel"], 20, 6)
        for z in (-0.47, 1.23):
            ring(part, (x, 0.062, z), Z, 0.050, 0.008, m["alu"], 20, 8)
    for z in (-0.47, 1.23):
        sweep(part, [(1.10, 0.07, z), (1.02, 0.24, z), (0.68, 0.64, z), (-0.68, 0.64, z), (-1.02, 0.24, z), (-1.10, 0.07, z)],
              0.040, m["graphite"], 14, 0.20)
        for side in (-1, 1):
            box(part, (0.20, 0.10, 0.17), (side * 0.56, 0.655, z), m["case"], 0.025)


def lib_rotor(p, m):
    part = Part()
    cone = 2.4
    lathe(part, [(0.060, -0.190), (0.150, -0.188), (0.205, -0.178), (0.205, -0.164), (0.100, -0.154), (0.060, -0.154),
                 (0.060, -0.190)], m["alu"], 36, move(HUB))
    tube(part, HUB + Y * -0.222, HUB + Y * 0.04, 0.052, m["steel"], 24)
    lathe(part, [(0, -0.05), (0.20, -0.05), (0.215, -0.02), (0.215, 0.025), (0.19, 0.055), (0, 0.055)], m["graphite"], 36,
          move(HUB))
    lathe(part, [(0, 0.05), (0.14, 0.05), (0.13, 0.11), (0.09, 0.165), (0.04, 0.195), (0, 0.20)], p["lime"], 36, move(HUB))
    for k in range(9):
        a = 2 * math.pi * k / 9
        disc(part, HUB + Vector((0.172 * math.sin(a), 0.058, 0.172 * math.cos(a))), Y, 0.014, 0.022, m["alu"], 8, 0.003)
    stations = ((0.66, 0.15, 0.24, 11), (0.90, 0.29, 0.13, 10.5), (1.6, 0.30, 0.115, 8.5), (2.6, 0.30, 0.11, 6.5),
                (3.6, 0.30, 0.105, 5), (4.45, 0.30, 0.10, 4), (4.62, 0.30, 0.10, 3.8), (4.86, 0.30, 0.095, 3.5),
                (5.00, 0.285, 0.09, 3.3), (5.07, 0.22, 0.085, 3.2), (5.10, 0.12, 0.08, 3.2))
    for k in range(3):
        turn = rot(Y, 120 * k + 180)
        along = turn @ X
        motion = turn @ -Z

        def pick(r0, r1, i):
            if r0 >= 4.99:
                return m["alu"]
            if r0 >= 4.62:
                return p["lime"]
            if r0 >= 4.45:
                return m["mark"]
            return m["alu"] if i in (7, 8) and r0 >= 1.6 else p["blade"]

        blade(part, along, motion, Y, stations, pick, cone, HUB)
        lift = math.tan(math.radians(cone))

        def at(r, forward=0.0, up=0.0, along=along, motion=motion, lift=lift):
            return HUB + along * r + motion * forward + Y * (r * lift + up)

        # Braço do cubo, punho com rolamentos, parafusos da pá, corno de passo e haste.
        tube(part, at(0.14), at(0.34), 0.060, m["graphite"], 16)
        tube(part, at(0.32), at(0.62), 0.070, m["case"], 18)
        for r in (0.34, 0.60):
            tube(part, at(r - 0.018), at(r + 0.018), 0.083, m["alu"], 18)
        for up in (0.028, -0.028):
            tube(part, at(0.60, 0, up), at(0.82, 0, up), 0.020, m["alu"], 10)
        box(part, (0.14, 0.022, 0.13), at(0.76, 0, 0.038), m["steel"], 0.006, rot(Y, 120 * k + 180))
        box(part, (0.14, 0.022, 0.13), at(0.76, 0, -0.038), m["steel"], 0.006, rot(Y, 120 * k + 180))
        for r in (0.72, 0.80):
            disc(part, at(r, 0, 0.0), Y, 0.022, 0.13, m["graphite"], 12, 0.004)
        horn = at(0.36, 0.165, -0.035)
        sweep(part, [at(0.40, 0.04, -0.02), horn], 0.022, m["steel"], 10)
        ball(part, horn, 0.028, m["alu"], 10, 6)
        a = math.atan2(horn.x, horn.z)
        low = Vector((0.185 * math.sin(a), HUB.y - 0.162, 0.185 * math.cos(a)))
        tube(part, low, horn, 0.013, m["alu"], 10)
        ball(part, low, 0.024, m["steel"], 10, 6)
    # Tesoura que arrasta o prato rotativo.
    sweep(part, [HUB + Vector((0.0, -0.17, -0.19)), HUB + Vector((0.0, -0.10, -0.27)), HUB + Vector((0.0, -0.030, -0.12))],
          0.014, m["steel"], 8)
    return part


def lib_tail_rotor(p, m):
    part = Part()
    hub = TAIL_HUB
    stations = ((0.09, 0.075, 0.30, 12), (0.20, 0.135, 0.12, 11), (0.58, 0.135, 0.11, 9), (0.66, 0.135, 0.10, 8.5),
                (0.77, 0.130, 0.09, 8), (0.80, 0.06, 0.08, 8))
    for k in range(2):
        turn = rot(X, 180 * k + 28)
        along = turn @ Y
        motion = turn @ -Z

        def pick(r0, r1, i):
            return p["lime"] if r0 >= 0.66 else m["mark"] if r0 >= 0.58 else p["blade"]

        blade(part, along, motion, -X, stations, pick, 0.0, hub)
        tube(part, hub + along * 0.03, hub + along * 0.14, 0.032, m["steel"], 12)
        horn = hub + along * 0.10 + motion * 0.07 + X * 0.03
        sweep(part, [hub + along * 0.10, horn], 0.012, m["alu"], 8)
        tube(part, horn, hub + along * 0.02 + motion * 0.05 + X * 0.045, 0.008, m["alu"], 8)
    disc(part, hub, X, 0.068, 0.09, m["graphite"], 24, 0.012)
    hull(part, hub + Vector((-0.045, 0, 0)), -X, 0.045, m["alu"])
    return part


def libelinha(out):
    reset()
    m, p = common(), lib_paints()
    body = Part()
    lib_fuselage(body, p, m)
    lib_cabin(body, p, m)
    lib_cowling(body, p, m)
    lib_boom(body, p, m)
    lib_skids(body, p, m)
    north("Body", (0, 0, 0), body)
    north("Rotor_0", HUB, lib_rotor(p, m))
    north("Rotor_1", TAIL_HUB, lib_tail_rotor(p, m))
    export(out / "libelinha.glb")
    return out / "libelinha.glb"


# ---------------------------------------------------------------- principal

MODELS = {"pelicano": pelicano, "libelinha": libelinha}


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    out, wanted = Path(args[0]), args[1:] or list(MODELS)
    out.mkdir(parents=True, exist_ok=True)
    made = [MODELS[name](out) for name in wanted]
    for path in made:
        report(path)
    for name, points in LIGHTS.items():
        for label, at in points:
            print("LIGHT %s %s %s" % (name, label, at))


if __name__ == "__main__":
    main()
