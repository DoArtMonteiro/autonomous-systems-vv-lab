"""Modela a base costeira do M28 (launch.glb), os matos (scrub.glb) e o arquipélago (ilhas.glb). Desenhos
próprios, sem ativos externos.

Executar com o Blender:
  blender --factory-startup --background --python scripts/cinematic/m28/world_structures.py -- <pasta> [launch scrub ilhas]

No Blender, x é este, y é norte e z é altura; a exportação glTF passa para os eixos do Godot.
As dimensões têm de caber nos colisores circulares de `launch_site()` em worlds.py.
"""
import math
from pathlib import Path
import random
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

OUT = Path(sys.argv[sys.argv.index("--") + 1])
MATERIALS = {
    # cor linear, metalização, rugosidade
    "paint": ((0.62, 0.64, 0.66), 0.0, 0.55),
    "roof": ((0.24, 0.30, 0.36), 0.35, 0.45),
    "steel": ((0.20, 0.21, 0.22), 0.7, 0.45),
    "dark": ((0.030, 0.034, 0.040), 0.1, 0.6),
    "red": ((0.42, 0.045, 0.030), 0.2, 0.55),
    "white": ((0.78, 0.78, 0.75), 0.1, 0.4),
    "yellow": ((0.70, 0.42, 0.03), 0.1, 0.55),
    "concrete": ((0.30, 0.29, 0.27), 0.0, 0.9),
    "lamp": ((0.85, 0.82, 0.70), 0.0, 0.3),
    "leaf": ((0.052, 0.092, 0.028), 0.0, 0.9),
    "leaf_pale": ((0.130, 0.165, 0.070), 0.0, 0.9),
    "straw": ((0.36, 0.28, 0.12), 0.0, 0.95),
    "wood": ((0.075, 0.050, 0.030), 0.0, 0.95),
    # Arquipélago: cal, basalto, telha, madeira do cais, vidraças acesas à noite e balizas.
    "lime": ((0.80, 0.78, 0.72), 0.0, 0.85),
    "basalt": ((0.040, 0.038, 0.036), 0.0, 0.92),
    "tile": ((0.36, 0.105, 0.045), 0.0, 0.8),
    "plank": ((0.20, 0.145, 0.095), 0.0, 0.9),
    "lamp_window": ((0.060, 0.085, 0.11), 0.2, 0.15),
    "green": ((0.022, 0.30, 0.12), 0.2, 0.55),
    "blue": ((0.035, 0.12, 0.33), 0.1, 0.55),
}


def material(name):
    found = bpy.data.materials.get(name)
    if found:
        return found
    color, metal, rough = MATERIALS[name]
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    node = made.node_tree.nodes["Principled BSDF"]
    node.inputs["Base Color"].default_value = (*color, 1.0)
    node.inputs["Metallic"].default_value = metal
    node.inputs["Roughness"].default_value = rough
    return made


