extends "res://scripts/m28_hud.gd"
## Informação do voo. Os avisos são cálculos simples sobre o estado mostrado e não entram no modelo.

const BAD := Color("ff7a66")
const FEET := {"stowed": ["stowed", "f4efe63a"], "air": ["open", "f4efe6d8"], "ground": ["on the ground", "9fd8c4"], "slide": ["sliding", "ffb35c"], "broken": ["broken", "ff7a66"]}


## Velocidade de descida que ainda se trava com 60% da margem do motor.
func _safe(state: Dictionary) -> float:
	var g: float = host.terrain.meta.gravity_mm_s2 / 1000.0
	var spare: float = (host.craft.spec.thrust * (0.55 if state.failed else 1.0) - 1.0) * g * 0.6
	return 1.5 + sqrt(maxf(0.0, 2.0 * spare * maxf(0.0, state.height)))


func _drive(state: Dictionary) -> void:
	var y := size.y - 42
	var fall: float = -state.velocity.y
	var fast := fall > _safe(state)
	var tall := maxf(0.0, state.height)
	_word(Vector2(30, y), "%.0f" % tall if tall >= 10.0 else "%.1f" % tall, 60)
	_word(Vector2(160, y - 22), "m above ground", 16, SOFT)
	_word(Vector2(160, y), "%s %.1f m/s" % ["Descending" if fall > 0.05 else "Climbing" if fall < -0.05 else "Vertical", absf(fall)], 16, BAD if fast else TEXT)
	_word(Vector2(30, y - 76), "Horizontal %.1f m/s" % Vector2(state.velocity.x, state.velocity.z).length(), 16)
	if host.vehicle == "gannet":
		# Nele, `tilt` é a abertura dos flapes.
		if state.tilt > 0.6 and state.throttle < 0.03:
			_word(Vector2(30, y - 102), "Belly first, flaps out", 16, GOOD)
	elif _shows_tilt() and state.get("tilt", 0.0) > 0.005:
		_word(Vector2(30, y - 102), "%s %.0f%% forward" % ["Fans" if host.engine_kind() == "airship" else "Nacelles", state.tilt * 100.0], 16, SOFT)
	var tilt := rad_to_deg((state.attitude * Vector3.UP).angle_to(Vector3.UP))
	_word(Vector2(190, y - 76), "Tilt %.0f°" % tilt, 16, WARN if tilt > 20.0 else TEXT)
	_gauge(Rect2(30, y + 14, 130, 5), state.throttle, "Fans" if host.engine_kind() == "airship" else "Rotors" if host.craft.rotor else "Engine", TEXT)
	_gauge(Rect2(180, y + 14, 130, 5), state.fuel, "Battery" if host.craft.electric else "Fuel", WARN if state.fuel < 0.15 else TEXT)


func _shows_tilt() -> bool:
	return true


func _gauge(area: Rect2, share: float, label: String, tint: Color) -> void:
	draw_rect(area, FAINT)
	draw_rect(Rect2(area.position, Vector2(area.size.x * clampf(share, 0, 1), area.size.y)), tint)
	_word(area.position + Vector2(0, 20), "%s %.0f%%" % [label, share * 100], 13, SOFT)


## Trem visto de cima, com o norte para cima: apoio e compressão de cada perna e centro de massa.
func _wheels(state: Dictionary) -> void:
	var centre := Vector2(420, size.y - 96)
	var turn := -state.yaw as float
	for i in 4:
		var out := Vector2([1, -1, -1, 1][i], [-1, -1, 1, 1][i]).normalized().rotated(-turn)
		var tint := Color(FEET[state.feet[i]][1] as String)
		draw_line(centre + out * 12, centre + out * 42, tint, 3.0, true)
		draw_circle(centre + out * 48, 9.0, tint, state.feet[i] in ["ground", "slide", "broken"], -1.0 if state.feet[i] in ["ground", "slide", "broken"] else 2.0, true)
		var bar := Rect2(centre + out * 48 + Vector2(14 if out.x > 0 else -18, -11), Vector2(4, 22))
		draw_rect(bar, FAINT)
		var load_: float = clampf(state.stroke[i] / _stroke(), 0.0, 1.0)
		draw_rect(Rect2(bar.position, Vector2(4, 22 * load_)), GOOD if load_ < 0.85 else WARN)
	draw_circle(centre, 12.0, TEXT, false, 2.0, true)
	var x := centre.x + 92
	var standing: int = state.feet.filter(func(f): return f in ["ground", "slide"]).size()
	_word(Vector2(x, centre.y - 26), _limbs().all + " " + ("fixed" if host.craft.fixed else "open" if state.legs >= 1.0 else "stowed" if state.legs <= 0.0 else "moving"), 15, SOFT)
	_word(Vector2(x, centre.y - 2), "Site slope %.0f°" % rad_to_deg(atan(state.slope)), 15, WARN if state.slope > 0.18 else SOFT)
	var line := "No contact"
	var tint_ := SOFT
	if standing > 0:
		line = "%d of 4 %s down" % [standing, _limbs().ends]
		if state.margin >= 0.0:
			var spare := rad_to_deg(atan(state.margin))
			line += ", %.0f° before tipping" % spare
			tint_ = GOOD if spare > 8.0 else WARN
	_word(Vector2(x, centre.y + 22), line, 15, tint_)
	if state.wind != Vector2.ZERO:
		_word(Vector2(x, centre.y + 46), "Wind %.0f m/s" % state.wind.length(), 15, SOFT)


