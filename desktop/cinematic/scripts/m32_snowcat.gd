extends "res://scripts/m28_buggy.gd"
## Marmota, limpa-neves de lagartas (M32). Os contactos 0 e 2 são as pontas da lagarta esquerda e
## 1 e 3 as da direita, e cada lado anda à sua velocidade. O motor só publica as pontas, por isso
## cada lagarta sobe e inclina-se como um conjunto rígido com as suas rodas. A lâmina fica
## levantada: o motor não a usa. Dimensões de scripts/cinematic/m32/ground.py; o modelo aponta para
## +z, com x à esquerda do veículo.

const SNOWCATS := {
	"marmota": {"wheelbase": 3.40, "track": 2.15, "radius": 0.36, "centre": 0.90, "sag": 0.08, "rear": 0.0, "top": 6.0, "tyre": 0.75,
		"travel": 0.30, "size": 1.55, "lamp": Vector3(0.0, 2.67, 1.92), "seat": Vector3(0.40, 2.22, 1.25),
		"side": [Vector3(-4.3, 1.25, 2.6), Vector3(-0.8, 0.85, -0.5)],
		"lanes": [Vector2(-1.075, -1.7), Vector2(1.075, -1.7)]},
}
## Passo dos elos: o V da textura da lagarta conta elos.
const LINK := 0.148104
## Raios das rodas de apoio, da roda motora e da roda guia.
const ROAD := 0.36
const SPROCKET := 0.33
const IDLER := 0.30
## Altura em torno da qual cada lagarta se inclina.
const AXLE := 0.45
## Curso desenhado: acima disto a lagarta entrava no estrado.
const UP := 0.10

var _sides: Array[Node3D] = []
var _rollers: Array[Array] = [[], []]
var _belts: Array[StandardMaterial3D] = []
var _lenses: Array[StandardMaterial3D] = []
var _beacon: OmniLight3D
var _amber: StandardMaterial3D
var _night := false
## Curso de cada lagarta, à frente e atrás, para as provas.
var rise: Array[Vector2] = [Vector2.ZERO, Vector2.ZERO]


func build(name_: String) -> bool:
	spec = SNOWCATS.get(name_, {})
	if spec.is_empty():
		return false
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file("res://assets/m28/" + name_ + ".glb", state) != OK:
		return false
	var model := doc.generate_scene(state) as Node3D
	add_child(chassis)
	var shell := _take(model, "Chassis")
	var blade := _take(model, "Blade")
	if shell == null or blade == null:
		model.free()
		return false
	chassis.add_child(shell)
	chassis.add_child(blade)
	for index in 2:
		var tag: String = ["L", "R"][index]
		var side := Node3D.new()
		chassis.add_child(side)
		_sides.append(side)
		var names := []
		for i in 5:
			names.append(["Wheel_%s%d" % [tag, i], ROAD])
		names.append_array([["Sprocket_" + tag, SPROCKET], ["Idler_" + tag, IDLER], ["Track_" + tag, 0.0]])
		for entry in names:
			var node := _take(model, entry[0])
			if node == null:
				model.free()
				return false
			side.add_child(node)
			if entry[1] > 0.0:
				_rollers[index].append([node, entry[1]])
				continue
			var belt := node as MeshInstance3D
			var own := belt.get_active_material(0).duplicate() as StandardMaterial3D if belt else null
			if own == null:
				model.free()
				return false
			belt.set_surface_override_material(0, own)
			_belts.append(own)
	model.free()
	_lights(shell as MeshInstance3D)
	return true