class Model:
    """Uma malha com uma superfície por material, para poucas chamadas de desenho."""

    def __init__(self, name):
        self.name = name
        self.mesh = bmesh.new()
        self.slots = []

    def slot(self, name):
        if name not in self.slots:
            self.slots.append(name)
        return self.slots.index(name)

    def face(self, points, name, smooth=False):
        face = self.mesh.faces.new([self.mesh.verts.new(p) for p in points])
        face.material_index = self.slot(name)
        face.smooth = smooth
        return face

    def box(self, centre, size, name, turn=0.0):
        cx, cy, cz = centre
        c, s = math.cos(turn), math.sin(turn)
        corner = [(cx + (dx * size[0] * c - dy * size[1] * s) / 2, cy + (dx * size[0] * s + dy * size[1] * c) / 2,
                   cz + dz * size[2] / 2) for dz in (-1, 1) for dy in (-1, 1) for dx in (-1, 1)]
        for quad in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)):
            self.face([corner[i] for i in quad], name)

    def beam(self, a, b, width, name, sides=4):
        a, b = Vector(a), Vector(b)
        axis = (b - a).normalized()
        side = axis.orthogonal().normalized()
        other = axis.cross(side)
        ring = [(math.cos(2 * math.pi * k / sides), math.sin(2 * math.pi * k / sides)) for k in range(sides)]
        low = [a + (side * c + other * s) * width / 2 for c, s in ring]
        high = [p + (b - a) for p in low]
        for k in range(sides):
            n = (k + 1) % sides
            self.face([low[k], low[n], high[n], high[k]], name, sides > 6)

    def revolve(self, profile, sides, name, centre=(0, 0, 0), smooth=True):
        """Sólido de revolução a partir de pares (raio, altura)."""
        cx, cy, cz = centre
        rings = [[(cx + r * math.cos(2 * math.pi * k / sides), cy + r * math.sin(2 * math.pi * k / sides), cz + z)
                  for k in range(sides)] for r, z in profile]
        for low, high in zip(rings, rings[1:]):
            for k in range(sides):
                n = (k + 1) % sides
                points = [low[k], low[n], high[n], high[k]]
                unique = []
                for p in points:
                    if not unique or (Vector(p) - Vector(unique[-1])).length > 1e-4:
                        unique.append(p)
                if len(unique) > 2 and (Vector(unique[0]) - Vector(unique[-1])).length <= 1e-4:
                    unique.pop()
                if len(unique) > 2:
                    self.face(unique, name, smooth)

    def object(self):
        data = bpy.data.meshes.new(self.name)
        for name in self.slots:
            data.materials.append(material(name))
        self.mesh.to_mesh(data)
        self.mesh.free()
        made = bpy.data.objects.new(self.name, data)
        bpy.context.scene.collection.objects.link(made)
        return made


def hangar():
    m = Model("hangar")
    width, depth, wall = 32.0, 22.0, 8.0
    m.box((0, 0, 0.2), (width + 0.8, depth + 0.8, 0.4), "concrete")
    m.box((0, 0, wall / 2), (width, depth, wall), "paint")
    # Cobertura abobadada ao longo da largura, com as empenas fechadas.
    steps = 14
    arc = [(-depth / 2 * math.cos(math.pi * k / steps), wall + 4.4 * math.sin(math.pi * k / steps)) for k in range(steps + 1)]
    for (y0, z0), (y1, z1) in zip(arc, arc[1:]):
        m.face([(-width / 2 - 0.3, y0, z0), (width / 2 + 0.3, y0, z0), (width / 2 + 0.3, y1, z1), (-width / 2 - 0.3, y1, z1)], "roof", True)
    for x, order in ((-width / 2, -1), (width / 2, 1)):
        end = [(x, y, z) for y, z in arc]
        m.face(end if order < 0 else end[::-1], "paint")
    for x in range(-15, 16, 5):
        for (y0, z0), (y1, z1) in zip(arc, arc[1:]):
            m.beam((x, y0 * 1.012, z0 + 0.08), (x, y1 * 1.012, z1 + 0.08), 0.18, "steel")
    # Portão a sul, em painéis, com moldura de segurança.
    for k in range(6):
        m.box((-9.0 + 3.6 * k, -depth / 2 - 0.12, 3.5), (3.4, 0.2, 7.0), "dark" if k % 2 else "steel")
    m.box((0, -depth / 2 - 0.18, 7.3), (22.4, 0.35, 0.6), "yellow")
    for x in (-11.1, 11.1):
        m.box((x, -depth / 2 - 0.18, 3.6), (0.6, 0.35, 7.2), "yellow")
    for x in (-13.6, 13.6):
        m.box((x, -depth / 2 - 0.1, 2.2), (2.2, 0.2, 1.2), "dark")
        m.box((x, -depth / 2 - 0.1, 5.4), (2.2, 0.2, 1.2), "lamp")
    for x in (-width / 2 - 0.1, width / 2 + 0.1):
        for y in (-7.0, -2.0, 3.0, 8.0):
            m.box((x, y, 5.6), (0.2, 2.6, 1.3), "dark")
    for x in (-10, -2, 6):
        m.box((x, 0, wall + 4.6), (2.0, 1.6, 0.9), "steel")
    return m.object()


