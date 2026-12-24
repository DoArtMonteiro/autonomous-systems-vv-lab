"""Cinco veículos do M28 em GLB: três originais (lrv, dune, octo) e dois derivados de modelos NASA.

    blender --factory-startup --disable-autoexec --background --python-exit-code 1 \
        --python vehicles.py -- <pasta_repo> <pasta_nasa> [lrv dune octo lm ingenuity]

As fontes NASA são lidas de <pasta_nasa>/nasa/. Os derivados lm28.glb e ingenuity28.glb ficam em
<pasta_nasa>, fora do repositório.
Toda a geometria é escrita em eixos glTF: x = esquerda, y = cima, z = frente, em metros.
"""
import hashlib
import math
from pathlib import Path
import random
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector
import numpy as np

SOURCES = {"lm": "379101dfcee399267addf771709107c35e826b0b9e5233272f123e4c8a585c4e",
           "ingenuity": "9e5a5398ab335eae7d46335085301ce46fb7de052300b645debe8bac6d39f2b5"}
X, Y, Z = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))


def B(p):
    """Eixos glTF para eixos Blender (rotação própria, mantém a orientação das faces)."""
    return Vector((p[0], -p[2], p[1]))


# ---------------------------------------------------------------- materiais

def material(name, color, metal=0.0, rough=0.5, normal=None, strength=1.0, emit=None, double=False):
    found = bpy.data.materials.get(name)
    if found:
        return found
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.use_backface_culling = not double
    tree = m.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metal
    shader.inputs["Roughness"].default_value = rough
    if emit:
        shader.inputs["Emission Color"].default_value = (*emit, 1)
        shader.inputs["Emission Strength"].default_value = 1.0
    if normal:
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = normal
        bump = tree.nodes.new("ShaderNodeNormalMap")
        bump.inputs["Strength"].default_value = strength
        tree.links.new(tex.outputs["Color"], bump.inputs["Color"])
        tree.links.new(bump.outputs["Normal"], shader.inputs["Normal"])
    return m