func _lights(shell: MeshInstance3D) -> void:
	# Barra do tejadilho, para a frente, e dois faróis de trabalho atrás.
	for entry in [[Vector3(-0.5, 2.67, 1.92), -13.0, PI, 40.0, 8.0], [Vector3(0.5, 2.67, 1.92), -13.0, PI, 40.0, 8.0],
			[Vector3(-0.72, 2.50, -0.38), -28.0, 0.0, 48.0, 2.5], [Vector3(0.72, 2.50, -0.38), -28.0, 0.0, 48.0, 2.5]]:
		var lamp := SpotLight3D.new()
		lamp.position = entry[0]
		lamp.rotation = Vector3(deg_to_rad(entry[1]), entry[2], 0.0)
		lamp.spot_range = 55.0
		lamp.spot_angle = entry[3]
		lamp.spot_attenuation = 0.8
		lamp.light_color = Color("fff1da")
		lamp.light_energy = entry[4]
		lamp.shadow_enabled = lamps.size() == 1
		lamp.visible = false
		chassis.add_child(lamp)
		lamps.append(lamp)
	_beacon = OmniLight3D.new()
	_beacon.position = Vector3(0.62, 2.82, 0.20)
	_beacon.light_color = Color("ffa01e")
	_beacon.omni_range = 7.0
	_beacon.visible = false
	chassis.add_child(_beacon)
	for i in (shell.mesh.get_surface_count() if shell else 0):
		var material := shell.get_active_material(i) as StandardMaterial3D
		if material and material.resource_name in ["lamp", "tail_lamp", "marmota_beacon"]:
			var own := material.duplicate() as StandardMaterial3D
			shell.set_surface_override_material(i, own)
			if material.resource_name == "marmota_beacon":
				_amber = own
			else:
				_lenses.append(own)


func pose(state: Dictionary) -> void:
	var up: Vector3 = state.attitude * Vector3.UP
	position = state.position - up * spec.centre
	quaternion = state.attitude
	chassis.rotation.y = PI
	for index in 2:
		var front: float = clampf(state.stroke[index] - spec.sag, -spec.sag, UP)
		var back: float = clampf(state.stroke[index + 2] - spec.sag, -spec.sag, UP)
		rise[index] = Vector2(front, back)
		var tilt := Basis(Vector3.RIGHT, -atan((front - back) / spec.wheelbase))
		var axle := Vector3(0.0, AXLE, 0.0)
		_sides[index].transform = Transform3D(tilt, axle + Vector3.UP * (front + back) / 2.0 - tilt * axle)
		var travel: float = state.travel[index]
		for roller in _rollers[index]:
			(roller[0] as Node3D).basis = Basis(Vector3.RIGHT, fposmod(travel / roller[1], TAU))
		_belts[index].uv1_offset = Vector3(0.0, -fposmod(travel / LINK, 1.0), 0.0)
	for i in 4:
		var side := 1.0 if i % 2 == 0 else -1.0
		var end: float = spec.wheelbase / 2.0 * (1.0 if i < 2 else -1.0)
		hubs[i] = _sides[i % 2].global_transform * Vector3(side * spec.track / 2.0, AXLE, end)
	# O pirilampo pisca pelo passo da simulação, para a pose depender só do estado.
	var pulse := 1.0 if int(state.get("tick", 0)) % 16 < 5 else 0.0
	_beacon.visible = _night and pulse > 0.0
	_beacon.light_energy = 1.6
	if _amber:
		_amber.emission_energy_multiplier = 0.4 + pulse * (4.0 if _night else 1.6)


func light(on: bool) -> void:
	super.light(on)
	_night = on
	for material in _lenses:
		material.emission_energy_multiplier = 3.0 if on else 1.0


## Distância do pé das pontas apoiadas de cada lagarta ao solo desenhado. O pé está na origem do
## modelo.
func gaps(ground, state: Dictionary) -> Array[float]:
	var found: Array[float] = []
	for i in 4:
		# Um contacto conta como apoiado pela meia lagarta; só a ponta comprimida se mede.
		if int(state.ground) >> i & 1 and state.stroke[i] > 0.0:
			var low: Vector3 = hubs[i] - _sides[i % 2].global_basis.y.normalized() * AXLE
			found.append(absf(low.y - ground.height(low.x, low.z)) * ground.normal(low.x, low.z).y)
	return found


func fingerprint() -> String:
	var text := var_to_str(global_transform)
	for index in 2:
		text += var_to_str(_sides[index].global_transform) + var_to_str(_belts[index].uv1_offset)
		for roller in _rollers[index]:
			text += var_to_str((roller[0] as Node3D).global_transform)
	return text