def sphere():
    m = Model("sphere")
    radius, centre = 4.6, 6.6
    profile = [(radius * math.sin(math.pi * k / 16), centre - radius * math.cos(math.pi * k / 16)) for k in range(17)]
    m.revolve(profile, 28, "white")
    for k in range(8):
        a = 2 * math.pi * k / 8 + 0.2
        x, y = math.cos(a), math.sin(a)
        m.beam((x * 4.7, y * 4.7, 0), (x * 4.45, y * 4.45, centre), 0.34, "steel", 8)
        b = a + 2 * math.pi / 8
        m.beam((x * 4.65, y * 4.65, 0.6), (math.cos(b) * 4.5, math.sin(b) * 4.5, centre - 1.2), 0.1, "steel")
    # Passadiço no equador, corrimão e tubagem.
    m.revolve([(radius + 0.05, centre - 0.1), (radius + 0.7, centre - 0.1), (radius + 0.7, centre + 0.02), (radius + 0.05, centre + 0.02)],
              28, "steel", smooth=False)
    for k in range(28):
        a = 2 * math.pi * k / 28
        b = 2 * math.pi * (k + 1) / 28
        r = radius + 0.66
        m.beam((r * math.cos(a), r * math.sin(a), centre), (r * math.cos(a), r * math.sin(a), centre + 1.0), 0.06, "yellow")
        m.beam((r * math.cos(a), r * math.sin(a), centre + 1.0), (r * math.cos(b), r * math.sin(b), centre + 1.0), 0.07, "yellow")
    m.beam((0, 0, 0), (0, 0, centre - radius), 0.55, "steel", 10)
    m.beam((0, 0, 0.6), (-5.2, 0, 0.6), 0.4, "white", 10)
    m.beam((0, 0, centre + radius), (0, 0, centre + radius + 1.4), 0.3, "steel", 8)
    m.box((0, 0, 0.12), (10.0, 10.0, 0.24), "concrete")
    return m.object()


def tank():
    m = Model("tank")
    radius, height = 3.0, 12.0
    dome = [(radius * math.cos(math.pi / 2 * k / 6), height + 1.4 * math.sin(math.pi / 2 * k / 6)) for k in range(7)]
    m.revolve([(radius, 0.5), *dome], 28, "white")
    for z in (0.6, 3.6, 6.6, 9.6, 11.9):
        m.revolve([(radius, z - 0.12), (radius + 0.12, z - 0.12), (radius + 0.12, z + 0.12), (radius, z + 0.12)], 28, "steel")
    m.revolve([(radius + 0.01, 7.4), (radius + 0.01, 8.6)], 28, "red")
    m.revolve([(radius + 0.6, 0.0), (radius + 0.5, 0.5), (radius - 0.1, 0.5)], 28, "concrete", smooth=False)
    for dx in (-0.28, 0.28):
        m.beam((dx, -radius - 0.22, 0.4), (dx, -radius - 0.22, height + 0.6), 0.09, "yellow")
    for k in range(1, 33):
        m.beam((-0.28, -radius - 0.22, 0.4 + k * 0.36), (0.28, -radius - 0.22, 0.4 + k * 0.36), 0.05, "yellow")
    m.beam((radius, 0, 1.1), (radius + 0.6, 0, 1.1), 0.4, "steel", 10)
    m.beam((radius + 0.6, 0, 1.1), (radius + 0.6, 0, 0.0), 0.4, "steel", 10)
    return m.object()


