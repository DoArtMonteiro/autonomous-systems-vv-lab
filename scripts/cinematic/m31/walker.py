"""Explorador de seis pernas «caranguejo» em GLB, para o simulador recreativo.

    blender --factory-startup --disable-autoexec --background --python-exit-code 1 \
        --python walker.py -- <pasta_saida>

Geometria e materiais gerados integralmente por este guião, sem modelos, texturas ou marcas de
terceiros e com aleatoriedade de semente fixa. Não reproduz um produto real. Usa os auxiliares de
../m28.

Eixos glTF, como nos restantes veículos terrestres: x = esquerda, y = cima, z = frente, em metros.
O nariz aponta para +z. A origem está no eixo longitudinal, a meio do corpo, à altura do solo na
postura de repouso (ventre a 1,25 m, pivôs das ancas a 1,45 m).

Nós: Body; Coxa_i, Femur_i, Tibia_i (irmãos, sem hierarquia, rotação identidade), i = 0..5 na ordem
frente esquerda, frente direita, meio esquerda, meio direita, trás esquerda, trás direita. Nos seis
casos a peça estende-se em +x a partir do seu pivô: quem a mostra roda-a para o sítio.
  Coxa_i   roda em y (vertical) no seu pivô; 0,45 m até ao pivô do fémur.
  Femur_i  roda em z (eixo local atravessado à perna); positivo sobe; 1,25 m até ao joelho.
  Tibia_i  roda em z; ângulo absoluto = fémur - (180 - ângulo interior do joelho); 1,75 m até ao pé.
"""
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "m28"))
from vehicles import box as _box, disc as _disc, ring as _ring  # noqa: E402
from vehicles import (X, Y, Z, Part, convex, export, frame, image, lathe, loft, material,  # noqa: E402
                      move, node, report, reset, rot, sweep, textured_uv, tube)
from vehicles28 import paints, seam_map  # noqa: E402

COXA, FEMUR, TIBIA = 0.45, 1.25, 1.75
HIP_X, HIP_Y = 1.0, 1.45
STATIONS = (1.35, 0.0, -1.35)
# Pivôs das ancas na ordem das pernas: (x, z).
HIPS = tuple((side * HIP_X, z) for z in STATIONS for side in (1, -1))
FOOT_RADIUS = 0.15  # raio da calota do pé; o ponto mais distante fica exatamente em x = TIBIA


# ---------------------------------------------------------------- orçamento de triângulos

def box(part, size, at, mat, bevel=0.006, turn=None):
    """`vehicles.box` sem chanfro nas lâminas finas, onde não se vê."""
    _box(part, size, at, mat, 0.0 if min(size) <= 0.022 else bevel, turn)


def disc(part, at, axis, radius, width, mat, sides=14, bevel=0.01):
    """`vehicles.disc` com menos lados: as peças aqui são pequenas."""
    _disc(part, at, axis, radius, width, mat, max(8, min(sides, 20) * 3 // 4), bevel)


def ring(part, at, axis, radius, thick, mat, sides=16, minor=5):
    _ring(part, at, axis, radius, thick, mat, min(sides, 18), min(minor, 5))


# ---------------------------------------------------------------- materiais

def wear_map(name, base, spread, seed, size=256):
    """Rugosidade com manchas e riscos, repetível nos dois eixos (canal verde)."""
    rng = np.random.default_rng(seed)
    value = np.zeros((size, size))
    for cells, weight in ((5, 0.55), (13, 0.30), (41, 0.15)):
        grid = rng.random((cells, cells)) - 0.5
        at = np.arange(size) * cells / size
        i = at.astype(int)
        f = at - i
        f = f * f * (3 - 2 * f)
        j = (i + 1) % cells
        rows = grid[i] * (1 - f[:, None]) + grid[j] * f[:, None]
        value += weight * (rows[:, i] * (1 - f) + rows[:, j] * f)
    for _ in range(90):
        row, col = rng.integers(0, size, 2)
        slope = rng.normal(0, 0.35)
        for step in range(int(rng.integers(6, 34))):
            value[(row + int(step * slope)) % size, (col + step) % size] += 0.55
    rough = np.clip(base + spread * value, 0.05, 1.0)
    rgb = np.ones((size, size, 3), np.float32)
    rgb[..., 1] = rough
    return image(name, rgb)


def worn(name, color, metal, rough, seed, normal=None, strength=0.6):
    m = material(name, color, metal, rough, normal, strength)
    tree = m.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = wear_map(name + "_wear", rough, 0.22, seed)
    split = tree.nodes.new("ShaderNodeSeparateColor")
    tree.links.new(tex.outputs["Color"], split.inputs["Color"])
    tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
    return m


def clear_glass():
    """Vidro translúcido da cabina (alphaMode BLEND no glTF)."""
    m = material("walker_glass", (0.10, 0.22, 0.28), 0.0, 0.04)
    shader = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Alpha"].default_value = 0.22
    m.surface_render_method = "BLENDED"
    return m


def walker_materials():
    m = paints()
    seams = bpy.data.images.get("seams") or seam_map()
    m.update({
        "hull": worn("walker_white", (0.68, 0.66, 0.59), 0.08, 0.42, 3, seams),
        "hull_teal": worn("walker_teal", (0.012, 0.115, 0.125), 0.45, 0.36, 4, seams),
        "cover": worn("walker_amber", (0.80, 0.25, 0.018), 0.20, 0.44, 5),
        "frame": worn("walker_graphite", (0.075, 0.080, 0.088), 0.55, 0.46, 6),
        "shell": worn("walker_leg_white", (0.60, 0.59, 0.54), 0.10, 0.44, 7),
        "chrome": material("walker_chrome", (0.80, 0.81, 0.83), 1.0, 0.14),
        "hazard": material("walker_hazard", (0.90, 0.55, 0.01), 0.0, 0.55),
        "cable": material("walker_cable", (0.012, 0.012, 0.014), 0.0, 0.62),
        "seat": material("walker_seat", (0.030, 0.060, 0.070), 0.0, 0.92),
        "trim": material("walker_trim", (0.30, 0.29, 0.26), 0.0, 0.80),
        "floor": material("walker_floor", (0.085, 0.080, 0.072), 0.2, 0.75),
        "screen": material("walker_screen", (0.01, 0.06, 0.08), 0.0, 0.18, emit=(0.02, 0.30, 0.36)),
        "readout": material("walker_readout", (0.20, 0.09, 0.01), 0.0, 0.2, emit=(0.75, 0.32, 0.02)),
        "see": clear_glass(),
    })
    return m


# ---------------------------------------------------------------- auxiliares

def area(outline):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline, outline[1:] + outline[:1])) / 2


def plate(part, outline, z0, z1, mat, holes=(), matrix=None):
    """Prisma em x-y entre z0 e z1, com furos passantes."""
    loops = [list(outline) if area(list(outline)) > 0 else list(outline)[::-1]]
    loops += [list(h) if area(list(h)) < 0 else list(h)[::-1] for h in holes]
    flat = [p for loop in loops for p in loop]
    n = len(flat)
    verts = [Vector((x, y, z0)) for x, y in flat] + [Vector((x, y, z1)) for x, y in flat]
    faces = []
    for tri in tessellate_polygon([[Vector((x, y, 0)) for x, y in loop] for loop in loops]):
        a, b, c = tri
        if area([flat[a], flat[b], flat[c]]) < 0:
            b, c = c, b
        faces.append([n + a, n + b, n + c])
        faces.append([c, b, a])
    start = 0
    for loop in loops:
        count = len(loop)
        for i in range(count):
            a, b = start + i, start + (i + 1) % count
            faces.append([a, b, n + b, n + a])
        start += count
    part.add(verts, faces, mat, orient=False, matrix=matrix)


def arc(cx, cy, r, a0, a1, steps=10):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps + 1)]


def stadium(x0, x1, cy, r, steps=8):
    return arc(x1, cy, r, -90, 90, steps) + arc(x0, cy, r, 90, 270, steps)


