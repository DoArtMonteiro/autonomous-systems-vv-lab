extends "res://scripts/m28_buggy.gd"
## Cabra, mota de trilho (M32). O motor dá a atitude, com a inclinação, a curvatura e a compressão
## de quatro contactos: 0 e 1 são as duas metades do pneu da frente e 2 e 3 as do de trás. A forqueta
## vira em torno do eixo da direção, a roda da frente corre ao longo dele e a de trás no arco do
## braço oscilante. Dimensões de scripts/cinematic/m32/ground.py; o modelo aponta para +z.

const BIKES := {
	"cabra": {"wheelbase": 1.45, "track": 0.10, "radius": 0.33, "centre": 0.62, "sag": 0.09, "rear": 0.0, "top": 22.0, "tyre": 0.12,
		"travel": 0.28, "size": 0.66, "side": [Vector3(-1.75, 0.80, 1.35), Vector3(0.0, 0.55, -0.15)], "lamp": Vector3(0.0, 0.933, 0.60), "seat": Vector3(0.0, 1.50, -0.20), "roll": 0.35,
		# Um só rasto por roda, ao meio. A de trás deixa-o sempre.
		"lanes": [Vector2(0.0, -0.725), Vector2(0.0, 0.725)]},
}
const PIVOT := Vector3(0.0, 0.93, 0.371)
const AXIS := Vector3(0.0, 0.899, -0.438)
const SWING := Vector3(0.0, 0.40, -0.11)
## Curso desenhado: mais do que isto, a roda da frente entra no guarda-lamas e a de trás no quadro.
## O motor permite até 0,19 m acima do repouso; o que passa não se desenha.
const FRONT_UP := 0.097
const REAR_UP := 0.165
## Abaixo desta altura a forqueta acompanha a roda; acima da outra fica presa à mesa. Entre as duas,
## o fole e as bichas esticam.
const LOWER := 0.565
const UPPER := 0.765
## Peças da forqueta que nunca descem com a roda.
const FIXED := ["cabra_lime", "cabra_olive"]

var _fork: MeshInstance3D
var _swing: Node3D
var _front: Node3D
var _back: Node3D
var _lenses: Array[StandardMaterial3D] = []
var _glow: OmniLight3D
## Ângulo da forqueta e curso desenhado, para as provas.
var steer := 0.0
var rise := Vector2.ZERO


func build(name_: String) -> bool:
	spec = BIKES.get(name_, {})
	if spec.is_empty():
		return false
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file("res://assets/m28/" + name_ + ".glb", state) != OK:
		return false
	var model := doc.generate_scene(state) as Node3D
	add_child(chassis)
	var parts: Array[Node3D] = []
	for part in ["Chassis", "Fork", "Swingarm", "Wheel_0", "Wheel_1"]:
		var node := _take(model, part)
		if node == null:
			model.free()
			return false
		parts.append(node)
		chassis.add_child(node)
	model.free()
	_fork = parts[1] as MeshInstance3D
	_swing = parts[2]
	_front = parts[3]
	_back = parts[4]
	if _fork == null:
		return false
	_fork.mesh = _sliding(_fork.mesh)
	_own_lenses(parts[0] as MeshInstance3D)
	_own_lenses(_fork)
	var lamp := SpotLight3D.new()
	lamp.position = spec.lamp - PIVOT
	lamp.rotation = Vector3(deg_to_rad(-6.0), PI, 0.0)
	lamp.spot_range = 55.0
	lamp.spot_angle = 30.0
	lamp.spot_attenuation = 0.8
	lamp.light_color = Color("fff1da")
	lamp.light_energy = 9.0
	lamp.shadow_enabled = true
	lamp.visible = false
	_fork.add_child(lamp)
	lamps.append(lamp)
	_glow = OmniLight3D.new()
	_glow.position = Vector3(0.0, 0.86, -1.08)
	_glow.light_color = Color("ff2a12")
	_glow.omni_range = 1.3
	_glow.light_energy = 0.7
	_glow.visible = false
	chassis.add_child(_glow)
	return true


