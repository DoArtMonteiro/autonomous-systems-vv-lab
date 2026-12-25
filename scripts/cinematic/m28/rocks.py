"""Pedras do M28 com três níveis de detalhe, a partir das digitalizações CC0 da Poly Haven.

    blender --factory-startup --background --python rocks.py -- <saida.glb>

As originais têm cerca de 20 000 triângulos por exemplar e nenhum nível de detalhe: 980 pedras e quatro
cascatas de sombra levavam o M25 a 33 milhões de primitivas por imagem.
"""
from pathlib import Path
import sys

import bpy

SOURCE = Path(__file__).resolve().parents[3] / "desktop/cinematic/assets/cc0/rocks"
MODELS = ("namaqualand_boulder_03", "namaqualand_boulder_05", "namaqualand_boulder_06", "namaqualand_boulders_01")
LEVELS = (5000, 900, 140)

bpy.ops.wm.read_factory_settings(use_empty=True)
for index, name in enumerate(MODELS):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(SOURCE / name / f"{name}.glb"))
    parts = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    # O M25 usava a primeira malha de cada ficheiro.
    base = parts[0]
    bpy.ops.object.select_all(action="DESELECT")
    base.select_set(True)
    bpy.context.view_layer.objects.active = base
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    total = sum(len(p.vertices) - 2 for p in base.data.polygons)
    for level, target in enumerate(LEVELS):
        copy = base.copy()
        copy.data = base.data.copy()
        copy.name = copy.data.name = f"rock{index}_{level}"
        bpy.context.collection.objects.link(copy)
        bpy.context.view_layer.objects.active = copy
        bpy.ops.object.select_all(action="DESELECT")
        copy.select_set(True)
        reduce = copy.modifiers.new("reduce", "DECIMATE")
        reduce.ratio = min(1.0, target / total)
        bpy.ops.object.modifier_apply(modifier="reduce")
        print(copy.name, total, "->", len(copy.data.polygons))
    for item in set(bpy.data.objects) - before:
        if not item.name.startswith("rock"):
            bpy.data.objects.remove(item)
for image in bpy.data.images:
    if image.size[0] > 1024:
        image.scale(1024, 1024)
output = Path(sys.argv[sys.argv.index("--") + 1])
output.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.export_scene.gltf(filepath=str(output), export_format="GLB", export_image_format="JPEG", export_jpeg_quality=88)
print("bytes", output.stat().st_size)