## Sem motor ou com impulso reduzido.
func _failing() -> String:
	return "Reduced thrust: 55%"


## Como se chama o trem deste veículo.
func _limbs() -> Dictionary:
	return {"one": "Leg", "all": "Legs", "ends": "feet"}


func _stroke() -> float:
	return host.craft.spec.stroke


## Segundos que o relatório do pouso fica à vista.
const REPORT := 9.0


## Lugar do relatório: ao centro, ou à direita do cabeçalho quando o nome é longo. Sem espaço antes do
## mapa, desce para baixo dele.
func _report_area(width: float, height: float) -> Rect2:
	var left := maxf((size.x - width) / 2, _header_end() + 24)
	if left + width <= _map_area().position.x - 16:
		return Rect2(left, 24, width, height)
	return Rect2((size.x - width) / 2, 250, width, height)


## Relatório do pouso, com o que o motor mediu desde a última descolagem.
func _landing(state: Dictionary, down: Dictionary) -> void:
	var broken: int = state.feet.count("broken")
	var touch: Vector2 = down.touch
	var title := "Soft landing" if touch.x < 1.5 else "Firm landing" if touch.x < 3.0 else "Hard landing"
	if broken > 0:
		title = "Landed with %d broken %s" % [broken, (_limbs().one if broken == 1 else _limbs().all).to_lower()]
	var tint: Color = WARN if broken > 0 or touch.x >= 3.0 else GOOD
	var peak: Array = down.get("peak", [])
	var measured: bool = peak.size() == 4 and peak.max() > 0.0
	var area := _report_area(490, 140 if measured else 92)
	draw_rect(area, PANEL)
	draw_rect(Rect2(area.position, Vector2(area.size.x, 3)), tint)
	var x := area.position.x + 20
	var y := area.position.y + 32
	_word(Vector2(x, y), title, 24, tint)
	# Depois de uma paragem não há marca do utilizador a que medir a distância.
	if not state.get("halted", false):
		_word(Vector2(x, y), "%.1f m from the mark" % down.miss, 15, SOFT, HORIZONTAL_ALIGNMENT_RIGHT, area.size.x - 40)
	_word(Vector2(x, y + 28), "Touchdown %.1f m/s   sideways %.1f m/s" % [touch.x, touch.y], 16)
	var facts := "Ground %.0f°" % rad_to_deg(atan(down.get("slope", state.slope)))
	if measured:
		facts = "Tilt on contact %.0f°   " % rad_to_deg(atan(down.get("lean", 0.0))) + facts
	var margin: float = down.get("margin", -1.0)
	if margin >= 0.0:
		facts += "   %.0f° before tipping" % rad_to_deg(atan(margin))
	_word(Vector2(x, y + 52), facts, 15, SOFT)
	if not measured:
		return
	_word(Vector2(x, y + 90), _limbs().one + " travel used", 13, SOFT)
	for i in 4:
		# A mesma ordem do esquema das pernas: nordeste, noroeste, sudoeste, sudeste.
		var share: float = clampf(peak[i] / _stroke(), 0.0, 1.0)
		var bar := Rect2(x + 118 + i * 88, y + 80, 72, 8)
		draw_rect(bar, FAINT)
		draw_rect(Rect2(bar.position, Vector2(72 * share, 8)), GOOD if share < 0.6 else WARN if share < 0.95 else BAD)
		_word(bar.position + Vector2(0, 24), "%s %.0f%%" % [["NE", "NW", "SW", "SE"][i], share * 100.0], 12, SOFT)