def image(name, rgb):
    """Imagem de dados a partir de um array (linhas, colunas, 3) em [0, 1]."""
    h, w, _ = rgb.shape
    img = bpy.data.images.new(name, w, h, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    pixels = np.ones((h, w, 4), np.float32)
    pixels[..., :3] = rgb
    img.pixels.foreach_set(pixels.ravel())
    img.pack()
    return img


def encode_normal(nx, ny):
    n = np.stack([nx, ny, np.ones_like(nx)], axis=-1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    return n * 0.5 + 0.5


def crinkle_map(size=512, seed=7, tilt_scale=1.0):
    """Folha amarrotada: facetas planas inclinadas em duas escalas, repetível nos dois eixos."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size] / size
    nx = np.zeros((size, size))
    ny = np.zeros((size, size))
    for count, tilt in ((70, 0.30), (420, 0.17)):
        points = rng.random((count, 2))
        # Distorce as coordenadas para as arestas não serem retas.
        wx = xx + 0.012 * np.sin(2 * np.pi * (3 * yy + 0.3)) + 0.006 * np.sin(2 * np.pi * 9 * yy)
        wy = yy + 0.012 * np.sin(2 * np.pi * (4 * xx + 0.7)) + 0.006 * np.sin(2 * np.pi * 7 * xx)
        best = np.full((size, size), 9.0)
        cell = np.zeros((size, size), np.int32)
        for i, (px, py) in enumerate(points):
            dx = (wx - px + 0.5) % 1.0 - 0.5
            dy = (wy - py + 0.5) % 1.0 - 0.5
            d = dx * dx + 0.55 * dy * dy
            nearer = d < best
            best[nearer] = d[nearer]
            cell[nearer] = i
        slopes = rng.normal(0.0, tilt * tilt_scale, (count, 2))
        nx += slopes[cell, 0]
        ny += slopes[cell, 1]
    return image("crinkle", encode_normal(nx, ny).astype(np.float32))


def panel_map(size=512):
    """Juntas de painéis e rebites: um ladrilho de 2 x 2 painéis."""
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
    rng = np.random.default_rng(3)
    height += rng.normal(0, 0.03, height.shape)
    nx = -(np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.45
    ny = -(np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.45
    return image("panels", encode_normal(nx, ny).astype(np.float32))


# ---------------------------------------------------------------- geometria

class Part:
    """Acumula sólidos fechados de um nó, cada face com o seu material."""

    def __init__(self):
        self.verts, self.faces, self.mats = [], [], []

    def add(self, verts, faces, mat, orient=True, matrix=None):
        verts = [Vector(v) for v in verts]
        if orient:
            # Volume com sinal: um sólido virado do avesso é invertido.
            origin = sum(verts, Vector()) / len(verts)
            volume = 0.0
            for f in faces:
                a = verts[f[0]] - origin
                for i in range(1, len(f) - 1):
                    volume += a.dot((verts[f[i]] - origin).cross(verts[f[i + 1]] - origin))
            if volume < 0:
                faces = [f[::-1] for f in faces]
        if matrix is not None:
            verts = [matrix @ v for v in verts]
            if matrix.to_3x3().determinant() < 0:
                faces = [f[::-1] for f in faces]
        base = len(self.verts)
        self.verts += verts
        self.faces += [[base + i for i in f] for f in faces]
        self.mats += [mat] * len(faces)

    def merge(self, other, matrix=None):
        base = len(self.verts)
        flip = matrix is not None and matrix.to_3x3().determinant() < 0
        self.verts += [matrix @ v if matrix is not None else v.copy() for v in other.verts]
        self.faces += [[base + i for i in (f[::-1] if flip else f)] for f in other.faces]
        self.mats += other.mats

    def mirrored(self):
        out = Part()
        out.merge(self, Matrix.Scale(-1, 4, X))
        return out


def node(name, origin, part, sharp=38, mesh=None):
    """Cria o nó com o pivô em `origin`; `mesh` partilha os dados de outro nó."""
    origin = Vector(origin)
    if mesh is None:
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([B(v - origin) for v in part.verts], [], part.faces)
        slots = []
        for m in part.mats:
            if m not in slots:
                slots.append(m)
        for m in slots:
            mesh.materials.append(m)
        index = {m: i for i, m in enumerate(slots)}
        mesh.polygons.foreach_set("material_index", [index[m] for m in part.mats])
        mesh.polygons.foreach_set("use_smooth", [True] * len(part.faces))
        mesh.set_sharp_from_angle(angle=math.radians(sharp))
        mesh.update()
    item = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(item)
    item.location = B(origin)
    return item


def frame(at, forward, up=Y):
    """Matriz cujo eixo local z aponta em `forward`."""
    f = Vector(forward).normalized()
    u = Vector(up)
    if abs(f.dot(u.normalized())) > 0.999:
        u = Z if abs(f.z) < 0.9 else X
    r = u.cross(f).normalized()
    u = f.cross(r)
    m = Matrix((r, u, f)).transposed().to_4x4()
    m.translation = Vector(at)
    return m


def rot(axis, degrees):
    return Matrix.Rotation(math.radians(degrees), 4, axis)


def move(at):
    return Matrix.Translation(Vector(at))


def convex(part, points, faces, mat, matrix=None):
    """Sólido convexo centrado na origem local: cada face é virada para fora."""
    pts = [Vector(p) for p in points]
    centre = sum(pts, Vector()) / len(pts)
    out = []
    for f in faces:
        mid = sum((pts[i] for i in f), Vector()) / len(f)
        normal = (pts[f[1]] - pts[f[0]]).cross(pts[f[2]] - pts[f[0]])
        out.append(list(f) if normal.dot(mid - centre) > 0 else list(f)[::-1])
    part.add(pts, out, mat, orient=False, matrix=matrix)


def box(part, size, at, mat, bevel=0.006, turn=None):
    """Caixa com arestas chanfradas."""
    half = [s / 2 for s in size]
    k = min(bevel, min(half) * 0.8)
    pts, key = [], {}
    signs = (-1, 1)
    for sx in signs:
        for sy in signs:
            for sz in signs:
                s = (sx, sy, sz)
                for axis in range(3):
                    key[(s, axis)] = len(pts)
                    pts.append([s[i] * (half[i] - (0 if i == axis else k)) for i in range(3)])
    faces = []
    square = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    for axis in range(3):
        a, b = [i for i in range(3) if i != axis]
        for side in signs:
            face = []
            for u, v in square:
                s = [0, 0, 0]
                s[axis], s[a], s[b] = side, u, v
                face.append(key[(tuple(s), axis)])
            faces.append(face)
    if k > 0:
        for along in range(3):
            a, b = [i for i in range(3) if i != along]
            for u, v in square:
                ends = []
                for w in signs:
                    s = [0, 0, 0]
                    s[along], s[a], s[b] = w, u, v
                    ends.append(tuple(s))
                faces.append([key[(ends[0], a)], key[(ends[0], b)], key[(ends[1], b)], key[(ends[1], a)]])
        for sx in signs:
            for sy in signs:
                for sz in signs:
                    faces.append([key[((sx, sy, sz), i)] for i in range(3)])
    matrix = move(at) @ (turn if turn is not None else Matrix.Identity(4))
    convex(part, pts, faces, mat, matrix)


def loft(part, rings, mat, cap=True, closed=False, matrix=None):
    """Liga anéis com o mesmo número de pontos; `closed` une o último ao primeiro."""
    n = len(rings[0])
    verts = [v for ring in rings for v in ring]
    faces = []
    count = len(rings)
    for k in range(count if closed else count - 1):
        a, b = k * n, ((k + 1) % count) * n
        for i in range(n):
            j = (i + 1) % n
            faces.append([a + i, a + j, b + j, b + i])
    if cap and not closed:
        faces.append(list(range(n))[::-1])
        faces.append([(count - 1) * n + i for i in range(n)])
    part.add(verts, faces, mat, matrix=matrix)


def tube(part, a, b, radius, mat, sides=10, end=None, cap=True):
    a, b = Vector(a), Vector(b)
    if (b - a).length < 1e-5:
        return
    m = frame(a, b - a)
    r = m.to_3x3()
    rings = []
    for at, rad in ((a, radius), (b, radius if end is None else end)):
        rings.append([at + r @ Vector((math.cos(t) * rad, math.sin(t) * rad, 0))
                      for t in (2 * math.pi * (i + 0.5) / sides for i in range(sides))])
    loft(part, rings, mat, cap)


def fillet(points, radius, steps=4):
    """Arredonda os cantos de uma polilinha, como um tubo dobrado."""
    pts = [Vector(p) for p in points]
    out = [pts[0]]
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        u, v = (a - b), (c - b)
        cut = min(radius, u.length * 0.45, v.length * 0.45)
        p, q = b + u.normalized() * cut, b + v.normalized() * cut
        for i in range(steps + 1):
            t = i / steps
            out.append(p.lerp(b, t).lerp(b.lerp(q, t), t))
    out.append(pts[-1])
    return out


def sweep(part, points, radius, mat, sides=8, bend=0.0, closed=False, cap=True):
    """Tubo contínuo ao longo de uma polilinha, com cantos em meia esquadria."""
    pts = [Vector(p) for p in points]
    if bend and not closed:
        pts = fillet(pts, bend)
    n = len(pts)
    rings, side = [], None
    for i, p in enumerate(pts):
        before = p - pts[i - 1] if (i or closed) else None
        after = pts[(i + 1) % n] - p if (i < n - 1 or closed) else None
        d1 = (before or after).normalized()
        d2 = (after or before).normalized()
        tangent = (d1 + d2)
        tangent = tangent.normalized() if tangent.length > 1e-6 else d1
        if side is None:
            side = tangent.orthogonal().normalized()
        else:
            side = (side - tangent * side.dot(tangent))
            side = side.normalized() if side.length > 1e-6 else tangent.orthogonal().normalized()
        other = tangent.cross(side)
        miter = (d2 - d1)
        stretch = 1.0 / max(tangent.dot(d1), 0.5) - 1.0
        ring = []
        for k in range(sides):
            t = 2 * math.pi * (k + 0.5) / sides
            offset = (side * math.cos(t) + other * math.sin(t)) * radius
            if miter.length > 1e-6:
                m = miter.normalized()
                offset += m * offset.dot(m) * stretch
            ring.append(p + offset)
        rings.append(ring)
    loft(part, rings, mat, cap, closed)


def lathe(part, profile, mat, sides=32, matrix=None, phase=0.5):
    """Perfil [(raio, altura)] rodado em torno do eixo y local."""
    closed = len(profile) > 2 and profile[0] == profile[-1]
    if closed:
        profile = profile[:-1]
    verts, rings = [], []
    for r, h in profile:
        if r < 1e-5:
            rings.append([len(verts)])
            verts.append(Vector((0, h, 0)))
        else:
            rings.append(list(range(len(verts), len(verts) + sides)))
            verts += [Vector((r * math.sin(a), h, r * math.cos(a)))
                      for a in (2 * math.pi * (i + phase) / sides for i in range(sides))]
    faces = []
    for k in range(len(rings) if closed else len(rings) - 1):
        low, high = rings[k], rings[(k + 1) % len(rings)]
        for i in range(sides):
            j = (i + 1) % sides
            face = list(dict.fromkeys([low[i % len(low)], low[j % len(low)], high[j % len(high)], high[i % len(high)]]))
            if len(face) > 2:
                faces.append(face)
    part.add(verts, faces, mat, matrix=matrix)


def disc(part, at, axis, radius, width, mat, sides=24, bevel=0.01):
    """Cilindro curto com arestas quebradas, centrado em `at`, segundo `axis`."""
    w, k = width / 2, min(bevel, width / 4, radius / 4)
    m = frame(at, axis) @ Matrix.Rotation(math.pi / 2, 4, "X")
    lathe(part, [(0, -w), (radius - k, -w), (radius, -w + k), (radius, w - k), (radius - k, w), (0, w)], mat, sides, m)


def ring(part, at, axis, radius, thick, mat, sides=32, minor=8):
    """Toro."""
    m = frame(at, axis) @ Matrix.Rotation(math.pi / 2, 4, "X")
    profile = [(radius + thick * math.cos(t), thick * math.sin(t)) for t in (2 * math.pi * i / minor for i in range(minor))]
    lathe(part, profile + profile[:1], mat, sides, m)


def panel(part, corners, thick, mat):
    """Placa fina a partir de um contorno plano convexo ou pouco côncavo."""
    pts = [Vector(p) for p in corners]
    normal = Vector()
    for i, p in enumerate(pts):
        q = pts[(i + 1) % len(pts)]
        normal += p.cross(q)
    normal.normalize()
    loft(part, [[p - normal * thick / 2 for p in pts], [p + normal * thick / 2 for p in pts]], mat)


def strap(part, size, at, bevel, axis, offset, width, mat):
    """Cinta em volta de uma caixa chanfrada: `axis` é a normal do plano da cinta."""
    a, b = [i for i in range(3) if i != axis]
    ha, hb = size[a] / 2 + 0.005, size[b] / 2 + 0.005
    k = min(bevel, ha * 0.8, hb * 0.8)
    outline = ((ha, -hb + k), (ha, hb - k), (ha - k, hb), (-ha + k, hb), (-ha, hb - k), (-ha, -hb + k),
               (-ha + k, -hb), (ha - k, -hb))
    rings = []
    for d in (offset - width / 2, offset + width / 2):
        ring_ = []
        for u, v in outline:
            p = [0.0, 0.0, 0.0]
            p[a], p[b], p[axis] = u, v, d
            ring_.append(Vector(at) + Vector(p))
        rings.append(ring_)
    loft(part, rings, mat)


def coil(part, a, b, radius, wire, turns, mat, sides=6, per=10):
    a, b = Vector(a), Vector(b)
    m = frame(a, b - a)
    length = (b - a).length
    n = int(turns * per)
    path = [m @ Vector((radius * math.cos(2 * math.pi * i / per), radius * math.sin(2 * math.pi * i / per), length * i / n))
            for i in range(n + 1)]
    sweep(part, path, wire, mat, sides)


def arc_band(part, centre, r0, r1, x0, x1, a0, a1, mat, steps=16, lip=0.0):
    """Guarda-lamas: faixa em arco em torno do eixo x. Ângulo 0 aponta para a frente, 90 para cima."""
    c = Vector(centre)
    rings = []
    for i in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * i / steps)
        d = Vector((0, math.sin(a), math.cos(a)))
        section = [(x0, r0 - lip), (x0, r1 - lip), (x0 + 0.02, r1), (x1 - 0.02, r1), (x1, r1 - lip), (x1, r0 - lip),
                   (x1 - 0.02, r0), (x0 + 0.02, r0)]
        rings.append([c + X * x + d * r for x, r in section])
    loft(part, rings, mat)


# ---------------------------------------------------------------- exportação e relatório

def export(path, tangents=False):
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", export_yup=True, export_animations=False,
                              export_draco_mesh_compression_enable=False, export_tangents=tangents,
                              export_apply=False)


def report(path):
    """Reimporta o GLB e mede o que lá está."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(path))
    bpy.context.view_layer.update()
    total, lines = 0, []
    low, high = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in sorted(bpy.context.scene.objects, key=lambda o: o.name):
        t = o.matrix_world.translation
        at = (round(t.x, 4), round(t.z, 4), round(-t.y, 4))
        count, extent = 0, ""
        if o.type == "MESH":
            o.data.calc_loop_triangles()
            count = len(o.data.loop_triangles)
            pts = [o.matrix_world @ v.co for v in o.data.vertices]
            pts = [Vector((p.x, p.z, -p.y)) for p in pts]
            a = Vector([min(p[i] for p in pts) for i in range(3)])
            b = Vector([max(p[i] for p in pts) for i in range(3)])
            low = Vector(map(min, low, a))
            high = Vector(map(max, high, b))
            extent = " min=%s max=%s" % (tuple(round(v, 3) for v in a), tuple(round(v, 3) for v in b))
        total += count
        skew = max(abs(v) for v in o.matrix_world.to_euler()) + max(abs(v - 1) for v in o.matrix_world.to_scale())
        lines.append("  node %-12s origin=%s tris=%d%s%s" % (o.name, at, count, extent,
                                                            " TRANSFORM!" if skew > 1e-3 else ""))
    data = Path(path).read_bytes()
    print("MODEL %s bytes=%d tris=%d sha256=%s" % (path.name, len(data), total, hashlib.sha256(data).hexdigest()))
    print("  bbox min=%s max=%s" % (tuple(round(v, 3) for v in low), tuple(round(v, 3) for v in high)))
    print("\n".join(lines))


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


# ---------------------------------------------------------------- derivados NASA

def load_source(folder, name):
    path = folder / "nasa" / (name + ".glb")
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCES[name]:
        raise SystemExit("Modelo de origem inesperado: " + name)
    reset()
    bpy.ops.import_scene.gltf(filepath=str(path))
    bpy.context.view_layer.update()
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    for o in meshes:
        world = o.matrix_world.copy()
        o.parent = None
        o.data = o.data.copy()
        o.data.transform(world)
        o.matrix_world = Matrix.Identity(4)
    for o in list(bpy.context.scene.objects):
        if o.type != "MESH":
            bpy.data.objects.remove(o)
    return {o.name: o for o in meshes}


def joined(name, origin, objects):
    """Une os objetos num nó com pivô em `origin` (coordenadas Blender)."""
    bpy.ops.object.select_all(action="DESELECT")
    for o in objects:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    if len(objects) > 1:
        bpy.ops.object.join()
    item = objects[0]
    item.name = name
    item.data.name = name
    item.data.transform(Matrix.Translation(-Vector(origin)))
    item.location = origin
    return item


def ingenuity(repo, out):
    parts = load_source(out, "ingenuity")
    hubs = [v.co for n in ("parts_01", "parts_02") for v in parts[n].data.vertices]
    axis = Vector(((min(p.x for p in hubs) + max(p.x for p in hubs)) / 2,
                   (min(p.y for p in hubs) + max(p.y for p in hubs)) / 2, 0))
    for o in parts.values():
        o.data.transform(Matrix.Translation(-axis))
    legs = [parts["leg_0%d" % i] for i in range(1, 5)]
    tips = []
    for leg in legs:
        low = min(v.co.z for v in leg.data.vertices)
        near = [v.co for v in leg.data.vertices if v.co.z < low + 0.003]
        tip = sum(near, Vector()) / len(near)
        tips.append(Vector((tip.x, tip.y, low)))
    spread = sum(abs(t.x) + abs(t.y) for t in tips) / 8
    ground = sum(t.z for t in tips) / 4
    for leg, tip in zip(legs, tips):
        # Correção linear: nula na junta, total no pé.
        goal = Vector((math.copysign(spread, tip.x), math.copysign(spread, tip.y), ground))
        top = max(v.co.z for v in leg.data.vertices)
        for v in leg.data.vertices:
            v.co += (goal - tip) * min(1.0, (top - v.co.z) / (top - tip.z))
    # A frente da origem é +x (câmaras); passa a -y, ou seja, +z em glTF.
    turn = Matrix.Rotation(-math.pi / 2, 4, "Z")
    for o in parts.values():
        o.data.transform(Matrix.Translation((0, 0, -(ground + 0.13))) @ turn)
    rotors = []
    for name, source, hub in (("Rotor_0", "rotors_01", "parts_01"), ("Rotor_1", "rotors_02", "parts_02")):
        zs = [v.co.z for v in parts[source].data.vertices]
        rotors.append((name, parts.pop(source), (min(zs) + max(zs)) / 2))
    made = [joined(name, Vector((0, 0, z)), [o]) for name, o, z in rotors]
    joined("Body", Vector(), list(parts.values()))
    radius = max(math.hypot(v.co.x, v.co.y) for o in made for v in o.data.vertices)
    print("INGENUITY foot_radius=%.4f foot_xz=%.4f drop=0.13 rotor_diameter=%.4f rotor_heights=%s"
          % (spread * math.sqrt(2), spread, 2 * radius, [round(o.location.z, 4) for o in made]))
    export(out / "ingenuity28.glb")
    return out / "ingenuity28.glb"


def box_uv(item, tile, only=None, snap=False):
    """UV por projeção na face dominante, em metros.

    Com `snap`, as faces verticais projetam segundo o azimute arredondado a 45 graus (casco do LM).
    """
    mesh = item.data
    layer = mesh.uv_layers.active or mesh.uv_layers.new(name="UVMap")
    for polygon in mesh.polygons:
        if only is not None and polygon.material_index not in only:
            continue
        n = polygon.normal
        if not snap:
            a, b = [(1, 2), (0, 2), (0, 1)][max(range(3), key=lambda i: abs(n[i]))]
            u_axis, v_axis = Vector([i == a for i in range(3)]), Vector([i == b for i in range(3)])
        elif abs(n.z) < 0.9:
            turn = round(math.atan2(n.y, n.x) / (math.pi / 4)) * math.pi / 4
            u_axis, v_axis = Vector((-math.sin(turn), math.cos(turn), 0)), Vector((0, 0, 1))
        else:
            c = math.sqrt(0.5)
            u_axis, v_axis = Vector((c, -c, 0)), Vector((c, c, 0))
        for loop in polygon.loop_indices:
            co = mesh.vertices[mesh.loops[loop].vertex_index].co + item.location
            layer.data[loop].uv = (co.dot(u_axis) / tile, co.dot(v_axis) / tile)


def paint(item, pick):
    """Substitui os materiais face a face: pick(nome_antigo, face) -> material novo."""
    mesh = item.data
    old = [m.name for m in mesh.materials]
    chosen = [pick(old[p.material_index], p) for p in mesh.polygons]
    mesh.materials.clear()
    slots = []
    for m in chosen:
        if m not in slots:
            slots.append(m)
            mesh.materials.append(m)
    for p, m in zip(mesh.polygons, chosen):
        p.material_index = slots.index(m)


def outward(item):
    """Vira para fora as peças fechadas que a origem traz do avesso."""
    bm = bmesh.new()
    bm.from_mesh(item.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    seen, wrong = set(), []
    for first in bm.faces:
        if first in seen:
            continue
        seen.add(first)
        stack, island, closed = [first], [], True
        while stack:
            face = stack.pop()
            island.append(face)
            for edge in face.edges:
                closed = closed and len(edge.link_faces) == 2
                for other in edge.link_faces:
                    if other not in seen:
                        seen.add(other)
                        stack.append(other)
        if not closed:
            continue
        base = island[0].verts[0].co.copy()
        volume = 0.0
        for face in island:
            v = [w.co - base for w in face.verts]
            volume += sum(v[0].dot(v[i].cross(v[i + 1])) for i in range(1, len(v) - 1))
        if volume < 0:
            wrong += island
    if wrong:
        bmesh.ops.reverse_faces(bm, faces=wrong)
        bm.to_mesh(item.data)
        if "custom_normal" in item.data.attributes:
            item.data.attributes.remove(item.data.attributes["custom_normal"])
        item.data.set_sharp_from_angle(angle=math.radians(35))
    bm.free()


def facet(item, width=0.012, angle=24):
    """Cascos facetados: funde vértices, quebra as arestas e dá-lhes um chanfro que apanha a luz."""
    bm = bmesh.new()
    bm.from_mesh(item.data)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=1e-4)
    bm.normal_update()
    # Cada face plana fica inteira, para a tinta não seguir os triângulos da origem.
    bmesh.ops.dissolve_limit(bm, angle_limit=math.radians(2), verts=bm.verts, edges=bm.edges, delimit=set())
    bm.normal_update()
    sharp = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > math.radians(angle)]
    bmesh.ops.bevel(bm, geom=sharp, offset=width, segments=1, affect="EDGES", clamp_overlap=True, profile=0.5)
    bm.normal_update()
    bm.to_mesh(item.data)
    bm.free()
    bpy.context.view_layer.objects.active = item
    if "custom_normal" in item.data.attributes:
        item.data.attributes.remove(item.data.attributes["custom_normal"])
    item.data.polygons.foreach_set("use_smooth", [True] * len(item.data.polygons))
    item.data.set_sharp_from_angle(angle=math.radians(angle))


def foil_panels(mats, rng, top_mat):
    """Andar de descida octogonal: mantas térmicas almofadadas e amarrotadas, em vez do prisma liso."""
    gold, amber, black, deck = mats
    part = Part()
    apothem, z0, z1 = 1.500, 1.067, 2.423
    half = apothem * math.tan(math.pi / 8)
    for k in range(8):
        a = k * math.pi / 4
        out = Vector((math.cos(a), math.sin(a), 0))
        side = Vector((-math.sin(a), math.cos(a), 0))
        cuts_u = [-half, -half * 0.36, half * 0.36, half] if k % 2 == 0 else [-half, 0.0, half]
        cuts_z = [z0, z0 + 0.52, z0 + 0.98, z1]
        for i in range(len(cuts_u) - 1):
            for j in range(len(cuts_z) - 1):
                if k % 2 == 0:
                    mat = amber if (i + j) % 3 == 2 else gold
                else:
                    mat = black if (j == 2 or (k in (1, 5) and i == 0)) else (amber if j == 0 else gold)
                u0, u1, w0, w1 = cuts_u[i] + 0.006, cuts_u[i + 1] - 0.006, cuts_z[j] + 0.006, cuts_z[j + 1] - 0.006
                nu, nw = 9, 8
                rows = []
                for r in range(nw + 1):
                    t = r / nw
                    row = []
                    for c in range(nu + 1):
                        s = c / nu
                        edge = c in (0, nu) or r in (0, nw)
                        bulge = -0.014 if edge else 0.012 * math.sin(math.pi * s) * math.sin(math.pi * t) + rng.uniform(-0.011, 0.006)
                        row.append(out * (apothem + bulge) + side * (u0 + (u1 - u0) * s) + Vector((0, 0, w0 + (w1 - w0) * t)))
                    rows.append(row)
                verts = [v for row in rows for v in row]
                faces = []
                for r in range(nw):
                    for c in range(nu):
                        p = r * (nu + 1) + c
                        faces.append([p, p + 1, p + nu + 2, p + nu + 1])
                part.add(verts, faces, mat, orient=False)
    # Núcleo escuro por dentro das mantas e coberta superior.
    core = [Vector((math.cos(t), math.sin(t), 0)) * (apothem - 0.028) / math.cos(math.pi / 8)
            for t in (math.pi / 8 + k * math.pi / 4 for k in range(8))]
    loft(part, [[p + Vector((0, 0, z0 + 0.004)) for p in core], [p + Vector((0, 0, z1 - 0.004)) for p in core]], deck)
    top = [Vector((p.x, p.y, 0)) * 1.012 for p in core]
    loft(part, [[p + Vector((0, 0, z1 - 0.02)) for p in top], [p + Vector((0, 0, z1 + 0.004)) for p in top]], top_mat)
    return part


def raw_object(name, part, sharp=30):
    """Objeto a partir de uma Part já escrita em coordenadas Blender."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(part.verts, [], part.faces)
    slots = []
    for m in part.mats:
        if m not in slots:
            slots.append(m)
            mesh.materials.append(m)
    mesh.polygons.foreach_set("material_index", [slots.index(m) for m in part.mats])
    mesh.polygons.foreach_set("use_smooth", [True] * len(part.faces))
    mesh.set_sharp_from_angle(angle=math.radians(sharp))
    item = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(item)
    return item


LM_RAKE = 0.457  # avanço radial da escora principal por metro de altura (usado também no Godot)


def strip_ladder(leg, reach):
    """Tira a escada (ilhas afastadas do eixo) para a parte fixa, acima do curso do prato."""
    bm = bmesh.new()
    bm.from_mesh(leg.data)
    seen, apart = set(), []
    for first in bm.verts:
        if first in seen:
            continue
        island, stack = [first], [first]
        seen.add(first)
        while stack:
            for edge in stack.pop().link_edges:
                for v in edge.verts:
                    if v not in seen:
                        seen.add(v)
                        stack.append(v)
                        island.append(v)
        if max(v.co.z for v in island) + leg.location.z > -0.15 and max(reach(v.co).length for v in island) > 0.2:
            apart += island
    if not apart:
        bm.free()
        return []
    indices = {v.index for v in apart}
    ladder = leg.copy()
    ladder.data = leg.data.copy()
    bpy.context.collection.objects.link(ladder)
    bmesh.ops.delete(bm, geom=apart, context="VERTS")
    bm.to_mesh(leg.data)
    bm.free()
    bm = bmesh.new()
    bm.from_mesh(ladder.data)
    bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.index not in indices], context="VERTS")
    # O último degrau fica a 0,56 m: o prato no curso máximo não lhe chega.
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(0, 0, 0.555 - leg.location.z),
                           plane_no=(0, 0, 1), clear_inner=True)
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary])
    bm.to_mesh(ladder.data)
    bm.free()
    return [ladder]


def telescope(leg, q, metal, black):
    """Parte a escora principal: `leg` fica só com a haste e o prato; devolve a parte fixa."""
    sx, sy = [(1, 1), (-1, 1), (-1, -1), (1, -1)][q]
    radial = Vector((sx, sy, 0)).normalized()
    axis = (Vector((0, 0, 1)) - radial * LM_RAKE).normalized()
    through = radial * 3.875 + Vector((0, 0, 0.41)) - leg.location  # ponto do eixo (coordenadas do nó)
    mouth = through + axis * ((0.56 - 0.41) / axis.z)
    reach = lambda p: (p - mouth) - axis * (p - mouth).dot(axis)
    ladder = strip_ladder(leg, reach)
    bm = bmesh.new()
    bm.from_mesh(leg.data)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=mouth, plane_no=axis)
    bm.to_mesh(leg.data)
    bm.free()
    fixed = leg.copy()
    fixed.data = leg.data.copy()
    bpy.context.collection.objects.link(fixed)
    # Haste: abaixo da boca e junto ao eixo (ou o prato); o resto, como a escada, fica fixo.
    piston = lambda c: (c - mouth).dot(axis) < 0 and (c.z + leg.location.z < -0.2 or reach(c).length < 0.3)
    for item, below in ((leg, True), (fixed, False)):
        bm = bmesh.new()
        bm.from_mesh(item.data)
        bmesh.ops.delete(bm, context="FACES",
                         geom=[f for f in bm.faces if piston(f.calc_center_median()) != below])
        bm.to_mesh(item.data)
        bm.free()
    wide = max(reach(v.co).length for v in leg.data.vertices
               if abs((v.co - mouth).dot(axis)) < 0.01 and reach(v.co).length < 0.3)
    for v in leg.data.vertices:
        if v.co.z + leg.location.z > -0.2 and reach(v.co).length < 0.3:
            v.co -= reach(v.co) * 0.24
    if metal.name not in [m.name for m in leg.data.materials]:
        leg.data.materials.append(metal)
    slot = [m.name for m in leg.data.materials].index(metal.name)
    for polygon in leg.data.polygons:
        if polygon.center.z + leg.location.z > -0.2:
            polygon.material_index = slot
    rod = Part()
    top = mouth + leg.location
    tube(rod, top - axis * 0.05, top + axis * 0.95, wide * 0.7, metal, 16)
    inner = raw_object("rod", rod)
    bpy.ops.object.select_all(action="DESELECT")
    leg.select_set(True)
    inner.select_set(True)
    bpy.context.view_layer.objects.active = leg
    bpy.ops.object.join()
    # Boca do cilindro: coroa escura entre a haste e a manga, e aro metálico.
    lip = Part()
    at = mouth + leg.location
    disc(lip, at + axis * 0.02, axis, wide, 0.04, black, 24, 0.006)
    ring(lip, at + axis * 0.02, axis, wide, 0.022, metal, 24, 8)
    return [fixed, raw_object("mouth_%d" % q, lip), *ladder]


def lm(repo, out):
    parts = load_source(out, "lm")
    rng = random.Random(11)
    crinkle, seams = crinkle_map(tilt_scale=0.65), panel_map()
    gold = material("foil_gold", (0.86, 0.56, 0.17), 1.0, 0.30, crinkle, 0.9, double=True)
    amber = material("foil_amber", (0.68, 0.40, 0.09), 1.0, 0.30, crinkle, 0.8, double=True)
    black = material("foil_black", (0.028, 0.028, 0.032), 0.55, 0.36, crinkle, 1.0, double=True)
    alu = material("ascent_alu", (0.50, 0.52, 0.55), 0.75, 0.42, seams, 0.8, double=True)
    grey = material("ascent_grey", (0.22, 0.23, 0.25), 0.55, 0.48, seams, 0.8, double=True)
    dark = material("ascent_black", (0.030, 0.031, 0.036), 0.35, 0.40, seams, 0.7, double=True)
    metal = material("strut_metal", (0.66, 0.67, 0.69), 0.9, 0.34, double=True)
    matte = material("matte_black", (0.022, 0.022, 0.024), 0.2, 0.55, double=True)
    nozzle = material("nozzle", (0.17, 0.135, 0.12), 0.9, 0.36)
    glass = material("window_glass", (0.012, 0.018, 0.028), 0.4, 0.05)

    # "group31 16" duplica "group31 15" face a face e causava z-fighting.
    for name in ("group31 16", "pCylinder1", "group13 pC"):
        bpy.data.objects.remove(parts.pop(name))

    plain = {"blinn1SG.002": gold, "blinn9SG.001": amber, "blinn4SG.002": metal, "blinn6SG.001": matte,
             "blinn3SG.001": alu, "blinn2SG.002": grey, "initialShadingGr.001": alu, "blinn10SG.001": metal,
             "blinn7SG.002": metal}
    hull = ("polySurfac", "pCube2", "pCylinde9", "pCylinde10")
    crafted = [o for n, o in parts.items() if n in hull]
    for name, o in parts.items():
        if name in hull or name.startswith("pPlane") or name == "group13 pC":
            continue
        if name.startswith("group13") and name != "group13 p2":
            paint(o, lambda old, p: nozzle)  # propulsores de atitude
        else:
            paint(o, lambda old, p: plain.get(old, metal))
    for o in crafted:
        facet(o)
    front = {"polySurfac"}
    for o in crafted:
        def pick(old, p, name=o.name):
            n, c = p.normal, p.center
            if name.startswith("pCylinde"):
                return grey
            if name == "pCube2":
                return dark if n.z > 0.6 else (grey if n.z < -0.3 else alu)
            if n.z < -0.7:
                return matte
            if name in front and n.y < -0.55 and c.z > 3.45:
                return dark
            if name in front and c.z > 4.55:
                return grey
            if abs(n.x) > 0.9 and c.z > 3.0:
                return dark if c.y > 0.05 else alu
            if n.y > 0.9:
                return grey if c.z > 3.9 else alu
            return alu if (int(c.x * 2.3 + 9) + int(c.z * 1.7)) % 3 else grey
        paint(o, pick)

    # Janelas triangulares inclinadas, com aro escuro.
    windows = Part()
    left = [Vector((-0.31, -1.51, 4.32)), Vector((-0.84, -1.03, 3.94)), Vector((-0.17, -1.51, 4.04))]
    for tri in (left, [Vector((0.07 - v.x, v.y, v.z)) for v in left]):
        centre = sum(tri, Vector()) / 3
        normal = (tri[1] - tri[0]).cross(tri[2] - tri[0]).normalized()
        if normal.y > 0:
            normal = -normal
        for shrink, lift, mat in ((0.86, 0.022, matte), (0.68, 0.034, glass)):
            pts = [centre + (v - centre) * shrink for v in tri]
            panel(windows, [p + normal * (lift - 0.012) for p in pts], 0.024, mat)
    crafted.append(raw_object("windows", windows))
    # Baía de equipamento à ré (face plana em y = 1,42 na origem): radiadores, caixas e reforços.
    aft = Part()
    for x in (-0.46, 0.46):
        box(aft, (0.66, 0.022, 0.46), (x, 1.432, 3.86), dark, 0.008)
        for i in range(8):
            box(aft, (0.60, 0.012, 0.012), (x, 1.447, 3.68 + 0.052 * i), grey, 0.003)
    for x, z, w, h, mat in ((-0.52, 3.28, 0.44, 0.40, grey), (0.02, 3.24, 0.40, 0.30, amber), (0.54, 3.30, 0.46, 0.44, grey),
                            (0.02, 3.56, 0.30, 0.18, matte)):
        box(aft, (w, 0.085, h), (x, 1.45, z), mat, 0.022)
    for x in (-0.84, -0.22, 0.24, 0.84):
        tube(aft, (x, 1.438, 3.02), (x, 1.438, 4.16), 0.011, metal, 8)
    for z in (3.02, 4.16):
        tube(aft, (-0.84, 1.438, z), (0.84, 1.438, z), 0.011, metal, 8)
    crafted.append(raw_object("aft", aft))

    # Tubeira de descida oca, com saída em z = 0,407 (unidades da origem).
    bell = Part()
    outer = [(0.205 + (0.497 - 0.205) * math.sin(t * math.pi / 2) ** 0.85, 1.00 - (1.00 - 0.407) * t)
             for t in (i / 18 for i in range(19))]
    inner = [(r - 0.022, z) for r, z in reversed(outer)]
    profile = [(0.0, 1.075), (0.26, 1.075), (0.24, 1.02), *outer, *inner, (0.0, 0.975)]
    upright = Matrix.Rotation(math.pi / 2, 4, "X")  # o eixo y da revolução passa a z
    lathe(bell, [(r, h) for r, h in profile], nozzle, 48, upright)
    for t in (0.3, 0.55, 0.8, 0.985):
        r, z = outer[int(round(t * 18))]
        ring(bell, (0, 0, z), (0, 0, 1), r + 0.002, 0.008, metal, 48, 6)
    deck_grey = material("deck_grey", (0.07, 0.07, 0.075), 0.4, 0.5, double=True)
    deck_top = material("foil_deck", (0.022, 0.022, 0.026), 0.4, 0.46, crinkle, 0.3, double=True)
    stage = raw_object("descent", foil_panels((gold, amber, black, deck_grey), rng, deck_top))
    crafted += [stage, raw_object("bell", bell)]
    for o in crafted:
        parts[o.name] = o
    for name in ("pPlane1", "pPlane2"):
        o = parts[name]
        for v in o.data.vertices:
            flat = Vector((v.co.x, v.co.y, 0)).normalized()
            v.co += flat * 0.022

    # Pernas: cada ilha do conjunto "group31" vai para o quadrante pelo azimute.
    legs = [[] for _ in range(4)]
    moving = ["group31 %s" % k for k in ("10", "11", "12", "13", "14", "15", "17", "18", "19", "20", "21", "22",
                                          "g1", "g2", "g3", "g4", "g5", "g6", "g7", "g8", "g9", "gr")] + ["pCylinder3", "polySurfa1"]
    for name in moving:
        source = parts.pop(name)
        bm = bmesh.new()
        bm.from_mesh(source.data)
        bm.verts.ensure_lookup_table()
        where = {}
        for v in bm.verts:
            where.setdefault(tuple(round(c, 4) for c in v.co), []).append(v.index)
        parent = list(range(len(bm.verts)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for ids in where.values():
            for i in ids[1:]:
                parent[find(i)] = find(ids[0])
        for e in bm.edges:
            parent[find(e.verts[0].index)] = find(e.verts[1].index)
        bounds = {}
        for v in bm.verts:
            box_ = bounds.setdefault(find(v.index), [v.co.copy(), v.co.copy()])
            box_[0] = Vector(map(min, box_[0], v.co))
            box_[1] = Vector(map(max, box_[1], v.co))
        quadrant = {}
        for root, (a, b) in bounds.items():
            c = (a + b) / 2
            quadrant[root] = round(math.atan2(c.y, c.x) / (math.pi / 2)) % 4
        of_face = [quadrant[find(f.verts[0].index)] for f in bm.faces]
        bm.free()
        for q in range(4):
            if q not in of_face:
                continue
            copy = source.copy()
            copy.data = source.data.copy()
            bpy.context.collection.objects.link(copy)
            bm = bmesh.new()
            bm.from_mesh(copy.data)
            bm.faces.ensure_lookup_table()
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if of_face[f.index] != q], context="FACES")
            bm.to_mesh(copy.data)
            bm.free()
            legs[q].append((name, copy))
        bpy.data.objects.remove(source)

    # Centro de cada prato e correção da pequena torção de cada perna.
    pads, fix = [], []
    for q in range(4):
        dish = next(o for n, o in legs[q] if n == "group31 19")
        lo = Vector([min(v.co[i] for v in dish.data.vertices) for i in range(3)])
        hi = Vector([max(v.co[i] for v in dish.data.vertices) for i in range(3)])
        centre = (lo + hi) / 2
        pads.append((math.hypot(centre.x, centre.y), (hi.x - lo.x + hi.y - lo.y) / 4, lo.z))
        fix.append(q * math.pi / 2 - math.atan2(centre.y, centre.x))
    reach = sum(p[0] for p in pads) / 4
    pad_radius = sum(p[1] for p in pads) / 4
    bottom = min(p[2] for p in pads)
    scale = 9.4 / (2 * (reach + pad_radius))  # medida exterior dos pratos em diagonal
    exit_z = 0.407
    place = Matrix.Scale(scale, 4) @ Matrix.Translation((0, 0, -exit_z)) @ Matrix.Rotation(math.pi / 4, 4, "Z")

    for q in range(4):
        turn = Matrix.Rotation(fix[q], 4, "Z")
        shift = Matrix.Translation(Vector((math.cos(q * math.pi / 2), math.sin(q * math.pi / 2), 0))
                                   * (reach - pads[q][0]))
        for n, o in legs[q]:
            o.data.transform(place @ shift @ turn)
    body = list(parts.values())
    for o in body:
        o.data.transform(place)
        outward(o)
    for leg in legs:
        for n, o in leg:
            outward(o)

    textured = {m.name for m in (gold, amber, black, deck_top, alu, grey, dark)}
    # Depois de +45 graus, o quadrante q da origem (+x, +y, -x, -y) fica em NE, NW, SW, SE.
    drop = (exit_z - bottom) * scale
    d = reach * scale / math.sqrt(2)
    made = []
    for q, name in enumerate(("Leg_NE", "Leg_NW", "Leg_SW", "Leg_SE")):
        sx, sy = [(1, 1), (-1, 1), (-1, -1), (1, -1)][q]
        made.append(joined(name, Vector((sx * d, sy * d, -drop)), [o for n, o in legs[q]]))
    for q, item in enumerate(made):
        for piece in telescope(item, q, metal, matte):
            piece.data.transform(Matrix.Translation(piece.location))
            piece.location = (0, 0, 0)
            body.append(piece)
    body_node = joined("Body", Vector(), body)
    for o in [body_node, *made]:
        slots = {i for i, m in enumerate(o.data.materials) if m.name in textured}
        if slots:
            for i, m in enumerate(o.data.materials):
                box_uv(o, 0.8 if m.name.startswith("foil") else 1.3, {i}, snap=True) if i in slots else None
    top = max(v.co.z for v in body_node.data.vertices)
    print("LM scale=%.4f drop=%.3f foot_radius_centre=%.3f foot_xz=%.3f pad_radius=%.3f "
          "height_pad_to_top=%.3f height_bell_to_top=%.3f"
          % (scale, drop, reach * scale, d, pad_radius * scale, top + drop, top))
    export(out / "lm28.glb", tangents=True)
    return out / "lm28.glb"


# ---------------------------------------------------------------- buggies

CORNERS = (("FL", 1, 1), ("FR", -1, 1), ("RL", 1, -1), ("RR", -1, -1))


def corners(track, base, radius, pivot_x, wheel, knuckle, arm):
    """Cria rodas, mangas e braços. `wheel(), knuckle(fz), arm(fz)` modelam o lado esquerdo (+x),
    em coordenadas relativas ao centro da roda (rodas e mangas) ou ao pivô interior (braços)."""
    shared = {}
    for tag, sx, sz in CORNERS:
        centre = Vector((sx * track / 2, radius, sz * base / 2))
        pivot = Vector((sx * pivot_x, radius, sz * base / 2))
        for kind, key, at, build in (("Wheel", sx, centre, wheel), ("Knuckle", (sx, sz), centre, lambda: knuckle(sz)),
                                     ("Arm", (sx, sz), pivot, lambda: arm(sz))):
            if (kind, key) not in shared:
                part = build()
                if sx < 0:
                    part = part.mirrored()
                placed = Part()
                placed.merge(part, move(at))
                shared[kind, key] = node("%s_%s" % (kind, tag), at, placed).data
            else:
                node("%s_%s" % (kind, tag), at, None, mesh=shared[kind, key])


def revolve_point(r, angle, x):
    """Ponto de uma roda: ângulo em torno do eixo x, 0 à frente, 90 graus em cima."""
    return Vector((x, r * math.sin(angle), r * math.cos(angle)))


def sample(profile, t):
    """Interpola uma secção [(x, raio)] para t em [0, 1]."""
    f = t * (len(profile) - 1)
    i = min(int(f), len(profile) - 2)
    a, b = profile[i], profile[i + 1]
    return a[0] + (b[0] - a[0]) * (f - i), a[1] + (b[1] - a[1]) * (f - i)


def lrv_wheel():
    wire = material("mesh_wire", (0.36, 0.37, 0.39), 0.85, 0.42)
    ti = material("titanium", (0.44, 0.38, 0.30), 0.85, 0.40)
    hub = material("alu", (0.66, 0.67, 0.68), 0.9, 0.34)
    dark = material("black", (0.018, 0.018, 0.02), 0.1, 0.55)
    part = Part()
    # Secção do pneu de rede: flanco interior, ombro, coroa, ombro, flanco.
    profile = [(-0.072, 0.268), (-0.104, 0.292), (-0.115, 0.330), (-0.106, 0.368), (-0.080, 0.391), (-0.040, 0.398),
               (0.0, 0.400), (0.040, 0.398), (0.080, 0.391), (0.106, 0.368), (0.115, 0.330), (0.104, 0.292), (0.072, 0.268)]
    count, steps = 40, 12
    for way, lift in ((1, 0.0026), (-1, -0.0006)):
        for k in range(count):
            path = []
            for i in range(steps + 1):
                t = i / steps
                x, r = sample(profile, t)
                a = 2 * math.pi * k / count + way * 2 * math.pi * 3.2 / count * (t - 0.5) * 2
                path.append(revolve_point(r + lift, a, x))
            sweep(part, path, 0.0040, wire, 3, cap=False)
    # Forro escuro interior, para a rede ter profundidade sem transparências.
    lining = [(x * 0.80, 0.268 + (r - 0.268) * 0.62) for x, r in profile]
    lathe(part, [(r, x) for x, r in lining] + [(r - 0.006, x) for x, r in reversed(lining)] + [(lining[0][1], lining[0][0])],
          dark, 40, rot(Z, -90))
    # Nervuras de titânio em V (cerca de metade da superfície de contacto).
    for k in range(22):
        a0 = 2 * math.pi * k / 22
        for side in (-1, 1):
            rows = []
            for i in range(5):
                t = i / 4
                x = side * (0.003 + 0.092 * t)
                radius = 0.409 - 0.024 * t ** 2.4
                a = a0 - 0.15 * t
                rows.append([revolve_point(radius - 0.009, a - 0.066, x), revolve_point(radius, a - 0.063, x),
                             revolve_point(radius, a + 0.063, x), revolve_point(radius - 0.009, a + 0.066, x)])
            loft(part, rows, ti)
    for x in (-0.074, 0.074):
        ring(part, (x, 0, 0), X, 0.268, 0.011, hub, 44, 6)
    ring(part, (0, 0, 0), X, 0.305, 0.008, ti, 40, 5)
    for k in range(10):
        a = 2 * math.pi * k / 10
        ring_point = revolve_point(0.305, a, 0.0)
        for x in (-0.072, 0.072):
            tube(part, revolve_point(0.268, a, x), ring_point, 0.006, ti, 5)
    # Cubo: disco estampado, raios e tampa exterior.
    disc(part, (0.012, 0, 0), X, 0.105, 0.085, hub, 28, 0.012)
    for k in range(8):
        a = 2 * math.pi * k / 8
        tube(part, revolve_point(0.09, a, 0.045), revolve_point(0.264, a, 0.070), 0.013, hub, 7, 0.009)
        tube(part, revolve_point(0.028, a, 0.084), revolve_point(0.028, a, 0.098), 0.008, ti, 6)
    disc(part, (0.066, 0, 0), X, 0.065, 0.040, hub, 24, 0.012)
    disc(part, (0.092, 0, 0), X, 0.022, 0.022, dark, 14, 0.006)
    return part


def lrv_knuckle(sz):
    orange = material("fender_orange", (0.66, 0.34, 0.055), 0.30, 0.52)
    stripe = material("fender_edge", (0.10, 0.075, 0.05), 0.1, 0.6)
    gold = material("drive_gold", (0.55, 0.40, 0.17), 0.85, 0.40)
    alu = material("alu", (0.66, 0.67, 0.68), 0.9, 0.34)
    dark = material("black", (0.018, 0.018, 0.02), 0.1, 0.55)
    part = Part()
    arc_band(part, (0, 0, 0), 0.442, 0.452, -0.14, 0.14, 29, 151, orange, 22, lip=0.022)
    # Extensão traseira do guarda-lamas, ligeiramente mais fora.
    arc_band(part, (0, 0, 0), 0.454, 0.461, -0.145, 0.145, 128 if sz > 0 else 22, 158 if sz > 0 else 52, orange, 8, lip=0.012)
    for angle in (29, 151):
        arc_band(part, (0, 0, 0), 0.421, 0.455, -0.142, 0.142, angle - 1, angle + 1, stripe, 1)
    # Motor e redutor do cubo, virados para dentro.
    disc(part, (-0.125, 0, 0), X, 0.105, 0.075, gold, 28, 0.012)
    disc(part, (-0.178, 0, 0), X, 0.082, 0.044, alu, 24, 0.01)
    for k in range(6):
        ring(part, (-0.105 - 0.009 * k, 0, 0), X, 0.106, 0.0028, alu, 28, 5)
    # Manga de direção: pino vertical, forquilha e barra.
    tube(part, (-0.19, -0.11, 0), (-0.19, 0.15, 0), 0.022, alu, 12)
    for y in (-0.09, 0.09):
        box(part, (0.075, 0.035, 0.075), (-0.175, y, 0), dark, 0.008)
    tube(part, (-0.19, 0.03, 0), (-0.205, 0.035, -0.11 * sz), 0.012, alu, 8)
    disc(part, (-0.205, 0.035, -0.11 * sz), Y, 0.02, 0.035, dark, 10)
    # Suporte do guarda-lamas.
    sweep(part, [(-0.185, 0.13, 0), (-0.168, 0.40, 0), (-0.10, 0.446, 0)], 0.012, alu, 8, 0.07)
    for dz in (-0.17, 0.17):
        tube(part, (-0.17, 0.39, 0), (-0.12, 0.42, dz), 0.006, alu, 6)
    return part


def lrv_arm(sz):
    """Triângulos sobrepostos: do pivô (origem) até à manga, ao longo de +x."""
    alu = material("alu", (0.66, 0.67, 0.68), 0.9, 0.34)
    dark = material("black", (0.018, 0.018, 0.02), 0.1, 0.55)
    gold = material("drive_gold", (0.55, 0.40, 0.17), 0.85, 0.40)
    part = Part()
    for y, rad in ((-0.070, 0.019), (0.062, 0.015)):
        tip = Vector((0.425, y, 0))
        for z in (-0.17, 0.17):
            tube(part, (0.0, y, z), tip, rad, alu, 8)
            disc(part, (0.0, y, z), Z, 0.028, 0.05, dark, 12)
        tube(part, (0.16, y, -0.106), (0.16, y, 0.106), rad * 0.7, alu, 6)
        disc(part, tip, Y, 0.028, 0.045, dark, 14)
    # Amortecedor entre o braço inferior e o chassis.
    tube(part, (0.31, -0.06, 0.02 * sz), (0.16, 0.05, 0.02 * sz), 0.020, gold, 12)
    tube(part, (0.19, 0.03, 0.02 * sz), (0.08, 0.075, 0.02 * sz), 0.012, alu, 8)
    return part


def lrv_seat(part, x, alu, web, dark):
    """Cadeira de tubo com correias, como uma cadeira de jardim dobrável."""
    w = 0.21
    seat_y, back_z = 0.86, -0.32
    for dx in (-w, w):
        sweep(part, [(x + dx, seat_y, 0.20), (x + dx, seat_y, back_z), (x + dx, 1.40, back_z - 0.14)], 0.016, alu, 10, 0.07)
        tube(part, (x + dx, seat_y, 0.14), (x + dx, 0.56, -0.22), 0.013, alu, 8)
        tube(part, (x + dx, seat_y, -0.26), (x + dx, 0.56, 0.12), 0.013, alu, 8)
        disc(part, (x + dx, 0.71, -0.05), X, 0.022, 0.045, dark, 10)
    for p in ((seat_y, 0.20), (seat_y, back_z), (1.40, back_z - 0.14), (0.60, -0.19), (0.60, 0.09)):
        tube(part, (x - w, p[0], p[1]), (x + w, p[0], p[1]), 0.012, alu, 8)
    for i in range(5):
        z = -0.25 + 0.098 * i
        box(part, (2 * w - 0.01, 0.007, 0.058), (x, seat_y + 0.012, z), web, 0.003)
    for i in range(3):
        box(part, (0.055, 0.006, 0.47), (x - 0.12 + 0.12 * i, seat_y + 0.002, -0.06), web, 0.002)
    lean = rot(X, -15)
    for i in range(5):
        t = 0.17 + 0.18 * i
        box(part, (2 * w - 0.01, 0.062, 0.007), (x, seat_y + (1.40 - seat_y) * t, back_z - 0.14 * t + 0.012), web, 0.003, lean)
    for i in range(3):
        box(part, (0.05, 0.50, 0.006), (x - 0.12 + 0.12 * i, 1.12, back_z - 0.072 + 0.003), web, 0.002, lean)
    # Cinto e apoio de braço.
    sweep(part, [(x - w, 0.90, -0.14), (x - 0.02, 0.905, -0.02), (x + w, 0.90, -0.14)], 0.008, dark, 6, 0.1)
    box(part, (0.07, 0.03, 0.04), (x - 0.02, 0.905, -0.02), alu, 0.008)
    sweep(part, [(x + (w if x > 0 else -w), seat_y, 0.10), (x + (0.27 if x > 0 else -0.27), 1.02, 0.02),
                 (x + (0.26 if x > 0 else -0.26), 1.02, -0.30), (x + (w if x > 0 else -w), 1.04, back_z - 0.03)],
          0.012, alu, 8, 0.05)


def wire_dish(part, matrix, radius, depth, gold, rib):
    """Antena de guarda-chuva: varetas, rede de arame e alimentador; o eixo local é +z."""
    def point(r, a):
        return matrix @ Vector((r * math.cos(a), r * math.sin(a), depth * (r / radius) ** 2))

    for k in range(12):
        a = 2 * math.pi * k / 12
        sweep(part, [point(radius * i / 6, a) for i in range(7)], 0.0065, rib, 5)
    for k in range(36):
        a = 2 * math.pi * (k + 0.5) / 36
        sweep(part, [point(radius * i / 5, a) for i in range(1, 6)], 0.0022, gold, 3, cap=False)
    for i in range(1, 11):
        r = radius * i / 10
        sweep(part, [point(r, 2 * math.pi * k / 36) for k in range(36)], 0.0022 if i < 10 else 0.008, gold, 3 if i < 10 else 6,
              closed=True)
    feed = matrix @ Vector((0, 0, radius * 0.78))
    tube(part, point(0, 0), feed, 0.011, rib, 8)
    disc(part, feed, matrix.to_3x3() @ Z, 0.045, 0.035, rib, 16)
    for a in (0.3, 2.4, 4.5):
        tube(part, point(radius * 0.72, a), feed, 0.004, rib, 4)


def lrv_chassis():
    alu = material("alu", (0.66, 0.67, 0.68), 0.9, 0.34)
    floor = material("alu_floor", (0.38, 0.39, 0.40), 0.85, 0.48)
    web = material("webbing", (0.40, 0.36, 0.27), 0.0, 0.92)
    cloth = material("beta_cloth", (0.68, 0.66, 0.60), 0.0, 0.85)
    white = material("white_paint", (0.76, 0.76, 0.73), 0.0, 0.45)
    dark = material("black", (0.018, 0.018, 0.02), 0.1, 0.55)
    panel_ = material("console", (0.035, 0.037, 0.042), 0.2, 0.38)
    dial = material("dial", (0.72, 0.73, 0.70), 0.0, 0.35)
    red = material("red_accent", (0.55, 0.05, 0.03), 0.0, 0.45)
    lens = material("lens", (0.01, 0.015, 0.03), 0.4, 0.05)
    crinkle = crinkle_map(256, 5)
    mylar = material("mylar_silver", (0.72, 0.73, 0.76), 1.0, 0.30, crinkle, 0.7)
    foil = material("mylar_gold", (0.83, 0.56, 0.18), 1.0, 0.32, crinkle, 0.8)
    gold = material("antenna_gold", (0.78, 0.60, 0.26), 0.9, 0.36)
    part = Part()

    # Longarinas e travessas. Junto às rodas o chassis fica por dentro de |x| = 0,54.
    for sx in (-1, 1):
        sweep(part, [(sx * 0.36, 0.55, 1.46), (sx * 0.52, 0.55, 1.30), (sx * 0.52, 0.55, -1.30), (sx * 0.40, 0.55, -1.46)],
              0.024, alu, 12, 0.09)
        sweep(part, [(sx * 0.40, 0.50, 0.74), (sx * 0.51, 0.445, 0.60), (sx * 0.51, 0.445, -0.60), (sx * 0.40, 0.50, -0.74)],
              0.018, alu, 10, 0.08)
        for z in (-0.60, -0.36, -0.12, 0.12, 0.36, 0.60):
            tube(part, (sx * 0.515, 0.445, z), (sx * 0.52, 0.55, z), 0.012, alu, 8)
        for z0, z1 in ((-0.60, -0.36), (-0.12, -0.36), (-0.12, 0.12), (0.36, 0.12), (0.36, 0.60)):
            tube(part, (sx * 0.515, 0.448, z0), (sx * 0.52, 0.545, z1), 0.008, alu, 6)
        # Dobradiças do chassis dobrável.
        for z in (-0.73, 0.73):
            box(part, (0.08, 0.075, 0.10), (sx * 0.52, 0.55, z), dark, 0.012)
            disc(part, (sx * 0.566, 0.55, z), X, 0.026, 0.024, alu, 14)
    for z in (-1.42, -1.14, -0.73, -0.30, 0.20, 0.73, 1.14, 1.44):
        tube(part, (-0.50 if abs(z) < 1.35 else -0.40, 0.55, z), (0.50 if abs(z) < 1.35 else 0.40, 0.55, z), 0.018, alu, 10)
    # Piso nervurado.
    box(part, (1.00, 0.012, 1.42), (0, 0.548, 0), floor, 0.004)
    for i in range(13):
        box(part, (0.035, 0.012, 1.34), (-0.42 + 0.07 * i, 0.559, 0), floor, 0.004)
    for z in (-1.02, 1.02):
        box(part, (0.54, 0.01, 0.54), (0, 0.545, z), floor, 0.003)
    # Torres dos braços de suspensão.
    for sx in (-1, 1):
        for sz in (-1, 1):
            for dz in (-0.17, 0.17):
                box(part, (0.05, 0.22, 0.045), (sx * 0.30, 0.45, sz * 1.145 + dz), floor, 0.008)

    for x in (-0.34, 0.34):
        lrv_seat(part, x, alu, web, dark)
    # Sacos sob os bancos.
    for x in (-0.34, 0.34):
        box(part, (0.34, 0.17, 0.30), (x, 0.66, -0.16), cloth, 0.05)
        for dz in (-0.08, 0.08):
            strap(part, (0.34, 0.17, 0.30), (x, 0.66, -0.16), 0.05, 2, dz, 0.022, web)

    # Consola central: coluna, painel inclinado com mostradores e punho em T.
    tube(part, (0, 0.55, 0.36), (0, 0.93, 0.40), 0.028, alu, 12)
    tilt = rot(X, 28)
    face = move((0, 1.04, 0.40)) @ tilt
    box(part, (0.40, 0.27, 0.13), (0, 1.04, 0.40), panel_, 0.022, tilt)
    box(part, (0.42, 0.018, 0.17), (0, 1.183, 0.437), alu, 0.006, tilt)
    normal = tilt.to_3x3() @ Vector((0, 0, -1))
    for x, y, r in ((-0.12, 0.055, 0.042), (0.0, 0.06, 0.048), (0.12, 0.055, 0.042), (-0.14, -0.045, 0.028), (-0.07, -0.05, 0.028),
                    (0.07, -0.05, 0.028), (0.14, -0.045, 0.028), (0.0, -0.045, 0.022)):
        at = face @ Vector((x, y, -0.068))
        disc(part, at, normal, r, 0.012, alu, 20, 0.004)
        disc(part, at + normal * 0.006, normal, r * 0.80, 0.006, dial, 20, 0.002)
        tube(part, at + normal * 0.012, face @ Vector((x + r * 0.55, y + r * 0.35, -0.080)), 0.0028, red, 4)
    for i in range(7):
        at = face @ Vector((-0.15 + 0.05 * i, -0.103, -0.066))
        tube(part, at, at + normal * 0.03 + Vector((0, 0.008, 0)), 0.006, alu, 6)
    # Punho em T.
    box(part, (0.11, 0.07, 0.14), (0, 0.90, 0.10), panel_, 0.018)
    tube(part, (0, 0.55, 0.12), (0, 0.88, 0.10), 0.022, alu, 10)
    tube(part, (0, 0.93, 0.09), (0, 1.075, 0.07), 0.016, alu, 10)
    tube(part, (-0.085, 1.08, 0.07), (0.085, 1.08, 0.07), 0.024, dark, 14)
    for x in (-0.085, 0.085):
        disc(part, (x, 1.08, 0.07), X, 0.028, 0.012, red, 14)
    # Apoios dos pés.
    for x in (-0.34, 0.34):
        sweep(part, [(x - 0.14, 0.56, 0.70), (x - 0.14, 0.72, 0.62), (x + 0.14, 0.72, 0.62), (x + 0.14, 0.56, 0.70)],
              0.012, alu, 8, 0.04)

    # Frente: baterias com mantas de alumínio e unidade de comunicações.
    for x in (-0.20, 0.20):
        box(part, (0.34, 0.20, 0.38), (x, 0.66, 0.98), mylar, 0.035)
        box(part, (0.35, 0.025, 0.40), (x, 0.772, 0.98), white, 0.008)
        for dz in (-0.11, 0.11):
            box(part, (0.20, 0.018, 0.035), (x, 0.792, 0.98 + dz), dark, 0.006)
    box(part, (0.48, 0.30, 0.22), (0.02, 0.73, 1.37), foil, 0.04)
    box(part, (0.50, 0.035, 0.24), (0.02, 0.895, 1.37), white, 0.01)
    for x in (-0.12, 0.0, 0.12):
        disc(part, (x, 0.918, 1.37), Y, 0.03, 0.016, alu, 14)
    for x0, z0, x1, z1 in ((-0.3, 1.0, -0.1, 1.36), (0.22, 1.02, 0.1, 1.38), (0.25, 0.85, 0.05, 0.45), (-0.28, 0.85, -0.06, 0.45)):
        sweep(part, [(x0, 0.79, z0), ((x0 + x1) / 2, 0.86, (z0 + z1) / 2), (x1, 0.80, z1)], 0.008, dark, 6, 0.2)

    # Antena de alto ganho: mastro e prato de rede dourada.
    sweep(part, [(0.20, 0.55, 1.20), (0.20, 1.30, 1.20), (0.20, 1.62, 1.14), (0.20, 1.80, 1.02)], 0.022, alu, 12, 0.08)
    for y in (0.62, 0.95, 1.28):
        disc(part, (0.20, y, 1.20), Y, 0.033, 0.045, dark, 14)
    for dz in (0.16, -0.16):
        tube(part, (0.20, 0.95, 1.20), (0.20 + dz * 0.4, 0.55, 1.20 + dz), 0.008, alu, 6)
    aim = Vector((0.12, 0.72, -0.45)).normalized()
    hinge = Vector((0.20, 1.80, 1.02))
    disc(part, hinge, X, 0.048, 0.07, dark, 14)
    wire_dish(part, frame(hinge + aim * 0.07, aim), 0.46, 0.13, gold, alu)
    # Antena de baixo ganho: haste com hélice, à direita para não atravessar o prato.
    tube(part, (-0.43, 0.55, 0.78), (-0.45, 1.56, 0.82), 0.013, alu, 8)
    tube(part, (-0.45, 1.56, 0.82), (-0.452, 1.80, 0.83), 0.028, white, 14)
    coil(part, (-0.452, 1.56, 0.82), (-0.454, 1.82, 0.83), 0.040, 0.005, 6, gold, 5, 8)
    lathe(part, [(0, 0), (0.03, 0), (0.008, 0.07), (0, 0.07)], dark, 14, move((-0.454, 1.81, 0.83)))
    # Câmara de televisão sobre cabeça orientável.
    tube(part, (-0.34, 0.55, 1.22), (-0.34, 1.05, 1.22), 0.026, alu, 12)
    disc(part, (-0.34, 1.07, 1.22), Y, 0.062, 0.055, dark, 20)
    for x in (-0.455, -0.225):
        box(part, (0.022, 0.16, 0.07), (x, 1.165, 1.22), alu, 0.008)
    box(part, (0.22, 0.02, 0.09), (-0.34, 1.098, 1.22), alu, 0.006)
    box(part, (0.19, 0.17, 0.27), (-0.34, 1.22, 1.20), foil, 0.035)
    box(part, (0.20, 0.022, 0.29), (-0.34, 1.318, 1.20), white, 0.008)
    lathe(part, [(0, 0), (0.062, 0), (0.062, 0.09), (0.074, 0.095), (0.078, 0.17), (0.068, 0.17), (0.058, 0.10), (0, 0.10)],
          alu, 24, move((-0.34, 1.215, 1.335)) @ rot(X, 90))
    disc(part, (-0.34, 1.215, 1.44), Z, 0.055, 0.008, lens, 24, 0.002)

    # Palete traseira de ferramentas.
    rear = Part()
    pallet, part = part, rear
    for x in (-0.48, 0.0, 0.48):
        tube(part, (x, 0.55, -1.44), (x, 1.22, -1.50), 0.018, alu, 10)
    for y, z in ((0.82, -1.465), (1.22, -1.50)):
        tube(part, (-0.50, y, z), (0.50, y, z), 0.016, alu, 10)
    for x in (-0.48, 0.48):
        tube(part, (x, 1.00, -1.48), (x, 0.56, -1.14), 0.012, alu, 8)
    # Ancinho, pá, pinça e martelo presos à palete.
    for x, top in ((-0.38, 1.52), (-0.27, 1.46), (0.36, 1.55)):
        tube(part, (x, 0.70, -1.515), (x, top, -1.535), 0.012, alu, 8)
        disc(part, (x, top, -1.535), Y, 0.021, 0.09, dark, 10)
        for y in (0.82, 1.22):
            box(part, (0.04, 0.035, 0.045), (x, y, -1.515), dark, 0.006)
    box(part, (0.20, 0.035, 0.028), (-0.38, 0.70, -1.52), alu, 0.008)
    for i in range(7):
        tube(part, (-0.465 + 0.028 * i, 0.70, -1.52), (-0.465 + 0.028 * i, 0.63, -1.53), 0.004, alu, 4)
    loft(part, [[Vector((-0.27 + sx * w, y, -1.52 + d)) for sx, d in ((-1, 0), (1, 0), (1, -0.022), (-1, -0.022))]
                for y, w in ((0.72, 0.03), (0.66, 0.06), (0.58, 0.055))], alu)
    for dx in (-0.025, 0.025):
        tube(part, (0.36, 0.71, -1.515), (0.36 + dx, 0.62, -1.52), 0.006, alu, 6)
    box(part, (0.055, 0.075, 0.11), (0.24, 1.33, -1.52), floor, 0.01)
    tube(part, (0.24, 0.95, -1.52), (0.24, 1.31, -1.52), 0.013, dark, 8)
    # Sacos de amostras e tubos de testemunho.
    box(part, (0.30, 0.33, 0.14), (-0.16, 1.00, -1.40), cloth, 0.05)
    box(part, (0.31, 0.06, 0.15), (-0.16, 1.17, -1.40), cloth, 0.022)
    for y in (0.93, 1.06):
        strap(part, (0.30, 0.33, 0.14), (-0.16, 1.00, -1.40), 0.05, 1, y - 1.00, 0.025, web)
    box(part, (0.27, 0.24, 0.13), (0.18, 0.92, -1.405), mylar, 0.04)
    box(part, (0.28, 0.03, 0.14), (0.18, 1.05, -1.405), white, 0.01)
    for i in range(4):
        x = 0.10 + 0.055 * i
        tube(part, (x, 1.08, -1.40), (x, 1.34, -1.415), 0.020, alu, 10)
        disc(part, (x, 1.345, -1.415), Y, 0.024, 0.02, dark, 10)
    box(part, (0.52, 0.22, 0.26), (0, 0.68, -1.04), cloth, 0.06)
    for x in (-0.15, 0.15):
        strap(part, (0.52, 0.22, 0.26), (0, 0.68, -1.04), 0.06, 0, x, 0.03, web)
    pallet.merge(rear, move((0, 0, 0.026)))
    return pallet


def textured_uv(item, tile=0.5):
    """UV só nas malhas que têm algum material com textura."""
    used = any(n.type == "TEX_IMAGE" for m in item.data.materials for n in m.node_tree.nodes)
    if used:
        box_uv(item, tile)


def lrv(repo, out):
    reset()
    textured_uv(node("Chassis", (0, 0, 0), lrv_chassis()))
    corners(1.83, 2.29, 0.409, 0.30, lrv_wheel, lrv_knuckle, lrv_arm)
    export(repo / "lrv.glb")
    return repo / "lrv.glb"


# ---------------------------------------------------------------- Dune Scout

def dune_paint():
    return {
        "teal": material("teal_paint", (0.012, 0.115, 0.125), 0.45, 0.30),
        "graphite": material("graphite", (0.055, 0.060, 0.066), 0.55, 0.42),
        "steel": material("steel", (0.46, 0.47, 0.49), 0.95, 0.30),
        "rubber": material("rubber", (0.016, 0.016, 0.017), 0.0, 0.88),
        "orange": material("amber_accent", (0.82, 0.25, 0.015), 0.25, 0.38),
        "dark": material("black", (0.018, 0.018, 0.02), 0.1, 0.55),
        "seat": material("seat_cloth", (0.045, 0.047, 0.052), 0.0, 0.85),
        "lamp": material("lamp", (0.90, 0.92, 0.95), 0.1, 0.12, emit=(0.55, 0.55, 0.50)),
        "tail": material("tail_lamp", (0.45, 0.01, 0.005), 0.1, 0.18, emit=(0.18, 0.0, 0.0)),
        "glass": material("lens", (0.01, 0.015, 0.03), 0.4, 0.05),
        "cargo": material("cargo_canvas", (0.36, 0.29, 0.17), 0.0, 0.85),
    }


def dune_wheel():
    m = dune_paint()
    part = Part()
    # Carcaça com flancos cheios.
    carcass = [(-0.118, 0.282), (-0.155, 0.300), (-0.172, 0.345), (-0.170, 0.385), (-0.152, 0.418), (-0.115, 0.434),
               (0.0, 0.438), (0.115, 0.434), (0.152, 0.418), (0.170, 0.385), (0.172, 0.345), (0.155, 0.300), (0.118, 0.282)]
    profile = [(r, x) for x, r in carcass] + [(0.255, 0.10), (0.255, -0.10), (carcass[0][1], carcass[0][0])]
    lathe(part, profile, m["rubber"], 48, rot(Z, -90))
    for x in (-0.166, 0.166):
        ring(part, (x, 0, 0), X, 0.372, 0.008, m["rubber"], 48, 6)

    def lug(a, x0, x1, skew, half, top0, top1):
        rows = []
        for i in range(4):
            t = i / 3
            x = x0 + (x1 - x0) * t
            top = top0 + (top1 - top0) * t * t
            angle = a + skew * t
            rows.append([revolve_point(top - 0.040, angle - half, x), revolve_point(top - 0.004, angle - half * 0.82, x),
                         revolve_point(top, angle - half * 0.55, x), revolve_point(top, angle + half * 0.55, x),
                         revolve_point(top - 0.004, angle + half * 0.82, x), revolve_point(top - 0.040, angle + half, x)])
        loft(part, rows, m["rubber"])

    count = 17
    for k in range(count):
        a = 2 * math.pi * k / count
        for side in (-1, 1):
            shift = 0 if side < 0 else math.pi / count
            lug(a + shift, side * 0.008, side * 0.108, -0.14, 0.074, 0.460, 0.459)
            lug(a + shift - 0.19, side * 0.096, side * 0.180, -0.05, 0.078, 0.458, 0.425)
    # Jante funda com aro de fixação.
    lathe(part, [(0.255, -0.11), (0.268, -0.11), (0.268, -0.09), (0.248, -0.075), (0.235, 0.02), (0.262, 0.105), (0.292, 0.118),
                 (0.292, 0.142), (0.262, 0.142), (0.215, 0.04), (0.215, -0.095), (0.255, -0.11)], m["graphite"], 40, rot(Z, -90))
    ring(part, (0.143, 0, 0), X, 0.276, 0.0095, m["orange"], 48, 8)
    for k in range(18):
        a = 2 * math.pi * k / 18
        disc(part, revolve_point(0.254, a, 0.140), X, 0.0085, 0.02, m["steel"], 8, 0.002)
    for k in range(6):
        a = 2 * math.pi * k / 6
        for side in (-0.14, 0.14):
            rows = []
            for r, x, w, d in ((0.06, 0.105, 0.030, 0.045), (0.14, 0.070, 0.020, 0.034), (0.228, 0.094, 0.018, 0.030)):
                da = a + side * min(r / 0.228, 1) * 0.9
                c = revolve_point(r, da, x)
                t = Vector((0, math.cos(da), -math.sin(da)))
                rows.append([c - t * w - X * d, c + t * w - X * d, c + t * w * 0.6, c - t * w * 0.6])
            loft(part, rows, m["steel"])
    disc(part, (0.085, 0, 0), X, 0.090, 0.075, m["graphite"], 24, 0.016)
    disc(part, (0.135, 0, 0), X, 0.048, 0.035, m["orange"], 20, 0.012)
    for k in range(6):
        disc(part, revolve_point(0.068, 2 * math.pi * (k + 0.5) / 6, 0.128), X, 0.010, 0.022, m["steel"], 8, 0.003)
    return part


def dune_knuckle(sz):
    m = dune_paint()
    part = Part()
    # Montante, motor do cubo, disco e pinça de travão.
    loft(part, [[Vector((x, y, z)) for x, z in ((-0.245, -0.045), (-0.185, -0.06), (-0.185, 0.06), (-0.245, 0.045))]
                for y in (-0.165, 0.175)], m["graphite"])
    for y in (-0.135, 0.135):
        disc(part, (-0.215, y, 0), Y, 0.036, 0.055, m["steel"], 14)
    disc(part, (-0.165, 0, 0), X, 0.125, 0.095, m["graphite"], 28, 0.02)
    for k in range(5):
        ring(part, (-0.132 - 0.016 * k, 0, 0), X, 0.127, 0.0042, m["steel"], 30, 5)
    disc(part, (-0.102, 0, 0), X, 0.185, 0.016, m["steel"], 36, 0.003)
    box(part, (0.06, 0.09, 0.14), (-0.10, 0.095, -0.13), m["orange"], 0.022, rot(X, -52))
    tube(part, (-0.215, 0.03, -0.04 * sz), (-0.225, 0.035, -0.17 * sz), 0.020, m["graphite"], 10)
    disc(part, (-0.225, 0.035, -0.17 * sz), Y, 0.028, 0.05, m["steel"], 12)
    # Guarda-lamas solidário com a roda.
    arc_band(part, (0, 0, 0), 0.515, 0.533, -0.19, 0.185, 42, 140, m["teal"], 18, lip=0.030)
    for angle in (42, 140):
        arc_band(part, (0, 0, 0), 0.482, 0.536, -0.194, 0.189, angle - 1.6, angle + 1.6, m["dark"], 2)
    arc_band(part, (0, 0, 0), 0.532, 0.538, -0.035, 0.035, 48, 134, m["orange"], 14)
    for a in (68, 112):
        d = Vector((0, math.sin(math.radians(a)), math.cos(math.radians(a))))
        sweep(part, [(-0.23, 0.14, d.z * 0.05), (-0.225, d.y * 0.46, d.z * 0.46), (-0.10, d.y * 0.515, d.z * 0.515),
                     (0.08, d.y * 0.515, d.z * 0.515)], 0.012, m["graphite"], 8, 0.06)
    return part


def dune_arm(sz):
    """Do pivô (origem) até à manga, ao longo de +x."""
    m = dune_paint()
    part = Part()
    for y, rad, spread in ((-0.135, 0.030, 0.22), (0.135, 0.024, 0.19)):
        tip = Vector((0.43, y, 0))
        for z in (-spread, spread):
            tube(part, (0.0, y, z), tip, rad, m["graphite"], 10)
            disc(part, (0.0, y, z), Z, rad * 1.45, 0.066, m["dark"], 14)
        tube(part, (0.20, y, -spread * 0.55), (0.20, y, spread * 0.55), rad * 0.7, m["graphite"], 8)
        disc(part, tip, Y, 0.042, 0.07, m["orange"], 14)
    # Chapa de proteção do braço inferior.
    panel(part, [(0.05, -0.150, -0.19), (0.36, -0.150, -0.045), (0.36, -0.150, 0.045), (0.05, -0.150, 0.19)], 0.012, m["teal"])
    # Semieixo.
    tube(part, (0.02, 0, 0), (0.42, 0, 0), 0.022, m["steel"], 10)
    for x in (0.07, 0.36):
        for i in range(4):
            disc(part, (x + 0.018 * i, 0, 0), X, 0.046 - 0.004 * abs(i - 1), 0.014, m["dark"], 14, 0.004)
    return part


def section(z, bottom, shoulder, top, w_low, w_mid, w_top):
    """Secção facetada da carroçaria: oito pontos em torno do eixo z."""
    return [Vector(p) for p in ((w_low, bottom, z), (w_mid, bottom + (shoulder - bottom) * 0.45, z), (w_mid * 0.97, shoulder, z),
                                (w_top, top, z), (-w_top, top, z), (-w_mid * 0.97, shoulder, z),
                                (-w_mid, bottom + (shoulder - bottom) * 0.45, z), (-w_low, bottom, z))]


def dune_seat(part, x, m):
    lean = rot(X, -14)
    box(part, (0.40, 0.09, 0.46), (x, 0.70, -0.14), m["seat"], 0.035, rot(X, -5))
    base = move((x, 0.72, -0.34)) @ lean
    box(part, (0.40, 0.66, 0.10), base @ Vector((0, 0.33, 0)), m["seat"], 0.040, lean)
    box(part, (0.22, 0.15, 0.085), base @ Vector((0, 0.76, 0.005)), m["seat"], 0.040, lean)
    for dx in (-0.17, 0.17):
        box(part, (0.085, 0.50, 0.14), base @ Vector((dx, 0.34, 0.045)), m["graphite"], 0.035, lean)
        box(part, (0.085, 0.10, 0.40), (x + dx, 0.745, -0.13), m["graphite"], 0.035, rot(X, -5))
    for dx in (-0.065, 0.065):
        box(part, (0.038, 0.52, 0.012), base @ Vector((dx, 0.37, 0.058)), m["orange"], 0.003, lean)
    box(part, (0.30, 0.035, 0.014), base @ Vector((0, 0.30, 0.066)), m["dark"], 0.004, lean)
    box(part, (0.06, 0.05, 0.02), base @ Vector((0, 0.30, 0.074)), m["steel"], 0.006, lean)


def dune_chassis():
    m = dune_paint()
    teal, graphite, steel, dark, orange = m["teal"], m["graphite"], m["steel"], m["dark"], m["orange"]
    part = Part()
    # Quadro inferior.
    for x in (-0.34, 0.34):
        sweep(part, [(x * 0.95, 0.60, 1.90), (x, 0.40, 1.62), (x, 0.40, -1.62), (x * 0.95, 0.58, -1.88)], 0.035, graphite, 10, 0.12)
        tube(part, (x, 0.63, 1.60), (x, 0.63, -1.60), 0.027, graphite, 10)
        for z in (-1.60, -1.20, -0.62, 0.0, 0.62, 1.20, 1.60):
            tube(part, (x, 0.40, z), (x, 0.63, z), 0.022, graphite, 8)
    for z in (-1.70, -1.20, -0.62, 0.0, 0.62, 1.20, 1.70):
        tube(part, (-0.34, 0.42, z), (0.34, 0.42, z), 0.022, graphite, 8)
    # Diferenciais/motores centrais e apoios dos braços.
    for sz in (-1, 1):
        z = sz * 1.45
        box(part, (0.40, 0.25, 0.34), (0, 0.47, z), steel, 0.07)
        disc(part, (0, 0.47, z), X, 0.11, 0.52, graphite, 24, 0.02)
        for sx in (-1, 1):
            for spread, y in ((0.22, 0.325), (-0.22, 0.325), (0.19, 0.595), (-0.19, 0.595)):
                box(part, (0.075, 0.075, 0.055), (sx * 0.345, y, z + spread), dark, 0.012)
    # Fundo e chapas de proteção.
    panel(part, [(0.56, 0.375, 0.90), (0.56, 0.375, -0.90), (-0.56, 0.375, -0.90), (-0.56, 0.375, 0.90)], 0.02, graphite)
    for sz in (-1, 1):
        panel(part, [(0.30, 0.34, sz * 1.62), (0.33, 0.56, sz * 1.97), (-0.33, 0.56, sz * 1.97), (-0.30, 0.34, sz * 1.62)], 0.02, steel)
    # Nariz facetado, estreito entre as rodas.
    loft(part, [section(0.70, 0.64, 0.97, 1.13, 0.46, 0.56, 0.40), section(0.98, 0.64, 0.94, 1.08, 0.40, 0.50, 0.36),
                section(1.58, 0.66, 0.84, 0.93, 0.36, 0.47, 0.30), section(1.94, 0.62, 0.73, 0.79, 0.30, 0.40, 0.24)], teal)
    for x in (-0.13, 0.13):
        panel(part, [(x - 0.055, 1.093, 0.96), (x + 0.055, 1.093, 0.96), (x + 0.045, 0.945, 1.56), (x - 0.045, 0.945, 1.56)], 0.012, orange)
    for i in range(6):
        t = i / 5
        box(part, (0.11, 0.014, 0.03), (0, 1.095 - 0.11 * t, 1.04 + 0.44 * t), dark, 0.004, rot(X, 14))
    # Grelha e faróis.
    box(part, (0.40, 0.12, 0.03), (0, 0.69, 1.948), dark, 0.008)
    for i in range(3):
        box(part, (0.37, 0.012, 0.018), (0, 0.655 + 0.035 * i, 1.965), steel, 0.003)
    for x in (-0.27, 0.27):
        box(part, (0.14, 0.085, 0.07), (x, 0.755, 1.925), graphite, 0.022, rot(X, -8))
        box(part, (0.105, 0.052, 0.012), (x, 0.757, 1.962), m["lamp"], 0.005, rot(X, -8))
    # Cuba: flancos entre as rodas.
    for sx in (-1, 1):
        rows = []
        for z, inner, outer, low, high in ((0.90, 0.46, 0.60, 0.55, 0.92), (0.62, 0.48, 0.80, 0.46, 1.00), (-0.30, 0.48, 0.82, 0.46, 0.93),
                                           (-0.72, 0.48, 0.80, 0.48, 1.02), (-0.94, 0.46, 0.60, 0.58, 1.02)):
            rows.append([Vector((sx * x, y, z)) for x, y in ((inner, low), (outer - 0.09, low), (outer, low + 0.14),
                                                             (outer - 0.02, high - 0.09), (outer - 0.11, high), (inner, high))])
        loft(part, rows, teal)
        # Remates laranja e entradas de ar.
        panel(part, [(sx * 0.808, 0.80, 0.52), (sx * 0.822, 0.80, -0.24), (sx * 0.815, 0.855, -0.24), (sx * 0.801, 0.855, 0.50)][::sx], 0.012, orange)
        for i in range(4):
            box(part, (0.02, 0.19, 0.028), (sx * 0.808, 0.65, -0.44 - 0.065 * i), dark, 0.006, rot(X, -24))
        # Estribos tubulares.
        sweep(part, [(sx * 0.50, 0.42, 0.90), (sx * 0.87, 0.44, 0.60), (sx * 0.87, 0.44, -0.66), (sx * 0.50, 0.42, -0.94)],
              0.034, graphite, 12, 0.14)
        for z in (0.45, 0.02, -0.45):
            tube(part, (sx * 0.34, 0.42, z), (sx * 0.87, 0.44, z), 0.018, graphite, 8)
        box(part, (0.10, 0.016, 0.62), (sx * 0.87, 0.482, -0.02), steel, 0.004)
    # Interior: piso, bancos, tablier e volante.
    box(part, (0.98, 0.04, 1.45), (0, 0.46, -0.05), dark, 0.01)
    box(part, (0.98, 0.56, 0.05), (0, 0.76, -0.76), graphite, 0.012)
    box(part, (0.16, 0.20, 1.10), (0, 0.57, 0.02), graphite, 0.035)
    for x in (-0.27, 0.27):
        dune_seat(part, x, m)
    loft(part, [[Vector((x, y, z)) for y, z in ((0.82, 0.70), (1.10, 0.74), (1.14, 0.62), (0.98, 0.54))] for x in (-0.54, 0.54)], graphite)
    for x, w in ((0.27, 0.24), (-0.08, 0.20), (-0.34, 0.18)):
        box(part, (w, 0.11, 0.012), (x, 1.052, 0.563), m["glass"], 0.004, rot(X, 37))
    wheel_at = move((0.27, 1.02, 0.36)) @ rot(X, 20)
    ring(part, wheel_at @ Vector(), wheel_at.to_3x3() @ Z, 0.16, 0.020, dark, 32, 8)
    for a in (-0.3, math.pi + 0.3, -math.pi / 2):
        tube(part, wheel_at @ Vector(), wheel_at @ Vector((0.155 * math.cos(a), 0.155 * math.sin(a), 0)), 0.013, steel, 8)
    disc(part, wheel_at @ Vector(), wheel_at.to_3x3() @ Z, 0.045, 0.04, orange, 16)
    tube(part, wheel_at @ Vector(), (0.27, 0.97, 0.62), 0.022, graphite, 10)
    # Vidro baixo de deflexão.
    panel(part, [(0.42, 1.125, 0.77), (-0.42, 1.125, 0.77), (-0.36, 1.27, 0.70), (0.36, 1.27, 0.70)], 0.010, m["glass"])
    sweep(part, [(0.43, 1.12, 0.78), (0.37, 1.275, 0.70), (-0.37, 1.275, 0.70), (-0.43, 1.12, 0.78)], 0.012, graphite, 8, 0.05)

    # Exosqueleto.
    for sx in (-1, 1):
        sweep(part, [(sx * 0.54, 0.95, 0.90), (sx * 0.60, 1.12, 0.72), (sx * 0.54, 1.74, 0.24), (sx * 0.54, 1.76, -0.62),
                     (sx * 0.56, 1.10, -1.02), (sx * 0.52, 0.72, -1.05)], 0.038, graphite, 12, 0.16)
        tube(part, (sx * 0.545, 1.755, -0.56), (sx * 0.56, 0.90, -0.74), 0.032, graphite, 12)
        sweep(part, [(sx * 0.56, 1.14, -0.98), (sx * 0.47, 0.96, -1.70), (sx * 0.36, 0.66, -1.94)], 0.030, graphite, 10, 0.14)
        sweep(part, [(sx * 0.60, 1.06, 0.72), (sx * 0.76, 0.99, 0.30), (sx * 0.76, 0.99, -0.55), (sx * 0.56, 1.10, -0.96)],
              0.028, graphite, 10, 0.12)
        tube(part, (sx * 0.58, 1.34, 0.55), (sx * 0.55, 1.75, -0.30), 0.022, graphite, 8)
        for y, z in ((1.743, 0.24), (1.762, -0.62)):
            disc(part, (sx * 0.54, y, z), Y, 0.050, 0.09, steel, 14)
        # Luz traseira.
        box(part, (0.075, 0.16, 0.045), (sx * 0.555, 0.94, -1.055), graphite, 0.014, rot(X, 6))
        box(part, (0.045, 0.12, 0.014), (sx * 0.555, 0.94, -1.083), m["tail"], 0.005, rot(X, 6))
    for y, z in ((1.74, 0.24), (1.76, -0.62), (1.12, 0.72), (1.12, -1.00)):
        tube(part, (-0.55, y, z), (0.55, y, z), 0.032 if y > 1.5 else 0.026, graphite, 12)
    tube(part, (-0.55, 1.76, -0.62), (0.55, 1.12, -1.00), 0.018, graphite, 8)
    # Para-choques.
    for sz in (-1, 1):
        sweep(part, [(-0.30, 0.56, sz * 1.78), (-0.50, 0.62, sz * 2.02), (0.50, 0.62, sz * 2.02), (0.30, 0.56, sz * 1.78)],
              0.034, graphite, 12, 0.10)
        sweep(part, [(-0.32, 0.64, sz * 1.90), (-0.30, 0.84, sz * 2.01), (0.30, 0.84, sz * 2.01), (0.32, 0.64, sz * 1.90)],
              0.022, graphite, 10, 0.07)
        for x in (-0.20, 0.20):
            ring(part, (x, 0.55, sz * 2.015), X, 0.040, 0.012, orange, 16, 6)
    # Amortecedores com mola.
    for sx in (-1, 1):
        for sz in (-1, 1):
            low, high = Vector((sx * 0.62, 0.36, sz * 1.45)), Vector((sx * 0.45, 1.00, sz * 1.34))
            along = high - low
            tube(part, low, low + along * 0.56, 0.038, steel, 14)
            tube(part, low + along * 0.52, high, 0.024, steel, 10)
            coil(part, low + along * 0.16, low + along * 0.86, 0.064, 0.0135, 7.5, orange, 6, 11)
            for t, r in ((0.15, 0.080), (0.87, 0.080)):
                disc(part, low + along * t, along, r, 0.022, graphite, 20, 0.005)
            tube(part, low + Vector((sx * 0.01, 0.06, -sz * 0.09)), high + Vector((-sx * 0.02, -0.14, -sz * 0.09)), 0.030, orange, 12)
            sweep(part, [(sx * 0.34, 0.63, sz * 1.20), (sx * 0.45, 1.01, sz * 1.34), (sx * 0.34, 0.63, sz * 1.60)], 0.026, graphite, 10, 0.06)
        tube(part, (sx * 0.45, 1.01, 1.34), (sx * 0.54, 0.98, 0.88), 0.022, graphite, 8)
        tube(part, (sx * 0.45, 1.01, -1.34), (sx * 0.55, 1.08, -1.00), 0.022, graphite, 8)
    for sz in (-1, 1):
        tube(part, (-0.45, 1.01, sz * 1.34), (0.45, 1.01, sz * 1.34), 0.024, graphite, 10)

    # Barra de luzes.
    box(part, (0.98, 0.105, 0.09), (0, 1.855, 0.27), graphite, 0.028)
    for x in (-0.40, -0.24, -0.08, 0.08, 0.24, 0.40):
        disc(part, (x, 1.855, 0.318), Z, 0.056, 0.012, steel, 20, 0.003)
        disc(part, (x, 1.855, 0.326), Z, 0.043, 0.010, m["lamp"], 20, 0.003)
    for i in range(9):
        box(part, (0.014, 0.012, 0.085), (-0.44 + 0.11 * i, 1.912, 0.268), dark, 0.003)
    for x in (-0.42, 0.42):
        box(part, (0.05, 0.09, 0.05), (x, 1.785, 0.25), dark, 0.01)
    # Carga no tejadilho.
    for x in (-0.46, 0.46):
        sweep(part, [(x, 1.77, 0.14), (x, 1.87, 0.08), (x, 1.87, -0.60), (x, 1.78, -0.66)], 0.018, steel, 8, 0.05)
    for z in (0.02, -0.22, -0.46):
        tube(part, (-0.46, 1.87, z), (0.46, 1.87, z), 0.014, steel, 8)
    box(part, (0.40, 0.17, 0.44), (-0.22, 1.968, -0.22), m["cargo"], 0.055)
    for z in (-0.34, -0.10):
        strap(part, (0.40, 0.17, 0.44), (-0.22, 1.968, -0.22), 0.055, 2, z + 0.22, 0.028, dark)
    disc(part, (0.22, 1.95, -0.34), X, 0.082, 0.40, m["cargo"], 20, 0.03)
    for x in (0.10, 0.34):
        ring(part, (x, 1.95, -0.34), X, 0.084, 0.008, dark, 20, 5)
    box(part, (0.40, 0.085, 0.24), (0.22, 1.926, -0.06), orange, 0.026)
    box(part, (0.10, 0.02, 0.05), (0.22, 1.974, -0.06), dark, 0.006)
    # Antenas e câmara de mastro.
    tube(part, (-0.52, 1.76, -0.60), (-0.56, 2.34, -0.74), 0.006, dark, 6)
    disc(part, (-0.56, 2.34, -0.74), Y, 0.016, 0.04, orange, 10)
    tube(part, (0.50, 1.78, -0.60), (0.50, 2.02, -0.62), 0.018, graphite, 10)
    disc(part, (0.50, 2.05, -0.62), Y, 0.075, 0.06, steel, 24, 0.022)

    # Traseira: bateria com aletas e carga.
    loft(part, [section(-0.80, 0.66, 0.92, 1.02, 0.40, 0.48, 0.38), section(-1.14, 0.66, 0.92, 1.02, 0.40, 0.50, 0.38),
                section(-1.72, 0.66, 0.83, 0.90, 0.34, 0.44, 0.32)], teal)
    for i in range(7):
        box(part, (0.50, 0.035, 0.030), (0, 1.02 - 0.0072 * i * 2.4, -1.14 - 0.072 * i), dark, 0.008)
    for x in (-0.23, 0.23):
        box(part, (0.36, 0.23, 0.42), (x, 1.155, -1.32), graphite if x < 0 else orange, 0.045, rot(X, -6))
        for dx in (-0.11, 0.11):
            box(part, (0.045, 0.06, 0.012), (x + dx, 1.19, -1.098), steel, 0.004, rot(X, -6))
    disc(part, (0, 1.33, -1.20), X, 0.075, 0.70, m["cargo"], 20, 0.03)
    for x in (-0.24, 0.24):
        ring(part, (x, 1.33, -1.20), X, 0.078, 0.009, dark, 20, 5)
    for x in (-0.43, 0.43):
        sweep(part, [(x, 0.98, -0.98), (x, 1.02, -1.62)], 0.020, steel, 8)
    # Pá presa ao flanco.
    tube(part, (0.80, 1.035, 0.28), (0.80, 1.035, -0.42), 0.017, steel, 8)
    box(part, (0.03, 0.16, 0.22), (0.805, 1.03, -0.52), graphite, 0.012)
    tube(part, (0.80, 0.99, 0.31), (0.80, 1.08, 0.31), 0.017, dark, 8)
    for z in (0.14, -0.30):
        box(part, (0.06, 0.06, 0.05), (0.78, 1.015, z), dark, 0.012)
    return part


def dune(repo, out):
    reset()
    node("Chassis", (0, 0, 0), dune_chassis(), sharp=30)
    corners(2.00, 2.90, 0.46, 0.36, dune_wheel, dune_knuckle, dune_arm)
    export(repo / "dune.glb")
    return repo / "dune.glb"


# ---------------------------------------------------------------- octocóptero de Titã

ARM_X, ARM_Z, UPPER_Y, LOWER_Y, ROTOR_R = 1.37, 1.09, 0.775, 0.335, 0.675


def octo_paint():
    seams = panel_map()
    crinkle = crinkle_map(256, 9)
    return {
        "foam": material("foam_shell", (0.60, 0.50, 0.32), 0.0, 0.72, seams, 0.6),
        "white": material("white_shell", (0.72, 0.71, 0.66), 0.05, 0.48, seams, 0.8),
        "gold": material("mylar_gold", (0.83, 0.55, 0.17), 1.0, 0.32, crinkle, 0.8),
        "graphite": material("graphite", (0.055, 0.058, 0.064), 0.45, 0.45),
        "carbon": material("blade_carbon", (0.030, 0.032, 0.036), 0.35, 0.34),
        "alu": material("alu", (0.62, 0.63, 0.65), 0.9, 0.34),
        "dark": material("black", (0.016, 0.016, 0.018), 0.1, 0.55),
        "orange": material("amber_accent", (0.82, 0.27, 0.02), 0.2, 0.42),
        "radiator": material("rtg_fin", (0.11, 0.11, 0.12), 0.75, 0.40),
        "lens": material("lens", (0.01, 0.015, 0.03), 0.4, 0.05),
    }


def octo_blade(mirror):
    """Rotor tripá com torção e afilamento; o eixo é y."""
    m = octo_paint()
    part = Part()
    stations = ((0.085, 0.060, 24, 0.20), (0.14, 0.105, 23, 0.13), (0.22, 0.150, 20, 0.11), (0.30, 0.150, 16.5, 0.095),
                (0.40, 0.134, 13, 0.090), (0.50, 0.116, 10.5, 0.085), (0.58, 0.098, 9, 0.085), (0.625, 0.082, 8.2, 0.085),
                (0.655, 0.062, 7.8, 0.085), (0.670, 0.036, 7.5, 0.085), (ROTOR_R, 0.012, 7.5, 0.085))
    foil = ((0.00, 0.00), (0.06, 0.34), (0.20, 0.52), (0.45, 0.48), (0.72, 0.28), (1.00, 0.02), (0.72, -0.06),
            (0.45, -0.16), (0.20, -0.24), (0.06, -0.20))
    for k in range(3):
        rings, tips = [], []
        for r, chord, twist, thick in stations:
            t = math.radians(twist)
            ring_ = []
            for u, v in foil:
                along, up = (0.34 - u) * chord, v * chord * thick * 1.6
                ring_.append(Vector((r, up * math.cos(t) + along * math.sin(t), along * math.cos(t) - up * math.sin(t))))
            (tips if r >= 0.625 else rings).append(ring_)
        turn = rot(Y, 120 * k)
        loft(part, rings + tips[:1], m["carbon"], matrix=turn)
        loft(part, tips, m["orange"], matrix=turn)
        tube(part, turn @ Vector((0.03, 0, 0)), turn @ Vector((0.11, 0, 0)), 0.020, m["alu"], 14)
        disc(part, turn @ Vector((0.085, 0, 0)), turn.to_3x3() @ X, 0.027, 0.028, m["graphite"], 16, 0.005)
    lathe(part, [(0, -0.030), (0.048, -0.030), (0.056, -0.018), (0.056, 0.018), (0.045, 0.030), (0, 0.030)], m["graphite"], 32)
    lathe(part, [(0, 0.030), (0.036, 0.030), (0.030, 0.052), (0.016, 0.066), (0, 0.070)], m["alu"], 32)
    for k in range(6):
        a = math.pi * k / 3
        disc(part, (0.042 * math.cos(a), 0.033, 0.042 * math.sin(a)), Y, 0.006, 0.008, m["alu"], 8, 0.001)
    return part.mirrored() if mirror else part


def superellipse(z, half_w, low, high, power=3.4, count=56, inset=0.0):
    """Secção arredondada da carroçaria em torno do eixo z; o fundo é mais chato."""
    mid, half_h = (low + high) / 2, (high - low) / 2
    out = []
    for i in range(count):
        a = 2 * math.pi * (i + 0.5) / count
        c, s = math.cos(a), math.sin(a)
        p = power if s > 0 else power * 1.7
        x = math.copysign(abs(c) ** (2 / p), c) * (half_w + inset)
        y = mid + math.copysign(abs(s) ** (2 / p), s) * (half_h + inset)
        out.append(Vector((x, y, z)))
    return out


HULL = ((-1.50, 0.34, 0.20, 0.72), (-1.42, 0.45, 0.12, 0.80), (-1.20, 0.53, 0.07, 0.86), (-0.70, 0.56, 0.05, 0.89),
        (0.40, 0.56, 0.05, 0.89), (0.95, 0.55, 0.06, 0.87), (1.30, 0.50, 0.09, 0.81), (1.55, 0.40, 0.15, 0.70),
        (1.68, 0.28, 0.21, 0.58), (1.74, 0.14, 0.29, 0.48))


def hull_at(z):
    for (z0, *a), (z1, *b) in zip(HULL, HULL[1:]):
        if z0 <= z <= z1:
            t = (z - z0) / (z1 - z0)
            return [u + (v - u) * t for u, v in zip(a, b)]
    return list(HULL[-1][1:])


def octo_body():
    m = octo_paint()
    foam, white, gold, graphite, alu, dark = (m[k] for k in ("foam", "white", "gold", "graphite", "alu", "dark"))
    part = Part()
    # Casco isolado, com o nariz branco.
    split = 6
    loft(part, [superellipse(z, w, lo, hi) for z, w, lo, hi in HULL[:split + 1]], foam)
    loft(part, [superellipse(z, w, lo, hi) for z, w, lo, hi in HULL[split:]], white)
    # Cintas sobre as juntas do isolamento.
    for z, mat, wide in ((-1.20, graphite, 0.045), (-0.48, alu, 0.022), (0.30, alu, 0.022), (0.95, graphite, 0.045), (1.30, alu, 0.022)):
        loft(part, [superellipse(z + d, *hull_at(z + d), inset=h) for d, h in
                    ((-wide / 2, 0.001), (-wide / 2 + 0.005, 0.011), (wide / 2 - 0.005, 0.011), (wide / 2, 0.001))], mat, cap=False)
    # Coberta superior, painéis laterais e escotilhas.
    box(part, (0.62, 0.035, 1.75), (0, 0.892, -0.10), white, 0.012)
    for z in (-0.82, -0.44, -0.06, 0.32, 0.66):
        box(part, (0.50, 0.012, 0.012), (0, 0.912, z), alu, 0.003)
        for x in (-0.28, 0.28):
            disc(part, (x, 0.912, z), Y, 0.011, 0.012, alu, 10, 0.002)
    for sx in (-1, 1):
        box(part, (0.035, 0.36, 0.60), (sx * 0.557, 0.47, 0.02), gold, 0.015)
        for z in (-0.285, 0.325):
            box(part, (0.042, 0.39, 0.022), (sx * 0.562, 0.47, z), graphite, 0.006)
        for y in (0.28, 0.66):
            box(part, (0.042, 0.022, 0.63), (sx * 0.562, y, 0.02), graphite, 0.006)
        for i in range(9):
            box(part, (0.022, 0.30, 0.018), (sx * 0.558, 0.47, -0.45 - 0.052 * i), dark if i % 2 else alu, 0.004)
        disc(part, (sx * 0.545, 0.45, 0.62), X, 0.115, 0.05, white, 40, 0.014)
        ring(part, (sx * 0.572, 0.45, 0.62), X, 0.085, 0.008, graphite, 40, 8)
        for k in range(8):
            a = math.pi * k / 4
            disc(part, (sx * 0.570, 0.45 + 0.101 * math.sin(a), 0.62 + 0.101 * math.cos(a)), X, 0.008, 0.01, alu, 8, 0.001)
        # Cablagem ao longo do ventre.
        sweep(part, [(sx * 0.42, 0.085, -1.15), (sx * 0.46, 0.070, -0.4), (sx * 0.45, 0.075, 0.5), (sx * 0.36, 0.12, 1.2)],
              0.016, dark, 10, 0.3)

    # Braços dos rotores, escoras e motores.
    for sx in (-1, 1):
        for sz in (-1, 1):
            root = Vector((sx * 0.45, 0.555, sz * 0.93))
            tip = Vector((sx * ARM_X, 0.555, sz * ARM_Z))
            along = (tip - root).normalized()
            side = along.cross(Y).normalized()
            rings = []
            for t, chord, tall in ((0.0, 0.30, 0.12), (0.18, 0.21, 0.085), (0.6, 0.165, 0.068), (1.0, 0.14, 0.062)):
                c = root.lerp(tip, t)
                rings.append([c + side * (math.cos(a) * chord / 2) + Y * (math.sin(a) * tall / 2)
                              for a in (2 * math.pi * i / 32 for i in range(32))])
            loft(part, rings, white)
            disc(part, root.lerp(tip, 0.20), along, 0.078, 0.05, graphite, 32, 0.008)
            tube(part, (sx * 0.46, 0.14, sz * 0.93), root.lerp(tip, 0.60) - Y * 0.03, 0.026, graphite, 16)
            disc(part, (sx * 0.475, 0.155, sz * 0.93), X, 0.052, 0.07, alu, 24)
            disc(part, (sx * 0.52, 0.56, sz * 0.94), along, 0.12, 0.09, graphite, 32, 0.015)
            # Carenagem do par de motores.
            pod = move((tip.x, 0, tip.z))
            lathe(part, [(0, 0.385), (0.066, 0.385), (0.088, 0.41), (0.102, 0.48), (0.108, 0.555), (0.102, 0.63),
                         (0.088, 0.70), (0.066, 0.725), (0, 0.725)], white, 40, pod)
            for y in (0.412, 0.698):
                lathe(part, [(0.085, y - 0.014), (0.099, y - 0.014), (0.101, y), (0.099, y + 0.014), (0.085, y + 0.014),
                             (0.085, y - 0.014)], graphite, 40, pod)
            ring(part, (tip.x, 0.555, tip.z), Y, 0.108, 0.006, m["orange"], 40, 8)
            tube(part, (tip.x, 0.72, tip.z), (tip.x, UPPER_Y - 0.02, tip.z), 0.020, alu, 16)
            tube(part, (tip.x, LOWER_Y + 0.02, tip.z), (tip.x, 0.39, tip.z), 0.020, alu, 16)

    # Esquis com quatro apoios em x = z = ±0,92, a 0,25 abaixo da origem.
    for sx in (-1, 1):
        x = sx * 0.92
        sweep(part, [(x, -0.085, 1.46), (x, -0.195, 1.20), (x, -0.200, 1.02), (x, -0.200, -1.02), (x, -0.195, -1.20),
                     (x, -0.100, -1.40)], 0.038, graphite, 20, 0.14)
        for z in (-0.92, 0.92):
            lathe(part, [(0, -0.25), (0.070, -0.25), (0.082, -0.236), (0.082, -0.224), (0.048, -0.19), (0, -0.19)],
                  alu, 32, move((x, 0, z)))
        for z in (-0.62, 0.62):
            sweep(part, [(sx * 0.44, 0.13, z * 0.82), (sx * 0.62, 0.07, z), (x, -0.19, z * 1.12)], 0.030, white, 16, 0.16)
            disc(part, (x, -0.195, z * 1.12), Z, 0.052, 0.085, alu, 24)
            disc(part, (sx * 0.455, 0.127, z * 0.825), X, 0.055, 0.075, graphite, 24)
        tube(part, (sx * 0.50, 0.11, -0.50), (sx * 0.78, -0.08, 0.68), 0.011, alu, 10)
        # Broca de amostragem presa a cada esqui.
        tube(part, (x, -0.135, -0.16), (x, -0.135, 0.16), 0.048, gold, 24)
        for z in (-0.17, 0.17):
            disc(part, (x, -0.135, z), Z, 0.055, 0.03, graphite, 24)
        lathe(part, [(0, -0.247), (0.012, -0.225), (0.024, -0.215), (0.024, -0.17), (0, -0.17)], alu, 20, move((x, 0, 0.0)))
        sweep(part, [(x, -0.10, -0.17), (sx * 0.70, 0.02, -0.34), (sx * 0.44, 0.09, -0.30)], 0.018, dark, 10, 0.12)

    # Antena de alto ganho: prato plano redondo sobre suporte orientável.
    base = Vector((0, 0.91, -0.34))
    lathe(part, [(0, 0), (0.12, 0), (0.12, 0.04), (0.075, 0.065), (0, 0.065)], graphite, 40, move(base))
    tube(part, base + Y * 0.06, base + Vector((0, 0.40, 0.0)), 0.045, white, 24)
    for x in (-0.10, 0.10):
        box(part, (0.035, 0.17, 0.09), (x, 1.36, -0.34), alu, 0.012)
    disc(part, (0, 1.385, -0.34), X, 0.032, 0.24, graphite, 24)
    dish = move((0, 1.445, -0.34)) @ rot(X, -6)
    lathe(part, [(0, -0.045), (0.16, -0.045), (0.47, -0.010), (0.485, 0.004), (0.47, 0.016), (0, 0.016)], white, 72, dish)
    ring(part, dish @ Vector((0, 0.006, 0)), dish.to_3x3() @ Y, 0.484, 0.011, alu, 72, 8)
    for r in (0.34, 0.19):
        ring(part, dish @ Vector((0, 0.018, 0)), dish.to_3x3() @ Y, r, 0.0045, alu, 64, 6)
    for k in range(12):
        a = math.pi * k / 6
        tube(part, dish @ Vector((0.06 * math.cos(a), 0.018, 0.06 * math.sin(a))),
             dish @ Vector((0.34 * math.cos(a), 0.018, 0.34 * math.sin(a))), 0.0028, graphite, 6)
    lathe(part, [(0, 0.016), (0.055, 0.016), (0.040, 0.040), (0, 0.048)], gold, 32, dish)
    sweep(part, [(0.11, 0.91, -0.34), (0.11, 1.05, -0.25), (0.05, 1.25, -0.30)], 0.012, dark, 10, 0.08)

    # Cabeça de câmaras no nariz e sensores.
    tube(part, (0, 0.82, 1.14), (0, 1.09, 1.20), 0.032, white, 20)
    disc(part, (0, 0.89, 1.156), Y, 0.055, 0.04, graphite, 32)
    box(part, (0.40, 0.13, 0.15), (0, 1.14, 1.22), white, 0.040)
    box(part, (0.42, 0.022, 0.17), (0, 1.212, 1.225), graphite, 0.008)
    for x, r in ((-0.13, 0.040), (0.0, 0.028), (0.13, 0.040)):
        disc(part, (x, 1.14, 1.305), Z, r + 0.012, 0.035, graphite, 32, 0.006)
        disc(part, (x, 1.14, 1.325), Z, r * 0.8, 0.008, m["lens"], 32, 0.002)
    box(part, (0.56, 0.15, 0.085), (0, 0.405, 1.736), graphite, 0.030)
    box(part, (0.20, 0.095, 0.012), (0.13, 0.405, 1.782), m["lens"], 0.004)
    for x, y, r in ((-0.17, 0.405, 0.052), (-0.055, 0.432, 0.022), (-0.055, 0.378, 0.022)):
        disc(part, (x, y, 1.782), Z, r, 0.030, alu, 36, 0.007)
        disc(part, (x, y, 1.799), Z, r * 0.70, 0.008, m["lens"], 32, 0.002)
    for x in (-0.255, 0.255):
        for y in (0.355, 0.455):
            disc(part, (x, y, 1.780), Z, 0.009, 0.008, alu, 10, 0.002)
    lathe(part, [(0, -0.07), (0.07, -0.055), (0.095, 0), (0.095, 0.04), (0, 0.04)], graphite, 32, move((0, 0.08, 1.05)))
    disc(part, (0, 0.04, 1.13), Vector((0, -0.45, 0.9)), 0.040, 0.03, m["lens"], 24, 0.004)
    # Hastes meteorológicas.
    for x, z, h in ((-0.34, 0.66, 1.22), (0.34, -0.98, 1.16)):
        tube(part, (x, 0.88, z), (x, h, z), 0.012, alu, 12)
        for dx, dz in ((0.10, 0.0), (-0.05, 0.087), (-0.05, -0.087)):
            tube(part, (x, h - 0.02, z), (x + dx, h, z + dz), 0.005, alu, 8)
            disc(part, (x + dx, h + 0.012, z + dz), Y, 0.012, 0.026, dark, 12, 0.003)
    # Caixas de instrumentos no ventre.
    for x, z, w, d, mat in ((-0.20, 0.45, 0.30, 0.38, gold), (0.22, 0.20, 0.26, 0.55, graphite), (-0.10, -0.55, 0.50, 0.40, gold)):
        box(part, (w, 0.085, d), (x, 0.050, z), mat, 0.028)
        box(part, (w * 0.7, 0.014, d * 0.7), (x, 0.004, z), alu, 0.004)

    # RTG à cauda, inclinado, com alhetas.
    axis = Vector((0, 0.20, -1)).normalized()
    start = Vector((0, 0.48, -1.46))
    seat = frame(start, axis) @ rot(X, 90)
    lathe(part, [(0, 0), (0.17, 0), (0.19, 0.035), (0.19, 0.075), (0.12, 0.10), (0.12, 0.13), (0, 0.13)], graphite, 40, seat)
    lathe(part, [(0, 0.12), (0.165, 0.12), (0.18, 0.145), (0.18, 0.55), (0.165, 0.575), (0.09, 0.60), (0.09, 0.63), (0, 0.63)],
          m["radiator"], 48, seat)
    for k in range(12):
        turn = seat @ rot(Y, 30 * k + 15)
        loft(part, [[turn @ Vector((x, h, z)) for x, h in ((0.17, 0.15), (0.315, 0.20), (0.315, 0.50), (0.17, 0.545))]
                    for z in (-0.007, 0.007)], m["radiator"])
        tube(part, turn @ Vector((0.314, 0.20, 0)), turn @ Vector((0.314, 0.50, 0)), 0.009, alu, 8)
    for h in (0.155, 0.54):
        ring(part, seat @ Vector((0, h, 0)), axis, 0.183, 0.011, alu, 48, 8)
    for k in range(3):
        a = 2 * math.pi * k / 3
        tube(part, (0.30 * math.sin(a), 0.46 + 0.24 * math.cos(a), -1.38), seat @ Vector((0.16 * math.sin(a), 0.11, 0.16 * math.cos(a))),
             0.018, alu, 12)
    return part


def octo(repo, out):
    reset()
    textured_uv(node("Body", (0, 0, 0), octo_body()), 0.8)
    shared = {}
    index = 0
    for level, y in enumerate((UPPER_Y, LOWER_Y)):
        for tag, sx, sz in CORNERS:
            # Pás espelhadas rodam no sentido positivo em torno de +y (como em m28_rotorcraft.gd):
            # pares coaxiais contrarrotativos e lados opostos alternados.
            mirror = (sx > 0) != bool(level)
            at = (sx * ARM_X, y, sz * ARM_Z)
            name = "Rotor_%d" % index
            if mirror not in shared:
                placed = Part()
                placed.merge(octo_blade(mirror), move(at))
                shared[mirror] = node(name, at, placed).data
            else:
                node(name, at, None, mesh=shared[mirror])
            index += 1
    export(repo / "octo.glb")
    return repo / "octo.glb"


# ---------------------------------------------------------------- principal

MODELS = {"lrv": lrv, "dune": dune, "octo": octo, "lm": lm, "ingenuity": ingenuity}


def main():
    args = sys.argv[sys.argv.index("--") + 1:]
    repo, out, wanted = Path(args[0]), Path(args[1]), args[2:] or list(MODELS)
    repo.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    made = [MODELS[name](repo, out) for name in wanted]
    for path in made:
        report(path)


if __name__ == "__main__":
    main()
