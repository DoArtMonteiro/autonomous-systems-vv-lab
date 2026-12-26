extends "res://scripts/m25_hud.gd"
## Informação do veículo de seis rodas no M28 e base das outras. Só lê o estado apresentado.

const Quality := preload("res://scripts/m28_quality.gd")
const Catalogue := preload("res://scripts/m28_catalogue.gd")
## Até onde vão os instrumentos do canto inferior esquerdo, no veículo que mais ocupa.
const INSTRUMENTS := 690.0
## Quem comanda, em cada modo.
const IN_CONTROL := {
	true: {"auto": "Autonomous: it flies, you point", "assist": "Assisted: you command speed, it keeps level", "manual": "Manual: you have direct control"},
	false: {"auto": "Autonomous: it drives, you point", "assist": "Assisted: you drive, it takes over when you let go", "manual": "Manual: you have direct control"},
}

var _said := {}


## Quem comanda, em palavras.
func _control() -> String:
	return IN_CONTROL[host.flying][host.mode]


## Aviso breve. A duração conta em tempo de ecrã e não entra na sessão.
func say(title: String, body: String, tint: Color) -> void:
	_said = {"title": title, "body": body, "tint": tint, "until": Time.get_ticks_msec() + 4500}


func hush() -> void:
	_said = {}


func said() -> String:
	return _said.title if not _said.is_empty() and Time.get_ticks_msec() < _said.until else ""


## Sobre um painel, um clique não escolhe um destino no terreno.
func blocked(at: Vector2) -> bool:
	return _mission_area(true).has_point(at) or _map_area().has_point(at) or (not host.live and _bar.grow(16).has_point(at)) \
			or Rect2(0, 0, 420, 130).has_point(at)


func _shade() -> ImageTexture:
	var terrain = host.terrain
	var look: Dictionary = host.world.look
	var image := Image.create(MAP, MAP, false, Image.FORMAT_RGB8)
	var span: float = terrain.half * 2.0
	var low := INF
	var high := -INF
	for tile in terrain.meta.tiles:
		low = minf(low, tile[0] / 1000.0)
		high = maxf(high, tile[1] / 1000.0)
	var crust := Color(look.crust[1] as String)
	var sand := Color(look.sand[1] as String).lerp(Color("a8643c"), 0.0 if look.has("bare") else 0.25)
	var rock := Color(look.strata[1] as String)
	for j in MAP:
		for i in MAP:
			var x := (i + 0.5) / MAP * span - span / 2
			var z := (j + 0.5) / MAP * span - span / 2
			var n: Vector3 = terrain.normal(x, z, span / MAP)
			var light := clampf(0.62 + n.dot(Vector3(-0.75, 0.0, -0.65)) * 1.1, 0.10, 1.15)
			var tone := crust.lerp(sand, terrain.sand(x, z)).lerp(rock, smoothstep(0.90, 0.75, n.y))
			var level: float = (terrain.height(x, z) - low) / maxf(high - low, 1.0)
			# Mundos escuros precisam de mais luz para o mapa se ler.
			var lift := maxf(1.0, 0.55 / maxf(crust.get_luminance(), 0.05))
			var value := tone * light * lift * (0.72 + 0.45 * level)
			image.set_pixel(i, j, Color(minf(value.r, 1.0), minf(value.g, 1.0), minf(value.b, 1.0)))
			if terrain.meta.get("sea", false) and terrain.height(x, z) < 0.0:
				image.set_pixel(i, j, Color("5b8f99").lerp(Color("2f5a6d"), smoothstep(0.0, 9.0, -terrain.height(x, z))))
	# A água é plana e o relevo não a distingue.
	for c in terrain.meta.get("water", []):
		var a := (Vector2(c[0], -c[1]) / 1000.0 / span + Vector2(0.5, 0.5)) * MAP
		var b := (Vector2(c[2], -c[3]) / 1000.0 / span + Vector2(0.5, 0.5)) * MAP
		var radius: float = c[4] / 1000.0 / span * MAP
		var box := Rect2(a, Vector2.ZERO).expand(b).grow(radius)
		for j in range(maxi(0, int(box.position.y)), mini(MAP, ceili(box.end.y))):
			for i in range(maxi(0, int(box.position.x)), mini(MAP, ceili(box.end.x))):
				var p := Vector2(i + 0.5, j + 0.5)
				if p.distance_to(Geometry2D.get_closest_point_to_segment(p, a, b)) < radius:
					image.set_pixel(i, j, Color("4a7482"))
	for stone in terrain.stones:
		var c := Vector2i(((Vector2(stone.position.x, stone.position.z) / span) + Vector2(0.5, 0.5)) * MAP)
		var r := maxi(1, roundi(stone.radius / span * MAP))
		image.fill_rect(Rect2i(c - Vector2i(r, r), Vector2i(2 * r, 2 * r)), Color("2c211c"))
	return ImageTexture.create_from_image(image)