def flat_plate(part, outline, y0, y1, mat):
    """Chapa horizontal: contorno (x, z) entre as alturas y0 e y1."""
    plate(part, outline, -y1, -y0, mat, matrix=rot(X, 90))


def along(at, axis):
    """Matriz para `lathe` com a altura do perfil segundo `axis`."""
    return frame(at, axis) @ rot(X, 90)


def stud(part, at, axis, radius, height, mat, sides=6):
    """Cabeça de parafuso ou rebite: prisma curto centrado em `at`."""
    step = Vector(axis).normalized() * height / 2
    tube(part, Vector(at) - step, Vector(at) + step, radius, mat, sides)


def bolts(part, at, axis, radius, count, size, mat, height=0.007, phase=0.0):
    m = frame(at, axis)
    for i in range(count):
        a = 2 * math.pi * (i + phase) / count
        p = m @ Vector((radius * math.cos(a), radius * math.sin(a), 0))
        tube(part, p, p + Vector(axis).normalized() * height, size, mat, 6)


def hazard_band(part, at, axis, radius, z0, z1, sectors, m, thick=0.003):
    """Faixa de aviso em setores alternados à volta de um tambor."""
    mat = frame(at, axis)
    for i in range(sectors):
        a0, a1 = 2 * math.pi * i / sectors, 2 * math.pi * (i + 1) / sectors
        pts = [Vector((r * math.cos(a), r * math.sin(a), z))
               for a in (a0, a1) for r in (radius - 0.004, radius + thick) for z in (z0, z1)]
        faces = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
        convex(part, pts, faces, m["hazard"] if i % 2 else m["dark"], mat)


def hazard_stripes(part, x0, x1, y0, y1, z0, z1, count, m, slant=0.6):
    """Riscas inclinadas sobre uma face plana em z."""
    step = (x1 - x0) / count
    lean = (y1 - y0) * slant
    for i in range(count):
        a = x0 + step * i
        plate(part, [(a, y0), (a + step, y0), (a + step + lean, y1), (a + lean, y1)], z0, z1,
              m["hazard"] if i % 2 else m["dark"])


def drum(part, at, axis, radius, length, m, fins=2, cap="alu", bolt_count=8, boss=True):
    """Atuador rotativo: corpo alhetado, tampa maquinada, parafusos e cubo central."""
    matrix = along(at, axis)
    top = length - 0.022
    profile = [(0, 0), (radius - 0.008, 0), (radius, 0.008)]
    gap = (top - 0.016) / (fins + 1)
    for k in range(fins):
        h = 0.012 + gap * (k + 0.6)
        profile += [(radius, h), (radius - 0.016, h + 0.003), (radius - 0.016, h + 0.010), (radius, h + 0.013)]
    profile += [(radius, top), (radius - 0.012, top), (0, top)]
    lathe(part, profile, m["frame"], 20, matrix)
    lathe(part, [(radius - 0.010, top), (radius - 0.006, top + 0.004), (radius - 0.006, length - 0.006),
                 (radius - 0.014, length), (radius * 0.55, length), (radius * 0.52, length - 0.006),
                 (0, length - 0.006)], m[cap], 20, matrix)
    unit = Vector(axis).normalized()
    face = Vector(at) + unit * length
    bolts(part, face - unit * 0.001, axis, radius * 0.74, bolt_count, radius * 0.075, m["steel"])
    if boss:
        lathe(part, [(0, length - 0.008), (radius * 0.34, length - 0.008), (radius * 0.34, length + 0.002),
                     (radius * 0.24, length + 0.006), (0, length + 0.006)], m["frame"], 12, matrix)


def spline3(points, steps=6):
    """Catmull-Rom pelos pontos dados, para cabos com folga."""
    pts = [Vector(p) for p in points]
    ends = [pts[0]] + pts + [pts[-1]]
    out = []
    for p0, p1, p2, p3 in zip(ends, ends[1:], ends[2:], ends[3:]):
        for i in range(steps):
            t = i / steps
            out.append(0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                              + (3 * p1 - p0 - 3 * p2 + p3) * t * t * t))
    out.append(pts[-1])
    return out


def cable(part, points, radius, m, steps=3):
    sweep(part, spline3(points, steps), radius, m["cable"], 6)


def gland(part, at, axis, m, radius=0.034, length=0.028):
    matrix = along(at, axis)
    lathe(part, [(0, 0), (radius, 0), (radius, length * 0.55), (radius * 0.72, length), (0, length)], m["steel"], 10, matrix)
    lathe(part, [(radius, length * 0.15), (radius + 0.005, length * 0.2), (radius + 0.005, length * 0.4),
                 (radius, length * 0.45), (radius, length * 0.15)], m["dark"], 10, matrix)


def clip(part, at, size, m):
    box(part, size, at, m["steel"], 0.005)


# ---------------------------------------------------------------- pernas

def coxa_part(m):
    """Da rotação vertical (origem) ao pivô do fémur em (0,45; 0; 0)."""
    part = Part()
    # Atuador de guinada: tambor vertical com munhões para os rolamentos do corpo.
    lathe(part, [(0, -0.135), (0.150, -0.135), (0.165, -0.120), (0.165, -0.078), (0.147, -0.074), (0.147, -0.064),
                 (0.165, -0.060), (0.165, -0.030), (0.147, -0.026), (0.147, -0.016), (0.165, -0.012), (0.165, 0.120),
                 (0.150, 0.135), (0, 0.135)], m["frame"], 28)
    hazard_band(part, (0, 0, 0), Y, 0.165, 0.062, 0.104, 20, m)
    for sy in (-1, 1):
        lathe(part, [(0, sy * 0.130), (0.085, sy * 0.130), (0.085, sy * 0.142), (0.060, sy * 0.148), (0, sy * 0.148)],
              m["chrome"], 20)
        bolts(part, (0, sy * 0.134, 0), (0, sy, 0), 0.120, 8, 0.011, m["steel"])
    for side in (-1, 1):
        # Braços da forquilha, fora do plano do fémur (|z| > 0,145), e os atuadores da anca.
        outline = [(0.02, -0.105)] + [(0.30, -0.118)] + arc(COXA, 0, 0.128, -90, 90, 10) + [(0.30, 0.118), (0.02, 0.105)]
        z0, z1 = sorted((side * 0.155, side * 0.192))
        plate(part, outline, z0, z1, m["frame"], (stadium(0.19, 0.28, 0.0, 0.042, 5),))
        z0, z1 = sorted((side * 0.100, side * 0.160))
        box(part, (0.11, 0.20, z1 - z0), (0.035, 0, (z0 + z1) / 2), m["frame"], 0.02)
        drum(part, (COXA, 0, side * 0.190), (0, 0, side), 0.142, 0.095, m, fins=2, boss=True)
        for x in (0.17, 0.32):
            for y in (-0.082, 0.082):
                stud(part, (x, y, side * 0.194), Z, 0.013, 0.010, m["steel"])
    # Cabo de potência: do tambor de guinada ao bucim no eixo da anca (face -z).
    gland(part, (COXA, 0, -0.290), (0, 0, -1), m)
    gland(part, (-0.035, 0.020, -0.158), (-0.2, 0, -1), m, 0.028, 0.03)
    cable(part, [(-0.04, 0.02, -0.180), (0.02, -0.030, -0.245), (0.16, -0.105, -0.262), (0.29, -0.122, -0.300),
                 (0.40, -0.075, -0.322), (COXA, 0.000, -0.312)], 0.016, m)
    clip(part, (0.18, -0.108, -0.225), (0.032, 0.022, 0.085), m)
    return part


FEMUR_TOP = ((0.0, 0.135), (0.30, 0.160), (0.70, 0.150), (FEMUR, 0.122))


