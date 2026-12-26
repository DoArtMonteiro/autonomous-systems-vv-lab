extends "res://scripts/m28_winged.gd"
## Libelinha: helicóptero ligeiro de patins. `state.tilt` traz a rotação do rotor principal (0 a 1), que
## continua a girar sem motor, em autorrotação. Dimensões de src/bin/vv_horizon/craft.rs.

const HELICOPTERS := {
	# `centre` conta até ao plano dos patins, que é a origem do modelo; no motor é `centre` + `drop`.
	"libelinha": {"height": 3.2, "radius": 0.75, "centre": 1.40, "foot": 1.56, "drop": 0.0, "stroke": 0.20, "pad": 0.05,
		"flame": 0.6, "reach": 9.0, "span": 5.1, "lift": [2.1, 1.2, 9.81], "pairs": [1.0], "blur": 0.10, "pods": [], "fuelled": true,
		"seat": Vector3(0.40, 1.92, -1.62), "lamp": Vector3(0.0, 0.59, -2.985), "beacon": Vector3(0.0, 2.962, 6.82),
		"marks": [["ff2a18", Vector3(-1.236, 1.80, 4.52), 4.0], ["20ff60", Vector3(1.236, 1.80, 4.52), 4.0], ["eef2ff", Vector3(0.0, 2.25, 6.92), 4.0]]},
}

var _tail: Node3D


func _frames() -> Dictionary:
	return HELICOPTERS


func build(name_: String, ground, look: Dictionary) -> bool:
	if not super.build(name_, ground, look):
		return false
	_tail = _body.find_child("Rotor_1", true, false) as Node3D
	return _tail != null


func _whirl(state: Dictionary) -> float:
	return clampf(state.get("tilt", 0.0), 0.0, 1.0)


func _animate(state: Dictionary, clock: float) -> void:
	var turning := _whirl(state)
	_tail.rotation.x = fposmod(clock * SPIN * 1.7, TAU) if turning > 0.05 else 0.4
	_flash.visible = turning > 0.05 and fposmod(clock, 1.3) < 0.09


func _wash(_state: Dictionary) -> float:
	return 1.0


func fingerprint() -> String:
	return super.fingerprint() + var_to_str(_tail.global_transform)
