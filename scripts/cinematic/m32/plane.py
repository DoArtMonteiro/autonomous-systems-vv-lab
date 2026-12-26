"""Cegonha: avião de mato fictício, de dois lugares, asa alta com montantes em V e roda de cauda.

    blender --factory-startup --disable-autoexec --background --python-exit-code 1 \
        --python plane.py -- <pasta_saida>

Geometria, materiais e texturas gerados integralmente por este guião, sem aleatoriedade sem semente. Não
reproduz um produto real. Usa os auxiliares de ../m28 e ../m31.

Toda a geometria é escrita como em vehicles.py (x = esquerda, y = cima, z = frente, em metros) e sai rodada
180 graus, com o nariz em -z. O modelo está em atitude de voo nivelado. A origem fica na linha de centro,
por baixo do centro de massa, ao nível da base dos pneus principais.
"""
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "m28"))
sys.path.insert(0, str(HERE / "m31"))

from mathutils import Matrix, Vector  # noqa: E402
from mathutils.geometry import tessellate_polygon  # noqa: E402

from aircraft import (blade, common, gauge, glazed, hinge_line, hull, naca, outline, section_fixed,  # noqa: E402
                      section_flap, side_x, span_loft, worn)
from vehicles import (X, Y, Z, Part, box, coil, disc, export, lathe, loft, material, move, report,  # noqa: E402
                      reset, ring, rot, sweep, tube)
from vehicles28 import ball, north, spline, strut  # noqa: E402

# ---------------------------------------------------------------- cotas

WING_Y, WING_LE, CHORD = 2.12, 0.47, 1.55
THICK, CAMBER = 0.12, 0.03
TE = WING_LE - CHORD
FLAP_HINGE, AILERON_HINGE = WING_LE - 0.70 * CHORD, WING_LE - 0.73 * CHORD
FLAP_SPAN, AILERON_SPAN = (0.47, 2.74), (2.80, 4.96)
SPAN_HALF = 5.40

ENGINE_Y, PROP_Z, PROP_R = 1.34, 2.085, 0.98
MAIN = Vector((1.05, 0.38, 0.35))        # eixo da roda esquerda
MAIN_R = 0.38
TAIL = Vector((0.0, 1.09, -4.25))        # eixo da roda de cauda
TAIL_R = 0.12
STEER = Vector((0.0, 1.27, -4.16))       # pivô de direção da roda de cauda
TAIL_Y, ELEVATOR_HINGE, RUDDER_HINGE = 1.625, -4.10, -4.20
TAIL_T = 0.044


def rest_pitch():
    """Atitude de repouso (graus, nariz para cima) com os três pneus no chão."""
    dy, dz, dr = TAIL.y - MAIN.y, TAIL.z - MAIN.z, MAIN_R - TAIL_R
    # dy cos a + dz sin a + dr = 0
    size = math.hypot(dy, dz)
    return math.degrees(math.atan2(dy, -dz) + math.asin(dr / size))


# ---------------------------------------------------------------- materiais

def paints():
    return {
        "spruce": worn("ceg_spruce_fabric", (0.016, 0.105, 0.072), 0.0, 0.46, 0.0),
        "sage": worn("ceg_sage_fabric", (0.47, 0.56, 0.49), 0.0, 0.50, 0.0),
        "tang": worn("ceg_tangerine_fabric", (0.80, 0.17, 0.008), 0.0, 0.44, 0.0),
        "cowl": worn("ceg_spruce_cowl", (0.014, 0.090, 0.062), 0.30, 0.34, 0.45),
        "tape": material("ceg_rib_tape", (0.36, 0.45, 0.39), 0.0, 0.55),
        "tape_d": material("ceg_stringer", (0.030, 0.150, 0.105), 0.0, 0.48),
        "frame": material("ceg_tube_paint", (0.050, 0.060, 0.058), 0.5, 0.45),
        "liner": material("ceg_liner", (0.23, 0.20, 0.15), 0.0, 0.82),
        "canvas": material("ceg_seat_canvas", (0.20, 0.105, 0.040), 0.0, 0.75),
        "floor": material("ceg_floor", (0.070, 0.062, 0.050), 0.1, 0.78),
        "panel": material("ceg_panel", (0.020, 0.022, 0.024), 0.25, 0.52),
        "bungee": material("ceg_bungee", (0.34, 0.29, 0.21), 0.0, 0.88),
        "rim": material("ceg_wheel_alloy", (0.44, 0.45, 0.46), 0.85, 0.42),
    }


# ---------------------------------------------------------------- fuselagem

KNOTS = ((-4.165, 0.022, 1.360, 1.630), (-3.60, 0.082, 1.250, 1.655), (-2.80, 0.172, 1.105, 1.705),
         (-2.00, 0.262, 0.980, 1.775), (-1.40, 0.332, 0.900, 1.850), (-1.05, 0.368, 0.862, 2.070),
         (-0.40, 0.392, 0.830, 2.120), (0.45, 0.392, 0.830, 2.105), (0.62, 0.386, 0.838, 1.975),
         (0.95, 0.372, 0.860, 1.690), (1.20, 0.362, 0.890, 1.650))
AFT_Z = (-4.165, -3.95, -3.60, -3.20, -2.80, -2.40, -2.00, -1.70, -1.40, -1.22, -1.05)
CAB_Z = (-1.05, -0.98, -0.69, -0.40, -0.31, 0.06, 0.40, 0.47, 0.62, 0.78, 0.92, 0.98, 1.10, 1.20)
WINDOWS = ((-0.98, -0.40), (-0.31, 0.40))
AFT_FRACTIONS = (0.0, 0.055, 0.14, 0.26, 0.42, 0.58, 0.72, 0.82, 0.90, 0.965, 1.0)


def ring_at(z):
    """Secção da fuselagem de tubo entelado: flancos direitos na cabina, dorso redondo atrás."""
    w, low, high = spline(KNOTS, z)
    levels = [low, low + 0.04, low + 0.11, 1.06, 1.36, 1.40, 1.95, 2.00]
    widths = [0.56, 0.87, 0.985, 1.0, 1.0, 1.0, 0.965, 0.93]
    for i in range(1, len(levels)):
        levels[i] = max(levels[i - 1] + 0.008, min(levels[i], high - (11 - i) * 0.012))
    head = levels[-1]
    levels += [head + (high - head) * 0.55, head + (high - head) * 0.86, high]
    widths += [0.82, 0.58, 0.05]
    blend = min(max((-1.05 - z) / 0.95, 0.0), 1.0)
    if blend:
        aft_w = (0.50, 0.82, 0.97, 1.0, 0.97, 0.90, 0.78, 0.64, 0.47, 0.25, 0.05)
        levels = [a + (low + (high - low) * f - a) * blend for a, f in zip(levels, AFT_FRACTIONS)]
        widths = [a + (b - a) * blend for a, b in zip(widths, aft_w)]
    # O friso tangerina afila até se fechar no cone de cauda.
    taper = min(max((-1.05 - z) / 1.35, 0.0), 1.0)
    levels[3] += max(levels[4] - levels[3] - 0.008, 0.0) * taper
    points = [Vector((w * a, y, z)) for a, y in zip(widths, levels)]
    return points + [Vector((-p.x, p.y, p.z)) for p in reversed(points)]


def rows(i):
    """Faixa (0 = fundo, 10 = topo) do segmento i; -1 no ventre."""
    return i if i <= 10 else (20 - i if i <= 20 else -1)


def skin_paint(p, row, z):
    """Pintura: ventre e costado verde-abeto, friso tangerina em cunha, dorso salva."""
    if row < 0 or row <= 2:
        return p["spruce"]
    if row == 3:
        return p["tang"] if z > -2.4 else p["spruce"]
    if row == 4:
        return p["sage"] if z > -1.05 else p["spruce"]
    return p["spruce"] if z <= -1.05 and row <= 5 else p["sage"]