## Porque se perdeu ou tombou, com os números do motor.
func _why(state: Dictionary) -> String:
	if state.cause == "water":
		return "Came down in the water."
	var broken: int = state.feet.count("broken")
	var speed: float = state.touch.length()
	if state.phase == "tipped":
		if state.cause == "slide":
			return "It slid down a %.0f° slope." % rad_to_deg(atan(state.slope))
		var tilt := rad_to_deg((state.attitude * Vector3.UP).angle_to(Vector3.UP))
		var cause := "A leg broke and it fell over." if broken > 0 else "Its centre of mass went past the feet."
		return "%s It lies at %.0f°." % [cause, tilt]
	if state.get("struck", 0.0) > 0.0:
		return "The hull struck the ground at %.1f m/s." % state.struck
	return "It hit the ground at %.1f m/s." % speed if speed > 0.1 else "The hull hit the ground."


func _message(state: Dictionary) -> void:
	if _interrupted():
		return
	var again := "  Enter starts again." if host.live else ""
	match state.phase:
		"landed":
			var down: Dictionary = host.timeline.event(["landed"], host.cursor)
			if not down.is_empty() and ((host.cursor - down.tick) * host._tick < REPORT or state.feet.count("broken") > 0):
				_landing(state, down)
			return
		"tipped":
			_notice("Tipped over", _why(state) + again, BAD)
			return
		"lost":
			_notice("Vehicle lost", _why(state) + again, BAD)
			return
	if state.cause == "fuel":
		_notice("Battery empty" if host.craft.electric else "Out of fuel",
				"The fans stopped." if host.engine_kind() == "airship" else "The rotors stopped." if host.craft.electric else "The engine went out.", BAD)
	elif state.cause == "edge":
		_notice("Edge of the area", "The autopilot is bringing it back.", WARN)
	elif state.cause == "slide":
		_notice("Sliding", "The feet cannot hold on this slope.", WARN)
	elif state.cause == "hard":
		_notice("Hard contact", "A leg broke.", BAD)
	elif host.engine_kind() in ["flight", "rotor"] and not (state.failed and host.timeline.unpowered) \
			and -state.velocity.y > _safe(state) and state.height > 0.5:
		_notice("Brake now", "The descent is too fast for this height.", BAD)
	elif state.failed:
		_word(Vector2(0, 74), _failing() + (". F restores it" if host.live else ""), 20, WARN, HORIZONTAL_ALIGNMENT_CENTER, size.x)
	elif not host.craft.fixed and state.legs < 0.05 and state.height < 45.0 and state.velocity.y < -0.5 and state.mode == "manual":
		_notice("Legs stowed", "T opens them.", WARN)


## A cronologia começa depois do esquema do trem.
func _timeline() -> void:
	_bar_at(760.0, 20.0)


func _lines(state: Dictionary) -> Array:
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Request %s   pending %s   fuel needed %.0f%%   vector %.0f%%" % [state.verdict, "yes" if state.pending else "no", state.need * 100, state.tilt * 100],
		"Position %.1f / %.1f m   altitude %.1f m" % [state.x, -state.z, state.position.y],
		"Velocity %.2f / %.2f / %.2f m/s" % [state.velocity.x, -state.velocity.z, state.velocity.y],
		"Spin %.2f / %.2f / %.2f rad/s   nozzle %.1f° / %.1f°" % [state.spin.x, state.spin.y, state.spin.z, rad_to_deg(state.gimbal.x), rad_to_deg(state.gimbal.y)],
		"Leg travel %.2f  %.2f  %.2f  %.2f m" % [state.stroke[0], state.stroke[1], state.stroke[2], state.stroke[3]],
		"Feet: " + ", ".join(state.feet.map(func(f): return FEET[f][0]))]


func _rows() -> Array:
	var rows := [["W A S D", "Tilt (manual) or move (assisted)"], ["Shift  Ctrl", "More or less thrust, climb or descend"], ["Q  E", "Rotate"],
		["1  2  3", "Manual, assisted, autonomous"], ["P", "Exact point, or look for flat ground"],
		["V", "Wind"], ["F", "Reduced thrust"]]
	if not host.craft.fixed:
		rows.insert(3, ["T", "Landing legs"])
	return rows
