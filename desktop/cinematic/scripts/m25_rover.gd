extends Node3D
## Modelo Perseverance (NASA/JPL-Caltech) com suspensão e direção articuladas.
## As peças vêm de scripts/cinematic/m25/rig.py. O ficheiro derivado não segue no repositório.

const FILE := "D:/Dev/BuildCache/vv-play/m25/rover25.glb"
const SHA := "758c5b85220839575d66ecadb7adc9026bbb4ac904c48ebbbd617623f1a3d7ac"
const Suspension := preload("res://scripts/m25_suspension.gd")

var suspension := Suspension.new()
var chassis := Node3D.new()
var _rockers: Array[Node3D] = []
var _bogies: Array[Node3D] = []
var _steers: Array[Node3D] = [null, null, null, null, null, null]
var _wheels: Array[Node3D] = [null, null, null, null, null, null]
var _bar: Node3D


func build(terrain) -> bool:
	suspension.terrain = terrain
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if FileAccess.get_sha256(FILE) != SHA or doc.append_from_file(FILE, state) != OK:
		return false
	var model := doc.generate_scene(state) as Node3D
	_polish(model)
	add_child(chassis)
	_mount(model, "Chassis", chassis, Vector3.ZERO)
	_bar = _mount(model, "Diff", chassis, Vector3.ZERO)
	for side in 2:
		var tag := "L" if side == 0 else "R"
		var arm := _mount(model, "Rocker_" + tag, chassis, Vector3.ZERO)
		var pivot := arm.position
		var bogie := _mount(model, "Bogie_" + tag, arm, pivot)
		var joint := bogie.position + pivot
		_rockers.append(arm)
		_bogies.append(bogie)
		for axle in 3:
			var name_ := ["F", "M", "R"][axle] + tag as String
			var link := arm if axle == 0 else bogie
			var base := pivot if axle == 0 else joint
			var index := side * 3 + axle
			if axle != 1:
				_steers[index] = _mount(model, "Steer_" + name_, link, base)
				base = base + _steers[index].position
				link = _steers[index]
			_wheels[index] = _mount(model, "Wheel_" + name_, link, base)
	model.free()
	return true


func _mount(model: Node3D, part: String, parent: Node3D, base: Vector3) -> Node3D:
	var node := model.find_child(part, true, false) as Node3D
	var rest := node.position
	node.get_parent().remove_child(node)
	node.owner = null
	parent.add_child(node)
	node.position = rest - base
	return node


## Sem mapas mip, a chapa branca cintila à distância.
func _polish(model: Node3D) -> void:
	var seen := {}
	for item in model.find_children("*", "MeshInstance3D", true, false):
		for i in item.mesh.get_surface_count():
			var material := item.mesh.surface_get_material(i) as BaseMaterial3D
			if material == null or seen.has(material):
				continue
			seen[material] = true
			material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
			for slot in [BaseMaterial3D.TEXTURE_ALBEDO, BaseMaterial3D.TEXTURE_NORMAL,
					BaseMaterial3D.TEXTURE_ROUGHNESS, BaseMaterial3D.TEXTURE_METALLIC,
					BaseMaterial3D.TEXTURE_AMBIENT_OCCLUSION]:
				var texture := material.get_texture(slot)
				if texture == null:
					continue
				if not seen.has(texture):
					var image := texture.get_image()
					if image.is_compressed():
						image.decompress()
					image.generate_mipmaps(slot == BaseMaterial3D.TEXTURE_NORMAL)
					seen[texture] = ImageTexture.create_from_image(image)
				material.set_texture(slot, seen[texture])


## Aplica um estado interpolado. `travel` segue a ordem do registo e `sway` vem em graus e metros.
func pose(state: Dictionary) -> void:
	suspension.steer(state.curve, state.pivot)
	suspension.solve(state.x, state.z, state.yaw, state.sink)
	position = Vector3(state.x, suspension.height, state.z)
	# O modelo aponta para +z e o norte da cena é -z.
	rotation = Vector3(0.0, PI - state.yaw, 0.0)
	var frame := suspension.body()
	chassis.basis = frame
	chassis.position = Vector3.ZERO
	for side in 2:
		var swing: float = suspension.rocker if side == 0 else -suspension.rocker
		_rockers[side].rotation.x = -swing
		_bogies[side].rotation.x = -suspension.bogies[side]
		for axle in 3:
			var index := side * 3 + axle
			if _steers[index]:
				_steers[index].rotation.y = -suspension.steering[index]
			_wheels[index].rotation.x = fposmod(state.travel[index] / Suspension.RADIUS, TAU)
	_bar.rotation.y = atan(0.27 * sin(suspension.rocker) / 0.64)
	# O corpo oscila sobre os pivots; os braços e as rodas mantêm o contacto.
	var shell := chassis.get_node("Chassis") as Node3D
	shell.basis = Basis(Vector3.BACK, deg_to_rad(state.sway.y)) * Basis(Vector3.RIGHT, -deg_to_rad(state.sway.x))
	shell.position = Vector3(0.0, state.sway.z, 0.0) + ROCK_CENTRE - shell.basis * ROCK_CENTRE

const ROCK_CENTRE := Vector3(0.0, 0.895, 0.215)