## A forqueta vem numa só malha. A parte de baixo ganha uma forma de mistura com um deslocamento de
## um metro ao longo do eixo, e o curso desenhado é o peso dessa forma.
func _sliding(source: Mesh) -> ArrayMesh:
	var mesh := ArrayMesh.new()
	mesh.blend_shape_mode = Mesh.BLEND_SHAPE_MODE_RELATIVE
	mesh.add_blend_shape("slide")
	var along := AXIS.normalized()
	for surface in source.get_surface_count():
		var arrays := source.surface_get_arrays(surface)
		var material := source.surface_get_material(surface)
		var held: bool = material != null and material.resource_name in FIXED
		var points: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
		var moved := PackedVector3Array()
		moved.resize(points.size())
		for i in points.size():
			var at := points[i] + PIVOT
			moved[i] = Vector3.ZERO if held else along * clampf((UPPER - at.y) / (UPPER - LOWER), 0.0, 1.0)
		var still := PackedVector3Array()
		still.resize(points.size())
		var blend := []
		blend.resize(Mesh.ARRAY_MAX)
		blend[Mesh.ARRAY_VERTEX] = moved
		if arrays[Mesh.ARRAY_NORMAL] != null:
			blend[Mesh.ARRAY_NORMAL] = still
		if arrays[Mesh.ARRAY_TANGENT] != null:
			var flat := PackedFloat32Array()
			flat.resize((arrays[Mesh.ARRAY_TANGENT] as PackedFloat32Array).size())
			blend[Mesh.ARRAY_TANGENT] = flat
		mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays, [blend])
		mesh.surface_set_material(mesh.get_surface_count() - 1, material)
	return mesh


func _own_lenses(mesh: MeshInstance3D) -> void:
	for i in (mesh.mesh.get_surface_count() if mesh else 0):
		var material := mesh.get_active_material(i) as StandardMaterial3D
		if material and material.resource_name in ["lamp", "tail_lamp"]:
			var own := material.duplicate() as StandardMaterial3D
			mesh.set_surface_override_material(i, own)
			_lenses.append(own)


func pose(state: Dictionary) -> void:
	var up: Vector3 = state.attitude * Vector3.UP
	position = state.position - up * spec.centre
	quaternion = state.attitude
	chassis.rotation.y = PI
	var along := AXIS.normalized()
	steer = atan(state.curve * spec.wheelbase)
	rise.x = clampf((state.stroke[0] + state.stroke[1]) / 2.0 - spec.sag, -spec.sag, FRONT_UP)
	rise.y = clampf((state.stroke[2] + state.stroke[3]) / 2.0 - spec.sag, -spec.sag, REAR_UP)
	# Forqueta e roda da frente: a roda sobe pelo eixo e depois vira com tudo.
	var turn := Basis(along, -steer)
	var slide: float = rise.x / along.y
	_fork.transform = Transform3D(turn, PIVOT)
	_fork.set_blend_shape_value(0, slide)
	var axle: Vector3 = PIVOT + turn * (Vector3(0.0, spec.radius, spec.wheelbase / 2.0) - PIVOT + along * slide)
	_front.transform = Transform3D(turn * Basis(Vector3.RIGHT, fposmod((state.travel[0] + state.travel[1]) / 2.0 / spec.radius, TAU)), axle)
	# Braço oscilante: o ângulo que sobe o eixo de trás a altura pedida.
	var arm := Vector3(0.0, spec.radius, -spec.wheelbase / 2.0) - SWING
	var length := Vector2(arm.y, arm.z).length()
	var swing := atan2(-arm.z, arm.y) - acos(clampf((arm.y + rise.y) / length, -1.0, 1.0))
	var tilt := Basis(Vector3.RIGHT, swing)
	_swing.transform = Transform3D(tilt, SWING)
	_back.transform = Transform3D(Basis(Vector3.RIGHT, fposmod((state.travel[2] + state.travel[3]) / 2.0 / spec.radius, TAU)), SWING + tilt * arm)
	hubs[0] = chassis.global_transform * _front.position
	hubs[1] = hubs[0]
	hubs[2] = chassis.global_transform * _back.position
	hubs[3] = hubs[2]


func light(on: bool) -> void:
	super.light(on)
	_glow.visible = on
	for material in _lenses:
		material.emission_energy_multiplier = 3.0 if on else 1.0


## Distância do fundo de cada pneu apoiado ao solo desenhado. Inclinado, o fundo está na direção de
## baixo do corpo e não na vertical.
func gaps(ground, state: Dictionary) -> Array[float]:
	var found: Array[float] = []
	var down: Vector3 = -(global_basis.y.normalized())
	for i in [0, 2]:
		if int(state.ground) >> i & 3:
			var low: Vector3 = hubs[i] + down * spec.radius
			found.append(absf(low.y - ground.height(low.x, low.z)) * ground.normal(low.x, low.z).y)
	return found


func fingerprint() -> String:
	var text := var_to_str(global_transform)
	for part in [_fork, _swing, _front, _back]:
		text += var_to_str(part.global_transform)
	return text + var_to_str(rise)
