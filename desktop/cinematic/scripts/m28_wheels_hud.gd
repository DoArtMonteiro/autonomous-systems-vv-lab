extends "res://scripts/m28_hud.gd"
## Informação dos veículos de quatro rodas: molas, contacto e tempo no ar.


func _top() -> float:
	return host.buggy.spec.top


func _wheels(state: Dictionary) -> void:
	var centre := Vector2(360, size.y - 92)
	var spec: Dictionary = host.buggy.spec
	if spec.has("hover"):
		# Quatro cantos da saia: mais cheios quanto mais comprimidos.
		draw_rect(Rect2(centre - Vector2(16, 30), Vector2(32, 60)), FAINT)
		for i in 4:
			var at := centre + Vector2(-28.0 if i % 2 == 0 else 28.0, -24.0 if i < 2 else 24.0)
			draw_circle(at, 4.0 + 7.0 * clampf(state.stroke[i] / spec.travel, 0.0, 1.0), TEXT if int(state.ground) >> i & 1 else FAINT)
		_word(Vector2(centre.x + 58, centre.y - 22), "Air cushion" if state.ground != 0 else "Off the cushion", 14, GOOD if state.ground != 0 else WARN)
		_word(Vector2(centre.x + 58, centre.y), "%.0f%% sideways" % (state.slip * 100), 14, SOFT)
		return
	var steer: float = state.curve * spec.wheelbase
	draw_rect(Rect2(centre - Vector2(13, 28), Vector2(26, 56)), FAINT)
	for i in 4:
		var side := -1.0 if i % 2 == 0 else 1.0
		var down := (int(state.ground) >> i & 1) == 1
		var angle := atan(steer * (1.0 - spec.rear)) if i < 2 else -atan(steer * spec.rear)
		var tint := FAINT if not down else WARN if state.slip > 0.2 else TEXT
		_wheel(centre + Vector2(side * 28, -26.0 if i < 2 else 26.0), side, angle, clampf(state.stroke[i] / spec.travel * 2.0 - 1.0, -1.0, 1.0), tint)
	var at := Vector2(centre.x + 58, centre.y - 22)
	if state.ground == 0:
		_word(at, "Airborne", 14, GOOD)
		_word(at + Vector2(0, 22), "%.1f m up" % maxf(0.0, host.buggy.position.y - host.terrain.height(state.x, state.z)), 14, SOFT)
		return
	_soil(at, state)


func _message(state: Dictionary) -> void:
	if state.phase == "tipped" and not (host.live and (host.pipe.is_empty() or host.paused)):
		_notice("Rolled over", ("The autopilot rights it in a moment." if state.mode != "manual" else "Press T to put it back on its wheels.") if host.live else "It landed on its side.", WARN)
		return
	if state.phase == "align" and not host.paused:
		_word(Vector2(0, 74), "Turning around", 20, SOFT, HORIZONTAL_ALIGNMENT_CENTER, size.x)
		return
	super._message(state)


func _lines(state: Dictionary) -> Array:
	var up: Vector3 = state.attitude * Vector3.UP
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Position %.2f / %.2f m   heading %03d°" % [state.x, -state.z, posmod(roundi(rad_to_deg(state.yaw)), 360)],
		"Lean %.0f°   vertical speed %.1f m/s   slip %.0f%%" % [rad_to_deg(up.angle_to(Vector3.UP)), state.velocity.y, state.slip * 100],
		"Springs %.2f  %.2f  %.2f  %.2f m" % [state.stroke[0], state.stroke[1], state.stroke[2], state.stroke[3]]]


func _rows() -> Array:
	return [["W  S", "Accelerate, brake and reverse"], ["A  D", "Steer"], ["T", "Put it back on its wheels"], ["1  2  3", "Manual, assisted, autonomous"],
		["F", "Start or end a traction failure"]]


## Vinte passos por segundo, em vez de dez.
func _timeline() -> void:
	_bar_at(570.0, 20.0)
