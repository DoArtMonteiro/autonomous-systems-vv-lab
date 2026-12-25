"""Separa a suspensão do modelo NASA/JPL-Caltech em peças articuladas.

Uso: blender -b --factory-startup -P rig.py -- ORIGEM.glb DESTINO.glb
O modelo derivado fica fora do repositório. Os eixos foram lidos da geometria.
"""
import bmesh
import bpy
import hashlib
from mathutils import Matrix, Vector
from pathlib import Path
import sys

SOURCE, TARGET = sys.argv[sys.argv.index("--") + 1:]
SHA = "484f00aa5d3739b127b6d413e77149a2d74ae87b76ae57463c4b91965ffb4990"
# Coordenadas do Blender: x lateral, -y em frente, z para cima.
ROCKER = (0.80, -0.215, 0.895)
BOGIE = (0.85, 0.545, 0.665)
STEER = {"F": (1.065, -1.0947), "R": (1.065, 1.1647)}
WHEEL_Y = {"F": -1.0947, "M": 0.09, "R": 1.1647}
WHEEL = (1.10, 0.26375)


def islands(obj):
    parent = {}

    def find(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    ids = [tuple(round(c, 4) for c in v.co) for v in obj.data.vertices]
    for polygon in obj.data.polygons:
        first = find(ids[polygon.vertices[0]])
        for index in polygon.vertices[1:]:
            parent[find(ids[index])] = first
    points = {}
    for vertex, key in zip(obj.data.vertices, ids):
        points.setdefault(find(key), []).append(obj.matrix_world @ vertex.co)
    centres = {}
    for root, items in points.items():
        low = [min(p[k] for p in items) for k in range(3)]
        high = [max(p[k] for p in items) for k in range(3)]
        centres[root] = [(a + b) / 2 for a, b in zip(low, high)]
    return [centres[find(ids[p.vertices[0]])] for p in obj.data.polygons]


def suspension_part(centre):
    x, y, z = centre
    side = "L" if x > 0 else "R"
    if z > 1.05 and 0.0 < y < 0.3:
        return "Diff"
    if y < -0.98:
        return "Steer_F" + side
    if y > 1.05:
        return "Steer_R" + side
    if z < 0.6 or (abs(x) > 0.87 and y > 0.3):
        return "Bogie_" + side
    return "Rocker_" + side


def wheel_part(centre):
    axle = min(WHEEL_Y, key=lambda k: abs(WHEEL_Y[k] - centre[1]))
    return "Wheel_" + axle + ("L" if centre[0] > 0 else "R")


def split(obj, classify):
    names = [classify(c) for c in islands(obj)]
    result = {}
    for name in sorted(set(names)):
        copy = obj.copy()
        copy.data = obj.data.copy()
        bpy.context.collection.objects.link(copy)
        mesh = bmesh.new()
        mesh.from_mesh(copy.data)
        mesh.faces.ensure_lookup_table()
        bmesh.ops.delete(mesh, geom=[f for f in mesh.faces if names[f.index] != name], context="FACES")
        mesh.to_mesh(copy.data)
        mesh.free()
        copy.name = name
        result[name] = copy
    bpy.data.objects.remove(obj)
    return result


def pivot(name):
    side = 1 if name.endswith("L") else -1
    if name == "Diff":
        return (0, 0.145, 1.165)
    if name.startswith("Rocker"):
        return (ROCKER[0] * side, *ROCKER[1:])
    if name.startswith("Bogie"):
        return (BOGIE[0] * side, *BOGIE[1:])
    axle = name[-2]
    if name.startswith("Steer"):
        return (STEER[axle][0] * side, STEER[axle][1], 0.62)
    return (WHEEL[0] * side, WHEEL_Y[axle], WHEEL[1])


def main():
    if hashlib.sha256(Path(SOURCE).read_bytes()).hexdigest() != SHA:
        raise SystemExit("Modelo de origem inesperado")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=SOURCE)
    parts = split(bpy.data.objects["suspension"], suspension_part)
    parts |= split(bpy.data.objects["Wheels_objs"], wheel_part)
    for name, obj in parts.items():
        matrix = obj.matrix_world.copy()
        obj.parent = None
        obj.data.transform(matrix)
        origin = Vector(pivot(name))
        obj.data.transform(Matrix.Translation(-origin))
        obj.matrix_world = Matrix.Translation(origin)
    chassis = bpy.data.objects.new("Chassis", None)
    bpy.context.collection.objects.link(chassis)
    bpy.context.view_layer.update()
    for obj in list(bpy.data.objects):
        if obj.parent is None and obj is not chassis and obj.name not in parts:
            matrix = obj.matrix_world.copy()
            obj.parent = chassis
            obj.matrix_world = matrix
    for name, obj in parts.items():
        print("PEÇA", name, len(obj.data.polygons), [round(v, 3) for v in obj.location])
    bpy.ops.export_scene.gltf(filepath=TARGET, export_format="GLB", export_yup=True,
                              export_animations=False)
    print("SHA", hashlib.sha256(Path(TARGET).read_bytes()).hexdigest())


main()
