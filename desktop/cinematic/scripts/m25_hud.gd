extends Control
## Informação de condução. Lê o estado apresentado e não altera a sessão.

const TEXT := Color("f4efe6")
const SOFT := Color("f4efe6d8")
const FAINT := Color("f4efe63a")
const PANEL := Color("17120fcc")
const GOOD := Color("9fd8c4")
const WARN := Color("ffb35c")
const MAP := 256

var host
var guide := false
var details := false
var map_open := false
var font := SystemFont.new()
var _relief: ImageTexture
var _bar := Rect2()
var _fade := GradientTexture2D.new()


func _ready() -> void:
	font.font_names = ["Bahnschrift", "Segoe UI", "Noto Sans"]
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	_fade.fill_to = Vector2(0, 1)
	_fade.gradient = Gradient.new()
	_fade.gradient.set_color(0, Color("17120f00"))
	_fade.gradient.set_color(1, Color("17120fc0"))
	_relief = _shade()


func _shade() -> ImageTexture:
	var image := Image.create(MAP, MAP, false, Image.FORMAT_RGB8)
	var span: float = host.terrain.half * 2.0
	for j in MAP:
		for i in MAP:
			var x := (i + 0.5) / MAP * span - span / 2
			var z := (j + 0.5) / MAP * span - span / 2
			var n: Vector3 = host.terrain.normal(x, z, 0.8)
			var light := clampf(0.55 + n.dot(Vector3(-0.75, 0.0, -0.65)) * 1.1, 0.12, 1.0)
			image.set_pixel(i, j, Color("a99a88").lerp(Color("a8643c"), host.terrain.sand(x, z)) * light)
	for stone in host.terrain.stones:
		var c := Vector2i(((Vector2(stone.position.x, stone.position.z) / span) + Vector2(0.5, 0.5)) * MAP)
		var r := maxi(1, roundi(stone.radius / span * MAP))
		image.fill_rect(Rect2i(c - Vector2i(r, r), Vector2i(2 * r, 2 * r)), Color("2c211c"))
	return ImageTexture.create_from_image(image)


func _map_area() -> Rect2:
	if map_open:
		var side := minf(size.x, size.y) - 150.0
		return Rect2((size - Vector2(side, side)) / 2.0, Vector2(side, side))
	return Rect2(size.x - 216, 28, 188, 188)


func _on_map(area: Rect2, x: float, z: float) -> Vector2:
	return area.position + (Vector2(x, z) / (host.terrain.half * 2.0) + Vector2(0.5, 0.5)) * area.size


## Ponto do terreno sob o rato, ou null fora do mapa.
func map_point(at: Vector2) -> Variant:
	var area := _map_area()
	if not area.has_point(at):
		return null
	return ((at - area.position) / area.size - Vector2(0.5, 0.5)) * host.terrain.half * 2.0


func scrub(at: Vector2) -> float:
	return (at.x - _bar.position.x) / _bar.size.x if _bar.grow(12).has_point(at) else -1.0


func _word(at: Vector2, value: String, px := 16, tint := TEXT, align := HORIZONTAL_ALIGNMENT_LEFT, width := -1.0) -> void:
	draw_string_outline(font, at, value, align, width, px, 3 if px < 18 else 5, Color(0.06, 0.04, 0.03, 0.5))
	draw_string(font, at, value, align, width, px, tint)


func _draw() -> void:
	if host == null:
		return
	if host.timeline.frames.is_empty():
		_word(Vector2(0, size.y / 2), host.status, 24, TEXT, HORIZONTAL_ALIGNMENT_CENTER, size.x)
		_word(Vector2(0, size.y / 2 + 34), "Esc para voltar", 16, SOFT, HORIZONTAL_ALIGNMENT_CENTER, size.x)
		return
	var state: Dictionary = host.state
	if state.is_empty():
		return
	draw_texture_rect(_fade, Rect2(0, size.y - 190, size.x, 190), false)
	draw_set_transform(Vector2(0, 170), 0.0, Vector2(1, -1))
	draw_texture_rect(_fade, Rect2(0, 0, size.x, 170), false, Color(1, 1, 1, 0.7))
	draw_set_transform(Vector2.ZERO)
	_goal(state)
	_drive(state)
	_wheels(state)
	_message(state)
	_header()
	_map(state)
	if not host.live:
		_timeline()
	if details:
		_details(state)
	if guide:
		_guide()