func _draw() -> void:
	if host != null and host.timeline.frames.is_empty():
		_word(Vector2(0, size.y / 2), host.status, 24, TEXT, HORIZONTAL_ALIGNMENT_CENTER, size.x)
		_word(Vector2(0, size.y / 2 + 34), "Esc returns to the Studio", 16, SOFT, HORIZONTAL_ALIGNMENT_CENTER, size.x)
		return
	super._draw()


func _header() -> void:
	var title := "LIVE  ·  RECREATIONAL MODEL"
	var tint := GOOD
	if host.kind == "fixture":
		title = "TRANSPORT CHECK, NO ENGINE"
		tint = WARN
	if not host.live:
		var synthetic: bool = host.timeline.meta.get("synthetic", false)
		title = "SCRIPTED DEMONSTRATION, NO ENGINE" if synthetic else "REPLAY  ·  RECREATIONAL MODEL"
		tint = WARN if synthetic else GOOD
		if not host.timeline.complete:
			title += "  ·  INCOMPLETE RECORDING"
	_word(Vector2(30, 48), "%s in %s" % [Catalogue.entry("vehicles", host.vehicle).name, Catalogue.entry("worlds", host.terrain.meta.name).name], 24)
	_word(Vector2(30, 71), title, 13, tint)
	var x := 30.0
	var names: Dictionary = host.timeline.PILOTS
	for key in names:
		var active: bool = host.mode == key
		var width := font.get_string_size(names[key], HORIZONTAL_ALIGNMENT_LEFT, -1, 16).x + 40
		draw_rect(Rect2(x, 88, width, 30), Color("f4efe6e6") if active else PANEL)
		_plain(Vector2(x + 10, 108), str(names.keys().find(key) + 1), 12, Color("17120f99") if active else SOFT)
		_plain(Vector2(x + 26, 109), names[key], 16, Color("17120f") if active else TEXT)
		x += width + 4
	_word(Vector2(30, 140), _control(), 14, SOFT)
	var y := 166.0
	if host.course.active():
		var over: bool = host.course.done(host.cursor) == host.course.targets.size()
		_word(Vector2(30, y), "%s   %s" % [host.course.label(host.cursor), host.course.time(host.course.clock(host.cursor))], 18, GOOD if over else TEXT)
		y += 24.0
	if host.camera.view != 0:
		_word(Vector2(30, y), "Camera: " + host.camera.views[host.camera.view], 14, SOFT)
	_mission(host.state)


## Canto inferior direito, por cima da cronologia.
func _mission_area(extra: bool) -> Rect2:
	var tall := 108.0 if extra else 86.0
	# Numa janela estreita os instrumentos chegam aqui, e o painel fica por cima deles.
	var low := 84.0 if size.x >= INSTRUMENTS + 396.0 else 176.0
	return Rect2(size.x - 396, size.y - low - tall, 366, tall)