def fuselage(part, p, m):
    def kind(k, i, c):
        z = (CAB_Z[k] + CAB_Z[k + 1]) / 2
        row = rows(i)
        if 0.47 < z < 0.92 and row >= 5:
            return None
        if row == 5 and any(a < z < b for a, b in WINDOWS):
            return None
        if z > 0.92 and row >= 7:
            return m["graphite"]
        return skin_paint(p, row, z)

    glazed(part, [ring_at(z) for z in CAB_Z], kind, p["liner"], m["glass"], m["rubber"], 0.024)

    # Cone de cauda entelado, com os perfis das longarinas em relevo.
    rings = [ring_at(z) for z in AFT_Z]
    start = len(part.mats)
    loft(part, rings, p["spruce"])
    n = len(rings[0])
    for k in range(len(rings) - 1):
        for i in range(n):
            part.mats[start + k * n + i] = skin_paint(p, rows(i), (AFT_Z[k] + AFT_Z[k + 1]) / 2)
    dense = [-4.14 + (4.14 - 1.07) * i / 24 for i in range(25)]
    for index in (1, 2, 3, 5, 7, 9):
        for mirror in (index, 21 - index):
            path = [ring_at(z)[mirror] for z in dense]
            out = [Vector((v.x * 1.006, v.y, v.z)) for v in path]
            sweep(part, out, 0.0062, p["tape"] if index >= 7 else p["tape_d"], 5)
    sweep(part, [ring_at(z)[10] + Vector((-ring_at(z)[10].x, 0.002, 0)) for z in dense], 0.0062, p["tape"], 5)
    # Friso fino entre o tangerina e o salva.
    for side in (-1, 1):
        sweep(part, [(side * (side_x(ring_at(z), ring_at(z)[4].y) + 0.002), ring_at(z)[4].y, z)
                     for z in [-2.4 + 3.59 * i / 34 for i in range(35)]], 0.007, m["graphite"], 5)
    # Arestas da estrutura visíveis sob a tela: longarinas inferiores e superiores.
    for index in (1, 8):
        for mirror in (index, 21 - index):
            sweep(part, [ring_at(z)[mirror] for z in (-1.05, -0.4, 0.45, 0.95, 1.2)], 0.009, p["tape"] if index == 8
                  else p["tape_d"], 6)

    # Carenagens entre o ombro da cabina e o intradorso da asa.
    for side in (-1, 1):
        rings = []
        for z in (0.46, 0.30, 0.0, -0.40, -0.75, -1.04):
            under = wing_at(at_chord(z), False) + 0.022
            shoulder = min(1.97, spline(KNOTS, z)[2] - 0.09)
            rings.append([Vector((side * x, y, z)) for x, y in
                          ((0.26, shoulder), (side_x(ring_at(z), shoulder) - 0.003, shoulder), (0.405, under),
                           (0.26, under))])
        loft(part, rings, p["sage"])

    # Para-brisas: arco, montantes e travessa superior.
    for sx in (-1, 1):
        sweep(part, [ring_at(z)[5 if sx > 0 else 16] for z in (0.47, 0.62, 0.78, 0.92)], 0.012, p["spruce"], 8)
        sweep(part, [ring_at(z)[8 if sx > 0 else 13] for z in (0.47, 0.62, 0.78, 0.92)], 0.008, p["spruce"], 6)
    ledge = ring_at(0.925)
    sweep(part, [ledge[i] for i in range(5, 17)], 0.014, p["spruce"], 8)
    sweep(part, [ring_at(0.47)[i] + Vector((0, 0.002, 0)) for i in range(5, 17)], 0.012, p["spruce"], 8)

    # Porta rebatível à direita (metades para cima e para baixo), com charneiras e fecho.
    outline(part, ring_at, -1, -0.34, 0.43, 0.96, 1.975, m["graphite"], 0.008)
    sweep(part, [(-(side_x(ring_at(z), 1.385) + 0.006), 1.385, z) for z in (-0.33, -0.1, 0.15, 0.42)], 0.011,
          m["graphite"], 6)
    for z in (-0.22, 0.30):
        for y in (0.965, 1.972):
            x = side_x(ring_at(z), y)
            tube(part, (-(x + 0.010), y, z - 0.055), (-(x + 0.010), y, z + 0.055), 0.012, m["steel"], 10)
    x = side_x(ring_at(0.33), 1.33)
    box(part, (0.022, 0.028, 0.11), (-(x + 0.010), 1.33, 0.32), m["alu"], 0.006)
    # Caixilho das janelas do lado esquerdo e calha a meio.
    for z0, z1 in WINDOWS:
        for side in (-1, 1):
            outline(part, ring_at, side, z0 + 0.012, z1 - 0.012, 1.405, 1.945, m["alu"], 0.006, 0.0)
    # Porta de bagagem, à direita, atrás da cabina.
    outline(part, ring_at, -1, -1.62, -1.12, 1.20, 1.66, m["graphite"], 0.005)
    disc(part, (-(side_x(ring_at(-1.20), 1.43) + 0.006), 1.43, -1.20), X, 0.018, 0.016, m["alu"], 12, 0.003)
    # Tampas de inspeção junto à cauda.
    for side in (-1, 1):
        for z, y in ((-3.15, 1.30), (-1.95, 1.18)):
            x = side_x(ring_at(z), y)
            slope = (side_x(ring_at(z + 0.1), y) - side_x(ring_at(z - 0.1), y)) / 0.2
            axis = Vector((side, 0, -slope)).normalized()
            at = Vector((side * x, y, z))
            disc(part, at + axis * 0.002, axis, 0.055, 0.008, p["tape_d"], 24, 0.002)
            u = axis.cross(Y).normalized()
            for i in range(6):
                a = math.pi * i / 3
                disc(part, at + axis * 0.007 + (u * math.cos(a) + Y * math.sin(a)) * 0.043, axis, 0.005, 0.004, m["steel"], 8,
                     0.001)
        # Pega de manobra da cauda.
        x = side_x(ring_at(-3.45), 1.45)
        sweep(part, [(side * (side_x(ring_at(-3.62), 1.45) - 0.01), 1.45, -3.62), (side * (x + 0.05), 1.45, -3.56),
                     (side * (side_x(ring_at(-3.30), 1.45) + 0.05), 1.45, -3.34),
                     (side * (side_x(ring_at(-3.28), 1.45) - 0.01), 1.45, -3.28)], 0.011, m["alu"], 8, 0.02)
        # Degrau de embarque em tubo.
        sweep(part, [(side * 0.33, 0.88, 0.30), (side * 0.56, 0.70, 0.22), (side * 0.56, 0.70, 0.00),
                     (side * 0.33, 0.88, -0.08)], 0.013, m["graphite"], 8, 0.03)
        box(part, (0.075, 0.018, 0.17), (side * 0.56, 0.718, 0.11), m["rubber"], 0.004)
    # Antenas: vareta no dorso, lâmina no ventre e fio até à deriva.
    top = spline(KNOTS, -1.85)[2]
    disc(part, (0, top + 0.004, -1.85), Y, 0.035, 0.024, m["graphite"], 16, 0.005)
    tube(part, (0, top, -1.85), (0, top + 0.42, -1.97), 0.006, m["dark"], 6, 0.003)
    low = spline(KNOTS, -1.5)[1]
    span_loft(part, [(low - 0.13, 0, section_fixed(-1.52, -1.59, 0.12, 0)),
                     (low + 0.02, 0, section_fixed(-1.43, -1.62, 0.11, 0))], m["graphite"], vertical=True)
    sweep(part, [(0, 2.29, -0.55), (0, 2.70, -4.126)], 0.0032, m["dark"], 4)
    tube(part, (0, 2.19, -0.55), (0, 2.30, -0.55), 0.008, m["alu"], 8)


