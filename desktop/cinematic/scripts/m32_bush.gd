extends "res://scripts/m28_winged.gd"
## Cegonha: avião de mato de roda de cauda. `state.tilt` traz os flapes, `state.gimbal` os ailerons e o leme
## de profundidade, e `state.stroke` o curso de cada roda (principal esquerda, principal direita, cauda).
## A origem do modelo está no solo, sob o centro de massa, com o avião nivelado. Dimensões de
## src/bin/vv_horizon/bush.rs. A poeira do hélice é um enfeite e não entra no `fingerprint`.

const PLANES := {
	"cegonha": {"height": 2.8, "radius": 0.9, "centre": 1.25, "foot": 2.2, "drop": 0.0, "stroke": 0.2, "pad": 0.05,
		"flame": 0.22, "reach": 6.0, "span": 0.87, "thrust": 1.0, "pairs": [], "blur": 0.10, "pods": [], "fuelled": true,
		"seat": Vector3(0.0, 1.90, 0.08), "lamp": Vector3(-3.676, 2.118, -0.55), "beacon": Vector3(0.0, 2.82, 4.12),
		"marks": [["ff2a18", Vector3(-5.43, 2.085, 0.12), 4.0], ["20ff60", Vector3(5.43, 2.085, 0.12), 4.0], ["eef2ff", Vector3(0.0, 1.70, 4.62), 3.0]]},
}
## Deflexões máximas, em radianos.
const AILERON := 0.35
const ELEVATOR := 0.40
const FLAP := 0.60
const RUDDER := 0.35
const WHEELS := ["Wheel_L", "Wheel_R", "TailWheel"]
## Raio de cada pneu.
const RADIUS := [0.38, 0.38, 0.12]
## Da articulação da roda de cauda ao centro do pneu.
const TRAIL := Vector3(0.0, -0.18, 0.09)

var _parts := {}
var _wheel_nodes: Array[Node3D] = []
var _rest: Array[Vector3] = []
var _propeller: Node3D
var _prop_disc: MeshInstance3D
var _second := SpotLight3D.new()
var _gap: Array[float] = []


func _frames() -> Dictionary:
	return PLANES


func build(name_: String, ground, look: Dictionary) -> bool:
	if not super.build(name_, ground, look):
		return false
	for part in ["Flap_L", "Flap_R", "Aileron_L", "Aileron_R", "Elevator", "Rudder"]:
		_parts[part] = _body.find_child(part, true, false) as Node3D
		if _parts[part] == null:
			return false
	for part in WHEELS:
		var wheel := _body.find_child(part, true, false) as Node3D
		if wheel == null:
			return false
		_wheel_nodes.append(wheel)
		_rest.append(wheel.position)
	_propeller = _body.find_child("Propeller", true, false) as Node3D
	if _propeller == null:
		return false
	_prop_disc = _disc(_propeller)
	_prop_disc.rotation.x = PI / 2.0
	# Faróis de asa: apontam para baixo o bastante para chegarem ao solo com o nariz levantado em repouso.
	_second.spot_range = 130.0
	_second.spot_angle = 18.0
	_second.light_energy = 8.0
	_second.light_color = _lamp.light_color
	_second.visible = false
	_second.position = spec.lamp * Vector3(-1.0, 1.0, 1.0)
	_second.rotation = Vector3(deg_to_rad(-17.0), 0.0, 0.0)
	_body.add_child(_second)
	_lamp.spot_range = _second.spot_range
	_lamp.spot_angle = _second.spot_angle
	_lamp.light_energy = _second.light_energy
	_lamp.rotation = _second.rotation
	return true