def femur_top(x):
    for (x0, y0), (x1, y1) in zip(FEMUR_TOP, FEMUR_TOP[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return FEMUR_TOP[-1][1]


def femur_part(m):
    """Do pivô da anca (origem) ao joelho em (1,25; 0; 0)."""
    part = Part()
    # Duas chapas com furos de aligeiramento; a tíbia passa entre elas (|z| < 0,095).
    outline = (arc(0, 0, 0.135, 90, 270, 10) + [(0.30, -0.142), (0.72, -0.118)]
               + arc(FEMUR, 0, 0.122, -90, 90, 10) + [(0.70, 0.150), (0.30, 0.160)])
    holes = (arc(0.305, 0.008, 0.078, 0, 360, 14)[:-1], stadium(0.505, 0.665, 0.008, 0.070, 5),
             stadium(0.835, 0.975, 0.006, 0.056, 5))
    for side in (-1, 1):
        z0, z1 = sorted((side * 0.105, side * 0.137))
        plate(part, outline, z0, z1, m["shell"], holes)
        # Rebordos prensados em volta dos furos.
        for hole in holes:
            sweep(part, [(x, y, side * 0.138) for x, y in hole], 0.008, m["frame"], 4, closed=True)
        for x, y in ((0.20, 0.118), (0.20, -0.108), (0.42, 0.122), (0.42, -0.108), (0.75, 0.116), (0.75, -0.092),
                     (1.04, 0.100), (1.04, -0.090)):
            stud(part, (x, y, side * 0.139), Z, 0.012, 0.010, m["steel"])
        # Atuador do joelho na face exterior e rolamento da anca.
        drum(part, (FEMUR, 0, side * 0.137), (0, 0, side), 0.130, 0.083, m, fins=1, boss=True)
        hazard_band(part, (FEMUR, 0, side * 0.137), (0, 0, side), 0.130, 0.040, 0.058, 14, m)
        ring(part, (0, 0, side * 0.139), Z, 0.084, 0.011, m["chrome"], 24, 6)
        disc(part, (0, 0, side * 0.140), Z, 0.070, 0.008, m["frame"], 20, 0.002)
        bolts(part, (0, 0, side * 0.141), (0, 0, side), 0.052, 6, 0.010, m["steel"])
    # Cubo da anca, anteparas e caixa do controlador entre as chapas.
    tube(part, (0, 0, -0.106), (0, 0, 0.106), 0.092, m["frame"], 20)
    for x in (0.415, 0.750):
        box(part, (0.040, 0.205, 0.215), (x, 0.012, 0), m["frame"], 0.010)
    box(part, (0.300, 0.120, 0.150), (0.5825, 0.004, 0), m["frame"], 0.022)
    for i in range(6):
        box(part, (0.018, 0.100, 0.172), (0.505 + 0.032 * i, 0.004, 0), m["dark"], 0.004)
    tube(part, (0.985, 0.052, -0.108), (0.985, 0.052, 0.108), 0.024, m["steel"], 10)  # alto: a tíbia dobra por baixo
    # Cobertura superior.
    rings = []
    for x, lift, wide in ((0.225, 0.008, 0.138), (0.265, 0.030, 0.146), (0.55, 0.036, 0.146), (0.93, 0.030, 0.146),
                          (0.99, 0.008, 0.136)):
        top = femur_top(x)
        rings.append([Vector((x, top + y, z)) for y, z in
                      ((-0.020, -wide), (lift - 0.010, -wide), (lift, -wide + 0.022), (lift, wide - 0.022),
                       (lift - 0.010, wide), (-0.020, wide), (-0.020, wide - 0.018), (0.000, wide - 0.040),
                       (0.000, -wide + 0.040), (-0.020, -wide + 0.018))])
    loft(part, rings, m["cover"])
    for x in (0.31, 0.88):
        for z in (-0.095, 0.095):
            stud(part, (x, femur_top(x) + 0.033, z), Y, 0.013, 0.008, m["steel"])
    for i in range(4):
        x = 0.50 + 0.045 * i
        box(part, (0.022, 0.005, 0.120), (x, femur_top(x) + 0.036, -0.030), m["dark"], 0.001)
    # Cabo: do bucim sobre o eixo da anca (face +z) ao bucim do joelho, com folga sobre a cobertura.
    gland(part, (0, 0, 0.294), (0, 0, 1), m)
    gland(part, (FEMUR, 0, 0.228), (0, 0, 1), m)
    cable(part, [(0.000, 0.000, 0.320), (0.075, 0.095, 0.322), (0.190, 0.185, 0.245), (0.300, 0.212, 0.108),
                 (0.480, 0.232, 0.095), (0.660, 0.206, 0.092), (0.860, 0.222, 0.095), (1.040, 0.168, 0.168),
                 (1.170, 0.092, 0.252), (FEMUR, 0.004, 0.258)], 0.017, m)
    for x in (0.34, 0.66, 0.88):
        y = {0.34: 0.205, 0.66: 0.195, 0.88: 0.204}[x]
        clip(part, (x, y, 0.095), (0.030, 0.046, 0.055), m)
    return part


def octagon(x, half_h, half_w, cut=0.30, lift=0.0):
    ch, cw = half_h * cut, half_w * cut
    return [Vector((x, y + lift, z)) for y, z in
            ((-half_h, -half_w + cw), (-half_h, half_w - cw), (-half_h + ch, half_w), (half_h - ch, half_w),
             (half_h, half_w - cw), (half_h, -half_w + cw), (half_h - ch, -half_w), (-half_h + ch, -half_w))]


def tibia_part(m):
    """Do joelho (origem) à ponta do pé em (1,75; 0; 0)."""
    part = Part()
    tube(part, (0, 0, -0.092), (0, 0, 0.092), 0.098, m["frame"], 20)
    for side in (-1, 1):
        ring(part, (0, 0, side * 0.090), Z, 0.070, 0.008, m["chrome"], 20, 5)
        tube(part, (0, 0, side * 0.052), (0, 0, side * 0.064), 0.104, m["steel"], 18)
    # Braçadeira central com parafusos radiais.
    tube(part, (0, 0, -0.030), (0, 0, 0.030), 0.109, m["shell"], 18)
    for a in range(40, 360, 45):
        out = Vector((math.cos(math.radians(a)), math.sin(math.radians(a)), 0))
        tube(part, out * 0.106, out * 0.117, 0.009, m["steel"], 6)
    # Viga em caixa, mais estreita que a forquilha do fémur.
    loft(part, [octagon(*s) for s in ((0.02, 0.080, 0.078), (0.24, 0.102, 0.083), (0.55, 0.096, 0.083),
                                       (0.96, 0.072, 0.066), (1.30, 0.056, 0.052))], m["frame"])
    # Canela blindada e a sua junta.
    guard = []
    for x, half_h, half_w, lift in ((0.56, 0.026, 0.066, 0.092), (0.62, 0.040, 0.092, 0.096), (0.92, 0.038, 0.088, 0.078),
                                     (1.20, 0.030, 0.070, 0.058), (1.26, 0.018, 0.052, 0.052)):
        guard.append(octagon(x, half_h, half_w, 0.55, lift))
    loft(part, guard, m["cover"])
    for x, y in ((0.68, 0.134), (1.10, 0.097)):
        for z in (-0.045, 0.045):
            stud(part, (x, y, z), Y, 0.012, 0.012, m["steel"])
    for side in (-1, 1):
        # Painéis laterais, riscas de aviso junto ao joelho e parafusos.
        z0, z1 = sorted((side * 0.080, side * 0.088))
        plate(part, [(0.58, -0.062), (0.94, -0.046), (0.94, 0.036), (0.58, 0.058)], z0, z1, m["shell"])
        z0, z1 = sorted((side * 0.082, side * 0.087))
        hazard_stripes(part, 0.300, 0.475, -0.070, 0.070, z0, z1, 5, m, 0.45)
        for x, y in ((0.61, -0.038), (0.61, 0.034), (0.91, -0.028), (0.91, 0.020)):
            stud(part, (x, y, side * 0.090), Z, 0.010, 0.008, m["steel"])
    # Cabo do sensor de carga: do bucim do joelho (face -z) para dentro, já longe da forquilha.
    gland(part, (0, 0, -0.229), (0, 0, -1), m)
    cable(part, [(0.000, 0.000, -0.258), (0.120, 0.052, -0.265), (0.300, 0.112, -0.228), (0.430, 0.122, -0.140),
                 (0.540, 0.114, -0.112), (0.800, 0.086, -0.108), (1.060, 0.070, -0.090), (1.280, 0.062, -0.064),
                 (1.350, 0.040, -0.066)], 0.014, m)
    for x, y, z in ((0.545, 0.096, -0.100), (0.93, 0.064, -0.088), (1.25, 0.050, -0.060)):
        clip(part, (x, y, z), (0.030, 0.044, 0.038), m)
    gland(part, (1.35, 0.030, -0.052), (0, 0.15, -1), m, 0.022, 0.022)
    # Amortecedor: manga, haste cromada, mola e forqueta do tornozelo.
    lathe(part, [(0, 1.26), (0.066, 1.26), (0.074, 1.285), (0.068, 1.31), (0.062, 1.43), (0.078, 1.44), (0.078, 1.47),
                 (0.052, 1.475), (0, 1.475)], m["frame"], 18, rot(Z, -90))
    hazard_band(part, (1.335, 0, 0), X, 0.066, 0.0, 0.040, 16, m)
    tube(part, (1.46, 0, 0), (1.60, 0, 0), 0.036, m["chrome"], 14)
    coil = []
    for i in range(4 * 10 + 1):
        a = 2 * math.pi * i / 10
        coil.append((1.477 + 0.084 * i / (4 * 10), 0.060 * math.cos(a), 0.060 * math.sin(a)))
    sweep(part, coil, 0.0075, m["cover"], 5)
    lathe(part, [(0, 1.562), (0.082, 1.562), (0.082, 1.585), (0.060, 1.592), (0, 1.592)], m["steel"], 20, rot(Z, -90))
    # Fole de borracha e sapata redonda: a calota acaba exatamente em x = TIBIA.
    lathe(part, [(0, 1.585), (0.052, 1.585), (0.066, 1.597), (0.050, 1.606), (0.068, 1.618), (0.052, 1.628),
                 (0.064, 1.640), (0, 1.640)], m["rubber"], 20, rot(Z, -90))
    centre = TIBIA - FOOT_RADIUS
    cap = [(r * math.sin(math.radians(a)), centre + r * math.cos(math.radians(a)))
           for a, r in ((a, FOOT_RADIUS - dip) for a, dip in (
               (0, 0), (9, 0), (19, 0), (26, 0), (28, 0.009), (32, 0.009), (34, 0), (43, 0), (50, 0), (52, 0.009),
               (56, 0.009), (58, 0), (67, 0), (74, 0)))]
    cap[0] = (0.0, TIBIA)
    lathe(part, cap + [(0.140, 1.628), (0, 1.628)], m["rubber"], 28, rot(Z, -90))
    lathe(part, [(0, 1.618), (0.128, 1.618), (0.140, 1.626), (0.140, 1.640), (0, 1.640)], m["alu"], 28, rot(Z, -90))
    bolts(part, (1.619, 0, 0), (-1, 0, 0), 0.108, 8, 0.011, m["steel"], 0.010)
    return part


# ---------------------------------------------------------------- corpo

def chassis(part, m):
    frame_, alu, steel, dark = m["frame"], m["alu"], m["steel"], m["dark"]
    # Casco inferior estreito, para as ancas rodarem ao lado.
    section = ((0.46, 1.262), (0.68, 1.385), (0.68, 1.650), (0.61, 1.730), (-0.61, 1.730), (-0.68, 1.650),
               (-0.68, 1.385), (-0.46, 1.262))
    stations = ((-1.74, 0.86), (-1.64, 1.0), (1.60, 1.0), (1.74, 0.86))
    loft(part, [[Vector((x * s, 1.49 + (y - 1.49) * s, z)) for x, y in section] for z, s in stations], frame_)
    # Painéis do ventre (o ponto mais baixo fica a 1,25 m), grelhas e olhais.
    for z, depth in ((0.95, 0.66), (0.0, 0.92), (-0.95, 0.66)):
        box(part, (0.78, 0.012, depth), (0, 1.256, z), m["hull_teal"], 0.004)
        for x in (-0.34, 0.34):
            for dz in (-depth / 2 + 0.06, depth / 2 - 0.06):
                stud(part, (x, 1.253, z + dz), Y, 0.018, 0.006, steel)
    for i in range(7):
        box(part, (0.44, 0.008, 0.028), (0, 1.254, -0.24 + 0.08 * i), dark, 0.002)
    for side in (-1, 1):
        slope = rot(Z, side * 29.2)
        for zc in (0.675, -0.675):
            at = Vector((side * 0.573, 1.319, zc))
            box(part, (0.17, 0.016, 0.72), at, m["hull_teal"], 0.004, slope)
            for i in range(5):
                box(part, (0.11, 0.008, 0.035), at + slope @ Vector((0, -0.011, -0.16 + 0.08 * i)), dark, 0.002, slope)
            for dz in (-0.32, 0.32):
                for dx in (-0.062, 0.062):
                    stud(part, at + slope @ Vector((dx, -0.011, dz)), slope @ Y, 0.011, 0.006, steel)
    # Ancas: suportes superior e inferior com as tampas dos rolamentos.
    for zc in STATIONS:
        for side in (-1, 1):
            outline = [(0.44, zc - 0.180)] + arc(HIP_X, zc, 0.150, -90, 90, 8) + [(0.44, zc + 0.180)]
            outline = [(side * x, z) for x, z in outline]
            flat_plate(part, outline, 1.600, 1.668, frame_)
            flat_plate(part, outline, 1.252, 1.300, frame_)
            box(part, (0.13, 0.310, 0.200), (side * 0.705, 1.450, zc), frame_, 0.020)
            box(part, (0.012, 0.150, 0.130), (side * 0.773, 1.450, zc), m["hull_teal"], 0.004)
            for dy in (-0.050, 0.050):
                for dz in (-0.042, 0.042):
                    stud(part, (side * 0.780, 1.450 + dy, zc + dz), X, 0.011, 0.008, steel)
            at = (side * HIP_X, 0, zc)
            lathe(part, [(0, 1.668), (0.098, 1.668), (0.098, 1.684), (0.066, 1.700), (0, 1.700)], alu, 20, move(at))
            bolts(part, (side * HIP_X, 1.667, zc), Y, 0.122, 6, 0.012, steel, 0.012)
            disc(part, (side * HIP_X, 1.256, zc), Y, 0.092, 0.010, alu, 32, 0.002)
            bolts(part, (side * HIP_X, 1.252, zc), (0, -1, 0), 0.118, 6, 0.011, steel, 0.002)
            tube(part, (side * HIP_X, 1.698, zc), (side * HIP_X, 1.716, zc), 0.030, dark, 14)
            for dz in (-0.14, 0.14):
                box(part, (0.20, 0.064, 0.030), (side * 0.76, 1.690, zc + dz), frame_, 0.008)
            # Cabo do corpo até à tampa superior.
            cable(part, [(side * 0.66, 1.702, zc - 0.155), (side * 0.80, 1.712, zc - 0.110),
                         (side * 0.93, 1.720, zc - 0.035), (side * 0.99, 1.708, zc - 0.004)], 0.014, m)
    # Caixas de baterias entre as ancas.
    for side in (-1, 1):
        for zc in (0.675, -0.675):
            box(part, (0.14, 0.30, 0.78), (side * 0.745, 1.500, zc), m["hull_teal"], 0.035)
            for i in range(9):
                box(part, (0.012, 0.19, 0.022), (side * 0.818, 1.485, zc - 0.24 + 0.06 * i), dark, 0.003)
            box(part, (0.012, 0.022, 0.62), (side * 0.818, 1.620, zc), m["amber"], 0.003)
            for dz in (-0.33, 0.33):
                for y in (1.39, 1.61):
                    stud(part, (side * 0.817, y, zc + dz), X, 0.016, 0.010, steel)
    # Convés, faixa de proteção e rebites.
    deck = [(0.95, -1.74), (0.95, 1.42), (0.66, 1.80), (-0.66, 1.80), (-0.95, 1.42), (-0.95, -1.74), (-0.89, -1.80),
            (0.89, -1.80)]
    flat_plate(part, deck, 1.722, 1.800, m["hull"])
    rail = [(x * 0.992, 1.761, z * 0.996) for x, z in deck]
    sweep(part, rail, 0.022, m["amber"], 8, closed=True)
    for side in (-1, 1):
        for i in range(17):
            stud(part, (side * 0.953, 1.735, -1.64 + 0.19 * i), X, 0.009, 0.008, steel)
    # Proa: faróis, sensor, para-choques e olhais.
    box(part, (0.92, 0.20, 0.05), (0, 1.560, 1.743), m["hull_teal"], 0.018)
    for side in (-1, 1):
        for x in (0.25, 0.39):
            disc(part, (side * x, 1.560, 1.766), Z, 0.062, 0.042, alu, 24, 0.008)
            disc(part, (side * x, 1.560, 1.790), Z, 0.047, 0.010, m["lamp"], 24, 0.002)
        ring(part, (side * 0.30, 1.345, 1.745), X, 0.044, 0.014, m["amber"], 20, 8)
        box(part, (0.06, 0.035, 0.012), (side * 0.56, 1.761, 1.730), m["amber"], 0.003)
    box(part, (0.24, 0.10, 0.06), (0, 1.420, 1.745), dark, 0.02)
    for x in (-0.065, 0.065):
        disc(part, (x, 1.420, 1.778), Z, 0.032, 0.016, steel, 20, 0.004)
        disc(part, (x, 1.420, 1.788), Z, 0.023, 0.006, m["lens"], 20, 0.001)
    # Popa: farolins, tomada de reboque e escada recolhida (não passa abaixo do ventre).
    for side in (-1, 1):
        box(part, (0.17, 0.075, 0.030), (side * 0.66, 1.762, -1.806), m["tail"], 0.008)
    disc(part, (0, 1.440, -1.752), Z, 0.085, 0.050, frame_, 24, 0.008)
    ring(part, (0, 1.440, -1.790), Z, 0.048, 0.014, m["amber"], 20, 8)
    for x in (0.26, 0.56):
        sweep(part, [(x, 1.272, -1.812), (x, 1.79, -1.812), (x, 2.20, -1.812), (x, 2.28, -1.720), (x, 2.28, -1.640),
                     (x, 1.80, -1.640)], 0.018, alu, 10, 0.05)
    for y in (1.300, 1.440, 1.580, 1.700):
        box(part, (0.30, 0.022, 0.050), (0.41, y, -1.812), frame_, 0.006)
        for i in range(4):
            box(part, (0.022, 0.006, 0.052), (0.31 + 0.066 * i, y + 0.013, -1.812), m["hazard"], 0.001)
    for x in (0.26, 0.56):
        for y in (1.34, 1.66):
            tube(part, (x, y, -1.806), (x, y, -1.70), 0.012, frame_, 8)


CAB_LOW = ((0.90, 0.20), (0.90, 1.34), (0.60, 1.77), (-0.60, 1.77), (-0.90, 1.34), (-0.90, 0.20))
CAB_TOP = ((0.79, 0.20), (0.79, 1.20), (0.52, 1.52), (-0.52, 1.52), (-0.79, 1.20), (-0.79, 0.20))
SILL, HEAD, FLOOR = 2.20, 2.86, 1.80


def cab_ring(outline, y, grow=0.0):
    return [Vector((x + math.copysign(grow, x), y, z + (grow if z > 0.7 else -grow))) for x, z in outline]


def inward(ring_, by):
    centre = sum(ring_, Vector()) / len(ring_)
    return [p + Vector((-math.copysign(by, p.x), 0, -math.copysign(by, p.z - centre.z))) for p in ring_]


def pane(part, corners, m, inset=0.028):
    """Vidro fino com vedante, recuado das arestas do vão (cantos por ordem)."""
    pts = [Vector(p) for p in corners]
    centre = sum(pts, Vector()) / len(pts)
    normal = (pts[1] - pts[0]).cross(pts[3] - pts[0]).normalized()
    if normal.dot(Vector((centre.x, 0, centre.z - 0.9))) < 0:
        normal = -normal
    inner = [p + (centre - p).normalized() * inset - normal * 0.006 for p in pts]
    loft(part, [[p - normal * 0.005 for p in inner], [p + normal * 0.005 for p in inner]], m["see"])
    sweep(part, inner, 0.016, m["rubber"], 8, closed=True)


def cabin(part, m):
    hull, frame_, alu, steel, dark = m["hull"], m["frame"], m["alu"], m["steel"], m["dark"]
    # Parede baixa com espessura (fora, dentro e rebordo).
    outer_low, outer_sill = cab_ring(CAB_LOW, FLOOR), cab_ring(CAB_LOW, SILL)
    inner_low, inner_sill = inward(outer_low, 0.055), inward(outer_sill, 0.055)
    mid_low = [a.lerp(b, 0.36) for a, b in zip(outer_low, outer_sill)]
    mid_high = [a.lerp(b, 0.58) for a, b in zip(outer_low, outer_sill)]
    # Um só sólido fechado (assim a face interior fica virada para dentro), com um material por faixa.
    start = len(part.mats)
    loft(part, [outer_low, mid_low, mid_high, outer_sill, inner_sill, inner_low], hull, closed=True)
    count = len(outer_low)
    for k, mat in enumerate((m["hull_teal"], m["amber"], hull, frame_, m["trim"], frame_)):
        part.mats[start + k * count:start + (k + 1) * count] = [mat] * count
    # Antepara traseira acima do peitoril, com óculo e porta.
    back = [Vector((x, y, z)) for x, y, z in ((0.89, SILL, 0.20), (0.79, HEAD, 0.20), (-0.79, HEAD, 0.20),
                                               (-0.89, SILL, 0.20))]
    loft(part, [back, [p + Vector((0, 0, 0.055)) for p in back]], hull)
    box(part, (0.80, 0.90, 0.020), (-0.26, 2.29, 0.190), m["hull_teal"], 0.010)
    sweep(part, [(-0.66, 1.84, 0.176), (-0.66, 2.74, 0.176), (0.14, 2.74, 0.176), (0.14, 1.84, 0.176)], 0.018,
          m["rubber"], 8, 0.09, closed=False)
    box(part, (0.44, 0.24, 0.012), (-0.26, 2.50, 0.175), m["glass"], 0.004)
    for y in (2.02, 2.50):
        disc(part, (0.14, y, 0.168), Y, 0.020, 0.13, steel, 12, 0.003)
    sweep(part, [(-0.55, 2.17, 0.190), (-0.55, 2.17, 0.130), (-0.55, 2.36, 0.130), (-0.55, 2.36, 0.190)], 0.014, alu, 8, 0.03)
    for y in (2.06, 2.20, 2.34, 2.48):
        box(part, (0.30, 0.040, 0.020), (0.48, y, 0.192), dark, 0.006)
    # Montantes, travessas e vidros.
    top = cab_ring(CAB_TOP, HEAD)
    low = outer_sill
    centre = Vector((0, 0, 0.9))

    def tuck(p):
        return p + Vector((centre.x - p.x, 0, centre.z - p.z)).normalized() * 0.030

    low_t, top_t = [tuck(p) for p in low], [tuck(p) for p in top]
    for i in range(6):
        tube(part, low_t[i], top_t[i], 0.036, m["shell"], 12)
    mids = []
    for a, b in ((0, 1), (5, 4)):
        foot = low_t[a].lerp(low_t[b], 0.52)
        head = top_t[a].lerp(top_t[b], 0.52)
        tube(part, foot, head, 0.028, m["shell"], 10)
        mids.append((foot, head))
    sweep(part, low_t, 0.030, frame_, 8, closed=True)
    sweep(part, top_t, 0.034, m["shell"], 8, closed=True)
    for index, (a, b) in enumerate(((0, 1), (5, 4))):
        foot, head = mids[index]
        pane(part, (low_t[a], foot, head, top_t[a]), m)
        pane(part, (foot, low_t[b], top_t[b], head), m)
    for a, b in ((1, 2), (2, 3), (3, 4)):
        pane(part, (low_t[a], low_t[b], top_t[b], top_t[a]), m)
    # Escovas no para-brisas.
    for x in (-0.22, 0.30):
        foot = Vector((x, SILL + 0.03, 1.762))
        tip = Vector((x - 0.24, SILL + 0.34, 1.645))
        tube(part, foot, foot.lerp(tip, 0.6), 0.008, dark, 6)
        tube(part, foot.lerp(tip, 0.25), tip, 0.012, dark, 6)
        disc(part, foot, Vector((0, 0.4, 1)), 0.022, 0.020, frame_, 12, 0.004)
    # Teto.
    roof = [cab_ring(CAB_TOP, HEAD, 0.035), cab_ring(CAB_TOP, 2.905, 0.052), cab_ring(CAB_TOP, 2.965, 0.030),
            cab_ring(CAB_TOP, 2.995, -0.050)]
    loft(part, roof, hull)
    sweep(part, cab_ring(CAB_TOP, 2.905, 0.056), 0.012, m["amber"], 8, closed=True)
    # Escotilha com dobradiças e volante.
    lathe(part, [(0, 2.99), (0.300, 2.99), (0.300, 3.022), (0.272, 3.030), (0.262, 3.016), (0, 3.016)], frame_, 28,
          move((0, 0, 0.62)))
    lathe(part, [(0, 3.012), (0.252, 3.012), (0.248, 3.040), (0.180, 3.052), (0, 3.056)], hull, 28, move((0, 0, 0.62)))
    ring(part, (0, 3.078, 0.62), Y, 0.085, 0.011, m["amber"], 28, 8)
    for a in range(3):
        turn = rot(Y, 120 * a)
        tube(part, Vector((0, 3.078, 0.62)), Vector((0, 3.078, 0.62)) + turn @ Vector((0.085, 0, 0)), 0.008, m["amber"], 8)
    tube(part, (0, 3.050, 0.62), (0, 3.080, 0.62), 0.022, steel, 12)
    for x in (-0.12, 0.12):
        box(part, (0.07, 0.035, 0.09), (x, 3.028, 0.345), steel, 0.008)
    bolts(part, (0, 3.021, 0.62), Y, 0.285, 14, 0.009, steel, 0.006)
    # Barra de faróis, pirilampos e antenas.
    box(part, (1.00, 0.050, 0.09), (0, 3.010, 1.35), frame_, 0.012)
    for x in (-0.42, -0.21, 0.0, 0.21, 0.42):
        box(part, (0.04, 0.040, 0.04), (x, 3.045, 1.35), frame_, 0.006)
        disc(part, (x, 3.098, 1.36), Z, 0.062, 0.085, dark, 24, 0.014)
        disc(part, (x, 3.098, 1.405), Z, 0.047, 0.012, m["lamp"], 24, 0.002)
    for side in (-1, 1):
        at = (side * 0.62, 0, 0.42)
        disc(part, (side * 0.62, 3.000, 0.42), Y, 0.062, 0.030, frame_, 24, 0.006)
        lathe(part, [(0, 3.012), (0.048, 3.012), (0.044, 3.070), (0.026, 3.092), (0, 3.096)], m["amber"], 24, move(at))
        for z in (0.45, 1.05):
            tube(part, (side * 0.70, 2.97, z), (side * 0.72, 3.055, z), 0.012, alu, 8)
        sweep(part, [(side * 0.72, 3.055, 0.38), (side * 0.72, 3.055, 1.12)], 0.016, alu, 10)
    interior(part, m)


def seat(part, x, m):
    lean = rot(X, -10)
    box(part, (0.14, 0.14, 0.20), (x, 1.87, 0.62), m["frame"], 0.02)
    box(part, (0.46, 0.09, 0.46), (x, 1.975, 0.70), m["seat"], 0.035, rot(X, -4))
    base = move((x, 2.00, 0.50)) @ lean
    box(part, (0.46, 0.56, 0.10), base @ Vector((0, 0.29, 0)), m["seat"], 0.040, lean)
    box(part, (0.24, 0.16, 0.09), base @ Vector((0, 0.66, 0.0)), m["seat"], 0.040, lean)
    for dx in (-0.055, 0.055):
        tube(part, base @ Vector((dx, 0.55, -0.01)), base @ Vector((dx, 0.62, -0.01)), 0.012, m["chrome"], 8)
    for dx in (-0.20, 0.20):
        box(part, (0.070, 0.46, 0.14), base @ Vector((dx, 0.30, 0.040)), m["hull_teal"], 0.028, lean)
    for dx in (-0.085, 0.085):
        box(part, (0.040, 0.48, 0.012), base @ Vector((dx, 0.31, 0.058)), m["amber"], 0.003, lean)
    box(part, (0.07, 0.06, 0.02), base @ Vector((0, 0.20, 0.062)), m["steel"], 0.006, lean)
    for dx in (-0.27, 0.27):
        box(part, (0.070, 0.040, 0.34), (x + dx, 2.14, 0.70), m["frame"], 0.014)
        box(part, (0.030, 0.150, 0.030), (x + dx, 2.06, 0.60), m["frame"], 0.008)
    stick = Vector((x + (0.27 if x < 0 else -0.27), 2.16, 0.86))
    disc(part, stick, Y, 0.034, 0.018, m["rubber"], 16, 0.004)
    tube(part, stick, stick + Vector((0, 0.085, 0.02)), 0.012, m["chrome"], 10)
    box(part, (0.036, 0.062, 0.040), stick + Vector((0, 0.11, 0.025)), m["dark"], 0.014)
    disc(part, stick + Vector((0, 0.145, 0.028)), Y, 0.010, 0.012, m["red"], 10, 0.002)


def interior(part, m):
    frame_, dark, steel = m["frame"], m["dark"], m["steel"]
    flat_plate(part, [(x * 0.93, 0.9 + (z - 0.9) * 0.93) for x, z in CAB_LOW], 1.800, 1.812, m["floor"])
    for i in range(8):
        box(part, (1.30, 0.008, 0.026), (0, 1.815, 0.55 + 0.11 * i), frame_, 0.002)
    for x in (-0.38, 0.38):
        seat(part, x, m)
    # Consola: pedestal central, tablier inclinado e três ecrãs virados para os bancos.
    box(part, (0.20, 0.34, 0.62), (0, 1.98, 1.02), frame_, 0.03)
    for i in range(3):
        for j in range(4):
            disc(part, (-0.055 + 0.055 * i, 2.158, 0.82 + 0.075 * j), Y, 0.016, 0.018,
                 m["amber"] if (i + j) % 3 == 0 else m["alu"], 10, 0.003)
    flat_plate(part, [(0.72, 1.36), (0.55, 1.60), (-0.55, 1.60), (-0.72, 1.36), (-0.60, 1.30), (0.60, 1.30)],
               2.085, 2.150, frame_)
    box(part, (1.00, 0.26, 0.12), (0, 1.94, 1.47), frame_, 0.03)
    for x, w in ((-0.40, 0.34), (0.0, 0.30), (0.40, 0.34)):
        tilt = rot(X, 18)
        base = move((x, 2.215, 1.415)) @ tilt
        box(part, (w, 0.165, 0.045), base @ Vector((0, 0, 0)), dark, 0.012, tilt)
        box(part, (w * 0.6, 0.095, 0.018), base @ Vector((0, 0.005, 0.030)), frame_, 0.0, tilt)
        box(part, (w - 0.05, 0.120, 0.006), base @ Vector((0, 0, -0.024)), m["screen"], 0.002, tilt)
        for k in range(3):
            box(part, (0.05, 0.012, 0.004), base @ Vector((-w * 0.22 + 0.06 * k, -0.030 + 0.028 * (k % 2), -0.029)),
                m["readout"], 0.001, tilt)
    for x in (-0.38, 0.38):
        for dx in (-0.09, 0.09):
            box(part, (0.10, 0.025, 0.14), (x + dx, 1.86, 1.34), steel, 0.006, rot(X, -32))
            tube(part, (x + dx, 1.808, 1.41), (x + dx, 1.858, 1.345), 0.012, frame_, 6)
    # Painel superior e extintor.
    box(part, (0.52, 0.050, 0.26), (0, 2.840, 1.12), frame_, 0.015)
    for i in range(6):
        for z in (1.07, 1.17):
            tube(part, (-0.20 + 0.08 * i, 2.817, z), (-0.20 + 0.08 * i, 2.790, z + 0.012), 0.008, m["chrome"], 8)
        box(part, (0.022, 0.008, 0.018), (-0.20 + 0.08 * i, 2.816, 1.215), m["readout"], 0.002)
    tube(part, (0.77, 1.808, 0.36), (0.77, 2.14, 0.36), 0.055, m["red"], 18)
    for y in (1.90, 2.07):
        box(part, (0.050, 0.030, 0.075), (0.835, y, 0.36), steel, 0.006)
    tube(part, (0.77, 2.14, 0.36), (0.77, 2.19, 0.36), 0.022, steel, 10)


def locker(part, side, z0, z1, m, mat):
    """Cacifo lateral no convés, com porta, dobradiças e fechos."""
    zc, d = (z0 + z1) / 2, z1 - z0
    box(part, (0.30, 0.36, d), (side * 0.745, 1.985, zc), mat, 0.035)
    box(part, (0.014, 0.28, d - 0.09), (side * 0.901, 1.980, zc), m["hull"], 0.005)
    box(part, (0.33, 0.028, d + 0.02), (side * 0.745, 2.177, zc), m["frame"], 0.008)
    for k in (-1, 1):
        stud(part, (side * 0.910, 1.855, zc + k * (d / 2 - 0.12)), Z, 0.014, 0.085, m["steel"])
        box(part, (0.016, 0.050, 0.060), (side * 0.914, 2.085, zc + k * (d / 2 - 0.12)), m["steel"], 0.005)
    box(part, (0.006, 0.040, d - 0.20), (side * 0.909, 1.975, zc), m["amber"], 0.001)
    x = side * 0.80
    sweep(part, [(x, 2.188, zc - 0.13), (x, 2.225, zc - 0.13), (x, 2.225, zc + 0.13), (x, 2.188, zc + 0.13)], 0.011,
          m["steel"], 6, 0.02)
    for dz in (-d / 2 + 0.07, d / 2 - 0.07):
        box(part, (0.07, 0.010, 0.050), (side * 0.63, 2.194, zc + dz), m["steel"], 0.0)


def rear_deck(part, m):
    frame_, alu, steel, dark = m["frame"], m["alu"], m["steel"], m["dark"]
    for side in (-1, 1):
        locker(part, side, -0.55, 0.12, m, m["hull_teal"])
        locker(part, side, -1.28, -0.59, m, m["hull_teal"])
    # Suporte de amostras: estrutura com oito cilindros etiquetados.
    for x in (-0.36, 0.36):
        for z in (-1.14, -0.62):
            tube(part, (x, 1.80, z), (x, 2.19, z), 0.018, alu, 10)
        sweep(part, [(x, 2.19, -1.14), (x, 2.19, -0.62)], 0.016, alu, 10)
        for y in (1.93, 2.12):
            tube(part, (x, y, -1.14), (x, y, -0.62), 0.012, alu, 8)
    for z in (-1.14, -0.88, -0.62):
        for y in (1.93, 2.12):
            box(part, (0.74, 0.020, 0.026), (0, y, z), alu, 0.005)
    flat_plate(part, [(0.38, -1.16), (0.38, -0.60), (-0.38, -0.60), (-0.38, -1.16)], 1.800, 1.824, frame_)
    caps = (m["amber"], m["plain"], m["amber"], m["teal"], m["teal"], m["amber"], m["plain"], m["amber"])
    for i in range(8):
        x, z = -0.255 + 0.17 * (i % 4), (-1.01, -0.75)[i // 4]
        tube(part, (x, 1.82, z), (x, 2.16, z), 0.062, m["chrome"], 14)
        lathe(part, [(0, 2.155), (0.068, 2.155), (0.068, 2.195), (0.050, 2.215), (0, 2.218)], caps[i], 14, move((x, 0, z)))
        tube(part, (x, 2.03, z), (x, 2.08, z), 0.064, caps[i], 14)
    # Radiador traseiro inclinado, com alhetas e mangueiras.
    lean = rot(X, -14)
    base = move((-0.22, 1.84, -1.52)) @ lean
    box(part, (0.86, 0.60, 0.085), base @ Vector((0, 0.31, 0)), frame_, 0.022, lean)
    for i in range(22):
        box(part, (0.012, 0.50, 0.016), base @ Vector((-0.36 + 0.0343 * i, 0.31, -0.048)), alu, 0.002, lean)
    for y in (0.14, 0.31, 0.48):
        box(part, (0.78, 0.016, 0.010), base @ Vector((0, y, -0.060)), dark, 0.002, lean)
    for x in (-0.38, 0.38):
        tube(part, base @ Vector((x, 0.0, 0)), Vector((-0.22 + x, 1.795, -1.52)), 0.028, frame_, 10)
        tube(part, base @ Vector((x, 0.45, 0.03)), Vector((-0.22 + x, 1.80, -1.34)), 0.016, alu, 8)
    for x, y in ((-0.30, 0.52), (0.30, 0.10)):
        cable(part, [base @ Vector((x, y, 0.040)), base @ Vector((x, y - 0.03, 0.12)),
                     Vector((-0.22 + x * 1.1, 1.92, -1.30)), Vector((-0.22 + x * 1.15, 1.80, -1.24))], 0.030, m)
    # Garrafas de gás deitadas, à direita do radiador.
    for y in (1.92, 2.145):
        tube(part, (-0.79, y, -1.70), (-0.79, y, -1.36), 0.105, m["plain"], 18)
        for z, out in ((-1.70, -1), (-1.36, 1)):
            lathe(part, [(0.105, 0), (0.090, 0.035), (0.050, 0.055), (0, 0.062)], m["plain"], 18,
                  along((-0.79, y, z), (0, 0, out)))
        tube(part, (-0.79, y, -1.305), (-0.79, y, -1.265), 0.022, steel, 10)
        ring(part, (-0.79, y, -1.60), Z, 0.107, 0.012, m["amber"], 28, 6)
        ring(part, (-0.79, y, -1.45), Z, 0.107, 0.010, dark, 28, 6)
    box(part, (0.05, 0.54, 0.34), (-0.915, 2.07, -1.53), frame_, 0.012)
    # Balaustrada.
    for side in (-1, 1):
        path = [(side * 0.92, 1.80, 0.12), (side * 0.92, 2.42, 0.12), (side * 0.92, 2.42, -1.20), (side * 0.92, 1.80, -1.20)]
        sweep(part, path, 0.018, m["amber"], 10, 0.09)
        for z in (-0.55,):
            tube(part, (side * 0.92, 2.18, z), (side * 0.92, 2.42, z), 0.014, m["amber"], 8)
    deck_fittings(part, m)
    mast(part, m)


def deck_fittings(part, m):
    frame_, steel, dark = m["frame"], m["steel"], m["dark"]
    # Chapa antiderrapante junto à porta e alçapão de acesso entre o suporte e o radiador.
    for i in range(7):
        box(part, (0.40, 0.010, 0.028), (-0.36, 1.804, -0.48 + 0.09 * i), frame_, 0.0)
    box(part, (0.50, 0.018, 0.17), (0.02, 1.806, -1.30), m["hull_teal"], 0.0)
    for x in (-0.20, 0.24):
        for z in (-1.36, -1.24):
            stud(part, (x, 1.817, z), Y, 0.012, 0.006, steel)
    sweep(part, [(-0.05, 1.812, -1.30), (-0.05, 1.840, -1.30), (0.09, 1.840, -1.30), (0.09, 1.812, -1.30)], 0.009,
          steel, 6, 0.015)
    # Guincho com cabo enrolado.
    for x in (0.215, 0.465):
        disc(part, (x, 1.945, -0.03), X, 0.125, 0.022, m["amber"], 20, 0.004)
        box(part, (0.030, 0.150, 0.100), (x + math.copysign(0.026, x - 0.34), 1.872, -0.03), frame_, 0.008)
    tube(part, (0.215, 1.945, -0.03), (0.465, 1.945, -0.03), 0.070, m["cable"], 16)
    for i in range(6):
        ring(part, (0.245 + 0.038 * i, 1.945, -0.03), X, 0.072, 0.017, m["cable"], 14, 5)
    disc(part, (0.505, 1.945, -0.03), X, 0.055, 0.045, steel, 16, 0.008)
    tube(part, (0.530, 1.945, -0.03), (0.530, 2.015, 0.010), 0.010, steel, 8)
    tube(part, (0.525, 2.015, 0.010), (0.575, 2.015, 0.010), 0.016, dark, 10)
    # Sapata sobresselente presa ao convés.
    spare = (0.60, 0, -1.45)
    lathe(part, [(0, 1.80), (0.155, 1.80), (0.155, 1.825), (0.130, 1.830), (0, 1.830)], frame_, 24, move(spare))
    lathe(part, [(0.140, 1.828), (0.145, 1.858), (0.128, 1.890), (0.092, 1.918), (0.048, 1.933), (0, 1.938)],
          m["rubber"], 24, move(spare))
    sweep(part, [(0.44, 1.805, -1.45), (0.47, 1.90, -1.45), (0.60, 1.950, -1.45), (0.73, 1.90, -1.45),
                 (0.76, 1.805, -1.45)], 0.014, m["strap"], 6, 0.04)
    # Resguardo das garrafas: faixa e fixações.
    box(part, (0.008, 0.070, 0.30), (-0.943, 2.16, -1.53), m["amber"], 0.0)
    for y in (1.85, 2.29):
        for z in (-1.66, -1.40):
            stud(part, (-0.944, y, z), X, 0.012, 0.008, steel)


def mast(part, m):
    frame_, alu, steel, dark = m["frame"], m["alu"], m["steel"], m["dark"]
    at = (0.0, 0.0, -0.22)
    lathe(part, [(0, 1.80), (0.17, 1.80), (0.17, 1.835), (0.11, 1.86), (0.09, 1.96), (0.062, 1.98), (0, 1.98)], frame_, 32,
          move(at))
    bolts(part, (0, 1.833, -0.22), Y, 0.14, 8, 0.014, steel, 0.012)
    tube(part, (0, 1.96, -0.22), (0, 2.90, -0.22), 0.052, alu, 20)
    tube(part, (0, 2.88, -0.22), (0, 3.50, -0.22), 0.036, m["chrome"], 18)
    for y, r in ((2.90, 0.066), (2.40, 0.064)):
        tube(part, (0, y - 0.035, -0.22), (0, y + 0.035, -0.22), r, frame_, 20)
    for x in (-0.34, 0.34):
        tube(part, (x * 1.0, 1.80, -0.40), (0, 2.40, -0.22), 0.016, alu, 8)
    cable(part, [(0.06, 1.85, -0.29), (0.10, 2.10, -0.29), (0.07, 2.40, -0.29), (0.085, 2.70, -0.29),
                 (0.06, 2.95, -0.28), (0.07, 3.25, -0.275), (0.05, 3.48, -0.25)], 0.014, m)
    for y in (2.40, 2.90):
        box(part, (0.11, 0.035, 0.05), (0.045, y, -0.27), steel, 0.006)
    # Cabeça de sensores: barra estéreo, lidar, prato e anemómetro.
    box(part, (0.20, 0.09, 0.16), (0, 3.535, -0.22), frame_, 0.022)
    box(part, (0.70, 0.10, 0.11), (0, 3.625, -0.22), m["hull"], 0.030)
    for x in (-0.27, 0.27):
        disc(part, (x, 3.625, -0.152), Z, 0.047, 0.035, frame_, 24, 0.007)
        disc(part, (x, 3.625, -0.130), Z, 0.032, 0.012, m["lens"], 24, 0.003)
    disc(part, (0, 3.625, -0.155), Z, 0.026, 0.022, m["lamp"], 20, 0.004)
    lathe(part, [(0, 3.67), (0.092, 3.67), (0.092, 3.70), (0, 3.70)], frame_, 32, move(at))
    lathe(part, [(0, 3.70), (0.080, 3.70), (0.080, 3.755), (0, 3.755)], m["lens"], 32, move(at))
    lathe(part, [(0, 3.755), (0.092, 3.755), (0.086, 3.79), (0.045, 3.805), (0, 3.808)], m["amber"], 32, move(at))
    tube(part, (-0.02, 3.18, -0.22), (-0.30, 3.19, -0.22), 0.016, alu, 8)
    dish = along((-0.30, 3.19, -0.22), (-0.55, 0.75, -0.35))
    lathe(part, [(0, -0.012), (0.06, -0.006), (0.14, 0.022), (0.185, 0.055), (0.175, 0.058), (0.13, 0.032), (0.05, 0.008),
                 (0, 0.006)], m["plain"], 20, dish)
    for a in range(3):
        turn = rot(Y, 120 * a)
        tube(part, dish @ (turn @ Vector((0.15, 0.04, 0))), dish @ Vector((0, 0.14, 0)), 0.005, steel, 6)
    disc(part, dish @ Vector((0, 0.14, 0)), dish.to_3x3() @ Y, 0.022, 0.035, dark, 12, 0.005)
    tube(part, (0.02, 3.02, -0.22), (0.30, 3.02, -0.22), 0.014, alu, 8)
    tube(part, (0.30, 3.02, -0.22), (0.30, 3.15, -0.22), 0.012, alu, 8)
    for a in range(3):
        turn = rot(Y, 120 * a)
        end = Vector((0.30, 3.15, -0.22)) + turn @ Vector((0.085, 0, 0))
        tube(part, (0.30, 3.15, -0.22), end, 0.005, steel, 6)
        disc(part, end, turn @ Z, 0.026, 0.020, dark, 12, 0.008)
    tube(part, (0.14, 3.62, -0.26), (0.18, 4.15, -0.34), 0.006, dark, 6)
    box(part, (0.18, 0.034, 0.050), (0, 2.66, -0.262), steel, 0.006)
    for side in (-1, 1):
        box(part, (0.12, 0.08, 0.07), (side * 0.13, 2.66, -0.27), frame_, 0.018)
        disc(part, (side * 0.13, 2.66, -0.308), Z, 0.032, 0.012, m["lamp"], 20, 0.002)


def body_part(m):
    part = Part()
    chassis(part, m)
    cabin(part, m)
    rear_deck(part, m)
    return part


# ---------------------------------------------------------------- montagem

def walker(out):
    reset()
    m = walker_materials()
    textured_uv(node("Body", (0, 0, 0), body_part(m), sharp=32), 1.2)
    links = (("Coxa", 0.0, coxa_part(m)), ("Femur", COXA, femur_part(m)), ("Tibia", COXA + FEMUR, tibia_part(m)))
    shared = {}
    for index, (x, z) in enumerate(HIPS):
        for name, offset, part in links:
            at = Vector((x + offset, HIP_Y, z))
            label = "%s_%d" % (name, index)
            if name not in shared:
                placed = Part()
                placed.merge(part, move(at))
                item = node(label, at, placed, sharp=34)
                textured_uv(item, 0.9)
                item.data.name = name
                shared[name] = item.data
            else:
                node(label, at, None, mesh=shared[name])
    path = out / "caranguejo.glb"
    export(path)
    return path


def main():
    out = Path(sys.argv[sys.argv.index("--") + 1])
    out.mkdir(parents=True, exist_ok=True)
    report(walker(out))


if __name__ == "__main__":
    main()
