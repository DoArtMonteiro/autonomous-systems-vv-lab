extends Node3D
## Caranguejo, explorador de seis pernas (M31). O motor dá a atitude do corpo e as seis pontas dos
## pés; as juntas resolvem-se aqui, com os joelhos para fora e para cima. Dimensões de
## scripts/cinematic/m31/walker.py. O modelo aponta para +z, com x à esquerda do veículo.
## A pose depende só do estado. A poeira das passadas é enfeite e não entra no `fingerprint`.

const SPECS := {
	# `centre`: altura do centro do motor sobre os pés. `tracks`: não deixa rodados.
	"caranguejo": {"wheelbase": 4.3, "track": 5.2, "radius": 0.3, "centre": 1.75, "sag": 0.05, "rear": 0.0, "top": 3.0, "tyre": 0.28,
		"travel": 0.6, "size": 1.85, "tracks": false, "lamp": Vector3(0.0, 1.56, 1.84), "beam": 0.32, "seat": Vector3(0.42, 2.62, 0.80)},
}
const COXA := 0.45
const FEMUR := 1.25
const TIBIA := 1.75
const HIP := Vector3(1.0, 1.45, 1.35)
## Pés em repouso no referencial do modelo, para quando o estado não os traz (REST de legs.rs).
const REST: Array[Vector3] = [Vector3(2.15, 0, 2.15), Vector3(-2.15, 0, 2.15), Vector3(2.6, 0, 0),
	Vector3(-2.6, 0, 0), Vector3(2.15, 0, -2.15), Vector3(-2.15, 0, -2.15)]
## Folga para os dois ângulos da perna ficarem definidos nos alcances extremos.
const EDGE := 0.002

var spec := {}
var hubs: Array[Vector3] = [Vector3.ZERO, Vector3.ZERO, Vector3.ZERO, Vector3.ZERO]
var chassis := Node3D.new()
var lamps: Array[SpotLight3D] = []
var terrain
var dust := Color("b9a58a")
var _coxae: Array[Node3D] = []
var _femurs: Array[Node3D] = []
var _tibiae: Array[Node3D] = []
var _glows: Array[OmniLight3D] = []
var _lenses: Array[StandardMaterial3D] = []
var _puffs: Array[GPUParticles3D] = []
var _planted := -1
var _tick := -1


func build(name_: String) -> bool:
	spec = SPECS.get(name_, {})
	if spec.is_empty():
		return false
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file("res://assets/m28/" + name_ + ".glb", state) != OK:
		return false
	var model := doc.generate_scene(state) as Node3D
	add_child(chassis)
	var parts: Array[Node3D] = []
	var names := ["Body"]
	for i in 6:
		names.append_array(["Coxa_%d" % i, "Femur_%d" % i, "Tibia_%d" % i])
	for part in names:
		var node := model.find_child(part, true, false) as Node3D
		if node == null:
			model.free()
			return false
		parts.append(node)
	for node in parts:
		node.get_parent().remove_child(node)
		node.owner = null
		chassis.add_child(node)
	for i in 6:
		_coxae.append(parts[1 + 3 * i])
		_femurs.append(parts[2 + 3 * i])
		_tibiae.append(parts[3 + 3 * i])
		_puffs.append(_puff())
	model.free()
	_lights(parts[0])
	return true


func _lights(body: Node3D) -> void:
	# Dois faróis junto ao para-choques e a barra do tejadilho, mais aberta.
	for entry in [[Vector3(spec.beam, spec.lamp.y, spec.lamp.z), -9.0, 34.0, 8.0], [Vector3(-spec.beam, spec.lamp.y, spec.lamp.z), -9.0, 34.0, 8.0],
			[Vector3(0.0, 3.12, 1.46), -16.0, 52.0, 4.0]]:
		var lamp := SpotLight3D.new()
		lamp.position = entry[0]
		lamp.rotation = Vector3(deg_to_rad(entry[1]), PI, 0.0)
		lamp.spot_range = 55.0
		lamp.spot_angle = entry[2]
		lamp.spot_attenuation = 0.8
		lamp.light_color = Color("fff1da")
		lamp.light_energy = entry[3]
		lamp.shadow_enabled = lamps.size() == 2
		lamp.visible = false
		chassis.add_child(lamp)
		lamps.append(lamp)
	for entry in [[Vector3(0.66, 1.76, -1.9), Color("ff2a12"), 1.4, 0.3], [Vector3(-0.66, 1.76, -1.9), Color("ff2a12"), 1.4, 0.3],
			[Vector3(0.0, 2.75, 0.7), Color("ffd9a6"), 1.4, 0.35]]:
		var glow := OmniLight3D.new()
		glow.position = entry[0]
		glow.light_color = entry[1]
		glow.omni_range = entry[2]
		glow.light_energy = entry[3]
		glow.visible = false
		chassis.add_child(glow)
		_glows.append(glow)
	var mesh := body as MeshInstance3D
	for i in (mesh.mesh.get_surface_count() if mesh else 0):
		var material := mesh.get_active_material(i) as StandardMaterial3D
		if material and (material.resource_name in ["lamp", "tail_lamp"]):
			var own := material.duplicate() as StandardMaterial3D
			mesh.set_surface_override_material(i, own)
			_lenses.append(own)


