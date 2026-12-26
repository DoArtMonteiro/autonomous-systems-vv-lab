extends "res://scripts/m28_wheels_hud.gd"
## Informação do andarilho: que pés estão no solo e a inclinação do corpo.

func _drive(state: Dictionary) -> void:
	var y := size.y - 42
	_word(Vector2(30, y), "%.1f" % absf(state.speed), 60)
	var over := font.get_string_size("%.1f" % absf(state.speed), HORIZONTAL_ALIGNMENT_LEFT, -1, 60).x + 42
	_word(Vector2(over, y - 22), "m/s", 17, SOFT)
	_word(Vector2(over, y), "Backwards" if state.speed < -0.05 else "", 15, SOFT)
	draw_rect(Rect2(30, y + 14, 200, 4), FAINT)
	draw_rect(Rect2(30, y + 14, 200 * clampf(absf(state.speed) / _top(), 0, 1), 4), TEXT)


## Pares esquerdo e direito, da frente para trás: cheio no solo, vazio no ar.
func _wheels(state: Dictionary) -> void:
	var centre := Vector2(330, size.y - 88)
	draw_rect(Rect2(centre - Vector2(11, 26), Vector2(22, 52)), FAINT)
	var down := 0
	for i in 6:
		var planted := (int(state.ground) >> i & 1) == 1
		down += int(planted)
		var side := -1.0 if i % 2 == 0 else 1.0
		var at := centre + Vector2(side * 38, [-30.0, 0.0, 30.0][i / 2])
		draw_line(centre + Vector2(side * 11, [-18.0, 0.0, 18.0][i / 2]), at, TEXT if planted else FAINT, 2.0, true)
		draw_circle(at, 6.0, GOOD if planted else FAINT, planted, -1.0 if planted else 1.5, true)
	var x := centre.x + 62
	_word(Vector2(x, centre.y - 22), "%d of 6 feet planted" % down, 14, GOOD if down >= 3 else WARN)
	_word(Vector2(x, centre.y), "Body leaning %.0f°" % rad_to_deg((state.attitude * Vector3.UP).angle_to(Vector3.UP)), 14, SOFT)
	_word(Vector2(x, centre.y + 22), "Slope %.0f°" % rad_to_deg(atan(state.grade)), 14, SOFT)


func _message(state: Dictionary) -> void:
	if state.cause == "failure" and state.phase not in ["tipped", "back", "stuck"] and not _interrupted():
		_notice("Slippery footing", "The feet lost most of their grip. F restores it." if host.live else "The feet lost most of their grip.", WARN)
		return
	super._message(state)


func _control() -> String:
	return {"auto": "Autonomous: it walks, you point", "assist": "Assisted: you steer, it takes over when you let go", "manual": "Manual: you have direct control"}[host.mode]


func _lines(state: Dictionary) -> Array:
	var up: Vector3 = state.attitude * Vector3.UP
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Position %.2f / %.2f m   heading %03d°" % [state.x, -state.z, posmod(roundi(rad_to_deg(state.yaw)), 360)],
		"Lean %.0f°   vertical speed %.1f m/s   slip %.0f%%" % [rad_to_deg(up.angle_to(Vector3.UP)), state.velocity.y, state.slip * 100],
		"Feet planted %s" % String.num_int64(int(state.ground), 2).pad_zeros(6)]


func _rows() -> Array:
	return [["W  S", "Walk forwards and backwards"], ["A  D", "Turn"], ["T", "Put it back on its feet"], ["1  2  3", "Manual, assisted, autonomous"],
		["F", "Start or end slippery footing"]]
