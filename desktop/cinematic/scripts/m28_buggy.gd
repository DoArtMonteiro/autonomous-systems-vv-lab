extends Node3D
## Veículo de quatro rodas. O motor dá a atitude, a compressão e a rotação de cada roda.
## Dimensões de src/bin/vv_horizon/wheels.rs. O modelo aponta para +z e o norte da cena é -z.

const SPECS := {
	"lrv": {"wheelbase": 2.29, "track": 1.83, "radius": 0.409, "centre": 0.62, "sag": 0.08, "rear": 0.5, "top": 5.0, "tyre": 0.23,
		"travel": 0.26, "lamp": Vector3(0.0, 0.78, 1.55), "seat": Vector3(0.42, 1.55, -0.55), "size": 1.0},
	"dune": {"wheelbase": 2.90, "track": 2.00, "radius": 0.46, "centre": 0.74, "sag": 0.13, "rear": 0.0, "top": 14.0, "tyre": 0.32,
		"travel": 0.42, "lamp": Vector3(0.0, 0.85, 1.95), "seat": Vector3(0.36, 1.42, -0.15), "size": 1.25},
	# joint: distância do centro da roda à articulação do braço no montante.
	"mula": {"wheelbase": 3.60, "track": 2.60, "radius": 0.80, "centre": 1.30, "sag": 0.18, "rear": 0.5, "top": 8.0, "tyre": 0.62,
		"travel": 0.55, "lamp": Vector3(0.0, 1.74, 3.3), "beam": 0.84, "seat": Vector3(0.55, 3.02, 2.55), "size": 2.0, "joint": 0.44},
	# Hovercraft: sem rodas. `sag` é a compressão da almofada em repouso e `travel` a sua altura.
	"lontra": {"wheelbase": 4.8, "track": 2.8, "radius": 0.5, "centre": 0.90, "sag": 0.20, "rear": 0.0, "top": 15.0, "tyre": 0.2,
		"travel": 0.55, "lamp": Vector3(0.0, 1.25, 2.55), "beam": 0.8, "seat": Vector3(0.45, 1.75, 0.55), "size": 1.6, "hover": true},
}
const TAGS := ["FL", "FR", "RL", "RR"]

var spec := {}
var hubs: Array[Vector3] = [Vector3.ZERO, Vector3.ZERO, Vector3.ZERO, Vector3.ZERO]
var chassis := Node3D.new()
var lamps: Array[SpotLight3D] = []
var _wheels: Array[Node3D] = []
var _knuckles: Array[Node3D] = []
var _arms: Array[Node3D] = []
var _rests: Array[Vector3] = []
## Amortecedores opcionais: corpo preso ao chassis, haste presa ao braço.
var _shocks: Array[Node3D] = []
var _rods: Array[Node3D] = []
var _anchors: Array[Vector3] = []
## Só no hovercraft: saia, ventoinhas e borrifo.
var terrain
var dust := Color("b9a58a")
var _skirt: Node3D
var _fans: Array[Node3D] = []
var _spray: GPUParticles3D


func build(name_: String) -> bool:
	spec = SPECS[name_]
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file("res://assets/m28/" + name_ + ".glb", state) != OK:
		return false
	var model := doc.generate_scene(state) as Node3D
	add_child(chassis)
	var shell := _take(model, "Chassis")
	if shell == null:
		return false
	chassis.add_child(shell)
	if spec.has("hover"):
		_skirt = _take(model, "Skirt")
		if _skirt == null:
			return false
		chassis.add_child(_skirt)
		for tag in ["Fan_0", "Fan_1"]:
			var fan := _take(model, tag)
			if fan == null:
				return false
			chassis.add_child(fan)
			_fans.append(fan)
		_spray = _cloud()
		add_child(_spray)
	for tag in (TAGS if not spec.has("hover") else []):
		var wheel := _take(model, "Wheel_" + tag)
		var knuckle := _take(model, "Knuckle_" + tag)
		var arm := _take(model, "Arm_" + tag)
		if wheel == null or knuckle == null or arm == null:
			return false
		_rests.append(wheel.position)
		for part in [arm, knuckle, wheel]:
			chassis.add_child(part)
		_wheels.append(wheel)
		_knuckles.append(knuckle)
		_arms.append(arm)
		var shock := _take(model, "Shock_" + tag)
		var rod := _take(model, "Rod_" + tag)
		if shock != null and rod != null:
			chassis.add_child(shock)
			chassis.add_child(rod)
			_shocks.append(shock)
			_rods.append(rod)
			_anchors.append(rod.position - arm.position)
	model.free()
	for side in [-1.0, 1.0]:
		var lamp := SpotLight3D.new()
		lamp.position = spec.lamp + Vector3(spec.get("beam", 0.42) * side, 0.0, 0.0)
		lamp.rotation = Vector3(deg_to_rad(-7.0), PI, 0.0)
		lamp.spot_range = 60.0
		lamp.spot_angle = 30.0
		lamp.spot_attenuation = 0.8
		lamp.light_color = Color("fff1da")
		lamp.light_energy = 9.0
		lamp.shadow_enabled = side > 0.0
		lamp.visible = false
		chassis.add_child(lamp)
		lamps.append(lamp)
	return true


