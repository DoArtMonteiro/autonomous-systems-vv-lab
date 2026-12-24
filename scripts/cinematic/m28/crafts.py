"""Modelos ilustrativos do saltador e do módulo do M28, gerados por código. Não copiam veículos reais.

    blender --factory-startup --background --python crafts.py -- <pasta>

Eixo z a partir do plano da tubeira, em metros, com as dimensões de src/bin/vv_horizon/flight.rs.
As pernas são desenhadas pela cena, porque dependem do contacto com o solo.
"""
import math
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

MATERIALS = {
    "steel": ((0.62, 0.63, 0.65), 0.95, 0.30), "white": ((0.80, 0.80, 0.78), 0.0, 0.48),
    "foil": ((0.83, 0.52, 0.16), 1.0, 0.34), "dark": ((0.045, 0.047, 0.052), 0.2, 0.62),
    "bell": ((0.20, 0.17, 0.15), 0.9, 0.38), "glass": ((0.02, 0.03, 0.045), 0.3, 0.06),
    "orange": ((0.78, 0.22, 0.05), 0.0, 0.5), "grey": ((0.36, 0.37, 0.39), 0.4, 0.5),
}


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for name, (color, metal, rough) in MATERIALS.items():
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        shader = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value = (*color, 1)
        shader.inputs["Metallic"].default_value = metal
        shader.inputs["Roughness"].default_value = rough


def add(bm, material, smooth=30, bevel=0.0):
    mesh = bpy.data.meshes.new("part")
    bm.to_mesh(mesh)
    bm.free()
    item = bpy.data.objects.new("part", mesh)
    bpy.context.collection.objects.link(item)
    mesh.materials.append(bpy.data.materials[material])
    bpy.context.view_layer.objects.active = item
    bpy.ops.object.select_all(action="DESELECT")
    item.select_set(True)
    if bevel:
        mod = item.modifiers.new("bevel", "BEVEL")
        mod.width, mod.segments, mod.limit_method = bevel, 2, "ANGLE"
        bpy.ops.object.modifier_apply(modifier="bevel")
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(smooth))
    return item


def lathe(profile, material, sides=64, smooth=35, at=(0, 0, 0), turn=None):
    bm = bmesh.new()
    rings = []
    for r, z in profile:
        if r < 1e-4:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            rings.append([bm.verts.new((r * math.cos(a), r * math.sin(a), z))
                          for a in (2 * math.pi * (i + 0.5) / sides for i in range(sides))])
    for low, high in zip(rings, rings[1:]):
        for i in range(sides):
            j = (i + 1) % sides
            face = [low[i % len(low)], low[j % len(low)], high[j % len(high)], high[i % len(high)]]
            face = list(dict.fromkeys(face))
            if len(face) > 2:
                bm.faces.new(face)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.transform(Matrix.Translation(at) @ (turn or Matrix.Identity(4)))
    return add(bm, material, smooth)


def tube(a, b, radius, material, sides=14):
    a, b = Vector(a), Vector(b)
    turn = (b - a).to_track_quat("Z", "Y").to_matrix().to_4x4()
    return lathe([(0, 0), (radius, 0), (radius, (b - a).length), (0, (b - a).length)], material, sides, at=a, turn=turn)