def tower():
    """Torre de serviço treliçada, 40 m, com plataformas, braços e para-raios."""
    m = Model("tower")
    height, bays = 40.0, 10

    def corner(k, z):
        half = 3.2 - 1.5 * z / height
        x, y = ((-1, -1), (1, -1), (1, 1), (-1, 1))[k % 4]
        return (x * half, y * half, z)

    for bay in range(bays):
        low, high = bay * height / bays, (bay + 1) * height / bays
        paint = "red" if bay % 2 == 0 else "white"
        for k in range(4):
            m.beam(corner(k, low), corner(k, high), 0.34, paint)
            m.beam(corner(k, high), corner(k + 1, high), 0.16, paint)
            m.beam(corner(k, low), corner(k + 1, high), 0.11, paint)
            m.beam(corner(k + 1, low), corner(k, high), 0.11, paint)
        if bay % 2 == 1:
            half = 3.2 - 1.5 * high / height
            m.box((0, 0, high), (2 * half + 0.7, 2 * half + 0.7, 0.14), "steel")
            for k in range(4):
                a, b = Vector(corner(k, high)), Vector(corner(k + 1, high))
                m.beam((a.x * 1.2, a.y * 1.2, high + 1.0), (b.x * 1.2, b.y * 1.2, high + 1.0), 0.07, "yellow")
    # Poço do elevador e dois braços virados à plataforma, a oeste.
    m.box((1.0, 1.0, height / 2), (1.1, 1.1, height), "steel")
    for z in (20.0, 32.0):
        for dy in (-0.7, 0.7):
            m.beam((-2.0, dy, z), (-7.0, dy * 0.4, z), 0.2, "white")
            m.beam((-2.0, dy, z - 1.6), (-7.0, dy * 0.4, z), 0.12, "white")
        m.box((-7.1, 0, z), (0.5, 1.2, 0.5), "dark")
    m.beam((0, 0, height), (0, 0, height + 7.0), 0.2, "steel", 8)
    m.box((0, 0, height + 0.5), (0.5, 0.5, 0.5), "lamp")
    m.box((0, 0, 0.3), (8.0, 8.0, 0.6), "concrete")
    return m.object()


def mast():
    """Poste de 20 m com projetores virados para -y; a cena roda-o para a plataforma."""
    m = Model("mast")
    m.revolve([(0.55, 0.0), (0.55, 0.35), (0.22, 0.35), (0.13, 20.0)], 10, "steel")
    m.box((0, 0, 20.0), (3.0, 0.16, 0.16), "steel")
    for x in (-1.2, -0.4, 0.4, 1.2):
        m.box((x, -0.05, 19.7), (0.62, 0.30, 0.46), "dark")
        m.face([(x - 0.27, -0.23, 19.50), (x + 0.27, -0.23, 19.50), (x + 0.27, -0.21, 19.90), (x - 0.27, -0.21, 19.90)], "lamp")
    return m.object()


def leaf(m, at, size, turn, tilt, name):
    spin = Matrix.Rotation(turn, 3, "Z") @ Matrix.Rotation(tilt, 3, "X")
    points = [Vector(at) + spin @ Vector(p) * size for p in ((-0.5, 0, 0), (0, -0.28, 0.12), (0.62, 0, 0.05), (0, 0.28, 0.12))]
    m.face(points, name)


def bush(name, seed, leaves, size):
    """Cúpula irregular de folhas, com alguns ramos. A versão distante usa poucas folhas grandes."""
    rng = random.Random(seed)
    m = Model(name)
    lobes = [(0.0, 0.0, 0.42, 0.62)] + [(0.55 * math.cos(a), 0.55 * math.sin(a), 0.28, 0.42)
                                        for a in (rng.random() * 6.3 for _ in range(3))]
    for k in range(leaves):
        x, y, z, r = lobes[k % len(lobes)]
        a, u = rng.random() * 2 * math.pi, rng.random()
        ring = math.sqrt(1 - u * u)
        spread = r * (0.72 + 0.34 * rng.random())
        at = (x + spread * ring * math.cos(a), y + spread * ring * math.sin(a), max(0.04, z + spread * u * 0.9))
        leaf(m, at, size * (0.7 + 0.6 * rng.random()), a + rng.random(), rng.uniform(-0.9, 0.9),
             "leaf_pale" if at[2] > 0.62 and rng.random() < 0.55 else "leaf")
    for x, y, z, _ in lobes:
        m.beam((0, 0, 0), (x * 0.8, y * 0.8, z), 0.05, "wood", 3)
    return m.object()


def tuft():
    """Erva seca de duna."""
    rng = random.Random(9)
    m = Model("tuft")
    for k in range(26):
        a, lean = rng.random() * 2 * math.pi, rng.uniform(0.08, 0.7)
        base = Vector((0.12 * math.cos(a) * rng.random(), 0.12 * math.sin(a) * rng.random(), 0))
        side = Vector((-math.sin(a), math.cos(a), 0)) * 0.011
        tall = rng.uniform(0.28, 0.6)
        middle = base + Vector((math.cos(a) * lean * tall * 0.4, math.sin(a) * lean * tall * 0.4, tall * 0.65))
        tip = base + Vector((math.cos(a) * lean * tall, math.sin(a) * lean * tall, tall))
        m.face([base - side, base + side, middle + side * 0.7, middle - side * 0.7], "straw")
        m.face([middle - side * 0.7, middle + side * 0.7, tip], "straw")
    return m.object()