func pose(state: Dictionary, clock: float, running: bool) -> void:
	position = state.position
	quaternion = state.attitude
	_animate(state, clock)
	var ahead: Vector3 = basis * Vector3.FORWARD
	var speed: float = state.velocity.dot(ahead)
	var roll: float = state.get("roll", 0.0)
	# Só o leme não vem do motor: a roda de cauda vira o que a rotação sobre a vertical pede.
	var steer := clampf(-atan(state.spin.z * 4.6 / maxf(absf(speed), 1.0)), -0.6, 0.6) if state.feet[2] in ["ground", "slide"] else 0.0
	_gap.clear()
	for i in 3:
		var turn := Basis(Vector3.RIGHT, -fposmod(roll / RADIUS[i], TAU))
		var centre: Vector3 = _rest[i] + Vector3.UP * float(state.stroke[i])
		var offset := Vector3.ZERO
		if i == 2:
			# A peça traz a forqueta e o pneu juntos: só vira sobre a articulação, não roda.
			turn = Basis(Vector3.UP, steer)
			offset = turn * TRAIL
			centre += offset
		var down: bool = state.feet[i] in ["ground", "slide"]
		if down:
			# O motor dá o contacto; o pneu desenhado assenta na malha desenhada.
			var bottom: Vector3 = _body.to_global(centre) + Vector3.DOWN * RADIUS[i]
			var gap: float = terrain.height(bottom.x, bottom.z) - bottom.y
			_gap.append(absf(gap))
			if absf(gap) < 0.3:
				centre.y += gap / maxf(_body.global_basis.y.y, 0.5)
		_wheel_nodes[i].position = centre - offset
		_wheel_nodes[i].basis = turn
		feet[i] = _body.to_global(centre) + Vector3.DOWN * RADIUS[i]
	feet[3] = feet[2]
	# Sopro do hélice no solo, atrás da cauda.
	var grounded: bool = state.feet[0] in ["ground", "slide"] or state.feet[1] in ["ground", "slide"]
	var force: float = state.throttle * smoothstep(2.0, 9.0, absf(speed)) * 0.32 if grounded else 0.0
	var behind: Vector3 = state.position + basis.z * 5.5
	_sweep(Vector3(behind.x, terrain.surface(behind.x, behind.z), behind.z), force, running)


func _animate(state: Dictionary, clock: float) -> void:
	var powered: bool = state.throttle > 0.02
	# Sem motor, o ar faz o hélice rodar devagar e as pás veem-se.
	var gliding: bool = not powered and state.phase not in ["landed", "lost", "tipped"] and state.velocity.length() > 8.0
	_propeller.rotation.z = -fposmod(clock * (SPIN if powered else 9.0), TAU) if powered or gliding else 0.5
	_prop_disc.visible = powered
	_flash.visible = powered and fposmod(clock, 1.3) < 0.09
	# Rodar em +x baixa o bordo de fuga.
	for side in ["L", "R"]:
		(_parts["Flap_" + side] as Node3D).rotation.x = clampf(state.get("tilt", 0.0), 0.0, 1.0) * FLAP
	(_parts.Aileron_L as Node3D).rotation.x = state.gimbal.x * AILERON
	(_parts.Aileron_R as Node3D).rotation.x = -state.gimbal.x * AILERON
	(_parts.Elevator as Node3D).rotation.x = -state.gimbal.y * ELEVATOR
	# O motor não dá o leme de direção: desenha-se a deflexão que a rotação sobre a vertical pede.
	(_parts.Rudder as Node3D).rotation.y = clampf(-state.spin.z * 2.0, -1.0, 1.0) * RUDDER


## Distância entre cada pneu apoiado, como o motor o dá, e o solo desenhado. Mede antes de o pneu
## ser assente, para um desacerto não ficar escondido.
func gaps(_ground, _state: Dictionary) -> Array[float]:
	return _gap.duplicate()


func light(on: bool) -> void:
	super.light(on)
	_second.visible = on


func fingerprint() -> String:
	var text := super.fingerprint() + var_to_str(_propeller.global_transform)
	for part in _wheel_nodes + _parts.values():
		text += var_to_str(part.global_transform)
	return text