func pose(state: Dictionary) -> void:
	var up: Vector3 = state.attitude * Vector3.UP
	position = state.position - up * spec.centre
	quaternion = state.attitude
	chassis.rotation.y = PI
	var local := (transform * chassis.transform).affine_inverse()
	var feet: Array = state.get("feet", [])
	for i in 6:
		var goal := REST[i]
		if i < feet.size() and (feet[i] as Vector3).is_finite():
			goal = local * (feet[i] as Vector3)
		_leg(i, goal)
	for k in 4:
		var i: int = [0, 1, 4, 5][k]
		hubs[k] = _tip(i)
	_footfalls(int(state.get("ground", 63)), int(state.get("tick", 0)))


## Perna de dois elos no plano vertical que passa pelo pivô da anca e pelo pé.
func _leg(index: int, goal: Vector3) -> void:
	var side := 1.0 if index % 2 == 0 else -1.0
	var hip := Vector3(HIP.x * side, HIP.y, HIP.z * (1.0 - index / 2))
	var to := goal - hip
	var flat := Vector2(to.x, to.z).length()
	var yaw := atan2(-to.z, to.x) if flat > 0.001 else (0.0 if side > 0.0 else PI)
	# Alcance e altura vistos do pivô do fémur.
	var from := Vector2(flat - COXA, to.y)
	var span := clampf(from.length(), TIBIA - FEMUR + EDGE, FEMUR + TIBIA - EDGE)
	var line := from.angle() if from.length() > 0.001 else -PI / 2.0
	var femur := line + acos(clampf((FEMUR * FEMUR + span * span - TIBIA * TIBIA) / (2.0 * FEMUR * span), -1.0, 1.0))
	# Um alvo fora do alcance fica na mesma direção, ao alcance.
	var shank := Vector2.from_angle(line) * span - Vector2.from_angle(femur) * FEMUR
	var turn := Basis(Vector3.UP, yaw)
	var upper := turn * Basis(Vector3.BACK, femur)
	var shoulder := hip + turn.x * COXA
	var knee := shoulder + upper.x * FEMUR
	_coxae[index].transform = Transform3D(turn, hip)
	_femurs[index].transform = Transform3D(upper, shoulder)
	_tibiae[index].transform = Transform3D(turn * Basis(Vector3.BACK, shank.angle()), knee)


## Ponta do pé desenhada, em coordenadas da cena.
func _tip(index: int) -> Vector3:
	return _tibiae[index].global_transform * Vector3(TIBIA, 0.0, 0.0)


## Poeira no instante em que um pé assenta. Um salto na cronologia não levanta nada.
func _footfalls(planted: int, tick: int) -> void:
	var step := tick - _tick
	if _planted >= 0 and step >= 0 and step <= 4:
		var landed := planted & ~_planted
		for i in 6:
			if landed >> i & 1:
				var process := _puffs[i].process_material as ParticleProcessMaterial
				process.color = dust
				_puffs[i].global_position = _tip(i) + Vector3.UP * 0.06
				_puffs[i].restart()
	_planted = planted
	_tick = tick


func _puff() -> GPUParticles3D:
	var emitter := GPUParticles3D.new()
	emitter.top_level = true
	emitter.one_shot = true
	emitter.emitting = false
	emitter.explosiveness = 0.9
	emitter.amount = 28
	emitter.lifetime = 1.1
	emitter.visibility_aabb = AABB(Vector3(-4, -2, -4), Vector3(8, 5, 8))
	var process := ParticleProcessMaterial.new()
	process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_RING
	process.emission_ring_axis = Vector3.UP
	process.emission_ring_radius = 0.22
	process.emission_ring_inner_radius = 0.08
	process.emission_ring_height = 0.04
	process.direction = Vector3.UP
	process.spread = 80.0
	process.initial_velocity_min = 0.3
	process.initial_velocity_max = 1.0
	process.radial_accel_min = 0.6
	process.radial_accel_max = 1.8
	process.damping_min = 0.8
	process.damping_max = 1.6
	process.gravity = Vector3(0, -0.7, 0)
	process.scale_min = 0.5
	process.scale_max = 1.2
	var fade := GradientTexture1D.new()
	fade.gradient = Gradient.new()
	fade.gradient.set_color(0, Color(1, 1, 1, 0.55))
	fade.gradient.set_color(1, Color(1, 1, 1, 0.0))
	process.color_ramp = fade
	emitter.process_material = process
	var quad := QuadMesh.new()
	quad.size = Vector2.ONE * 0.55
	var material := StandardMaterial3D.new()
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	material.vertex_color_use_as_albedo = true
	material.proximity_fade_enabled = true
	material.proximity_fade_distance = 0.3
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
	add_child(emitter)
	return emitter


func light(on: bool) -> void:
	for lamp in lamps:
		lamp.visible = on
	for glow in _glows:
		glow.visible = on
	for material in _lenses:
		material.emission_energy_multiplier = 3.0 if on else 1.0


## Distância da ponta de cada pé apoiado ao solo desenhado, para a verificação sem motor.
func gaps(terrain, state: Dictionary) -> Array[float]:
	var found: Array[float] = []
	for i in 6:
		if int(state.ground) >> i & 1:
			var tip := _tip(i)
			found.append(absf(tip.y - terrain.height(tip.x, tip.z)))
	return found


func fingerprint() -> String:
	var text := var_to_str(global_transform)
	for part in _coxae + _femurs + _tibiae:
		text += var_to_str(part.global_transform)
	return text
