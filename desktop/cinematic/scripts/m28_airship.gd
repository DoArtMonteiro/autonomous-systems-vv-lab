extends "res://scripts/m28_winged.gd"
## Dirigível: quatro ventiladores em condutas que inclinam com `state.tilt` e janelas acesas à noite.
## Dimensões de src/bin/vv_horizon/craft.rs. O impulso é o dos ventiladores; a impulsão é do motor.

const AIRSHIPS := {
	"dirigivel": {"height": 8.4, "radius": 1.4, "centre": 3.6, "foot": 2.4, "drop": 0.7, "stroke": 0.45, "pad": 0.24,
		"flame": 0.8, "reach": 9.0, "span": 0.715, "thrust": 0.8, "pairs": [-1.0, 1.0, -1.0, 1.0], "blur": 0.10, "legs": true,
		"pods": ["Fan_0", "Fan_1", "Fan_2", "Fan_3"], "lamp": Vector3(0.0, 0.45, -4.5), "beacon": Vector3(0.0, 8.47, 1.0),
		"marks": [["ff2a18", Vector3(-3.70, 4.9, -1.0), 9.0], ["20ff60", Vector3(3.70, 4.9, -1.0), 9.0], ["eef2ff", Vector3(0.0, 4.9, 12.3), 8.0]]},
}

var _windows: Array[StandardMaterial3D] = []


func _frames() -> Dictionary:
	return AIRSHIPS


func build(name_: String, ground, look: Dictionary) -> bool:
	if not super.build(name_, ground, look):
		return false
	for item in _body.find_children("*", "MeshInstance3D", true, false):
		var mesh := (item as MeshInstance3D).mesh
		for i in mesh.get_surface_count() if mesh else 0:
			var found := mesh.surface_get_material(i) as StandardMaterial3D
			if found and found.resource_name == "cabin_glass":
				var glass := found.duplicate() as StandardMaterial3D
				glass.emission = Color("ffcf8a")
				glass.emission_energy_multiplier = 0.9
				(item as MeshInstance3D).set_surface_override_material(i, glass)
				_windows.append(glass)
	return true


func light(on: bool) -> void:
	super.light(on)
	for glass in _windows:
		glass.emission_enabled = on