def gable(m, centre, width, depth, rise, roof, wall, over=0.35):
    """Telhado de duas águas ao longo de x, com beiral, cumeeira e empenas fechadas."""
    cx, cy, cz = centre
    w, d = width / 2 + over, depth / 2 + over
    for side in (-1, 1):
        low, high = (cy + side * d, cz), (cy, cz + rise)
        quad = [(cx - w, low[0], low[1]), (cx + w, low[0], low[1]), (cx + w, high[0], high[1]), (cx - w, high[0], high[1])]
        m.face(quad if side < 0 else quad[::-1], roof)
        under = [(x, y, z - 0.12) for x, y, z in quad]
        m.face(under[::-1] if side < 0 else under, "wood")
        # Fiadas de telha.
        for k in range(1, 7):
            t = k / 7
            y, z = low[0] + (high[0] - low[0]) * t, low[1] + (high[1] - low[1]) * t
            m.beam((cx - w, y, z + 0.03), (cx + w, y, z + 0.03), 0.07, roof)
    m.beam((cx - w, cy, cz + rise + 0.05), (cx + w, cy, cz + rise + 0.05), 0.22, roof, 6)
    for end in (-1, 1):
        x = cx + end * width / 2
        points = [(x, cy - depth / 2, cz), (x, cy + depth / 2, cz), (x, cy, cz + rise * depth / (depth + 2 * over))]
        m.face(points if end > 0 else points[::-1], wall)


def window(m, x, y, z, width, height, facing):
    """Vidraça com caixilho e peitoril de basalto. `facing` é -1 ou 1 ao longo de y."""
    m.box((x, y + 0.02 * facing, z), (width, 0.06, height), "lamp_window")
    for dx in (-width / 2 - 0.06, width / 2 + 0.06):
        m.box((x + dx, y + 0.05 * facing, z), (0.12, 0.12, height + 0.24), "basalt")
    for dz in (-height / 2 - 0.06, height / 2 + 0.06):
        m.box((x, y + 0.05 * facing, z + dz), (width + 0.24, 0.12, 0.12), "basalt")
    m.box((x, y + 0.06 * facing, z), (0.05, 0.05, height), "lime")
    m.box((x, y + 0.06 * facing, z), (width, 0.05, 0.05), "lime")


def house(name, width, depth, wall, door, second):
    """Casa caiada com cunhais de basalto e telha. A porta fica virada a -y."""
    m = Model(name)
    m.box((0, 0, 0.0), (width + 0.2, depth + 0.2, 0.9), "basalt")
    m.box((0, 0, 0.4 + wall / 2), (width, depth, wall), "lime")
    for x in (-width / 2, width / 2):
        for y in (-depth / 2, depth / 2):
            m.box((x, y, 0.4 + wall / 2), (0.3, 0.3, wall), "basalt")
    front = -depth / 2
    m.box((door, front - 0.04, 1.45), (1.05, 0.1, 2.1), "blue" if second else "green")
    for dx in (-0.62, 0.62):
        m.box((door + dx, front - 0.06, 1.45), (0.16, 0.14, 2.1), "basalt")
    m.box((door, front - 0.06, 2.58), (1.4, 0.14, 0.18), "basalt")
    m.box((door, front - 0.45, 0.32), (1.6, 0.8, 0.2), "basalt")
    for x in (-width / 2 + 1.2, width / 2 - 1.2):
        if abs(x - door) > 1.2:
            window(m, x, front, 1.75, 0.95, 1.05, -1)
        window(m, x, depth / 2, 1.75, 0.95, 1.05, 1)
        if second:
            window(m, x, front, 3.9, 0.85, 0.95, -1)
    for x in (-width / 2 - 0.02, width / 2 + 0.02):
        m.box((x, 0, 1.75), (0.08, 0.9, 1.0), "lamp_window")
        m.box((x, 0, 2.31), (0.12, 1.15, 0.12), "basalt")
    rise = depth * 0.34
    gable(m, (0, 0, 0.4 + wall), width, depth, rise, "tile", "lime")
    m.box((width / 2 - 1.1, 0.6, 0.4 + wall + rise), (0.6, 0.6, 1.5), "lime")
    m.box((width / 2 - 1.1, 0.6, 0.4 + wall + rise + 0.85), (0.8, 0.8, 0.14), "basalt")
    return m.object()


