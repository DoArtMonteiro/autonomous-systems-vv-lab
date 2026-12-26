extends "res://scripts/m28_wheels_hud.gd"
## Informação da mota: inclinação, que rodas estão no solo e o curso de cada uma.


func _top() -> float:
	return host.buggy.spec.top


## Inclinação em relação à vertical, positiva para a direita.
func _lean(state: Dictionary) -> float:
	var up: Vector3 = state.attitude * Vector3.UP
	return atan2(up.dot(Vector3(cos(state.yaw), 0.0, sin(state.yaw))), up.y)


func _wheels(state: Dictionary) -> void:
	var spec: Dictionary = host.buggy.spec
	# Vista de trás: a mota inclina-se sobre o ponto em que toca no chão, com marcas a cada 15 graus.
	var foot := Vector2(352, size.y - 62)
	var lean := _lean(state)
	for k in range(-3, 4):
		var way := Vector2.from_angle(-PI / 2.0 + k * PI / 12.0)
		draw_line(foot + way * 58.0, foot + way * (66.0 if k % 3 == 0 else 63.0), FAINT, 1.5, true)
	draw_line(foot + Vector2(-34, 0), foot + Vector2(34, 0), FAINT, 1.5, true)
	var up := Vector2.from_angle(-PI / 2.0 + lean)
	var tint := WARN if state.slip > 0.2 or state.phase == "tipped" else TEXT
	draw_line(foot, foot + up * 52.0, tint, 5.0, true)
	draw_circle(foot + up * 56.0, 5.0, tint)
	draw_line(foot + up * 40.0 - up.orthogonal() * 14.0, foot + up * 40.0 + up.orthogonal() * 14.0, tint, 3.0, true)
	var x := foot.x + 80
	var y := size.y - 114
	var degrees := roundi(absf(rad_to_deg(lean)))
	_word(Vector2(x, y), "Upright" if degrees < 3 else "Lean %d° %s" % [degrees, "right" if lean > 0.0 else "left"], 14, WARN if degrees > 40 else TEXT)
	# Frente e trás: cheio no solo, e o traço mostra quanto a suspensão está comprimida.
	for i in 2:
		var down := (int(state.ground) >> (i * 2) & 3) != 0
		var row := Vector2(x, y + 24 + i * 22)
		_word(row, ["Front", "Rear"][i], 13, SOFT if down else WARN)
		draw_rect(Rect2(row + Vector2(46, -8), Vector2(60, 5)), FAINT)
		var squeeze := clampf((state.stroke[i * 2] + state.stroke[i * 2 + 1]) / 2.0 / spec.travel, 0.0, 1.0)
		draw_rect(Rect2(row + Vector2(46, -8), Vector2(60.0 * squeeze, 5)), GOOD if down else WARN)
	if state.ground == 0:
		_word(Vector2(x, y + 68), "Airborne", 14, GOOD)
	else:
		_word(Vector2(x, y + 68), "Slope %.0f° · grip %.0f%%" % [rad_to_deg(atan(state.grade)), state.grip * 100], 12, WARN if state.grip > 0.85 else SOFT)


func _message(state: Dictionary) -> void:
	if state.phase == "tipped" and not (host.live and (host.pipe.is_empty() or host.paused)):
		_notice("Bike down", ("The autopilot picks it up in a moment." if state.mode != "manual" else "Press T to pick it up.") if host.live else "It fell on its side.", WARN)
		return
	super._message(state)


func _control() -> String:
	return {"auto": "Autonomous: it rides, you point", "assist": "Assisted: you ride, it takes over when you let go", "manual": "Manual: you have direct control"}[host.mode]


func _lines(state: Dictionary) -> Array:
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Position %.2f / %.2f m   heading %03d°" % [state.x, -state.z, posmod(roundi(rad_to_deg(state.yaw)), 360)],
		"Lean %.0f°   curve %.3f 1/m   slip %.0f%%" % [rad_to_deg(_lean(state)), state.curve, state.slip * 100],
		"Contacts %.2f  %.2f  %.2f  %.2f m" % [state.stroke[0], state.stroke[1], state.stroke[2], state.stroke[3]]]


func _rows() -> Array:
	return [["W  S", "Accelerate, brake and walk it back"], ["A  D", "Steer. The bike leans by itself"], ["T", "Pick it up"],
		["1  2  3", "Manual, assisted, autonomous"], ["F", "Start or end a traction failure"]]