# ---------------------------------------------------------------- cabina

def seat(part, z, p, m, height=1.15):
    box(part, (0.44, 0.075, 0.40), (0, height, z), p["canvas"], 0.03)
    back = rot(X, -10)
    box(part, (0.42, 0.52, 0.055), (0, height + 0.31, z - 0.235), p["canvas"], 0.026, back)
    box(part, (0.24, 0.12, 0.05), (0, height + 0.61, z - 0.292), p["canvas"], 0.022, back)
    for sx in (-1, 1):
        box(part, (0.055, 0.44, 0.10), (sx * 0.185, height + 0.28, z - 0.200), p["canvas"], 0.026, back)
        box(part, (0.055, 0.07, 0.34), (sx * 0.190, height + 0.035, z + 0.005), p["canvas"], 0.024)
    for dy in (0.16, 0.30, 0.44):
        box(part, (0.30, 0.008, 0.008), (0, height + dy, z - 0.196 - (dy - 0.3) * 0.176), p["liner"], 0.002, back)
    for sx in (-1, 1):
        sweep(part, [(sx * 0.215, 0.94, z + 0.19), (sx * 0.215, height - 0.01, z + 0.18),
                     (sx * 0.215, height - 0.01, z - 0.19), (sx * 0.215, height + 0.55, z - 0.31)], 0.012,
              p["frame"], 8, 0.03)
        tube(part, (sx * 0.215, height - 0.02, z - 0.17), (sx * 0.215, 0.94, z - 0.21), 0.012, p["frame"], 8)
        sweep(part, [(sx * 0.11, height + 0.52, z - 0.245), (sx * 0.11, height + 0.28, z - 0.195),
                     (sx * 0.10, height + 0.06, z - 0.15), (sx * 0.02, height + 0.052, z - 0.02)], 0.010, m["dark"], 6,
              0.04)
    box(part, (0.065, 0.02, 0.045), (0, height + 0.055, z - 0.01), m["alu"], 0.005)


def cabin(part, p, m):
    box(part, (0.66, 0.035, 1.95), (0, 0.925, -0.05), p["floor"], 0.008)
    for x in (-0.18, 0.18):
        box(part, (0.035, 0.008, 1.85), (x, 0.946, -0.05), m["alu"], 0.002)
    box(part, (0.68, 1.02, 0.03), (0, 1.45, -1.015), p["liner"], 0.008)
    box(part, (0.60, 0.035, 0.34), (0, 1.40, -0.87), p["floor"], 0.008)
    box(part, (0.34, 0.22, 0.24), (0.08, 1.535, -0.87), p["canvas"], 0.06)
    # Estrutura de tubo soldado, à vista no interior.
    for sx in (-1, 1):
        for a, b in (((0.355, 0.95, -0.95), (0.355, 1.38, -0.34)), ((0.355, 1.38, -0.34), (0.355, 0.95, 0.45)),
                     ((0.355, 0.95, 0.45), (0.345, 1.38, 0.86)), ((0.352, 0.94, -0.355), (0.345, 2.02, -0.355)),
                     ((0.352, 0.94, 0.45), (0.340, 2.01, 0.45)), ((0.357, 1.38, -0.95), (0.357, 1.38, 0.84)),
                     ((0.340, 2.01, 0.45), (0.335, 2.05, -0.99))):
            tube(part, (sx * a[0], a[1], a[2]), (sx * b[0], b[1], b[2]), 0.011, p["frame"], 8)
    tube(part, (-0.34, 2.01, 0.45), (0.34, 2.01, 0.45), 0.012, p["frame"], 8)
    tube(part, (-0.34, 2.02, -0.355), (0.34, 2.02, -0.355), 0.012, p["frame"], 8)
    # Painel, pala e instrumentos.
    box(part, (0.712, 0.29, 0.045), (0, 1.505, 0.885), p["panel"], 0.015)
    box(part, (0.70, 0.026, 0.12), (0, 1.655, 0.85), m["dark"], 0.009)
    for x, y, r, a in ((0.20, 1.57, 0.047, 120), (0.085, 1.575, 0.047, 70), (-0.03, 1.575, 0.047, 210),
                       (0.20, 1.45, 0.047, 40), (0.085, 1.455, 0.047, 95), (-0.13, 1.57, 0.035, 30),
                       (-0.215, 1.57, 0.035, 140), (-0.13, 1.48, 0.035, 250), (-0.215, 1.48, 0.035, 300)):
        gauge(part, (x, y, 0.852), r, m, a)
    for i in range(6):
        disc(part, (0.02 - 0.045 * i, 1.40, 0.855), Z, 0.010, 0.026, m["alu"] if i % 3 else m["paint_red"], 10, 0.003)
    box(part, (0.11, 0.14, 0.02), (-0.27, 1.45, 0.855), m["graphite"], 0.004)
    # Bússola sobre a pala.
    ball(part, (0, 1.705, 0.855), 0.036, m["dial"], 14, 8)
    # Quadrante das manetes na parede esquerda.
    box(part, (0.05, 0.11, 0.22), (0.335, 1.45, 0.50), p["panel"], 0.015)
    for y, mat, z in ((1.49, m["dark"], 0.44), (1.45, m["paint_red"], 0.54)):
        tube(part, (0.325, y, 0.50), (0.27, y + 0.07, z), 0.007, m["alu"], 8)
        ball(part, (0.268, y + 0.074, z - 0.002), 0.018, mat, 12, 8)
    # Alavanca dos flaps junto ao chão, à esquerda, e compensador.
    sweep(part, [(0.30, 0.95, 0.28), (0.29, 1.10, 0.12), (0.28, 1.20, -0.02)], 0.012, m["alu"], 8, 0.04)
    tube(part, (0.282, 1.19, -0.006), (0.278, 1.225, -0.055), 0.018, m["dark"], 10)
    ring(part, (0.335, 1.27, 0.16), X, 0.062, 0.012, m["dark"], 28, 6)
    tube(part, (0.32, 1.27, 0.16), (0.38, 1.27, 0.16), 0.016, m["alu"], 10)
    for dy, dz in ((0.064, 0), (-0.032, 0.055), (-0.032, -0.055)):
        tube(part, (0.335, 1.27, 0.16), (0.335, 1.27 + dy, 0.16 + dz), 0.006, m["alu"], 6)
    # Manches e pedais, à frente e atrás.
    for z in (0.47, -0.27):
        disc(part, (0, 0.955, z), Y, 0.045, 0.03, p["frame"], 16, 0.006)
        sweep(part, [(0, 0.95, z), (0, 1.22, z + 0.0), (0, 1.40, z - 0.075)], 0.013, p["frame"], 8, 0.07)
        tube(part, (0, 1.38, z - 0.067), (0, 1.475, z - 0.108), 0.021, m["dark"], 12)
    for z in (0.93, 0.14):
        for x in (-0.235, 0.235):
            tube(part, (x, 0.915, z), (x, 1.045, z + 0.022), 0.009, p["frame"], 6)
            box(part, (0.085, 0.07, 0.016), (x, 1.07, z + 0.028), m["alu"], 0.005, rot(X, 22))
    seat(part, 0.17, p, m)
    seat(part, -0.58, p, m, 1.17)
    tube(part, (-0.30, 0.95, -0.92), (-0.30, 1.22, -0.92), 0.040, m["paint_red"], 14)
    disc(part, (-0.30, 1.235, -0.92), Y, 0.018, 0.045, m["alu"], 10, 0.004)