def chapel():
    m = Model("chapel")
    m.box((0, 0, 0.0), (7.2, 10.2, 1.0), "basalt")
    m.box((0, 0.6, 2.9), (6.6, 8.6, 5.0), "lime")
    for x in (-3.3, 3.3):
        for y in (-3.7, 4.9):
            m.box((x, y, 2.9), (0.36, 0.36, 5.0), "basalt")
    # O telhado segue y: desenha-se ao longo de x e roda-se no fim.
    roof = Model("chapel_roof")
    gable(roof, (0, 0, 0), 8.6, 6.6, 2.3, "tile", "lime")
    turned = roof.object()
    turned.rotation_euler.z = math.pi / 2
    turned.location = (0, 0.6, 5.4)
    # Fachada com porta em arco e óculo.
    m.box((0, -3.76, 1.9), (1.7, 0.14, 2.9), "wood")
    for x in (-1.0, 1.0):
        m.box((x, -3.78, 1.9), (0.28, 0.2, 2.9), "basalt")
    for k in range(9):
        a, b = math.pi * k / 9, math.pi * (k + 1) / 9
        m.beam((1.0 * math.cos(a), -3.79, 3.35 + 0.75 * math.sin(a)), (1.0 * math.cos(b), -3.79, 3.35 + 0.75 * math.sin(b)), 0.26, "basalt")
    m.revolve([(0.0, 0.0), (0.55, 0.0)], 14, "lamp_window", (0, -3.72, 5.3), smooth=False)
    for k in range(14):
        a, b = 2 * math.pi * k / 14, 2 * math.pi * (k + 1) / 14
        m.beam((0.6 * math.cos(a), -3.76, 5.3 + 0.6 * math.sin(a)), (0.6 * math.cos(b), -3.76, 5.3 + 0.6 * math.sin(b)), 0.14, "basalt")
    # Torre sineira encostada a nascente.
    m.box((4.4, -2.4, 4.6), (2.4, 2.4, 9.2), "lime")
    for x in (3.2, 5.6):
        for y in (-3.6, -1.2):
            m.box((x, y, 4.6), (0.3, 0.3, 9.2), "basalt")
    for z in (6.6, 9.2):
        m.box((4.4, -2.4, z), (2.8, 2.8, 0.26), "basalt")
    for y in (-3.62, -1.18):
        m.box((4.4, y, 7.9), (1.0, 0.06, 1.7), "dark")
    m.box((5.62, -2.4, 7.9), (0.06, 1.0, 1.7), "dark")
    m.revolve([(0.45, 7.6), (0.42, 8.1), (0.2, 8.45), (0.0, 8.5)], 10, "steel", (4.4, -2.4, 0))
    m.revolve([(1.75, 9.3), (1.2, 10.2), (0.35, 11.6), (0.0, 11.8)], 8, "tile", (4.4, -2.4, 0), smooth=False)
    m.beam((4.4, -2.4, 11.7), (4.4, -2.4, 12.8), 0.08, "steel", 6)
    m.beam((4.1, -2.4, 12.4), (4.7, -2.4, 12.4), 0.08, "steel", 6)
    made = m.object()
    turned.parent = made
    return [made, turned]


