extends "res://scripts/m23_rover.gd"

# NASA/JPL-Caltech, Mars Perseverance Rover. Modelo local para visualização.
const FILE := "D:/Dev/BuildCache/vv-play/m24/perseverance.glb"
const SHA := "484f00aa5d3739b127b6d413e77149a2d74ae87b76ae57463c4b91965ffb4990"

func _ready() -> void:
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if FileAccess.get_sha256(FILE)!=SHA or doc.append_from_file(FILE,state)!=OK:
		get_tree().quit(4)
		return
	var model := doc.generate_scene(state) as Node3D
	add_child(model)
	model.rotation.y = PI
	var axle := model.find_child("Wheels_objs",true,false) as MeshInstance3D
	if axle==null:
		get_tree().quit(5)
		return
	for z in [-1.1297,-0.055,1.1297]:
		for side in [-1,1]:
			var wheel := MeshInstance3D.new()
			var pieces := ArrayMesh.new()
			for i in axle.mesh.get_surface_count():
				var arrays := axle.mesh.surface_get_arrays(i)
				var verts: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
				var ids: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
				var selected := PackedInt32Array()
				for j in ids:
					if verts[j].x*side>0 and abs(verts[j].z-z)<0.35:
						selected.append(j)
				arrays[Mesh.ARRAY_INDEX] = selected
				for j in verts.size(): verts[j].z -= z
				arrays[Mesh.ARRAY_VERTEX] = verts
				pieces.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES,arrays)
				pieces.surface_set_material(i,axle.mesh.surface_get_material(i))
			wheel.mesh = pieces
			axle.get_parent().add_child(wheel)
			wheel.position = axle.position+Vector3(0,0,z)
			wheels.append(wheel)
	axle.hide()

func roll(distance: float) -> void:
	for w in wheels: w.rotate_x(distance/0.263)