# ---------------------------------------------------------------- motor

COWL = ((1.195, 0.372, 0.884, 1.662), (1.42, 0.384, 0.925, 1.655), (1.66, 0.372, 0.975, 1.635),
        (1.84, 0.348, 1.030, 1.602), (1.955, 0.322, 1.082, 1.572), (1.99, 0.305, 1.102, 1.556))
COWL_N = 36


def cowl_ring(z):
    """Retângulo arredondado, largo como um motor de cilindros opostos."""
    w, low, high = spline(COWL, z)
    cy, hh = (low + high) / 2, (high - low) / 2
    out = []
    for i in range(COWL_N):
        t = -math.pi / 2 + 2 * math.pi * (i + 0.5) / COWL_N
        c, s = math.cos(t), math.sin(t)
        out.append(Vector((w * math.copysign(abs(c) ** (2 / 3.3), c), cy + hh * math.copysign(abs(s) ** (2 / 3.3), s), z)))
    return out


def rounded(cx, cy, hw, hh, z, n=16):
    out = []
    for i in range(n):
        t = 2 * math.pi * (i + 0.5) / n
        c, s = math.cos(t), math.sin(t)
        out.append(Vector((cx + hw * math.copysign(abs(c) ** 0.6, c), cy + hh * math.copysign(abs(s) ** 0.6, s), z)))
    return out


INLETS = ((0.192, 1.405, 0.078, 0.064), (-0.192, 1.405, 0.078, 0.064), (0.0, 1.162, 0.115, 0.034))


def cowling(part, p, m):
    zs = (1.195, 1.30, 1.42, 1.54, 1.66, 1.75, 1.84, 1.91, 1.955, 1.99)
    rings = [cowl_ring(z) for z in zs]
    verts = [v for r in rings for v in r]
    faces, mats = [], []
    n = COWL_N
    for k in range(len(rings) - 1):
        for i in range(n):
            j = (i + 1) % n
            faces.append([k * n + i, k * n + j, (k + 1) * n + j, (k + 1) * n + i])
            centre = sum((verts[v] for v in faces[-1]), Vector()) / 4
            mats.append(p["tang"] if 1.91 < centre.z else p["cowl"])
    base = len(part.verts)
    part.verts += verts
    part.faces += [[base + i for i in f] for f in faces]
    part.mats += mats

    # Face da frente com as três aberturas.
    loops = [rings[-1]] + [rounded(cx, cy, hw, hh, 1.99) for cx, cy, hw, hh in INLETS]
    flat = [v for loop in loops for v in loop]
    base = len(part.verts)
    part.verts += [v.copy() for v in flat]
    for tri in tessellate_polygon(loops):
        a, b, c = (flat[i] for i in tri)
        face = [base + i for i in tri]
        part.faces.append(face if (b - a).cross(c - a).z > 0 else face[::-1])
        part.mats.append(p["cowl"])
    sweep(part, rings[-1], 0.008, p["tang"], 6, closed=True)

    for cx, cy, hw, hh in INLETS:
        front, back = rounded(cx, cy, hw, hh, 1.99), rounded(cx, cy, hw, hh, 1.80)
        base = len(part.verts)
        k = len(front)
        part.verts += front + back
        for i in range(k):
            j = (i + 1) % k
            # Paredes da conduta viradas para o eixo.
            part.faces.append([base + i, base + j, base + k + j, base + k + i])
            part.mats.append(m["graphite"])
        base = len(part.verts)
        part.verts += [v.copy() for v in back]
        part.faces.append([base + i for i in range(k)])
        part.mats.append(m["dark"])
        sweep(part, front, 0.010, p["cowl"], 8, closed=True)
        if hh > 0.04:
            # Cabeça de cilindro com aletas, à vista pela entrada de ar.
            for i in range(6):
                y = cy - hh * 0.70 + hh * 0.28 * i
                box(part, (hw * 2.08, 0.007, 0.09), (cx, y, 1.855), m["iron"], 0.002)
            for sx in (-1, 1):
                tube(part, (cx + sx * hw * 0.45, cy + hh * 0.8, 1.905), (cx + sx * hw * 0.45, cy - hh * 0.8, 1.905),
                     0.008, m["alu"], 8)
        else:
            for i in range(-3, 4):
                box(part, (0.006, hh * 2.1, 0.02), (i * hw * 0.26, cy, 1.93), m["alu"], 0.002)

    # Carenagens sobre as cabeças dos cilindros.
    for side in (-1, 1):
        lumps = []
        for z, depth, half in ((1.36, 0.004, 0.06), (1.46, 0.040, 0.11), (1.62, 0.046, 0.115), (1.76, 0.030, 0.095),
                               (1.84, 0.003, 0.055)):
            edge = side_x(cowl_ring(z)[:COWL_N], 1.37) - 0.006
            lumps.append([Vector((side * (edge + depth * math.sin(a)), 1.37 - half * math.cos(a), z))
                          for a in (math.pi * i / 10 for i in range(11))])
        loft(part, lumps, p["cowl"])
        # Persianas de saída de ar.
        for i in range(4):
            z = 1.27 + 0.055 * i
            sweep(part, [(side * (side_x(cowl_ring(z), y) + 0.003), y, z - (y - 1.13) * 0.18) for y in (1.07, 1.13, 1.20)],
                  0.008, m["dark"], 6)
        # Juntas e fechos rápidos.
        sweep(part, [(side * (side_x(cowl_ring(z), 1.52) + 0.001), 1.52, z) for z in (1.20, 1.42, 1.66, 1.84, 1.95)],
              0.0035, m["graphite"], 5)
        for z in (1.23, 1.45, 1.67, 1.89):
            disc(part, (side * (side_x(cowl_ring(z), 1.52) + 0.004), 1.52, z), X, 0.011, 0.008, m["alu"], 10, 0.002)
    for i in range(COWL_N):
        if i % 3 == 1:
            v = cowl_ring(1.215)[i]
            axis = Vector((v.x, v.y - ENGINE_Y, 0)).normalized()
            disc(part, v + axis * 0.002, axis, 0.009, 0.007, m["alu"], 8, 0.0015)
    ring_ = cowl_ring(1.20)
    sweep(part, ring_, 0.006, m["alu"], 5, closed=True)
    # Tampa do óleo.
    top = spline(COWL, 1.55)[2]
    disc(part, (0.10, top - 0.004, 1.52), Y, 0.052, 0.012, m["alu"], 24, 0.003)
    disc(part, (0.10, top + 0.004, 1.52), Y, 0.018, 0.008, m["graphite"], 14, 0.002)
    # Escapes, um de cada lado, e saída inferior de ar.
    for side in (-1, 1):
        sweep(part, [(side * 0.19, 1.00, 1.58), (side * 0.23, 0.87, 1.50), (side * 0.25, 0.775, 1.33),
                     (side * 0.255, 0.755, 1.17)], 0.038, m["burnt"], 14, 0.09)
        ring(part, (side * 0.255, 0.755, 1.17), (side * -0.03, 0.12, 1), 0.036, 0.007, m["steel"], 18, 6)
        disc(part, (side * 0.2551, 0.7548, 1.166), (side * -0.03, 0.12, 1), 0.031, 0.006, m["dark"], 14, 0.001)
    box(part, (0.34, 0.016, 0.20), (0, 0.890, 1.28), p["cowl"], 0.005, rot(X, -15))
    # Cubo do veio, coroa de arranque e antepara.
    lathe(part, [(0, 1.93), (0.075, 1.93), (0.070, 2.01), (0.045, 2.015), (0.040, 2.055), (0, 2.055)], m["case"], 28,
          move((0, ENGINE_Y, 0)) @ rot(X, 90))


