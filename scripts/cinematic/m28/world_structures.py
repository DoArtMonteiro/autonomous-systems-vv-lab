"""Modela a base costeira do M28 (launch.glb) e os matos (scrub.glb). Desenhos próprios, sem ativos externos.

Executar com o Blender:
  blender --factory-startup --background --python scripts/cinematic/m28/world_structures.py -- <pasta>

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


def export(path, objects):
    for item in bpy.data.objects:
        item.select_set(item in objects)
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", use_selection=True, export_apply=True)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    OUT.mkdir(parents=True, exist_ok=True)
    export(OUT / "launch.glb", [hangar(), sphere(), tank(), tower(), mast()])
    for item in list(bpy.data.objects):
        bpy.data.objects.remove(item)
    plants = [tuft()]
    for k in range(3):
        plants.append(bush(f"bush{k}", 40 + k, 520, 0.17))
        plants.append(bush(f"bush{k}_low", 40 + k, 90, 0.42))
    export(OUT / "scrub.glb", plants)
    for item in plants:
        item.data.calc_loop_triangles()
        print("TRI", item.name, len(item.data.loop_triangles))


main()
