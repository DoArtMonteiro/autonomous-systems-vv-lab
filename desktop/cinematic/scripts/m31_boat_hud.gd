extends "res://scripts/m28_wheels_hud.gd"
## Informação dos barcos: velocidade, rumo ao vento e escota, ou motores.

func _sails() -> bool:
	return host.vehicle == "garajau"


## Ângulo do vento que chega, a partir da proa, positivo a estibordo. Zero é vento de proa.
func _wind_angle(state: Dictionary) -> float:
	var from: Vector3 = -(state.wind as Vector3)
	return wrapf(atan2(from.x, -from.z) - state.yaw, -PI, PI)


func _drive(state: Dictionary) -> void:
	var y := size.y - 42
	var text := "%.1f" % absf(state.speed)
	_word(Vector2(30, y), text, 60)
	var over := font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, 60).x + 42
	_word(Vector2(over, y - 22), "m/s", 17, SOFT)
	_word(Vector2(over, y), "%.0f knots" % (absf(state.speed) * 1.944) if state.speed > -0.05 else "Astern", 15, SOFT)
	draw_rect(Rect2(30, y + 14, 200, 4), FAINT)
	draw_rect(Rect2(30, y + 14, 200 * clampf(absf(state.speed) / _top(), 0, 1), 4), TEXT)


## Barco visto de cima, com o vento à volta.
func _wheels(state: Dictionary) -> void:
	var centre := Vector2(330, size.y - 84)
	draw_circle(centre, 46.0, PANEL)
	draw_circle(centre, 46.0, FAINT, false, 1.5, true)
	draw_colored_polygon(PackedVector2Array([centre + Vector2(0, -26), centre + Vector2(9, -8), centre + Vector2(8, 22), centre + Vector2(-8, 22), centre + Vector2(-9, -8)]), FAINT)
	var wind: Vector3 = state.get("wind", Vector3.ZERO)
	var x := centre.x + 62
	var angle := _wind_angle(state)
	if wind.length() > 0.2:
		var way := Vector2.from_angle(angle - PI / 2.0)
		var tip := centre + way * 30.0
		draw_line(centre + way * 46.0, tip, GOOD, 3.0, true)
		draw_colored_polygon(PackedVector2Array([tip - way * 7.0, tip + way * 3.0 + way.orthogonal() * 6.0, tip + way * 3.0 - way.orthogonal() * 6.0]), GOOD)
	if _sails():
		var off := absf(rad_to_deg(angle))
		var side := "port" if angle < 0.0 else "starboard"
		var trim: float = state.get("trim", 0.0)
		var lee := -1.0 if angle > 0.0 else 1.0
		var boom := centre + Vector2(0, -4)
		draw_line(boom, boom + Vector2(0, 24).rotated(-lee * deg_to_rad(clampf((off - 22.0) * 0.52, 3.0, 75.0))), TEXT, 2.5, true)
		_word(Vector2(x, centre.y - 22), "Wind %.0f m/s, %.0f° to %s" % [wind.length(), off, side], 14, SOFT)
		_word(Vector2(x, centre.y), "Too close to the wind" if off < 38.0 else "Close-hauled" if off < 60.0 else "Reaching" if off < 135.0 else "Running", 14, WARN if off < 38.0 else GOOD)
		_word(Vector2(x, centre.y + 22), "Sheets in %.0f%%" % (trim * 100.0) if trim > 0.03 else "Sails loose" if state.speed < 0.3 else "On the auxiliary engine" if state.mode != "manual" else "Sails loose", 14, SOFT)
	else:
		_word(Vector2(x, centre.y - 22), "Planing" if state.speed > 9.0 else "Climbing onto the plane" if state.speed > 4.5 else "In displacement", 14, GOOD if state.speed > 9.0 else SOFT)
		_word(Vector2(x, centre.y), "Heel %.0f°" % absf(rad_to_deg(asin(clampf((state.attitude * Vector3.RIGHT).y, -1.0, 1.0)))), 14, SOFT)
		if wind.length() > 0.2:
			_word(Vector2(x, centre.y + 22), "Wind %.0f m/s" % wind.length(), 14, SOFT)


func _message(state: Dictionary) -> void:
	if state.phase == "tipped" and not (host.live and (host.pipe.is_empty() or host.paused)):
		_notice("Capsized", ("The autopilot rights it in a moment." if state.mode != "manual" else "Press T to right it.") if host.live else "It went over.", WARN)
		return
	if _interrupted():
		return
	var first: Dictionary = host.timeline.event(["accepted", "moved", "retarget"], host.cursor)
	if state.get("unreachable", false) and state.phase == "cruise" and host.timeline.asked(host.cursor) and (host.cursor - first.get("tick", 0)) * host._tick < 6.0:
		_notice("The boat cannot get that far in", "It stops at the closest deep water.", WARN)
		return
	var note := []
	match state.phase:
		"back":
			note = ["Backing off", "Attempt %d. It goes astern and tries again." % maxi(1, state.attempts)]
		"stuck":
			note = ["No way through", "It tries again in 10 s. Press 1 to take the helm." if host.live else "The autopilot waited before trying again."]
		"align":
			note = ["Turning around", ""]
	if note.is_empty():
		match state.cause:
			"failure":
				note = ["Sails eased", "It makes a third of its speed. F sheets them in again." if host.live else "It makes a third of its speed."] if _sails() \
						else ["Engines down to 30%", "F restores them." if host.live else ""]
			"water":
				note = ["Shallow water", "It cannot go further in. Go astern or turn away."]
			"stone":
				note = ["Rock ahead", "Go astern and pass around it."]
			"edge":
				note = ["Edge of the area", "Turn back into the area."]
	if note.is_empty() and _sails() and state.mode == "manual" and absf(_wind_angle(state)) < deg_to_rad(38.0) and state.speed < 1.2 and state.get("trim", 0.0) > 0.3:
		note = ["In irons", "The sails cannot pull this close to the wind. Bear away."]
	if not note.is_empty():
		_notice(note[0], note[1], WARN)


func _control() -> String:
	return {"auto": "Autonomous: it sails, you point", "assist": "Assisted: you steer, it takes over when you let go", "manual": "Manual: helm and %s are yours" % ("sheets" if _sails() else "throttle")}[host.mode]


func _lines(state: Dictionary) -> Array:
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Position %.2f / %.2f m   heading %03d°" % [state.x, -state.z, posmod(roundi(rad_to_deg(state.yaw)), 360)],
		"Wind %.1f m/s, %+.0f° off the bow   sheets %.0f%%" % [state.wind.length(), rad_to_deg(_wind_angle(state)), state.get("trim", 0.0) * 100.0],
		"Hull depth %.2f  %.2f  %.2f  %.2f m" % [state.stroke[0], state.stroke[1], state.stroke[2], state.stroke[3]]]


func _rows() -> Array:
	return [["W  S", "Sheet in or ease the sails, S also goes astern" if _sails() else "Throttle ahead and astern"], ["A  D", "Helm to port and starboard"], ["T", "Right the boat"],
		["1  2  3", "Manual, assisted, autonomous"], ["F", "Ease or restore the sails" if _sails() else "Reduce or restore engine power"]]


func _destinations() -> Array:
	var rows := super._destinations()
	rows[0] = ["Click", "Destination, on open water or the map"]
	rows[4] = ["B", "Go back to the mooring"]
	return rows