func _mission(state: Dictionary) -> void:
	var line: Dictionary = host.mission.report(state, host.cursor)
	var next: String = host.mission.upcoming()
	if next == "" and host.live and not host.pipe.is_empty() and host.mission.target() != null:
		next = "Shift + click adds a stop"
	var area := _mission_area(next != "")
	if line.detail == "" and line.progress < 0.0 and next == "":
		area = Rect2(area.position + Vector2(0, area.size.y - 46), Vector2(area.size.x, 46))
	draw_rect(area, PANEL)
	draw_rect(Rect2(area.position, Vector2(3, area.size.y)), line.tint if line.tint != TEXT else GOOD)
	var x := area.position.x + 18
	var wide := area.size.x - 30
	var px := 20
	while px > 16 and font.get_string_size(line.title, HORIZONTAL_ALIGNMENT_LEFT, -1, px).x > wide:
		px -= 1
	_word(Vector2(x, area.position.y + 30), line.title, px, line.tint, HORIZONTAL_ALIGNMENT_LEFT, wide)
	px = 15
	while px > 12 and font.get_string_size(line.detail, HORIZONTAL_ALIGNMENT_LEFT, -1, px).x > wide:
		px -= 1
	_word(Vector2(x, area.position.y + 56), line.detail, px, TEXT, HORIZONTAL_ALIGNMENT_LEFT, wide)
	if line.progress >= 0.0:
		var bar := Rect2(x, area.position.y + 70, wide, 4)
		draw_rect(bar, FAINT)
		draw_rect(Rect2(bar.position, Vector2(wide * line.progress, 4)), line.tint if line.tint != TEXT else GOOD)
	if next != "":
		_word(Vector2(x, area.position.y + 96), next, 14, SOFT, HORIZONTAL_ALIGNMENT_LEFT, wide)


## Etiquetas das marcas do mundo. O destino principal fora da vista fica indicado na margem.
func _goal(state: Dictionary) -> void:
	var camera: Camera3D = host.camera
	var here_ := Vector2(state.x, state.z)
	var margin := Rect2(Vector2(24, 24), size - Vector2(48, 48))
	for label in host.mission.labels:
		var at: Vector2 = label.at
		var gap := at.distance_to(here_)
		var base := Vector3(at.x, host.terrain.surface(at.x, at.y), at.y)
		var far := camera.global_position.distance_to(base)
		var top := base + Vector3.UP * maxf(label.lift, far * 0.028 * label.lift / 2.0)
		# Com o alvo dentro do enquadramento, a etiqueta fica junto dele, mesmo que o cimo da haste saia.
		var seen := not camera.is_position_behind(base) and margin.has_point(camera.unproject_position(base))
		var main: bool = label.get("main", false)
		if main and gap < 6.0 and host.mission.labels.size() == 1:
			continue # Junto ao destino, a etiqueta taparia o veículo.
		var text: String = label.text
		if main and gap >= 6.0:
			text += "  ·  %.0f m" % gap
		if seen:
			var point := camera.unproject_position(top).clamp(margin.position, margin.end - Vector2(150, 0))
			draw_line(camera.unproject_position(base), point, Color(label.tint, 0.7), 1.5, true)
			if label.get("stop", false):
				draw_circle(point, 13.0, PANEL)
				draw_circle(point, 13.0, label.tint, false, 1.5, true)
				_word(point + Vector2(-20, 5), text, 15, label.tint, HORIZONTAL_ALIGNMENT_CENTER, 40)
				continue
			draw_colored_polygon(PackedVector2Array([point + Vector2(0, -7), point + Vector2(6, 0), point + Vector2(0, 7), point + Vector2(-6, 0)]), label.tint)
			_tag(point + Vector2(14, 5), text, 15 if main else 13, label.tint)
		elif main:
			# Fora da vista: seta na margem, na direção mais curta.
			var local := camera.global_transform.affine_inverse() * base
			var side := 1.0 if local.x > 0 else -1.0
			var p := Vector2(size.x - 46 if side > 0 else 46.0, size.y * 0.46)
			draw_colored_polygon(PackedVector2Array([p + Vector2(side * 14, 0), p + Vector2(-side * 6, -11), p + Vector2(-side * 6, 11)]), label.tint)
			var width := font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, 15).x
			_tag(p + Vector2(-width - 14 if side > 0 else 22.0, 5), text, 15, label.tint)
	if host.live and host.mission.hover != null and not map_open:
		var point: Vector2 = host.mouse + Vector2(20, 26)
		var width := font.get_string_size(host.mission.hover_note, HORIZONTAL_ALIGNMENT_LEFT, -1, 14).x
		point.x = minf(point.x, size.x - width - 16)
		_tag(point, host.mission.hover_note, 14, TEXT if host.mission.hover_fine else WARN)