def propeller(p, m):
    part = Part()
    centre = Vector((0, ENGINE_Y, PROP_Z))
    stations = ((0.09, 0.090, 0.40, 50), (0.18, 0.110, 0.22, 46), (0.30, 0.165, 0.12, 38), (0.45, 0.190, 0.095, 30),
                (0.62, 0.188, 0.080, 24), (0.76, 0.170, 0.072, 20), (0.84, 0.155, 0.068, 18.5), (0.90, 0.135, 0.064, 17),
                (0.95, 0.100, 0.060, 16), (PROP_R - 0.005, 0.040, 0.055, 15))
    for k in range(2):
        turn = rot(Z, 180 * k + 62)
        along, motion = turn @ Y, turn @ -X

        def pick(r0, r1, i):
            if r0 >= 0.90:
                return m["mark"]
            if r0 >= 0.84:
                return p["tang"]
            return m["graphite"]

        blade(part, along, motion, Z, stations, pick, centre=centre)
        tube(part, centre + along * 0.05, centre + along * 0.15, 0.048, m["alu"], 16)
    spin = move((0, ENGINE_Y, 0)) @ rot(X, 90)
    lathe(part, [(0, 2.060), (0.130, 2.060), (0.136, 2.070), (0.134, 2.13), (0.116, 2.20), (0.080, 2.27), (0.040, 2.318),
                 (0, 2.335)], p["tang"], 40, spin)
    lathe(part, [(0.133, 2.066), (0.142, 2.070), (0.142, 2.084), (0.133, 2.088), (0.133, 2.066)], m["alu"], 40, spin)
    for i in range(8):
        a = 2 * math.pi * i / 8
        disc(part, (0.140 * math.cos(a), ENGINE_Y + 0.140 * math.sin(a), 2.077), (math.cos(a), math.sin(a), 0), 0.008,
             0.006, m["steel"], 8, 0.001)
    return part


# ---------------------------------------------------------------- asa

def wing_at(u, upper):
    half, mean = naca(u, THICK, CAMBER)
    return WING_Y + (mean + half if upper else mean - half) * CHORD


def at_chord(z):
    return (WING_LE - z) / CHORD


# Secção da ripa de bordo de ataque: (avanço em relação ao bordo de ataque, altura sobre a corda).
SLAT = ((-0.035, 0.116), (0.025, 0.122), (0.080, 0.100), (0.122, 0.062), (0.142, 0.020), (0.136, -0.014),
        (0.108, -0.030), (0.070, -0.032), (0.076, -0.004), (0.070, 0.030), (0.047, 0.062), (0.012, 0.090))
SLAT_SPANS = ((0.50, 3.38), (3.86, 5.02))


def wing(part, p, m):
    full = section_fixed(WING_LE, TE, THICK, CAMBER)
    flap_cut = section_fixed(WING_LE, TE, THICK, CAMBER, FLAP_HINGE)
    aileron_cut = section_fixed(WING_LE, TE, THICK, CAMBER, AILERON_HINGE)
    span_loft(part, [(x, WING_Y, full) for x in (-0.445, 0.445)], p["sage"])
    for side in (-1, 1):
        for (a, b), shape in (((0.445, FLAP_SPAN[0]), full), (FLAP_SPAN, flap_cut),
                              ((FLAP_SPAN[1], AILERON_SPAN[0]), full), (AILERON_SPAN, aileron_cut),
                              ((AILERON_SPAN[1], 5.02), full)):
            x0, x1 = sorted((side * a, side * b))
            span_loft(part, [(x0, WING_Y, shape), (x1, WING_Y, shape)], p["sage"])
        # Ponta recurvada, pintada.
        tips = []
        for x, le, chord, share, drop in ((5.02, WING_LE, CHORD, 1.0, 0.0), (5.15, 0.462, 1.535, 0.98, 0.0),
                                          (5.28, 0.415, 1.44, 0.82, -0.012), (5.36, 0.32, 1.27, 0.56, -0.028),
                                          (SPAN_HALF, 0.17, 0.98, 0.24, -0.045)):
            tips.append((side * x, WING_Y + drop, section_fixed(le, le - chord, THICK * share, CAMBER)))
        span_loft(part, tips if side > 0 else tips[::-1], p["tang"])
        # Faixa tangerina junto à ponta.
        band_ = section_fixed(WING_LE + 0.003, TE - 0.002, THICK * 1.035, CAMBER)
        for a, b in ((4.975, 5.022),):
            x0, x1 = sorted((side * a, side * b))
            span_loft(part, [(x0, WING_Y, band_), (x1, WING_Y, band_)], p["tang"])

        # Fitas sobre as nervuras, seguindo o perfil.
        x = 0.58
        while x < 4.93:
            hinge = FLAP_HINGE if FLAP_SPAN[0] < x < FLAP_SPAN[1] else AILERON_HINGE
            us = [at_chord(hinge) - 0.05] + [0.55, 0.38, 0.24, 0.13, 0.06, 0.02]
            path = [(side * x, wing_at(u, True), WING_LE - u * CHORD) for u in us]
            path += [(side * x, WING_Y, WING_LE + 0.002)]
            path += [(side * x, wing_at(u, False), WING_LE - u * CHORD) for u in us[::-1]]
            sweep(part, path, 0.0052, p["tape"], 4)
            x += 0.31
        # Fitas das longarinas.
        for u in (0.17, 0.60):
            sweep(part, [(side * a, wing_at(u, True), WING_LE - u * CHORD) for a in (0.45, 4.98)], 0.0052, p["tape"], 4)
        # Depósito de combustível: tampa metálica, parafusos, bocal e tubo de nível.
        u0, u1 = 0.20, 0.55
        rows_ = []
        for a in (0.50, 1.38):
            top = [Vector((side * a, wing_at(u, True) + 0.005, WING_LE - u * CHORD)) for u in (u0, 0.28, 0.37, 0.46, u1)]
            under = [Vector((v.x, v.y - 0.012, v.z)) for v in top]
            rows_.append(top + under[::-1])
        loft(part, rows_ if side > 0 else rows_[::-1], p["tape"])
        for a in (0.53, 0.74, 0.94, 1.14, 1.35):
            for u in (u0 + 0.018, u1 - 0.018):
                disc(part, (side * a, wing_at(u, True) + 0.006, WING_LE - u * CHORD), Y, 0.008, 0.006, m["alu"], 8, 0.001)
        cap = Vector((side * 0.94, wing_at(0.33, True) + 0.008, WING_LE - 0.33 * CHORD))
        disc(part, cap, Y, 0.066, 0.020, m["alu"], 24, 0.004)
        disc(part, cap + Y * 0.013, Y, 0.044, 0.012, m["paint_red"], 20, 0.003)
        box(part, (0.066, 0.012, 0.016), cap + Y * 0.022, m["alu"], 0.004)
        tube(part, (side * 0.55, wing_at(0.45, False) + 0.005, WING_LE - 0.45 * CHORD),
             (side * 0.55, wing_at(0.45, False) - 0.055, WING_LE - 0.45 * CHORD), 0.011, m["lamp_glass"], 10)

        # Ripas fixas, com fenda e suportes.
        for a, b in SLAT_SPANS:
            x0, x1 = sorted((side * a, side * b))
            shape = [(WING_LE + dz, v) for dz, v in SLAT]
            span_loft(part, [(x0, WING_Y, shape), (x1, WING_Y, shape)], p["tang"])
            count = max(2, round((b - a) / 0.62) + 1)
            for i in range(count):
                x = side * (a + 0.07 + (b - a - 0.14) * i / (count - 1))
                plate = [(x, WING_Y + 0.008, WING_LE - 0.035), (x, WING_Y + 0.050, WING_LE - 0.038),
                         (x, WING_Y + 0.072, WING_LE + 0.052), (x, WING_Y + 0.030, WING_LE + 0.078),
                         (x, WING_Y - 0.004, WING_LE + 0.040)]
                loft(part, [[Vector(v) + X * s * 0.005 for v in plate] for s in (-1, 1)], m["graphite"])

        # Farol de aterragem no intervalo entre ripas.
        at = Vector((side * 3.62, WING_Y - 0.002, WING_LE - 0.006))
        disc(part, at, Z, 0.074, 0.075, m["alu"], 24, 0.01)
        disc(part, at + Z * 0.040, Z, 0.056, 0.008, m["lamp"], 24, 0.002)
        hull(part, at + Z * 0.040, Z, 0.058, m["lamp_glass"], 24)
        # Luzes de navegação.
        tip = Vector((side * (SPAN_HALF - 0.008), WING_Y - 0.035, -0.12))
        hull(part, tip, X * side, 0.034, m["red"] if side > 0 else m["green"], 16)

        # Charneiras: braços por baixo da asa até à linha de charneira.
        for hinge, span in ((FLAP_HINGE, FLAP_SPAN), (AILERON_HINGE, AILERON_SPAN)):
            hy = WING_Y + hinge_line(WING_LE, TE, THICK, CAMBER, hinge)
            # Só nas folgas dos extremos, para nada atravessar a superfície quando ela roda.
            for x in (span[0] - 0.012, span[1] + 0.012):
                x *= side
                u = at_chord(hinge) - 0.19
                sweep(part, [(x, wing_at(u, False) + 0.012, hinge + 0.29), (x, hy - 0.092, hinge + 0.085),
                             (x, hy - 0.004, hinge)], 0.010, m["graphite"], 8, 0.05)
                disc(part, (x, hy, hinge), X, 0.017, 0.022, m["steel"], 12, 0.003)

        # Montantes em V, contramontantes e ferragens.
        low = Vector((side * 0.385, 0.905, -0.03))
        front = Vector((side * 2.62, wing_at(0.19, False) + 0.016, WING_LE - 0.19 * CHORD))
        rear = Vector((side * 2.62, wing_at(0.61, False) + 0.016, WING_LE - 0.61 * CHORD))
        for high in (front, rear):
            strut(part, low, high, 0.105, 0.040, p["spruce"])
            axis = (high - low).normalized()
            disc(part, high - axis * 0.04, axis, 0.026, 0.085, m["graphite"], 14, 0.006)
            disc(part, low + axis * 0.06, axis, 0.028, 0.09, m["graphite"], 14, 0.006)
        for high, u in ((front, 0.19), (rear, 0.61)):
            middle = low.lerp(high, 0.60)
            top = Vector((middle.x, wing_at(u, False) + 0.012, WING_LE - u * CHORD))
            strut(part, middle, top, 0.045, 0.018, p["spruce"])
            disc(part, middle, high - low, 0.030, 0.05, m["graphite"], 14, 0.005)
        tube(part, low.lerp(front, 0.60), low.lerp(rear, 0.60), 0.011, m["graphite"], 8)
        box(part, (0.09, 0.07, 0.17), low + Vector((-side * 0.012, 0, 0)), m["graphite"], 0.015)
        # Olhal de amarração no montante da frente.
        eye = low.lerp(front, 0.90) + Vector((0, -0.045, 0))
        ring(part, eye, Z, 0.022, 0.006, m["steel"], 18, 6)
        tube(part, eye + Y * 0.02, eye + Y * 0.045, 0.006, m["steel"], 8)

    # Tubo de Pitot sob a asa esquerda.
    u = 0.10
    sweep(part, [(3.20, wing_at(u, False) + 0.008, WING_LE - u * CHORD), (3.20, wing_at(u, False) - 0.12,
                 WING_LE - u * CHORD + 0.02), (3.20, wing_at(u, False) - 0.12, WING_LE + 0.20)], 0.009, m["alu"], 8, 0.04)