func _header() -> void:
	var title := "DIRETO  ·  MODELO RECREATIVO"
	var tint := GOOD
	if host.kind == "fixture":
		title = "ENSAIO DE TRANSPORTE, SEM MOTOR"
		tint = WARN
	if not host.live:
		var synthetic: bool = host.timeline.meta.get("synthetic", false)
		title = "DEMONSTRAÇÃO SINTÉTICA, SEM MOTOR" if synthetic else "REPRODUÇÃO  ·  MODELO RECREATIVO"
		tint = WARN if synthetic else GOOD
		if not host.timeline.complete:
			title += "  ·  REGISTO INCOMPLETO"
	_word(Vector2(30, 48), "Travessia do Sal", 24)
	_word(Vector2(30, 71), title, 13, tint)
	var x := 30.0
	for key in host.timeline.MODES:
		var active: bool = host.mode == key
		var label: String = host.timeline.MODES[key]
		var width := font.get_string_size(label, HORIZONTAL_ALIGNMENT_LEFT, -1, 16).x + 40
		draw_rect(Rect2(x, 88, width, 30), Color("f4efe6e6") if active else PANEL)
		_plain(Vector2(x + 10, 108), str(host.timeline.MODES.keys().find(key) + 1), 12, Color("17120f99") if active else SOFT)
		_plain(Vector2(x + 26, 109), label, 16, Color("17120f") if active else TEXT)
		x += width + 4
	if host.camera.view != 0:
		_word(Vector2(30, 142), "Câmara: " + host.camera.NAMES[host.camera.view], 14, SOFT)


func _plain(at: Vector2, value: String, px: int, tint: Color) -> void:
	draw_string(font, at, value, HORIZONTAL_ALIGNMENT_LEFT, -1, px, tint)


func _drive(state: Dictionary) -> void:
	var y := size.y - 42
	var trouble: bool = state.slip > 0.2
	_word(Vector2(30, y), "%.1f" % absf(state.speed), 60)
	_word(Vector2(128, y - 22), "m/s", 17, SOFT)
	var gear := "Marcha-atrás" if state.speed < -0.05 else ("A rodar no lugar" if state.pivot > 0.5 else "")
	_word(Vector2(128, y), gear, 15, SOFT)
	draw_rect(Rect2(30, y + 14, 200, 4), FAINT)
	draw_rect(Rect2(30, y + 14, 200 * clampf(absf(state.wheel) / 3.0, 0, 1), 4), WARN if trouble else SOFT)
	draw_rect(Rect2(30, y + 14, 200 * clampf(absf(state.speed) / 3.0, 0, 1), 4), TEXT)
	if trouble:
		_word(Vector2(240, y + 20), "rodas %.1f m/s" % absf(state.wheel), 14, WARN)


## Esquema visto de cima: orientação de cada roda e deslocamento da suspensão.
func _wheels(state: Dictionary) -> void:
	var centre := Vector2(330, size.y - 92)
	var suspension = host.rover.suspension
	var tint := WARN if state.slip > 0.2 else TEXT
	draw_rect(Rect2(centre - Vector2(13, 24), Vector2(26, 46)), FAINT)
	for index in 6:
		var side := -1.0 if index < 3 else 1.0
		var at := centre + Vector2(side * 28, [-34.0, 2.0, 36.0][index % 3])
		draw_set_transform(at, suspension.steering[index])
		draw_rect(Rect2(-6, -11, 12, 22), tint)
		draw_set_transform(Vector2.ZERO)
		var rise: float = clampf((suspension.hubs[index].y - suspension.height) / 0.35 - 0.75, -1.0, 1.0)
		draw_rect(Rect2(at.x + side * 15 - 1.5, at.y - 11, 3, 22), FAINT)
		draw_rect(Rect2(at.x + side * 15 - 3, at.y - rise * 11 - 1.5, 6, 3), GOOD)
	_word(Vector2(centre.x + 58, centre.y - 22), "Declive %.0f°" % rad_to_deg(atan(state.grade)), 14, SOFT)
	_word(Vector2(centre.x + 58, centre.y), "Areia" if state.sand > 0.55 else ("Crosta" if state.sand < 0.3 else "Solo misto"), 14, SOFT)
	_word(Vector2(centre.x + 58, centre.y + 22), "Aderência em uso %.0f%%" % (state.grip * 100), 14, WARN if state.grip > 0.85 else SOFT)


