extends "res://scripts/m28_flight_hud.gd"
## Informação do hidroavião: velocidade no ar, flapes, flutuadores e vento.

## Velocidades de src/bin/vv_horizon/plane.rs, em m/s: perda sem flapes, subida da água e cruzeiro.
const SLOWEST := 25.0
const CRUISE := 38.0


func _airspeed(state: Dictionary) -> float:
	return (state.velocity - Vector3(state.wind.x, 0.0, state.wind.y)).length()


func _afloat(state: Dictionary) -> int:
	return state.feet.filter(func(f): return f in ["ground", "slide"]).size()


func _drive(state: Dictionary) -> void:
	var y := size.y - 42
	var floating := _afloat(state) > 0
	var speed: float = Vector2(state.velocity.x, state.velocity.z).length() if floating else _airspeed(state)
	var slow := not floating and speed < SLOWEST
	_word(Vector2(30, y), "%.0f" % speed if speed >= 10.0 else "%.1f" % speed, 60, WARN if slow else TEXT)
	_word(Vector2(130, y - 22), "m/s on the water" if floating else "m/s airspeed", 16, SOFT)
	var climb: float = state.velocity.y
	_word(Vector2(130, y), "Afloat" if floating else "%s %.1f m/s" % ["Climbing" if climb > 0.05 else "Descending" if climb < -0.05 else "Level", absf(climb)], 16)
	_word(Vector2(30, y - 76), "Height %.0f m" % maxf(0.0, state.height), 16)
	var ahead: Vector3 = state.attitude * Vector3.FORWARD
	var right: Vector3 = state.attitude * Vector3.RIGHT
	_word(Vector2(150, y - 76), "Bank %.0f°   nose %+.0f°" % [absf(rad_to_deg(asin(clampf(right.y, -1.0, 1.0)))), rad_to_deg(asin(clampf(ahead.y, -1.0, 1.0)))], 16)
	_gauge(Rect2(30, y + 14, 130, 5), state.throttle, "Engine", TEXT)
	_gauge(Rect2(180, y + 14, 130, 5), state.fuel, "Fuel", WARN if state.fuel < 0.15 else TEXT)


## Horizonte artificial com o avião fixo, e ao lado flapes, flutuadores e vento.
func _wheels(state: Dictionary) -> void:
	var centre := Vector2(420, size.y - 96)
	var ahead: Vector3 = state.attitude * Vector3.FORWARD
	var right: Vector3 = state.attitude * Vector3.RIGHT
	var up: Vector3 = state.attitude * Vector3.UP
	var roll := atan2(right.y, up.y)
	var drop := clampf(asin(clampf(ahead.y, -1.0, 1.0)) * 90.0, -34.0, 34.0)
	draw_circle(centre, 48.0, PANEL)
	draw_circle(centre, 48.0, FAINT, false, 1.5, true)
	# A linha do horizonte roda ao contrário do avião e desce quando o nariz sobe.
	var along := Vector2.from_angle(roll)
	var middle := centre + along.orthogonal() * -drop
	var reach := sqrt(maxf(0.0, 46.0 * 46.0 - drop * drop))
	draw_line(middle - along * reach, middle + along * reach, GOOD, 2.0, true)
	draw_line(centre + Vector2(-22, 0), centre + Vector2(-8, 0), TEXT, 3.0)
	draw_line(centre + Vector2(8, 0), centre + Vector2(22, 0), TEXT, 3.0)
	draw_circle(centre, 2.5, TEXT)
	var x := centre.x + 66
	_word(Vector2(x, centre.y - 26), "Flaps %.0f%%" % (state.tilt * 100.0), 15, SOFT)
	var floating := _afloat(state)
	_word(Vector2(x, centre.y - 2), "Floats on the water" if floating == 4 else "Floats touching" if floating > 0 else "Floats clear", 15, GOOD if floating == 4 else SOFT)
	if state.wind != Vector2.ZERO:
		_word(Vector2(x, centre.y + 22), "Wind %.0f m/s" % state.wind.length(), 15, SOFT)


func _failing() -> String:
	return "Engine out: gliding"


func _landing(state: Dictionary, down: Dictionary) -> void:
	var touch: Vector2 = down.touch
	var hard := touch.x >= 2.2
	var area := _report_area(430, 76)
	var tint: Color = WARN if hard else GOOD
	draw_rect(area, PANEL)
	draw_rect(Rect2(area.position, Vector2(area.size.x, 3)), tint)
	var x := area.position.x + 20
	var y := area.position.y + 32
	_word(Vector2(x, y), "Hard on the water" if hard else "On the water", 24, tint)
	if not state.get("halted", false):
		_word(Vector2(x, y), "%.0f m from the mark" % down.miss, 15, SOFT, HORIZONTAL_ALIGNMENT_RIGHT, area.size.x - 40)
	_word(Vector2(x, y + 28), "Touched down at %.0f m/s, sinking %.1f m/s" % [touch.y, touch.x], 16)


func _why(state: Dictionary) -> String:
	if state.phase == "tipped":
		return "A wing went under."
	if state.get("struck", 0.0) > 0.0:
		return "It struck the surface at %.0f m/s." % state.struck
	return "It came down off the water."


func _message(state: Dictionary) -> void:
	if state.phase == "pilot" and _afloat(state) == 0 and _airspeed(state) < SLOWEST and state.height > 2.0 and not host.paused:
		_notice("Too slow", "Lower the nose or add power before the wing stalls.", BAD)
		return
	super._message(state)


func _control() -> String:
	return {"auto": "Autonomous: it takes off, flies and alights", "assist": "Assisted: you turn and climb, it holds speed",
		"manual": "Manual: stick, power and flaps are yours"}[host.mode]


func _lines(state: Dictionary) -> Array:
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Request %s   pending %s   flaps %.0f%%" % [state.verdict, "yes" if state.pending else "no", state.tilt * 100],
		"Position %.1f / %.1f m   altitude %.1f m" % [state.x, -state.z, state.position.y],
		"Velocity %.2f / %.2f / %.2f m/s   airspeed %.1f m/s" % [state.velocity.x, -state.velocity.z, state.velocity.y, _airspeed(state)],
		"Spin %.2f / %.2f / %.2f rad/s   ailerons %+.0f%%   elevator %+.0f%%" % [state.spin.x, state.spin.y, state.spin.z, state.gimbal.x * 100, state.gimbal.y * 100],
		"Float depth %.2f  %.2f  %.2f  %.2f m" % [state.stroke[0], state.stroke[1], state.stroke[2], state.stroke[3]]]


func _rows() -> Array:
	return [["W  S", "Nose down, nose up. On the water, W moves ahead"], ["A  D", "Bank. On the water, steer"], ["Shift  Ctrl", "More or less power. Assisted: Shift takes off"],
		["Q  E", "Water rudders"], ["T", "Flaps, in manual"], ["1  2  3", "Manual, assisted, autonomous"], ["V", "Wind"], ["F", "Stop or restart the engine"]]


func _destinations() -> Array:
	var rows := super._destinations()
	rows[0] = ["Click", "Destination, on open water or the map"]
	rows[3] = ["N", "Alight on the nearest open water"]
	return rows
