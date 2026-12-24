extends "res://scripts/m28_rotorcraft.gd"
## Tiltrotor: as naceles inclinam com `state.tilt` (0 paira, 1 cruzeiro). O nariz aponta para -z.
## Luzes de navegação à noite e clarão intermitente em função do relógio lógico.
## Dimensões de src/bin/vv_horizon/craft.rs.

const WINGED := {
	"garca": {"height": 2.9, "radius": 0.95, "centre": 1.15, "foot": 2.1, "drop": 0.55, "stroke": 0.35, "pad": 0.17,
		"flame": 0.6, "reach": 9.0, "span": 2.4, "lift": [2.15, 1.2, 9.81], "pairs": [-1.0, 1.0], "blur": 0.08, "legs": true,
		"pods": ["Nacelle_L", "Nacelle_R"], "lamp": Vector3(0.0, 0.42, -4.25), "beacon": Vector3(0.0, 2.12, 0.55),
		# [cor, posição, alcance]
		"marks": [["ff2a18", Vector3(-5.55, 1.92, -0.06), 5.0], ["20ff60", Vector3(5.55, 1.92, -0.06), 5.0], ["eef2ff", Vector3(0.0, 1.30, 4.75), 4.0]]},
}

var _pods: Array[Node3D] = []
var _marks: Array[OmniLight3D] = []
var _flash := Node3D.new()


func _frames() -> Dictionary:
	return WINGED


func build(name_: String, ground, look: Dictionary) -> bool:
	if not super.build(name_, ground, look):
		return false
	for part in spec.pods:
		var pod := _body.find_child(part, true, false) as Node3D
		if pod == null:
			return false
		_pods.append(pod)
	_lamp.position = spec.lamp
	for mark in spec.marks:
		var glow := _glow(Color(mark[0] as String), mark[2], 1.4)
		glow.position = mark[1]
		glow.visible = false
		_body.add_child(glow)
		_marks.append(glow)
	var bulb := SphereMesh.new()
	bulb.radius = 0.06
	bulb.height = 0.12
	var red := StandardMaterial3D.new()
	red.albedo_color = Color("ff3a20")
	red.emission_enabled = true
	red.emission = Color("ff3a20")
	red.emission_energy_multiplier = 6.0
	bulb.material = red
	var lens := MeshInstance3D.new()
	lens.mesh = bulb
	lens.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_flash.add_child(lens)
	_flash.add_child(_glow(Color("ff3a20"), 7.0, 3.0))
	_flash.position = spec.beacon
	_flash.visible = false
	_body.add_child(_flash)
	return true


func _glow(color: Color, reach: float, energy: float) -> OmniLight3D:
	var glow := OmniLight3D.new()
	glow.light_color = color
	glow.omni_range = reach
	glow.light_energy = energy
	return glow


func _animate(state: Dictionary, clock: float) -> void:
	var tilt: float = clampf(state.get("tilt", 0.0), 0.0, 1.0)
	for pod in _pods:
		pod.rotation.x = -tilt * PI / 2.0
	_flash.visible = state.throttle > 0.02 and fposmod(clock, 1.3) < 0.09


## Com os rotores para a frente, o sopro já não desce.
func _wash(state: Dictionary) -> float:
	return 1.0 - 0.85 * clampf(state.get("tilt", 0.0), 0.0, 1.0)


func light(on: bool) -> void:
	super.light(on)
	for glow in _marks:
		glow.visible = on


func fingerprint() -> String:
	var text := super.fingerprint() + str(_flash.visible)
	for pod in _pods:
		text += var_to_str(pod.global_transform)
	return text