## Texto sobre o mundo, com fundo, para se ler em solo claro.
func _tag(at: Vector2, value: String, px: int, tint: Color) -> void:
	var width := font.get_string_size(value, HORIZONTAL_ALIGNMENT_LEFT, -1, px).x
	draw_rect(Rect2(at + Vector2(-7, -px - 2), Vector2(width + 14, px + 9)), PANEL)
	_plain(at, value, px, tint)


func _drive(state: Dictionary) -> void:
	var y := size.y - 42
	var trouble: bool = state.slip > 0.2
	_word(Vector2(30, y), "%.1f" % absf(state.speed), 60)
	var over := font.get_string_size("%.1f" % absf(state.speed), HORIZONTAL_ALIGNMENT_LEFT, -1, 60).x + 42
	_word(Vector2(over, y - 22), "m/s", 17, SOFT)
	_word(Vector2(over, y), "Reverse" if state.speed < -0.05 else "Turning in place" if state.pivot > 0.5 else "", 15, SOFT)
	var top := _top()
	draw_rect(Rect2(30, y + 14, 200, 4), FAINT)
	draw_rect(Rect2(30, y + 14, 200 * clampf(absf(state.wheel) / top, 0, 1), 4), WARN if trouble else SOFT)
	draw_rect(Rect2(30, y + 14, 200 * clampf(absf(state.speed) / top, 0, 1), 4), TEXT)
	if trouble:
		_word(Vector2(240, y + 20), "wheels %.1f m/s" % absf(state.wheel), 14, WARN)


func _top() -> float:
	return 3.0


## Esquema visto de cima: orientação de cada roda e deslocamento da suspensão.
func _wheels(state: Dictionary) -> void:
	var centre := Vector2(330, size.y - 92)
	var suspension = host.rover.suspension
	var tint := WARN if state.slip > 0.2 else TEXT
	draw_rect(Rect2(centre - Vector2(13, 24), Vector2(26, 46)), FAINT)
	for index in 6:
		var side := -1.0 if index < 3 else 1.0
		var rise: float = clampf((suspension.hubs[index].y - suspension.height) / 0.35 - 0.75, -1.0, 1.0)
		_wheel(centre + Vector2(side * 28, [-34.0, 2.0, 36.0][index % 3]), side, suspension.steering[index], rise, tint)
	_soil(Vector2(centre.x + 58, centre.y - 22), state)


func _wheel(at: Vector2, side: float, turn: float, rise: float, tint: Color) -> void:
	draw_set_transform(at, turn)
	draw_rect(Rect2(-6, -11, 12, 22), tint)
	draw_set_transform(Vector2.ZERO)
	draw_rect(Rect2(at.x + side * 15 - 1.5, at.y - 11, 3, 22), FAINT)
	draw_rect(Rect2(at.x + side * 15 - 3, at.y - rise * 11 - 1.5, 6, 3), GOOD)


func _soil(at: Vector2, state: Dictionary) -> void:
	_word(at, "Slope %.0f°" % rad_to_deg(atan(state.grade)), 14, SOFT)
	_word(at + Vector2(0, 22), "Loose ground" if state.sand > 0.55 else "Firm ground" if state.sand < 0.3 else "Mixed ground", 14, SOFT)
	_word(at + Vector2(0, 44), "Grip in use %.0f%%" % (state.grip * 100), 14, WARN if state.grip > 0.85 else SOFT)