def surface(name, side, span, hinge, p, m):
    """Flap ou aileron como nó, com a origem na charneira a meio da envergadura."""
    hy = WING_Y + hinge_line(WING_LE, TE, THICK, CAMBER, hinge)
    points = section_flap(WING_LE, TE, THICK, CAMBER, hinge)
    part = Part()
    x0, x1 = sorted((side * (span[0] + 0.012), side * (span[1] - 0.012)))
    span_loft(part, [(x0, WING_Y, points), (x1, WING_Y, points)], p["sage"])
    count = int((x1 - x0) / 0.31)
    for i in range(count + 1):
        x = x0 + 0.03 + (x1 - x0 - 0.06) * i / count
        sweep(part, [(x, WING_Y + v, z) for z, v in points], 0.0048, p["tape"], 4, closed=True)
    sweep(part, [(x, WING_Y + points[12][1], points[12][0]) for x in (x0 + 0.01, x1 - 0.01)], 0.006, p["tang"], 6)
    # Alavanca de comando por baixo.
    x = side * (span[0] + 0.40)
    box(part, (0.014, 0.085, 0.055), (x, hy - 0.072, hinge - 0.055), m["steel"], 0.004)
    disc(part, (x, hy - 0.105, hinge - 0.055), X, 0.011, 0.028, m["alu"], 8, 0.002)
    at = Vector((side * (span[0] + span[1]) / 2, hy, hinge))
    north("%s_%s" % (name, "L" if side > 0 else "R"), at, part)


# ---------------------------------------------------------------- cauda

def plate_fixed(le, hinge, t=TAIL_T):
    """Contorno [(z, v)] de uma superfície fixa fina, terminada antes da charneira."""
    end, r = hinge + t / 2 + 0.010, t / 2
    nose = [(le - r + r * math.cos(a), r * math.sin(a)) for a in (math.radians(90 - 30 * i) for i in range(7))]
    return [(end, r)] + nose + [(end, -r)]


def plate_moving(hinge, te, t=TAIL_T):
    """Superfície móvel fina: nariz redondo na charneira e bordo de fuga delgado."""
    r = t / 2
    nose = [(hinge + r * math.cos(a), r * math.sin(a)) for a in (math.radians(-90 + 30 * i) for i in range(7))]
    return nose + [(te, 0.006), (te, -0.006)]


# (x, bordo de ataque do estabilizador, bordo de fuga do profundor, recorte do leme)
STAB = ((0.05, -3.45, -4.50), (0.45, -3.52, -4.56), (0.95, -3.65, -4.58), (1.32, -3.80, -4.54), (1.52, -3.93, -4.45),
        (1.60, -4.03, -4.34))
FIN = ((1.625, -3.12), (1.80, -3.40), (2.05, -3.70), (2.35, -3.93), (2.58, -4.05), (2.72, -4.12))
RUDDER = ((1.40, -4.42), (1.50, -4.58), (1.70, -4.66), (2.00, -4.685), (2.30, -4.66), (2.52, -4.60), (2.68, -4.50),
          (2.75, -4.39), (2.775, -4.30))


