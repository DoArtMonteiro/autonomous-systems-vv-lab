extends "res://scripts/m28_flight_hud.gd"
## Informação do helicóptero: rotação do rotor e autorrotação.

func _drive(state: Dictionary) -> void:
	super._drive(state)
	var turning: float = state.get("tilt", 0.0)
	_gauge(Rect2(30, size.y - 166, 130, 5), turning, "Rotor speed", BAD if turning < 0.75 and state.height > 1.0 else GOOD if turning > 0.9 else WARN)


## `tilt` é a rotação do rotor e já tem o seu mostrador.
func _shows_tilt() -> bool:
	return false


func _limbs() -> Dictionary:
	return {"one": "Skid", "all": "Skids", "ends": "ends"}


func _failing() -> String:
	return "Engine out: autorotating"


func _lines(state: Dictionary) -> Array:
	return super._lines(state) + ["Rotor speed %.0f%%" % (state.tilt * 100.0)]


func _rows() -> Array:
	var rows := super._rows()
	rows[rows.size() - 1] = ["F", "Stop or restart the engine"]
	return rows