## Mensagens comuns a todos os veículos. Devolve se já mostrou alguma.
func _interrupted() -> bool:
	if said() != "":
		_notice(_said.title, _said.body, _said.tint)
		return true
	if host.live and not host.pipe.is_empty() and not host.paused:
		var refusal: Dictionary = host.timeline.event(["refused"], host.cursor)
		if not refusal.is_empty() and (host.cursor - refusal.tick) * host._tick < host.mission.REFUSAL:
			var tank := "battery" if host.flying and host.craft.electric else "tank"
			_notice("Refused: " + host.timeline.WHY[refusal.reason], {"steep": "The vehicle cannot rest there. Try a flatter spot.",
					"range": "Land and let it refill, then click again. Or pick a closer place.", "water": "Pick dry ground near the shore.",
					"far": "Too far even on a full %s. Get there in two hops." % tank,
					"crowded": "There is no clear strip to land on, or no way to taxi there." if host.body == "bush" else "Land, rocks or the edge are too close for its size." if host.afloat() else "Rocks, slopes or the edge are too close for its size.",
					"land": "Pick a spot on open water, away from the shore."}[refusal.reason], host.mission.BAD)
			return true
		# Cenário livre ainda sem destino: um convite calmo até ao primeiro clique.
		if host.timeline.free and host.mission.target() == null and host.state.get("phase", "") in ["landed", "arrived", "cruise", "driver"] \
				and absf(host.state.get("speed", 0.0)) < 0.3 and not host.timeline.asked(host.cursor):
			_notice(("Click open water to %s there" if host.afloat() else "Click anywhere to %s there") % host.mission.word("verb"), "Shift + click adds more stops. H lists the controls.", TEXT)
			return true
	if host.live and host.pipe.is_empty():
		_notice("Session ended", host.status + ". Enter starts again. Esc returns to the Studio.", WARN)
		return true
	if host.paused and host.live:
		_notice("Paused", "Press Space to continue.", TEXT)
		return true
	if host.course.active() and host.course.reached.size() == host.course.targets.size() and host.course.done(host.cursor) == host.course.targets.size():
		var since: float = (host.cursor - host.course.reached[-1]) * host._tick
		if since < 8.0:
			_notice(host.course.label(host.cursor), "Time %s." % host.course.time(host.course.clock(host.cursor)), GOOD)
			return true
	return false


func _message(state: Dictionary) -> void:
	if _interrupted():
		return
	var asked: bool = host.timeline.asked(host.cursor)
	var first: Dictionary = host.timeline.event(["accepted", "moved", "retarget"], host.cursor)
	if state.get("unreachable", false) and state.phase == "cruise" and asked and (host.cursor - first.get("tick", 0)) * host._tick < 6.0:
		if host.mission.wet(state.goal):
			_notice("That point is water", "The route ends at the nearest bank it can reach.", WARN)
		else:
			_notice("The wheels cannot reach that point", "The route ends at the closest place they can reach.", WARN)
		return
	var note := {}
	match state.phase:
		"hold":
			note = {"title": "Safety stop", "body": "The wheels slipped or the vehicle touched something."}
			if state.slip > 0.2:
				note = {"title": "Wheels slipping", "body": "The autopilot is stopping before it digs in."}
		"back":
			note = {"title": "Backing up", "body": "Attempt %d. It resumes the route once it has grip." % maxi(1, state.attempts)}
		"resume":
			note = {"title": "Grip recovered", "body": "Returning to the route.", "tint": GOOD}
		"escape":
			note = {"title": "Looking for a way out", "body": "It turns to a clear heading and drives off."}
		"stuck":
			note = {"title": "No way through", "body": "It tries again in 10 s. Press 1 to drive yourself." if host.live else "The autopilot waited before trying again."}
	if note.is_empty():
		match state.cause:
			"failure":
				note = {"title": "Traction lost", "body": "The wheels are on loose ground. F ends the failure." if host.live else "The wheels lost grip on loose ground."}
			"slope":
				note = {"title": "At the limit of grip", "body": "This slope is too steep for this ground. Back off or go around."}
			"stone":
				note = {"title": "Rock ahead", "body": "Reverse to go around it."}
			"water":
				note = {"title": "Water ahead", "body": "It cannot go into water. Back off or go around the shore."}
			"rear":
				note = {"title": "Rock behind", "body": "Drive forward to make room."}
			"edge":
				note = {"title": "Edge of the area", "body": "Turn back into the area."}
	if not note.is_empty():
		_notice(note.title, note.body, note.get("tint", WARN))


## Onde acaba o cabeçalho, da esquerda.
func _header_end() -> float:
	return 30.0 + maxf(340.0, font.get_string_size("%s in %s" % [Catalogue.entry("vehicles", host.vehicle).name,
			Catalogue.entry("worlds", host.terrain.meta.name).name], HORIZONTAL_ALIGNMENT_LEFT, -1, 24).x)