def lighthouse():
    """Torre de 17 m com galeria e lanterna. A luz rotativa é da cena."""
    m = Model("lighthouse")
    m.revolve([(3.4, -0.6), (3.3, 0.5), (2.9, 0.7)], 24, "basalt", smooth=False)
    m.revolve([(2.55, 0.7), (2.25, 6.0), (2.0, 10.0), (1.8, 14.0)], 24, "lime")
    for z, r in ((5.0, 2.33), (9.5, 2.06)):
        m.revolve([(r, z - 0.6), (r - 0.05, z + 0.6)], 24, "red")
    m.revolve([(1.8, 14.0), (2.6, 14.15), (2.6, 14.4), (1.6, 14.4)], 24, "basalt", smooth=False)
    for k in range(20):
        a, b = 2 * math.pi * k / 20, 2 * math.pi * (k + 1) / 20
        m.beam((2.5 * math.cos(a), 2.5 * math.sin(a), 14.4), (2.5 * math.cos(a), 2.5 * math.sin(a), 15.4), 0.07, "steel")
        m.beam((2.5 * math.cos(a), 2.5 * math.sin(a), 15.4), (2.5 * math.cos(b), 2.5 * math.sin(b), 15.4), 0.08, "steel")
    m.revolve([(1.45, 14.4), (1.45, 15.0)], 16, "red")
    m.revolve([(1.4, 15.0), (1.4, 16.5)], 16, "lamp", smooth=False)
    for k in range(8):
        a = 2 * math.pi * k / 8
        m.beam((1.45 * math.cos(a), 1.45 * math.sin(a), 15.0), (1.45 * math.cos(a), 1.45 * math.sin(a), 16.5), 0.09, "dark")
    m.revolve([(1.75, 16.5), (1.3, 17.0), (0.5, 17.5), (0.16, 17.6), (0.16, 17.9), (0.0, 18.0)], 16, "red")
    m.beam((0, 0, 17.9), (0, 0, 19.0), 0.07, "steel", 6)
    m.box((0, -2.56, 1.75), (1.0, 0.14, 2.0), "blue")
    m.box((0, -2.6, 2.85), (1.3, 0.16, 0.2), "basalt")
    for z, r in ((5.0, 2.33), (8.0, 2.14), (11.8, 1.91)):
        m.box((0, -r, z), (0.45, 0.16, 0.8), "lamp_window")
    return m.object()


def pier():
    """Cais de tábuas sobre estacas, 50 m para -y desde a margem. A cota zero é o mar e o tabuado fica a 1,15 m."""
    m = Model("pier")
    rng = random.Random(31)
    y = 1.0
    while y > -50.0:
        m.box((rng.uniform(-0.04, 0.04), y - 0.14, 1.10 + rng.uniform(-0.006, 0.006)), (3.3, 0.26, 0.09), "plank")
        y -= 0.3
    for x in (-1.35, 1.35):
        m.box((x, -24.5, 0.94), (0.22, 51.0, 0.22), "wood")
    for k in range(17):
        y = -1.0 - k * 3.05
        for x in (-1.45, 1.45):
            m.beam((x, y, -7.0), (x, y, 1.0), 0.34, "wood", 8)
        m.beam((-1.45, y, 0.75), (1.45, y, 0.75), 0.2, "wood")
        m.beam((-1.45, y, -0.4), (1.45, y, 0.7), 0.12, "wood")
        if k % 3 == 2:
            for x in (-1.62, 1.62):
                m.beam((x, y, 0.2), (x, y, 1.62), 0.3, "wood", 8)
                m.revolve([(0.17, 1.62), (0.0, 1.74)], 8, "steel", (x, y, 0))
        if k % 5 == 1:
            m.beam((-1.5, y, 1.1), (-1.5, y, 4.1), 0.11, "steel", 8)
            m.box((-1.35, y, 4.1), (0.34, 0.34, 0.14), "dark")
            m.box((-1.35, y, 3.93), (0.2, 0.2, 0.22), "lamp")
    # Cabeça do cais, com escada e defensas.
    m.box((0, -49.6, 1.08), (7.0, 3.4, 0.14), "plank")
    for x in (-3.3, 3.3):
        for y in (-48.2, -51.0):
            m.beam((x, y, -7.0), (x, y, 1.5), 0.36, "wood", 8)
    for x in (-2.0, 0.0, 2.0):
        m.revolve([(0.22, -0.2), (0.34, 0.1), (0.34, 0.6), (0.22, 0.9)], 10, "dark", (x, -51.5, 0))
    for x in (2.3, 2.9):
        m.beam((x, -51.42, -0.8), (x, -51.42, 1.9), 0.08, "steel", 6)
    for k in range(8):
        m.beam((2.3, -51.42, -0.6 + 0.3 * k), (2.9, -51.42, -0.6 + 0.3 * k), 0.06, "steel", 6)
    return m.object()


