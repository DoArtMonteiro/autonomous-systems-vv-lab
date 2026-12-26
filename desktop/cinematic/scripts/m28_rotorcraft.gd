extends "res://scripts/m28_craft.gd"
## Veículos com rotores e trem fixo. O motor calcula a atitude e o impulso; a rotação das pás é só visual.
## m28_winged.gd e m28_airship.gd herdam daqui e acrescentam os apoios que inclinam.

const FRAMES := {
	"ingenuity": {"height": 0.42, "radius": 0.09, "centre": 0.08, "foot": 0.47, "drop": 0.13, "stroke": 0.11, "pad": 0.05,
		"flame": 0.05, "reach": 1.6, "span": 0.55, "lift": [2.0, 0.020, 3.71], "pairs": [1.0, -1.0], "blur": 0.10},
	"octo": {"height": 1.5, "radius": 0.75, "centre": 0.75, "foot": 1.30, "drop": 0.25, "stroke": 0.22, "pad": 0.12,
		"flame": 0.22, "reach": 5.0, "span": 0.67, "lift": [2.2, 5.4, 1.352], "pairs": [1.0, -1.0, 1.0, -1.0, -1.0, 1.0, -1.0, 1.0], "blur": 0.13},
	# lift: impulso sobre o peso e a densidade e gravidade de referência, como em craft.rs.
	"quad": {"height": 0.40, "radius": 0.16, "centre": 0.14, "foot": 0.42, "drop": 0.16, "stroke": 0.10, "pad": 0.03,
		"flame": 0.09, "reach": 2.5, "span": 0.23, "lift": [2.2, 1.2, 9.81], "pairs": [1.0, -1.0, 1.0, -1.0], "blur": 0.12, "legs": true},
}
## Ordem dos apoios no motor: nordeste, noroeste, sudoeste, sudeste.
const TAGS := ["NE", "NW", "SW", "SE"]
## Velocidade desenhada, em rad/s. A real daria imagens paradas ou a andar para trás a 60 Hz.
const SPIN := 41.0

var _rotors: Array[Node3D] = []
var _discs: Array[MeshInstance3D] = []
var _shoes: Array[Node3D] = []
var _gimbal: Node3D


func _frames() -> Dictionary:
	return FRAMES


## Peças próprias de cada classe.
func _animate(_state: Dictionary, _clock: float) -> void:
	pass


## Rotação dos rotores: 1 a girar, 0 parados. O helicóptero dá valores intermédios.
func _whirl(state: Dictionary) -> float:
	return 1.0 if state.throttle > 0.02 else 0.0


## Parte do sopro dos rotores que chega ao solo.
func _wash(_state: Dictionary) -> float:
	return 1.0


func build(name_: String, ground, look: Dictionary) -> bool:
	rotor = true
	fixed = true
	terrain = ground
	spec = _frames()[name_].duplicate()
	electric = not spec.has("fuelled")
	# Impulso máximo em relação ao peso, com a densidade do ar e a gravidade do mundo, como em flight.rs.
	if spec.has("lift"):
		var lift: Array = spec.lift
		spec.thrust = minf(3.0, lift[0] * terrain.meta.air_g_m3 / 1000.0 / lift[1] * lift[2] / (terrain.meta.gravity_mm_s2 / 1000.0))
	add_child(_body)
	var model := _load(name_)
	if model == null:
		return false
	_body.add_child(model)
	_body.position.y = -spec.centre
	for i in spec.pairs.size():
		var node := model.find_child("Rotor_%d" % i, true, false) as Node3D
		if node == null:
			return false
		_rotors.append(node)
		_discs.append(_disc(node))
	if spec.has("legs"):
		for tag in TAGS:
			var leg := model.find_child("Leg_" + tag, true, false) as Node3D
			var shoe := model.find_child("Shoe_" + tag, true, false) as Node3D
			if leg == null or shoe == null:
				return false
			_pads.append(leg)
			_shoes.append(shoe)
	_gimbal = model.find_child("Gimbal", true, false) as Node3D
	_finish(look)
	return true


## Disco desfocado, preso ao mesmo pai do rotor para inclinar com ele.
func _disc(rotor_node: Node3D) -> MeshInstance3D:
	var quad := QuadMesh.new()
	quad.size = Vector2.ONE * spec.span * 2.0
	quad.orientation = PlaneMesh.FACE_Y
	var material := StandardMaterial3D.new()
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.cull_mode = BaseMaterial3D.CULL_DISABLED
	material.albedo_color = Color(0.32, 0.33, 0.35, spec.blur)
	material.roughness = 0.5
	var fade := GradientTexture2D.new()
	fade.fill = GradientTexture2D.FILL_RADIAL
	fade.fill_from = Vector2(0.5, 0.5)
	fade.fill_to = Vector2(0.5, 0.0)
	fade.gradient = Gradient.new()
	fade.gradient.set_color(0, Color(1, 1, 1, 0.5))
	fade.gradient.set_color(1, Color(1, 1, 1, 0.0))
	fade.gradient.add_point(0.94, Color.WHITE)
	material.albedo_texture = fade
	quad.material = material
	var disc := MeshInstance3D.new()
	disc.mesh = quad
	disc.position = rotor_node.position
	disc.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	rotor_node.get_parent().add_child(disc)
	return disc


func pose(state: Dictionary, clock: float, running: bool) -> void:
	quaternion = state.attitude
	var up := basis.y
	# Trem de uma só peça: o corpo sobe o que as pernas cedem, para os pés não entrarem no solo.
	var give: float = (state.stroke[0] + state.stroke[1] + state.stroke[2] + state.stroke[3]) / 4.0 if _pads.is_empty() else 0.0
	position = state.position + up * give
	_animate(state, clock)
	for i in _pads.size():
		_pose_pad(i, state.stroke[i], state.feet[i])
	if _gimbal:
		# A câmara mantém-se nivelada enquanto o corpo se inclina para avançar.
		_gimbal.rotation.x = clampf(-asin(clampf((basis * Vector3.FORWARD).y, -1.0, 1.0)), -0.6, 0.6)
	var turning := _whirl(state)
	for i in _rotors.size():
		_rotors[i].rotation.y = fposmod(clock * SPIN * spec.pairs[i] + i * 0.7, TAU) if turning > 0.05 else i * 0.7
		_discs[i].visible = turning > 0.05
		_discs[i].transparency = 1.0 - turning
	var base: Vector3 = position - up * spec.centre
	var clear: float = maxf(0.05, base.y - terrain.surface(base.x, base.z))
	_sweep(base - Vector3.UP * clear, 0.55 * _wash(state) * state.throttle * clampf(1.1 - clear / (spec.reach * 1.5), 0.0, 1.0), running)


## A sapata é uma rótula: assenta no declive quando o pé está no solo.
func _pose_pad(index: int, stroke: float, state: String) -> void:
	super._pose_pad(index, stroke, state)
	var level := Vector3.UP
	if state in ["ground", "slide"]:
		level = (_pads[index].global_basis.inverse() * terrain.normal(feet[index].x, feet[index].z)).normalized()
	_shoes[index].basis = Basis(Quaternion(Vector3.UP, level))


func apply(detail: float) -> void:
	_dust.amount = int(300 * lerpf(0.45, 1.0, detail))


func fingerprint() -> String:
	var text := var_to_str(global_transform)
	for node in _rotors + _shoes:
		text += var_to_str(node.global_transform)
	if _gimbal:
		text += var_to_str(_gimbal.global_transform)
	return text