func _notice(title: String, body: String, tint: Color) -> void:
	var width := maxf(font.get_string_size(title, HORIZONTAL_ALIGNMENT_LEFT, -1, 24).x, font.get_string_size(body, HORIZONTAL_ALIGNMENT_LEFT, -1, 16).x) + 44
	# Numa janela estreita, um aviso largo desce para não tapar o cabeçalho.
	var y := 74.0 if (size.x - width) / 2.0 > _header_end() + 10.0 else 250.0
	draw_rect(Rect2((size.x - width) / 2, y - 34, width, 76 if body != "" else 48), PANEL)
	_word(Vector2(0, y), title, 24, tint, HORIZONTAL_ALIGNMENT_CENTER, size.x)
	_word(Vector2(0, y + 26), body, 16, TEXT, HORIZONTAL_ALIGNMENT_CENTER, size.x)


func _map(state: Dictionary) -> void:
	var area := _map_area()
	if map_open:
		draw_rect(Rect2(Vector2.ZERO, size), Color("17120f99"))
	draw_texture_rect(_relief, area, false)
	draw_rect(area, FAINT, false, 1.0)
	var k := 1.8 if map_open else 1.0
	var line_ = host.timeline
	var trail := PackedVector2Array()
	for i in line_.trail_ticks.bsearch(int(host.cursor), false):
		trail.append(_on_map(area, line_.trail[i].x, line_.trail[i].y))
	var here := _on_map(area, state.x, state.z)
	trail.append(here)
	if trail.size() > 1:
		draw_polyline(trail, TEXT, 1.5 * k, true)
	var route: PackedVector2Array = state.get("route", PackedVector2Array())
	if route.size() > 1 and state.mode != "manual" and state.phase != "arrived":
		var line := PackedVector2Array()
		for point in route:
			line.append(_on_map(area, point.x, point.y))
		draw_polyline(line, GOOD, 1.5 * k, true)
	var count: int = host.course.done(host.cursor)
	for i in host.course.targets.size():
		var at := _on_map(area, host.course.targets[i].x, host.course.targets[i].y)
		draw_circle(at, 4.5 * k, Color(GOOD if i < count else TEXT, 0.9), i < count, -1.0 if i < count else 1.5, true)
		if map_open:
			_word(at + Vector2(10, 5), str(i + 1), 15)
	var before := here
	for label in host.mission.labels:
		var at := _on_map(area, label.at.x, label.at.y)
		if label.get("stop", false):
			draw_dashed_line(before, at, Color(GOOD, 0.45), 1.0, 5.0)
			draw_circle(at, 7.0 * k, PANEL)
			draw_circle(at, 7.0 * k, GOOD, false, 1.5, true)
			_word(at + Vector2(-20, 4), label.text, 11, GOOD, HORIZONTAL_ALIGNMENT_CENTER, 40)
			before = at
		elif label.tint == host.mission.BAD:
			for way in [Vector2(1, 1), Vector2(1, -1)]:
				draw_line(at - way * 5.0 * k, at + way * 5.0 * k, label.tint, 2.0 * k, true)
		elif label.get("main", false):
			draw_dashed_line(here, at, Color(GOOD, 0.6), 1.0, 5.0)
			draw_circle(at, 4.0 * k, GOOD)
			before = at
	draw_set_transform(here, state.yaw, Vector2(k, k))
	draw_colored_polygon(PackedVector2Array([Vector2(0, -8), Vector2(5, 6), Vector2(0, 3), Vector2(-5, 6)]), WARN)
	draw_set_transform(Vector2.ZERO)
	if map_open:
		_word(area.position + Vector2(0, -14), "Click to choose a destination. Shift + click adds a stop" if host.live else "Recorded path", 18)
	else:
		_word(area.position + Vector2(0, area.size.y + 20), "M  Map     H  Controls", 13, SOFT)


func _lines(state: Dictionary) -> Array:
	var s = host.rover.suspension
	var worst := 0.0
	for gap in s.gaps:
		worst = maxf(worst, absf(gap))
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Position %.2f / %.2f m   heading %03d°" % [state.x, -state.z, posmod(roundi(rad_to_deg(state.yaw)), 360)],
		"Slip %.0f%%   side drift %.2f m/s" % [state.slip * 100, state.drift],
		"Pitch %.1f°   roll %.1f°   rocker %.1f°" % [rad_to_deg(s.pitch), rad_to_deg(s.roll), rad_to_deg(s.rocker)],
		"Bogies %.1f° / %.1f°   contact error %.1f mm" % [rad_to_deg(s.bogies[0]), rad_to_deg(s.bogies[1]), worst * 1000]]