def tail(part, p, m):
    for side in (-1, 1):
        rings = [(side * x, TAIL_Y, plate_fixed(le, ELEVATOR_HINGE)) for x, le, _ in STAB]
        span_loft(part, rings if side > 0 else rings[::-1], p["sage"])
        # Tubo do contorno e fitas das nervuras.
        edge = [(side * x, TAIL_Y, le - 0.02) for x, le, _ in STAB] + [(side * 1.605, TAIL_Y, ELEVATOR_HINGE + 0.03)]
        sweep(part, edge, 0.024, p["tang"], 8)
        for x in (0.30, 0.62, 0.94, 1.26):
            le = spline(tuple((a, b) for a, b, _ in STAB), x)[0]
            for dy in (-1, 1):
                sweep(part, [(side * x, TAIL_Y + dy * TAIL_T / 2, z) for z in (ELEVATOR_HINGE + 0.05, le - 0.04)], 0.005,
                      p["tape"], 4)
        for x in (0.38, 1.10):
            box(part, (0.03, 0.014, 0.05), (side * x, TAIL_Y - 0.027, ELEVATOR_HINGE + 0.060), m["graphite"], 0.004)
        # Montante e cabos de contraventamento.
        foot = Vector((side * 0.045, 1.37, -3.80))
        under = Vector((side * 1.02, TAIL_Y - TAIL_T / 2 - 0.004, -3.84))
        strut(part, foot, under, 0.055, 0.022, p["spruce"])
        sweep(part, [(side * 0.035, 1.38, -4.02), (side * 1.02, TAIL_Y - 0.022, -4.02)], 0.0045, m["steel"], 5)
        for x, z in ((1.02, -3.84), (1.02, -4.02)):
            sweep(part, [(side * 0.022, 2.46, -4.08), (side * x, TAIL_Y + 0.022, z)], 0.0045, m["steel"], 5)
            tube(part, (side * x, TAIL_Y + 0.02, z), (side * x, TAIL_Y + 0.048, z), 0.008, m["alu"], 8)
        # Cabos de comando externos até às alavancas do leme e do profundor.
        for y0, end in ((1.52, (side * 0.118, 1.80, RUDDER_HINGE + 0.012)),
                        (1.34, (side * 0.085, TAIL_Y - 0.105, ELEVATOR_HINGE + 0.012))):
            x = side_x(ring_at(-2.55), y0)
            sweep(part, [(side * (x - 0.01), y0, -2.55), end], 0.0036, m["steel"], 4)
            disc(part, (side * x, y0, -2.55), (side, 0, 0.18), 0.022, 0.010, m["dark"], 12, 0.002)
    rings = [(y, 0, plate_fixed(le, RUDDER_HINGE)) for y, le in FIN]
    span_loft(part, rings, p["sage"], lambda k, i, c: p["tang"] if c.y > 2.35 else p["sage"], vertical=True)
    sweep(part, [(0, 1.66, -3.11), (0, 1.80, -3.40), (0, 2.05, -3.72), (0, 2.35, -3.95), (0, 2.58, -4.07),
                 (0, 2.725, -4.14), (0, 2.73, RUDDER_HINGE + 0.03)], 0.022, p["tang"], 8)
    for y in (1.95, 2.25, 2.52):
        le = spline(FIN, y)[0]
        for side in (-1, 1):
            sweep(part, [(side * TAIL_T / 2, y, z) for z in (RUDDER_HINGE + 0.05, le - 0.04)], 0.005, p["tape"], 4)
    for y in (1.95, 2.32):
        box(part, (0.054, 0.03, 0.05), (0, y - 0.05, RUDDER_HINGE + 0.060), m["graphite"], 0.004)
    # Farolim de cauda sob a parte fixa e luz anticolisão no topo da deriva.
    disc(part, (0, 2.758, -4.13), Y, 0.022, 0.03, m["alu"], 16, 0.003)
    hull(part, (0, 2.772, -4.13), Y, 0.021, m["red"], 16)


def elevator(p, m):
    part = Part()
    for side in (-1, 1):
        rings = []
        # Junto à deriva o bordo interior abre em cunha para o leme poder rodar.
        outer = [(x, te) for x, _, te in STAB[1:]]
        rings.append((0.27, plate_moving(ELEVATOR_HINGE, -4.533)))
        for x, te in outer:
            rings.append((x, plate_moving(ELEVATOR_HINGE, te)))
        rings = [(side * x, TAIL_Y, shape) for x, shape in rings]
        span_loft(part, rings if side > 0 else rings[::-1], p["sage"])
        # Peça de raiz em cunha.
        r = TAIL_T / 2
        corner = [(0.050, ELEVATOR_HINGE), (0.050, -4.19), (0.215, -4.528), (0.27, -4.533), (0.27, ELEVATOR_HINGE)]
        loft(part, [[Vector((side * x, TAIL_Y + s * r * 0.55, z)) for x, z in corner] for s in (-1, 1)], p["sage"])
        tube(part, (side * 0.050, TAIL_Y, ELEVATOR_HINGE), (side * 0.28, TAIL_Y, ELEVATOR_HINGE), r, p["sage"], 14)
        sweep(part, [(side * 0.058, TAIL_Y, -4.19), (side * 0.215, TAIL_Y, -4.522)] +
              [(side * x, TAIL_Y, te - 0.004) for x, _, te in STAB[1:]] + [(side * 1.60, TAIL_Y, ELEVATOR_HINGE - 0.02)],
              0.012, p["tang"], 6)
        for x in (0.36, 0.64, 0.92, 1.20, 1.44):
            te = spline(tuple((a, c) for a, _, c in STAB), x)[0]
            sweep(part, [(side * x, TAIL_Y + v, z) for z, v in plate_moving(ELEVATOR_HINGE, te)], 0.0046, p["tape"], 4,
                  closed=True)
        # Alavanca por baixo.
        box(part, (0.012, 0.11, 0.045), (side * 0.085, TAIL_Y - 0.064, ELEVATOR_HINGE), m["steel"], 0.004)
    tube(part, (-0.085, TAIL_Y, ELEVATOR_HINGE), (0.085, TAIL_Y, ELEVATOR_HINGE), 0.014, m["steel"], 12)
    return part


def rudder(p, m):
    part = Part()
    rings = [(y, 0, plate_moving(RUDDER_HINGE, te)) for y, te in RUDDER]
    span_loft(part, rings, p["sage"], lambda k, i, c: p["tang"] if c.y > 2.35 else p["sage"], vertical=True)
    sweep(part, [(0, y, te - 0.004) for y, te in RUDDER] + [(0, 2.775, RUDDER_HINGE - 0.01)], 0.013, p["tang"], 6)
    for y in (1.55, 1.85, 2.15, 2.45):
        te = spline(RUDDER, y)[0]
        sweep(part, [(v, y, z) for z, v in plate_moving(RUDDER_HINGE, te)], 0.0046, p["tape"], 4, closed=True)
    box(part, (0.245, 0.034, 0.012), (0, 1.80, RUDDER_HINGE), m["steel"], 0.004)
    return part


# ---------------------------------------------------------------- trem de aterragem