## Retira um nó do modelo e guarda a sua posição de repouso no referencial do veículo.
func _take(model: Node3D, part: String) -> Node3D:
	var node := model.find_child(part, true, false) as Node3D
	if node == null:
		return null
	var rest := node.position
	var parent := node.get_parent()
	while parent != model and parent is Node3D:
		rest = (parent as Node3D).transform * rest
		parent = parent.get_parent()
	node.get_parent().remove_child(node)
	node.owner = null
	node.position = rest
	return node


func pose(state: Dictionary) -> void:
	var up: Vector3 = state.attitude * Vector3.UP
	position = state.position - up * spec.centre
	quaternion = state.attitude
	chassis.rotation.y = PI
	if spec.has("hover"):
		_pose_hover(state)
		return
	var steer: float = state.curve * spec.wheelbase
	for i in 4:
		var rise: float = clampf(state.stroke[i], 0.0, spec.travel) - spec.sag
		var at := _rests[i] + Vector3.UP * rise
		var angle := atan(steer * (1.0 - spec.rear)) if i < 2 else -atan(steer * spec.rear)
		var turn := Basis(Vector3.UP, -angle)
		_knuckles[i].transform = Transform3D(turn, at)
		_wheels[i].transform = Transform3D(turn * Basis(Vector3.RIGHT, fposmod(state.travel[i] / spec.radius, TAU)), at)
		# O braço roda na articulação interior para acompanhar a roda.
		var arm := _arms[i]
		var reach := _rests[i].x - arm.position.x
		if spec.has("joint"):
			# A ponta segue a articulação do montante, mesmo com direção e curso no extremo.
			var inboard: float = spec.joint * signf(reach)
			var along: Vector3 = (at + turn * Vector3(-inboard, 0.0, 0.0) - arm.position) / (reach - inboard)
			var across := Vector3.BACK.slide(along.normalized()).normalized()
			arm.basis = Basis(along, across.cross(along.normalized()), across)
		else:
			arm.rotation.z = asin(clampf(rise / maxf(absf(reach), 0.2), -0.8, 0.8)) * signf(reach)
		if i < _shocks.size():
			_pose_shock(i, arm)
		hubs[i] = chassis.global_transform * at


## A saia enche até à superfície, as ventoinhas rodam e o ar que escapa levanta água ou pó.
func _pose_hover(state: Dictionary) -> void:
	var mean: float = (state.stroke[0] + state.stroke[1] + state.stroke[2] + state.stroke[3]) / 4.0
	_skirt.scale.y = clampf((spec.travel - mean) / (spec.travel - spec.sag), 0.35, 1.5)
	for i in _fans.size():
		_fans[i].rotation.z = fposmod(state.travel[i] * 4.0, TAU)
	for i in 4:
		var at := Vector3(spec.track / 2.0 * (1.0 if i % 2 == 0 else -1.0), 0.0, spec.wheelbase / 2.0 * (1.0 if i < 2 else -1.0))
		hubs[i] = chassis.global_transform * at
	var wet := _wet(Vector2(position.x, position.z))
	var tint := Color("eef4f6") if wet else dust
	var process := _spray.process_material as ParticleProcessMaterial
	process.color = tint
	_spray.global_position = Vector3(position.x, position.y - 0.25, position.z)
	_spray.emitting = state.ground != 0
	_spray.amount_ratio = clampf(0.12 + absf(state.speed) / 9.0, 0.1, 1.0)