func _message(state: Dictionary) -> void:
	var title := ""
	var body := ""
	var tint := WARN
	match state.phase:
		"hold":
			title = "Paragem de segurança"
			body = "As rodas patinaram ou o veículo tocou num obstáculo."
			if state.slip > 0.2:
				title = "Rodas a patinar"
				body = "O controlador está a parar para não se enterrar."
		"back":
			title = "A testar o solo em marcha-atrás"
			body = "Tentativa %d. Retoma a rota quando recuperar aderência." % maxi(1, state.attempts)
		"resume":
			title = "Tração recuperada"
			body = "A retomar a rota para o destino."
			tint = GOOD
		"escape":
			title = "A procurar uma saída"
			body = "Roda até um rumo livre e afasta-se."
		"stuck":
			title = "Sem caminho encontrado"
			body = "Volta a tentar dentro de 10 s. Carrega em 1 para conduzires tu." if host.live else "O controlador esperou antes de voltar a tentar."
		"arrived":
			title = "Destino alcançado"
			body = "Clica no terreno ou no mapa para escolher outro." if host.live else ""
			tint = GOOD
	if state.cause == "failure" and title in ["", "Tração recuperada"]:
		title = "Falha de tração"
		body = "As rodas perderam aderência no solo solto. F termina a falha." if host.live else "As rodas perderam aderência no solo solto."
		tint = WARN
	elif state.cause == "slope" and title == "":
		title = "Aderência no limite"
		body = "O declive é demasiado forte para este solo. Recua ou contorna."
	elif state.cause == "stone" and state.phase not in ["escape", "stuck"]:
		title = "Pedra à frente"
		body = "Recua para contornar."
	elif state.cause == "rear" and state.phase not in ["escape", "stuck"]:
		title = "Pedra atrás"
		body = "Avança para ganhar espaço."
	elif state.cause == "edge" and state.phase not in ["escape", "stuck"]:
		title = "Limite da área"
		body = "Volta para dentro da área."
	if host.paused and host.live:
		title = "Em pausa"
		body = "Espaço para continuar."
		tint = TEXT
	if host.live and host.pipe.is_empty():
		title = "Sessão terminada"
		body = host.status + ". Esc para voltar."
		tint = WARN
	if title.is_empty():
		return
	var y := 74.0
	var width := maxf(font.get_string_size(title, HORIZONTAL_ALIGNMENT_LEFT, -1, 24).x, font.get_string_size(body, HORIZONTAL_ALIGNMENT_LEFT, -1, 16).x) + 44
	draw_rect(Rect2((size.x - width) / 2, y - 34, width, 76), PANEL)
	_word(Vector2(0, y), title, 24, tint, HORIZONTAL_ALIGNMENT_CENTER, size.x)
	_word(Vector2(0, y + 26), body, 16, TEXT, HORIZONTAL_ALIGNMENT_CENTER, size.x)


func _goal(state: Dictionary) -> void:
	var goal: Vector2 = host.goal
	var gap := goal.distance_to(Vector2(state.x, state.z))
	if gap < 0.7:
		return
	var base := Vector3(goal.x, host.terrain.height(goal.x, goal.y), goal.y)
	var camera: Camera3D = host.camera
	var label := "%.0f m" % gap
	var at := camera.unproject_position(base + Vector3.UP * 1.6)
	var margin := Rect2(Vector2(60, 150), size - Vector2(120, 330))
	if not camera.is_position_behind(base) and margin.has_point(at):
		var foot := camera.unproject_position(base)
		draw_line(foot, at, GOOD, 2.0, true)
		draw_colored_polygon(PackedVector2Array([at + Vector2(0, -9), at + Vector2(8, 0), at + Vector2(0, 9), at + Vector2(-8, 0)]), GOOD)
		_word(at + Vector2(14, 6), label, 17)
		return
	# Fora da vista: seta na margem, na direção mais curta.
	var local := camera.global_transform.affine_inverse() * base
	var side := 1.0 if local.x > 0 else -1.0
	var p := Vector2(size.x - 46 if side > 0 else 46.0, size.y * 0.46)
	draw_colored_polygon(PackedVector2Array([p + Vector2(side * 14, 0), p + Vector2(-side * 6, -11), p + Vector2(-side * 6, 11)]), GOOD)
	_word(p + Vector2(-70 if side > 0 else 22, 6), label, 17)