def gear(part, p, m):
    apex = Vector((0, 0.595, MAIN.z))
    for side in (-1, 1):
        axle = Vector((side * 0.835, MAIN.y, MAIN.z))
        for z in (0.74, 0.00):
            top = Vector((side * 0.335, 0.885, z))
            strut(part, top, axle, 0.070, 0.042, p["spruce"])
            disc(part, top.lerp(axle, 0.02), X, 0.034, 0.075, m["graphite"], 14, 0.006)
        # Semieixo, cubo do travão e tubagem.
        tube(part, axle - X * side * 0.01, (side * (MAIN.x + 0.055), MAIN.y, MAIN.z), 0.024, m["steel"], 16)
        disc(part, axle, X, 0.052, 0.06, m["graphite"], 18, 0.008)
        disc(part, (side * 0.925, MAIN.y, MAIN.z), X, 0.082, 0.028, m["case"], 28, 0.006)
        box(part, (0.035, 0.05, 0.08), (side * 0.905, MAIN.y + 0.07, MAIN.z - 0.02), m["alu"], 0.01)
        sweep(part, [(side * 0.905, MAIN.y + 0.095, MAIN.z - 0.02), (side * 0.74, 0.55, 0.18), (side * 0.36, 0.86, 0.10)],
              0.0055, m["dark"], 5, 0.08)
        # Tirante interior até à cabana, com o amortecedor de cordas elásticas.
        inner = Vector((side * 0.045, 0.605, MAIN.z))
        tube(part, axle, inner, 0.024, p["spruce"], 12)
        direction = (axle - inner).normalized()
        a, b = inner + direction * 0.10, inner + direction * 0.34
        tube(part, a, b, 0.033, m["steel"], 16)
        coil(part, a + direction * 0.015, b - direction * 0.015, 0.047, 0.013, 8, p["bungee"], 6, 12)
        for at in (a, b):
            disc(part, at, direction, 0.062, 0.016, m["graphite"], 20, 0.004)
        # Cabana: V sob o ventre onde os tirantes trabalham.
        for z in (0.56, 0.14):
            tube(part, (side * 0.30, 0.875, z), apex, 0.021, p["spruce"], 10)
            disc(part, (side * 0.30, 0.875, z), X, 0.030, 0.05, m["graphite"], 12, 0.004)
    tube(part, apex - Z * 0.06, apex + Z * 0.06, 0.038, m["graphite"], 18)
    disc(part, apex + Z * 0.068, Z, 0.016, 0.018, m["alu"], 10, 0.003)

    # Mola de lâminas da roda de cauda e caixa do pivô.
    for k, (z0, z1) in enumerate(((-3.50, -4.14), (-3.58, -4.02), (-3.66, -3.90))):
        a, b = Vector((0, 1.272, -3.50)), Vector((0, STEER.y + 0.040, -4.14))
        path = [a.lerp(b, (z - a.z) / (b.z - a.z)) - Y * 0.012 * k for z in (z0, z1)]
        loft(part, [[v + Vector((x, y, 0)) for x, y in ((-0.030, -0.006), (0.030, -0.006), (0.030, 0.006), (-0.030, 0.006))]
                    for v in path], m["iron"])
    box(part, (0.08, 0.05, 0.11), (0, 1.268, -3.54), m["graphite"], 0.012)
    tube(part, (0, STEER.y + 0.018, STEER.z), (0, STEER.y + 0.062, STEER.z), 0.028, m["graphite"], 18)


def wheel(side):
    """Pneu de tundra de baixa pressão, jante e tampão. Eixo segundo x, centrado na origem."""
    m = common()
    p = paints()
    part = Part()
    half = ((0.102, 0.148), (0.132, 0.172), (0.156, 0.225), (0.162, 0.268), (0.155, 0.312), (0.137, 0.345),
            (0.112, 0.368), (0.094, 0.3775), (0.084, 0.368), (0.074, 0.3795), (0.050, 0.380), (0.040, 0.370),
            (0.030, 0.380))
    carcass = [(-x, r) for x, r in half] + [(x, r) for x, r in reversed(half)]
    profile = [(r, x) for x, r in carcass] + [(0.150, 0.085), (0.158, 0.0), (0.150, -0.085)]
    lathe(part, profile + profile[:1], m["rubber"], 48, rot(Z, -90), 0)
    rim = ((0.036, -0.058), (0.062, -0.066), (0.118, -0.070), (0.142, -0.104), (0.160, -0.102), (0.151, -0.088),
           (0.150, 0.088), (0.160, 0.102), (0.142, 0.104), (0.118, 0.072), (0.060, 0.064), (0.052, 0.090),
           (0.036, 0.090), (0.036, -0.058))
    lathe(part, list(rim), p["rim"], 48, rot(Z, -90))
    for s in (-1, 1):
        ring(part, (s * 0.1615, 0, 0), X, 0.262, 0.005, m["rubber"], 48, 6)
        ring(part, (s * 0.1500, 0, 0), X, 0.318, 0.004, m["rubber"], 48, 6)
    outer = side
    disc(part, (outer * 0.094, 0, 0), X, 0.052, 0.016, p["tang"], 28, 0.005)
    hull(part, (outer * 0.101, 0, 0), X * outer, 0.034, p["tang"], 20)
    for i in range(6):
        a = 2 * math.pi * i / 6
        disc(part, (outer * 0.072, 0.092 * math.sin(a), 0.092 * math.cos(a)), X, 0.012, 0.016, m["steel"], 10, 0.003)
        b = a + math.pi / 6
        disc(part, (outer * 0.0665, 0.095 * math.sin(b), 0.095 * math.cos(b)), X, 0.022, 0.006, m["dark"], 14, 0.001)
    tube(part, (outer * 0.098, -0.135, 0.02), (outer * 0.135, -0.150, 0.022), 0.006, m["dark"], 8)
    return part


def tail_wheel(m, p):
    part = Part()
    c = TAIL
    half = ((0.022, 0.062), (0.034, 0.078), (0.038, 0.098), (0.031, 0.114), (0.018, 0.120))
    carcass = [(-x, r) for x, r in half] + [(x, r) for x, r in reversed(half)]
    profile = [(r, x) for x, r in carcass] + [(0.058, 0.0)]
    place = move(c) @ rot(Z, -90)
    lathe(part, profile + profile[:1], m["rubber"], 36, place, 0)
    disc(part, c, X, 0.064, 0.038, p["rim"], 28, 0.006)
    disc(part, c, X, 0.020, 0.052, p["tang"], 14, 0.004)
    tube(part, c - X * 0.062, c + X * 0.062, 0.010, m["steel"], 10)
    crown = 1.243
    for side in (-1, 1):
        sweep(part, [(side * 0.049, c.y, c.z), (side * 0.049, 1.20, c.z + 0.03), (side * 0.040, crown, STEER.z - 0.035)],
              0.010, m["graphite"], 8, 0.03)
    box(part, (0.11, 0.022, 0.085), (0, crown, STEER.z - 0.025), m["graphite"], 0.007)
    tube(part, (0, crown, STEER.z), (0, STEER.y + 0.015, STEER.z), 0.017, m["steel"], 14)
    box(part, (0.16, 0.012, 0.024), (0, crown + 0.012, STEER.z), m["steel"], 0.004)
    return part


# ---------------------------------------------------------------- montagem

def cegonha(out):
    reset()
    m, p = common(), paints()
    body = Part()
    fuselage(body, p, m)
    cabin(body, p, m)
    cowling(body, p, m)
    wing(body, p, m)
    tail(body, p, m)
    gear(body, p, m)
    north("Body", (0, 0, 0), body)
    north("Propeller", (0, ENGINE_Y, PROP_Z), propeller(p, m))
    for side in (1, -1):
        surface("Flap", side, FLAP_SPAN, FLAP_HINGE, p, m)
        surface("Aileron", side, AILERON_SPAN, AILERON_HINGE, p, m)
        at = Vector((side * MAIN.x, MAIN.y, MAIN.z))
        placed = Part()
        placed.merge(wheel(side), move(at))
        north("Wheel_%s" % ("L" if side > 0 else "R"), at, placed)
    north("Elevator", (0, TAIL_Y, ELEVATOR_HINGE), elevator(p, m))
    north("Rudder", (0, 2.05, RUDDER_HINGE), rudder(p, m))
    north("TailWheel", STEER, tail_wheel(m, p))
    out.mkdir(parents=True, exist_ok=True)
    export(out / "cegonha.glb")
    return out / "cegonha.glb"


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    path = cegonha(Path(args[0]))
    report(path)
    pitch = rest_pitch()
    a = math.radians(pitch)
    ground = MAIN.y * math.cos(a) + MAIN.z * math.sin(a) - MAIN_R
    print("GROUND level main=%.4f tailwheel=%.4f" % (MAIN.y - MAIN_R, TAIL.y - TAIL_R))
    print("REST pitch_deg=%.3f ground_y_in_pitched_frame=%.4f" % (pitch, ground))


if __name__ == "__main__":
    main()