func _wet(at: Vector2) -> bool:
	for c in terrain.meta.get("water", []) if terrain else []:
		var near := Geometry2D.get_closest_point_to_segment(at, Vector2(c[0], -c[1]) / 1000.0, Vector2(c[2], -c[3]) / 1000.0)
		if at.distance_to(near) < c[4] / 1000.0:
			return true
	return false


func _cloud() -> GPUParticles3D:
	var emitter := GPUParticles3D.new()
	emitter.top_level = true
	emitter.amount = 260
	emitter.lifetime = 1.2
	emitter.emitting = false
	emitter.visibility_aabb = AABB(Vector3(-30, -5, -30), Vector3(60, 20, 60))
	var process := ParticleProcessMaterial.new()
	process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_RING
	process.emission_ring_axis = Vector3.UP
	process.emission_ring_radius = 2.4
	process.emission_ring_inner_radius = 1.8
	process.emission_ring_height = 0.1
	process.direction = Vector3.UP
	process.spread = 60.0
	process.initial_velocity_min = 0.6
	process.initial_velocity_max = 2.4
	process.radial_accel_min = 1.5
	process.radial_accel_max = 4.0
	process.gravity = Vector3(0, -2.5, 0)
	process.scale_min = 0.4
	process.scale_max = 1.3
	var fade := GradientTexture1D.new()
	fade.gradient = Gradient.new()
	fade.gradient.set_color(0, Color(1, 1, 1, 0.0))
	fade.gradient.set_color(1, Color(1, 1, 1, 0.0))
	fade.gradient.add_point(0.12, Color(1, 1, 1, 0.34))
	process.color_ramp = fade
	emitter.process_material = process
	var quad := QuadMesh.new()
	quad.size = Vector2.ONE * 1.5
	var material := StandardMaterial3D.new()
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	material.vertex_color_use_as_albedo = true
	material.proximity_fade_enabled = true
	material.proximity_fade_distance = 0.8
	var puff := GradientTexture2D.new()
	puff.fill = GradientTexture2D.FILL_RADIAL
	puff.fill_from = Vector2(0.5, 0.5)
	puff.fill_to = Vector2(1.0, 0.5)
	puff.gradient = Gradient.new()
	puff.gradient.set_color(0, Color(1, 1, 1, 1))
	puff.gradient.set_color(1, Color(1, 1, 1, 0))
	material.albedo_texture = puff
	quad.material = material
	emitter.draw_pass_1 = quad
	return emitter


## O corpo e a mola esticam até ao prato da haste; a haste aponta para a fixação superior.
func _pose_shock(index: int, arm: Node3D) -> void:
	var top := _shocks[index].position
	var foot: Vector3 = arm.position + arm.basis * _anchors[index]
	var gap := top.distance_to(foot)
	var down := (foot - top) / gap
	_shocks[index].basis = Basis(Quaternion(Vector3.DOWN, down)) * Basis.from_scale(Vector3(1.0, (gap - 0.2) / 0.9, 1.0))
	_rods[index].transform = Transform3D(Basis(Quaternion(Vector3.UP, -down)), foot)


func light(on: bool) -> void:
	for lamp in lamps:
		lamp.visible = on


## Distância de cada roda apoiada ao solo desenhado, para a verificação sem motor.
func gaps(terrain, state: Dictionary) -> Array[float]:
	var found: Array[float] = []
	# O hovercraft não tem rodas para apoiar no solo desenhado.
	for i in (0 if spec.has("hover") else 4):
		if int(state.ground) >> i & 1:
			var slope: Vector3 = terrain.normal(hubs[i].x, hubs[i].z)
			found.append(absf((hubs[i].y - terrain.height(hubs[i].x, hubs[i].z)) * slope.y - spec.radius))
	return found


func fingerprint() -> String:
	var text := var_to_str(global_transform)
	for wheel in _wheels:
		text += var_to_str(wheel.global_transform)
	for part in _arms + _shocks + _rods + _fans:
		text += var_to_str(part.global_transform)
	return text