func _details(state: Dictionary) -> void:
	var lines := _lines(state) + ["Engine %.0f ms per command   %.0f frames/s   gravity %.2f m/s²" % [state.latency, Engine.get_frames_per_second(), host.terrain.meta.gravity_mm_s2 / 1000.0],
		"Graphics: %s, %d%% resolution" % [Quality.label(), roundi(get_viewport().scaling_3d_scale * 100)],
		"Uncalibrated recreational model. Not scientific evidence."]
	draw_rect(Rect2(28, 198, 580, lines.size() * 23 + 20), PANEL)
	for i in lines.size():
		_plain(Vector2(42, 222 + i * 23), lines[i], 15, TEXT)


func _timeline() -> void:
	_bar_at(540.0, 10.0)


func _bar_at(from: float, rate: float) -> void:
	var last := maxi(1, host.timeline.frames.size() - 1)
	_bar = Rect2(from, size.y - 42, size.x - from - 40, 6)
	draw_rect(_bar, FAINT)
	draw_rect(Rect2(_bar.position, Vector2(_bar.size.x * host.cursor / last, 6)), TEXT)
	var label := ""
	for index in host.timeline.marks:
		draw_rect(Rect2(_bar.position.x + _bar.size.x * index / last - 1, _bar.position.y - 5, 2, 16), WARN)
		if index <= host.cursor:
			label = host.timeline.marks[index]
	_word(_bar.position + Vector2(0, -16), "%s   %.1f / %.1f s   ×%s" % ["II" if host.paused else "▶", host.cursor / rate, last / rate, host.speed], 15)
	_word(_bar.position + Vector2(230, -16), label, 15, SOFT)


func _rows() -> Array:
	return [["W  S", "Accelerate, brake and reverse"], ["A  D", "Steer. When stopped, turn in place"], ["1  2  3", "Manual, assisted, autonomous"],
		["F", "Start or end a traction failure"]]


func _destinations() -> Array:
	var rows := [["Click", "Destination, on the ground or the map"], ["Shift + click", "Add a stop. Alt + click does the same"],
		["Backspace", "Remove the last stop, or give up"], ["N", "%s here now" % ("Land" if host.flying else "Stop")], ["B", "Go back to the start point"]]
	if host.flying:
		rows[1] = ["Shift + click", "Add a stop. By hand, use Alt + click"]
	return rows


## Duas colunas, para caber em 1280 × 720.
func _guide() -> void:
	var view := [["C", "Change camera"], ["Right button", "Orbit. The wheel changes the distance"], ["R", "Reset the camera"], ["Arrows, Q, E", "Move the free camera"],
		["M", "Map"], ["L", "Day, low sun or night"], ["G", "Graphics"], ["I", "Telemetry"], ["F11", "Window or full screen"], ["Esc", "Back to the Studio"]]
	var left := [[host.mission.word("verb").capitalize(), ""]] + _rows() + [["", ""], ["Destinations", ""]] + _destinations()
	if host.live:
		view = [["Space", "Pause"], ["Enter", "Start the session again"]] + view
	else:
		left = [["Playback", ""], ["Space", "Pause"], ["←  →", "Back or forward 1 s"], ["↑  ↓", "Next or previous event"], ["Tab", "Playback speed"],
			["Home", "Back to the start"], ["Click", "Jump on the timeline"]]
	var right := [["View and session", ""]] + view
	var tall := maxi(left.size(), right.size()) * 27 + 36
	var area := Rect2(size / 2 - Vector2(460, tall / 2.0), Vector2(920, tall))
	draw_rect(area, Color("17120ff2"))
	for column in 2:
		var rows: Array = [left, right][column]
		var x := area.position.x + 26 + column * 462
		for i in rows.size():
			var y := area.position.y + 34 + i * 27
			if rows[i][1] == "":
				_plain(Vector2(x, y), rows[i][0], 18, TEXT)
			else:
				_plain(Vector2(x, y), rows[i][0], 16, GOOD)
				_plain(Vector2(x + 128, y), rows[i][1], 16, TEXT)