func _map(state: Dictionary) -> void:
	var area := _map_area()
	if map_open:
		draw_rect(Rect2(Vector2.ZERO, size), Color("17120f99"))
	draw_texture_rect(_relief, area, false)
	draw_rect(area, FAINT, false, 1.0)
	var frames: Array = host.timeline.frames
	var last := mini(int(host.cursor), frames.size() - 1)
	var trail := PackedVector2Array()
	var stride := maxi(1, last / 400)
	for i in range(0, last + 1, stride):
		trail.append(_on_map(area, frames[i].x, frames[i].z))
	var here := _on_map(area, state.x, state.z)
	trail.append(here)
	draw_polyline(trail, TEXT, 1.5 if not map_open else 2.5, true)
	var goal := _on_map(area, host.goal.x, host.goal.y)
	draw_dashed_line(here, goal, GOOD, 1.0, 5.0)
	draw_circle(goal, 4.0 if not map_open else 7.0, GOOD)
	var k := 1.0 if not map_open else 1.8
	draw_set_transform(here, state.yaw, Vector2(k, k))
	draw_colored_polygon(PackedVector2Array([Vector2(0, -8), Vector2(5, 6), Vector2(0, 3), Vector2(-5, 6)]), WARN)
	draw_set_transform(Vector2.ZERO)
	if map_open:
		_word(area.position + Vector2(0, -14), "Clica para escolher o destino" if host.live else "Percurso gravado", 18)
	else:
		_word(area.position + Vector2(0, area.size.y + 20), "M  Mapa     H  Comandos", 13, SOFT)


func _timeline() -> void:
	var frames: Array = host.timeline.frames
	_bar = Rect2(540, size.y - 42, size.x - 580, 6)
	draw_rect(_bar, FAINT)
	var last := maxi(1, frames.size() - 1)
	draw_rect(Rect2(_bar.position, Vector2(_bar.size.x * host.cursor / last, 6)), TEXT)
	var label := ""
	for index in host.timeline.marks:
		draw_rect(Rect2(_bar.position.x + _bar.size.x * index / last - 1, _bar.position.y - 5, 2, 16), WARN)
		if index <= host.cursor:
			label = host.timeline.marks[index]
	_word(_bar.position + Vector2(0, -16), "%s   %.1f / %.1f s   ×%s" % ["II" if host.paused else "▶", host.cursor / 10, last / 10.0, host.speed], 15)
	_word(_bar.position + Vector2(230, -16), label, 15, SOFT)


func _details(state: Dictionary) -> void:
	var s = host.rover.suspension
	var worst := 0.0
	for gap in s.gaps:
		worst = maxf(worst, absf(gap))
	var lines := [
		"Passo %d   fase %s   causa %s" % [state.tick, state.phase, state.cause],
		"Posição %.2f / %.2f m   rumo %03d°" % [state.x, -state.z, posmod(roundi(rad_to_deg(state.yaw)), 360)],
		"Patinagem %.0f%%   deriva lateral %.2f m/s" % [state.slip * 100, state.drift],
		"Arfagem %.1f°   rolamento %.1f°   diferencial %.1f°" % [rad_to_deg(s.pitch), rad_to_deg(s.roll), rad_to_deg(s.rocker)],
		"Bogies %.1f° / %.1f°   erro de contacto %.1f mm" % [rad_to_deg(s.bogies[0]), rad_to_deg(s.bogies[1]), worst * 1000],
		"Motor %.0f ms por comando   %.0f imagens/s" % [state.latency, Engine.get_frames_per_second()],
		"Modelo recreativo sem calibração. Não é evidência científica.",
	]
	draw_rect(Rect2(28, 160, 470, lines.size() * 23 + 20), PANEL)
	for i in lines.size():
		_plain(Vector2(42, 184 + i * 23), lines[i], 15, TEXT)


func _guide() -> void:
	var rows := [["W  S", "Acelerar, travar e recuar"], ["A  D", "Virar. Parado, roda no lugar"], ["1  2  3", "Manual, assistido, autónomo"],
		["Clique", "Destino no terreno ou no mapa"], ["F", "Provocar ou terminar a falha de tração"], ["Espaço", "Pausa"]]
	if not host.live:
		rows = [["Espaço", "Pausa"], ["←  →", "Recuar ou avançar 1 s"], ["↑  ↓", "Evento seguinte ou anterior"], ["Tab", "Velocidade"], ["Início", "Voltar ao princípio"], ["Clique", "Saltar na cronologia"]]
	rows += [["C", "Mudar de câmara"], ["Botão direito", "Rodar a câmara. Roda do rato: distância"], ["R", "Repor a câmara"], ["Setas, Q, E", "Mover a câmara livre"],
		["M", "Mapa"], ["L", "Luz"], ["I", "Telemetria"], ["Esc", "Sair"]]
	var area := Rect2(size / 2 - Vector2(250, 220), Vector2(500, rows.size() * 27 + 36))
	draw_rect(area, Color("17120fee"))
	for i in rows.size():
		_plain(area.position + Vector2(26, 38 + i * 27), rows[i][0], 16, GOOD)
		_plain(area.position + Vector2(160, 38 + i * 27), rows[i][1], 16, TEXT)