def buoy(name, color):
    """Boia de sinalização com a linha de água na origem."""
    m = Model(name)
    m.revolve([(0.0, -0.7), (0.55, -0.45), (0.85, 0.0), (0.82, 0.35), (0.45, 0.55)], 18, color)
    m.revolve([(0.86, -0.02), (0.90, 0.06), (0.83, 0.14)], 18, "dark")
    for k in range(3):
        a = 2 * math.pi * k / 3
        m.beam((0.4 * math.cos(a), 0.4 * math.sin(a), 0.5), (0.16 * math.cos(a), 0.16 * math.sin(a), 2.0), 0.07, "steel")
    m.revolve([(0.34, 0.95), (0.27, 1.5)], 14, color)
    m.revolve([(0.2, 2.0), (0.22, 2.06), (0.09, 2.1)], 12, "dark")
    m.revolve([(0.11, 2.1), (0.11, 2.3), (0.0, 2.38)], 12, "lamp")
    return m.object()


def dinghy():
    """Bote de madeira varado na praia."""
    m = Model("dinghy")
    ribs = [(-1.9, 0.02, 0.62), (-1.4, 0.55, 0.55), (-0.5, 0.78, 0.5), (0.5, 0.80, 0.5), (1.4, 0.66, 0.55), (1.8, 0.5, 0.6)]
    ring = lambda y, w, top, lift: [(-w, y, top), (-0.82 * w, y, 0.18 + lift), (0.0, y, lift), (0.82 * w, y, 0.18 + lift), (w, y, top)]
    for (y0, w0, t0), (y1, w1, t1) in zip(ribs, ribs[1:]):
        a, b = ring(y0, w0, t0, 0.0), ring(y1, w1, t1, 0.0)
        c, d = ring(y0, max(w0 - 0.07, 0.0), t0, 0.08), ring(y1, max(w1 - 0.07, 0.0), t1, 0.08)
        for k in range(4):
            m.face([a[k], a[k + 1], b[k + 1], b[k]], "blue" if k in (0, 3) else "lime")
            m.face([c[k], d[k], d[k + 1], c[k + 1]], "plank")
        for k in (0, 4):
            m.beam(a[k], b[k], 0.10, "red")
    m.face(ring(1.8, 0.5, 0.6, 0.0), "blue")
    for y, w in ((-0.6, 0.72), (0.7, 0.72)):
        m.box((0, y, 0.36), (1.5 * w, 0.22, 0.06), "plank")
    return m.object()


def export(path, objects):
    for item in bpy.data.objects:
        item.select_set(item in objects)
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True, export_apply=True)


def report(items):
    for item in items:
        item.data.calc_loop_triangles()
        print("TRI", item.name, len(item.data.loop_triangles))


def clear():
    for item in list(bpy.data.objects):
        bpy.data.objects.remove(item)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[sys.argv.index("--") + 2:] or ["launch", "scrub", "ilhas"]
    if "launch" in wanted:
        export(OUT / "launch.glb", [hangar(), sphere(), tank(), tower(), mast()])
        clear()
    if "scrub" in wanted:
        plants = [tuft()]
        for k in range(3):
            plants.append(bush(f"bush{k}", 40 + k, 520, 0.17))
            plants.append(bush(f"bush{k}_low", 40 + k, 90, 0.42))
        export(OUT / "scrub.glb", plants)
        report(plants)
        clear()
    if "ilhas" in wanted:
        village = [house("house0", 7.2, 5.4, 2.9, -0.4, False), house("house1", 6.4, 5.0, 4.6, 1.5, True),
                   house("house2", 8.0, 5.2, 2.8, 0.0, False), *chapel(), lighthouse(), pier(),
                   buoy("buoy_red", "red"), buoy("buoy_green", "green"), buoy("buoy_yellow", "yellow"), dinghy()]
        export(OUT / "ilhas.glb", village)
        report(village)


main()