def box(size, at, material, yaw=0.0, bevel=0.02, pitch=0.0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bm.transform(Matrix.Translation(at) @ Matrix.Rotation(yaw, 4, "Z") @ Matrix.Rotation(pitch, 4, "Y") @ Matrix.Diagonal((*size, 1)))
    return add(bm, material, 30, bevel)


def polar(r, angle, z):
    return (r * math.cos(angle), r * math.sin(angle), z)


def bell(r, z0, z1, throat, material="bell", at=(0, 0)):
    outer = [(throat + (r - throat) * math.sin(t * math.pi / 2) ** 0.8, z1 + (z0 - z1) * t) for t in (i / 14 for i in range(15))]
    inner = [(max(0.02, a - 0.025), z) for a, z in reversed(outer)]
    lathe([(throat * 0.6, z1 + 0.25), *outer, *inner, (0, z1)], material, 48, 60, at=(*at, 0))
    for t in (0.35, 0.62, 0.97):
        a, z = outer[int(t * 14)]
        lathe([(a, z - 0.02), (a + 0.03, z - 0.02), (a + 0.03, z + 0.02), (a, z + 0.02)], "steel", 48, 30, at=(*at, 0))


def pod(r, angle, z, scale=1.0):
    box((0.30 * scale, 0.34 * scale, 0.34 * scale), polar(r, angle, z), "grey", angle, 0.03)
    c = Vector(polar(r + 0.05 * scale, angle, z))
    side = Vector((-math.sin(angle), math.cos(angle), 0))
    for way in (side, -side, Vector((0, 0, 1)), Vector((0, 0, -1))):
        turn = (-way).to_track_quat("Z", "Y").to_matrix().to_4x4()
        start = c + way * 0.34 * scale
        lathe([(0.075 * scale, 0), (0.03 * scale, 0.16 * scale), (0, 0.16 * scale)], "bell", 16, 40, at=start, turn=turn)


def export(path):
    bpy.ops.object.select_all(action="SELECT")
    bpy.context.view_layer.objects.active = bpy.context.selected_objects[0]
    bpy.ops.object.join()
    bpy.context.active_object.name = path.stem
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB")
    print(path.name, len(bpy.context.active_object.data.polygons), "faces", path.stat().st_size, "bytes")


def saltador(path):
    reset()
    r = 1.15
    # Tanques de aço com juntas, secção interna branca e nariz em ogiva.
    seams = [2.0, 3.35, 4.7, 6.05, 7.4]
    profile = [(0.9, 1.35), (r, 1.62)]
    for z in seams:
        profile += [(r, z - 0.045), (r + 0.022, z - 0.03), (r + 0.022, z + 0.03), (r, z + 0.045)]
    lathe([*profile, (r, 8.2)], "steel")
    lathe([(r, 8.2), (r + 0.03, 8.22), (r + 0.03, 8.42), (r, 8.44), (r, 10.4)], "white")
    nose = [(r * math.sqrt(max(0, 1 - t**2.1)), 10.4 + 2.5 * t) for t in (i / 18 for i in range(19))]
    lathe(nose, "white")
    lathe([(0.0, 12.86), (0.05, 12.86), (0.03, 13.35), (0, 13.4)], "dark", 12)
    lathe([(r + 0.004, 9.0), (r + 0.004, 9.35)], "orange")
    lathe([(r + 0.004, 10.05), (r + 0.004, 10.12)], "dark")
    lathe([(0, 1.35), (0.9, 1.35), (1.0, 1.05), (0.78, 0.92), (0, 0.92)], "dark")
    bell(0.62, 0.0, 1.0, 0.19)
    for k in range(4):
        a = math.pi / 4 + k * math.pi / 2
        # Carenagens das dobradiças das pernas.
        box((0.30, 0.52, 1.15), polar(r + 0.08, a, 1.75), "grey", a, 0.05)
        box((0.20, 0.30, 0.42), polar(r + 0.05, a, 5.2), "grey", a, 0.04)
        b = k * math.pi / 2
        pod(r + 0.12, b, 9.72, 0.8)
        tube(polar(0.30, b, 1.0), polar(0.80, b + 0.4, 1.45), 0.045, "steel")
    for a in (0.35, 0.47):
        tube(polar(r + 0.05, a, 1.7), polar(r + 0.05, a, 8.3), 0.045, "white", 10)
    for z in seams:
        box((0.12, 0.34, 0.07), polar(r + 0.05, 0.41, z + 0.3), "grey", 0.41, 0.01)
    for k in range(9):
        a, z = 2.9, 8.7 + 0.0 * k
        box((0.05, 0.40, 0.035), polar(r + 0.09, a, 2.3 + 0.68 * k), "grey", a, 0.0)
    box((0.03, 0.62, 0.95), polar(r + 0.005, 2.9, z + 0.9), "grey", 2.9, 0.02)
    export(path)


def modulo(path):
    reset()
    # Andar de descida octogonal com folha dourada e quatro tanques à vista.
    lathe([(0, 0.95), (1.95, 0.95), (2.22, 1.2), (2.22, 2.25), (1.95, 2.5), (0, 2.5)], "foil", 8, 20)
    for k in range(8):
        a = k * math.pi / 4 + math.pi / 8
        tube(polar(2.23, a, 1.18), polar(2.23, a, 2.28), 0.045, "steel", 8)
        n = k * math.pi / 4
        box((0.04, 1.15, 0.72), polar(2.06, n, 1.72), "dark" if k % 2 else "foil", n, 0.03)
    lathe([(0, 2.5), (2.05, 2.5), (2.05, 2.6), (0, 2.6)], "grey", 8, 20)
    bell(0.78, 0.0, 1.0, 0.22)
    for k in range(4):
        a = k * math.pi / 2
        ball = [(0.62 * math.sin(t), 3.12 - 0.62 * math.cos(t)) for t in (math.pi * i / 20 for i in range(21))]
        lathe(ball, "foil" if k % 2 else "white", 32, 60, at=(1.42 * math.cos(a), 1.42 * math.sin(a), 0))
        d = a + math.pi / 4
        box((0.36, 0.62, 0.62), polar(2.12, d, 1.85), "grey", d, 0.05)
        pod(1.72, d, 4.35, 1.0)
        tube(polar(1.0, d, 4.35), polar(1.62, d, 4.35), 0.05, "steel")
    # Cabina: cilindro com anéis, janelas inclinadas, escotilha e túnel de acoplagem.
    lathe([(0, 2.6), (1.12, 2.6), (1.28, 2.85), (1.28, 3.55), (1.34, 3.6), (1.34, 3.72), (1.28, 3.77),
           (1.28, 4.75), (1.05, 5.3), (0.62, 5.55), (0.62, 5.9), (0.52, 5.95), (0.52, 6.0), (0, 6.0)], "white", 48, 28)
    for side in (-1, 1):
        a = side * 0.42
        box((0.07, 0.56, 0.50), polar(1.245, a, 4.42), "dark", a, 0.05, -0.08)
        box((0.05, 0.44, 0.38), polar(1.282, a, 4.42), "glass", a, 0.04, -0.08)
    box((0.08, 0.82, 0.95), polar(1.25, 0, 3.42), "grey", 0, 0.06)
    box((0.05, 0.16, 0.05), polar(1.33, 0.22, 3.42), "steel", 0.22, 0.01)
    lathe([(0.66, 5.62), (0.70, 5.62), (0.70, 5.70), (0.66, 5.70)], "orange", 40)
    # Escada, antena e radiadores.
    for y in (-0.24, 0.24):
        tube((2.05, y, 2.62), (2.62, y, 0.35), 0.03, "steel", 8)
    for k in range(7):
        t = (k + 0.5) / 7
        tube((2.05 + 0.57 * t, -0.24, 2.62 - 2.27 * t), (2.05 + 0.57 * t, 0.24, 2.62 - 2.27 * t), 0.022, "steel", 8)
    tube((0, -0.95, 5.35), (0, -1.55, 6.05), 0.035, "steel", 8)
    dish = [(0.62 * t, 0.26 * t * t) for t in (i / 10 for i in range(11))]
    turn = Matrix.Rotation(math.radians(38), 4, "X")
    lathe([*dish, *[(max(0, a - 0.012), z + 0.02) for a, z in reversed(dish)]], "white", 40, 60, at=(0, -1.55, 6.05), turn=turn)
    tube((0, -1.55, 6.05), Vector((0, -1.55, 6.05)) + turn.to_3x3() @ Vector((0, 0, 0.42)), 0.018, "dark", 8)
    for a in (2.2, 4.1):
        box((0.04, 0.95, 0.85), polar(1.31, a, 4.15), "steel", a, 0.02)
        for k in range(5):
            box((0.03, 0.9, 0.03), polar(1.345, a, 3.82 + 0.165 * k), "grey", a, 0.0)
    tube(polar(0.9, 1.2, 5.3), polar(0.9, 1.2, 6.6), 0.014, "steel", 6)
    export(path)


folder = Path(sys.argv[sys.argv.index("--") + 1])
folder.mkdir(parents=True, exist_ok=True)
saltador(folder / "saltador.glb")
modulo(folder / "modulo.glb")
