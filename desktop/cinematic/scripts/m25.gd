extends Node3D
## Horizonte (M25). Direto e reprodução de sessões recreativas no terreno comum ao motor.

const ROOT := "D:/Dev/BuildCache/vv-play/m25/"
const HOST := ROOT + "target/release/vv-drive.exe"
const TERRAIN := preload("res://scripts/m25_terrain.gd")
const ENGINE := "vv-drive / modelo reduzido m25 / observações exatas"
const TICK := 0.1
## O comando segue 25 ms antes do fim do passo, para usar a leitura mais recente das teclas.
const SEND_AFTER_US := 75000
## Encerra antes do limite de 900 s, que o motor aplica por si.
const SESSION_US := 895000000

var terrain := TERRAIN.new()
var timeline := preload("res://scripts/m25_timeline.gd").new()
var world := preload("res://scripts/m25_world.gd").new()
var rover := preload("res://scripts/m25_rover.gd").new()
var tracks := preload("res://scripts/m25_tracks.gd").new()
var camera := preload("res://scripts/m25_camera.gd").new()
var overlay := preload("res://scripts/m25_hud.gd").new()

var kind := ""
var live := false
var state := {}
var cursor := 0.0
var speed := 1.0
var paused := false
var dusk := true
var status := ""
var goal := Vector2(56, -52)
var mode := "manual"
var failed := false
var pipe := {}
var recording: FileAccess
var digest := HashingContext.new()
var latency := 0.0
var _buffer := ""
var _waiting := false
var _matched := false
var _begun_us := 0
var _session_us := SESSION_US
var _sent := ""
var _sent_us := 0
var _received_us := 0
var _written := 0
var _last_us := 0
var _intervals := PackedFloat32Array()
var _shots := PackedInt32Array()


func _ready() -> void:
	set_process(false)
	set_process_input(false)
	var token := OS.get_environment("VVLAB_DEV_LAUNCH")
	if RuntimeGuard._why != "" or token.is_empty() or DirAccess.rename_absolute(token, token + ".used") != OK \
			or ProjectSettings.get_setting("application/config/name") != "VV Lab Cinematic Dev":
		get_tree().quit(78)
		return
	var args := OS.get_cmdline_user_args()
	kind = args[0] if not args.is_empty() else ""
	live = kind in ["drive", "mission", "fixture"]
	if not terrain.open() or not rover.build(terrain):
		printerr("Terreno ou modelo ausente ou diferente do esperado.")
		get_tree().quit(4)
		return
	if kind in ["replay", "shots", "bench", "check"]:
		if not _open_recording():
			printerr(timeline.problem)
			get_tree().quit(5)
			return
	elif not live and kind != "menu":
		get_tree().quit(78)
		return
	get_viewport().msaa_3d = Viewport.MSAA_4X
	add_child(world)
	world.build(terrain)
	add_child(rover)
	add_child(tracks)
	tracks.build(terrain)
	camera.terrain = terrain
	camera.far = 900.0
	add_child(camera)
	if kind == "menu":
		_menu(args.has("ready"))
		return
	var layer := CanvasLayer.new()
	add_child(layer)
	overlay.host = self
	layer.add_child(overlay)
	overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	if kind == "mission":
		mode = "auto"
	if kind == "shots":
		for value in args.slice(1):
			if value.begins_with("c"):
				camera.view = int(value)
			elif value == "mapa":
				overlay.map_open = true
			elif value == "guia":
				overlay.guide = true
				overlay.details = true
			else:
				_shots.append(int(value))
		paused = true
	if kind in ["bench", "shots", "check"]:
		DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
	if kind == "bench":
		# Carga fixa: 35 s da gravação, com a falha, a retoma e a mudança de luz.
		cursor = 300.0
	set_process(true)
	set_process_input(true)
	if kind == "check":
		_check()
	elif live:
		_start()


func _menu(ready_to_drive: bool) -> void:
	rover.pose({"x": -61.0, "z": 57.0, "yaw": 0.8, "curve": 0.12, "pivot": 0.0, "sink": 0.0, "sway": Vector3.ZERO,
		"travel": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]})
	camera.fov = 44
	camera.position = rover.position + Vector3(-1.6, 1.25, -5.4)
	camera.position.y = maxf(camera.position.y, terrain.height(camera.position.x, camera.position.z) + 0.7)
	camera.look_at(rover.position + Vector3(1.7, 0.85, 0.0))
	var menu := preload("res://scripts/m25_menu.gd").new()
	add_child(menu)
	menu.display(ready_to_drive)
	if OS.get_cmdline_user_args().has("captura"):
		for i in 5:
			await RenderingServer.frame_post_draw
		get_viewport().get_texture().get_image().save_png(ROOT + "work/menu.png")
		get_tree().quit()


func _open_recording() -> bool:
	var path := OS.get_environment("VV25_FILE").replace("\\", "/")
	if path.get_base_dir() != ROOT + "recordings" and path not in [ROOT + "preview.jsonl", ROOT + "work/fixture.jsonl"]:
		timeline.problem = "Gravação fora da pasta permitida."
		return false
	return timeline.open(path, terrain.sha)


# --- Sessão em direto ---

func _start() -> void:
	_begun_us = Time.get_ticks_usec()
	status = "A validar a sessão"
	if kind == "fixture":
		_start_fixture()
		return
	var key := OS.get_environment("VV25_TOKEN")
	if key.length() != 64 or not key.is_valid_hex_number(false):
		_stop("Credencial indisponível")
		return
	var output := ROOT + "recordings/" + Time.get_datetime_string_from_system().replace(":", "-") + "-" + key.sha256_text().left(8) + ".jsonl"
	if FileAccess.file_exists(output):
		_stop("A gravação já existe")
		return
	recording = FileAccess.open(output, FileAccess.WRITE)
	if recording == null:
		_stop("Não foi possível criar a gravação")
		return
	digest.start(HashingContext.HASH_SHA256)
	_write(JSON.stringify({"schema": timeline.SCHEMA, "profile": OS.get_environment("VV25_PROFILE"), "session": kind,
		"scenario": "Travessia do Sal 1:1", "engine": ENGINE, "terrain": terrain.sha, "scientific": false, "synthetic": false}))
	pipe = OS.execute_with_pipe(HOST, [key], false)
	if pipe.is_empty():
		_stop("Motor indisponível")
		return
	_waiting = true
	_received_us = Time.get_ticks_usec()


## Ensaio do transporte com respostas fixas em Python. Não usa o motor nem uma credencial.
func _start_fixture() -> void:
	var variant := OS.get_cmdline_user_args()
	if variant.has("curta"):
		_session_us = 3000000
	recording = FileAccess.open(ROOT + "work/fixture.jsonl", FileAccess.WRITE)
	digest.start(HashingContext.HASH_SHA256)
	_write(JSON.stringify({"schema": timeline.SCHEMA, "profile": "sem-perfil", "session": kind, "scenario": "Ensaio de transporte",
		"engine": "nenhum, respostas fixas", "terrain": terrain.sha, "scientific": false, "synthetic": true}))
	pipe = OS.execute_with_pipe("C:/Python314/python.exe", ["-I", "-B", ProjectSettings.globalize_path("res://../../scripts/cinematic/m25/pipe.py"),
		"0" if variant.has("outro") else terrain.sha], false)
	_waiting = true
	_received_us = Time.get_ticks_usec()


func _write(line: String) -> void:
	if recording == null:
		return
	var bytes := (line + "\n").to_utf8_buffer()
	if _written + bytes.size() > timeline.LIMIT - 4096:
		_stop("Limite da gravação atingido")
		return
	recording.store_buffer(bytes)
	recording.flush()
	if recording.get_error() != OK:
		_stop("Falha ao gravar")
		return
	digest.update(bytes)
	_written += bytes.size()


func _stop(reason: String) -> void:
	if not pipe.is_empty():
		pipe.stdio.close()
		pipe.stderr.close()
		pipe = {}
	status = reason
	if kind == "fixture":
		print("FIM ", reason)
		if reason != "Fim":
			get_tree().quit()
	_waiting = false
	_close_recording()


func _close_recording() -> void:
	if recording == null:
		return
	var file := recording
	recording = null
	if not timeline.frames.is_empty():
		var summary := _summary()
		summary.merge({"end": timeline.frames.size() - 1, "sha256": digest.finish().hex_encode()})
		file.store_line(JSON.stringify(summary))
	file.close()


func _summary() -> Dictionary:
	var sorted := _intervals.duplicate()
	sorted.sort()
	var result := {"frames": sorted.size(), "gpu": RenderingServer.get_video_adapter_name(),
		"cpu": OS.get_processor_name(), "resolution": str(get_viewport().get_visible_rect().size)}
	if sorted.size() > 100:
		for q in [["p50_ms", 0.5], ["p95_ms", 0.95], ["p99_ms", 0.99], ["max_ms", 1.0]]:
			result[q[0]] = snappedf(sorted[int((sorted.size() - 1) * q[1])], 0.001)
	return result


func _exit_tree() -> void:
	_stop("Fim")


func _exchange() -> void:
	if pipe.is_empty():
		return
	var now := Time.get_ticks_usec()
	if now - _begun_us >= _session_us:
		_stop("Fim da sessão de 15 minutos")
		return
	if not OS.is_process_running(pipe.pid):
		_receive()
		if not pipe.is_empty():
			_stop("O motor terminou ou a autorização foi revogada")
		return
	if _waiting:
		_receive()
		if _waiting and now - _received_us > 5000000 and now - _sent_us > 5000000:
			_stop("O motor não respondeu")
	elif not paused and now - _received_us >= SEND_AFTER_US:
		_send()


func _receive() -> void:
	_buffer += pipe.stdio.get_buffer(4096).get_string_from_utf8()
	if _buffer.length() > 4096:
		_stop("Resposta inválida")
		return
	var end := _buffer.find("\n")
	if end < 0:
		return
	var line := _buffer.left(end).strip_edges()
	_buffer = _buffer.substr(end + 1)
	var raw = JSON.parse_string(line)
	if raw is Dictionary and raw.has("error"):
		_stop(str(raw.error))
		return
	if not _matched:
		if not raw is Dictionary or raw.get("terrain") != terrain.sha:
			_stop("O motor usa outro terreno")
			return
		_matched = true
		_receive()
		return
	var now := Time.get_ticks_usec()
	latency = (now - _sent_us) / 1000.0 if _sent_us else 0.0
	var frame := timeline.parse(raw, dusk, latency)
	if not _waiting or frame.is_empty() or not _buffer.is_empty():
		_stop("Resposta inválida")
		return
	# O registo guarda a linha do motor sem a converter.
	_write('{"frame":%s,"command":%s,"ms":%.2f,"dusk":%s}' % [line, _sent if _sent else "null", latency, dusk])
	timeline.append(frame)
	_received_us = now
	_waiting = false
	if frame.tick == timeline.MAX_TICKS:
		_stop("Limite de passos atingido")


func _send() -> void:
	var axis := controls()
	_sent = JSON.stringify({"mode": mode, "steer": roundi(axis.x * 1000), "throttle": roundi(axis.y * 1000),
		"goal": [roundi(goal.x * 1000), roundi(-goal.y * 1000)], "traction_loss": failed})
	_sent_us = Time.get_ticks_usec()
	pipe.stdio.store_string(_sent + "\n")
	_waiting = true


## Teclado ou comando de jogo. Em autónomo ou sem foco, não há comandos do condutor.
func controls() -> Vector2:
	if not live or mode == "auto" or not (get_window().has_focus() or kind == "fixture"):
		return Vector2.ZERO
	var axis := Vector2(_down(KEY_D) - _down(KEY_A), _down(KEY_W) - _down(KEY_S))
	if not Input.get_connected_joypads().is_empty():
		var pad: int = Input.get_connected_joypads()[0]
		var turn := Input.get_joy_axis(pad, JOY_AXIS_LEFT_X)
		axis.x += signf(turn) * maxf(0.0, (absf(turn) - 0.15) / 0.85)
		var push := Input.get_joy_axis(pad, JOY_AXIS_TRIGGER_RIGHT) - Input.get_joy_axis(pad, JOY_AXIS_TRIGGER_LEFT)
		axis.y += push if absf(push) > 0.05 else 0.0
	return axis.clamp(-Vector2.ONE, Vector2.ONE)


func _down(key: Key) -> int:
	return int(Input.is_key_pressed(key))


# --- Interação ---

func _input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		_press(event.keycode)
	elif event is InputEventMouseButton:
		match event.button_index:
			MOUSE_BUTTON_RIGHT:
				camera.orbiting = event.pressed
			MOUSE_BUTTON_WHEEL_UP when event.pressed:
				camera.zoom = maxf(4.2, camera.zoom - 0.7)
			MOUSE_BUTTON_WHEEL_DOWN when event.pressed:
				camera.zoom = minf(30.0, camera.zoom + 0.7)
			MOUSE_BUTTON_LEFT when event.pressed:
				_click(event.position)
	elif event is InputEventMouseMotion and camera.orbiting:
		camera.drag(event.relative)


func _press(key: Key) -> void:
	match key:
		KEY_ESCAPE:
			if overlay.map_open:
				overlay.map_open = false
			else:
				get_tree().quit()
		KEY_F11:
			var full := get_window().mode == Window.MODE_FULLSCREEN
			get_window().mode = Window.MODE_WINDOWED if full else Window.MODE_FULLSCREEN
		KEY_H:
			overlay.guide = not overlay.guide
		KEY_I:
			overlay.details = not overlay.details
		KEY_M:
			overlay.map_open = not overlay.map_open
		KEY_C:
			camera.cycle()
		KEY_R:
			camera.reset()
		KEY_L:
			dusk = not dusk
			world.set_dusk(dusk)
		KEY_SPACE:
			if not live and cursor >= timeline.frames.size() - 1:
				cursor = 0.0
			paused = not paused
		KEY_1, KEY_2, KEY_3:
			if live:
				mode = timeline.MODES.keys()[key - KEY_1]
		KEY_F:
			if live:
				failed = not failed
		KEY_TAB:
			if not live:
				speed = {0.25: 0.5, 0.5: 1.0, 1.0: 2.0, 2.0: 4.0, 4.0: 0.25}[speed]
		KEY_HOME:
			_seek(0)
		KEY_RIGHT:
			_seek(int(cursor) + 10)
		KEY_LEFT:
			_seek(int(cursor) - 10)
		KEY_UP:
			_seek(timeline.next_mark(int(cursor), 1))
		KEY_DOWN:
			_seek(timeline.next_mark(int(cursor), -1))


func _seek(index: int) -> void:
	if live or camera.view == 3:
		return
	cursor = clampf(index, 0, timeline.frames.size() - 1)
	paused = true


func _click(at: Vector2) -> void:
	if not live:
		var place: float = overlay.scrub(at)
		if place >= 0.0:
			_seek(roundi(place * (timeline.frames.size() - 1)))
		return
	var target = overlay.map_point(at)
	if target == null and not overlay.map_open:
		var hit = terrain.intersect(camera.project_ray_origin(at), camera.project_ray_normal(at))
		if hit != null:
			target = Vector2(hit.x, hit.z)
	if target != null and maxf(absf(target.x), absf(target.y)) <= 86.0:
		goal = target


# --- Ciclo ---

func _process(dt: float) -> void:
	if live:
		if kind == "fixture":
			_exercise()
		elif not get_window().has_focus() and not timeline.frames.is_empty() and not paused:
			paused = true
		_exchange()
	if timeline.frames.is_empty():
		overlay.queue_redraw()
		return
	_measure()
	var latest := timeline.frames.size() - 1.0
	if live:
		# Segue cerca de um passo atrás do motor e absorve pequenas variações de chegada.
		var lag := latest - cursor
		cursor = minf(latest, cursor + dt / TICK * clampf(1.0 + (lag - 0.55) * 0.35, 0.8, 1.6))
	elif not _shots.is_empty() or kind == "shots":
		_shoot()
	elif not paused:
		cursor = minf(latest, cursor + dt / TICK * speed)
	show_state(dt)
	if kind == "bench" and cursor >= minf(latest, 650.0):
		print("BENCH ", JSON.stringify(_summary()))
		var slow := []
		for i in _intervals.size():
			if _intervals[i] > 16.7:
				slow.append("%d: %.1f ms" % [i, _intervals[i]])
		print("LENTAS ", slow.size(), " ", slow.slice(0, 12))
		get_tree().quit()


func show_state(dt: float) -> void:
	state = timeline.at(cursor)
	if not live:
		goal = state.goal
		mode = state.mode
		if state.dusk != dusk and kind != "shots":
			dusk = state.dusk
			world.set_dusk(dusk)
	rover.pose(state)
	tracks.follow(timeline.frames, cursor, state)
	tracks.dust(rover.suspension, state, not paused and (live or cursor < timeline.frames.size() - 1))
	var keys := Vector3(_down(KEY_RIGHT) - _down(KEY_LEFT), _down(KEY_E) - _down(KEY_Q), _down(KEY_DOWN) - _down(KEY_UP))
	camera.follow(rover, state, keys, dt)
	overlay.queue_redraw()


func _measure() -> void:
	var now := Time.get_ticks_usec()
	if _last_us and _intervals.size() < 400000 and (not paused or kind == "bench"):
		_intervals.append((now - _last_us) / 1000.0)
	_last_us = now


# --- Verificação sem motor ---

var _script_tick := -1

## Teclas e cliques reais, em passos fixos, para o ensaio de transporte.
func _exercise() -> void:
	var tick := timeline.frames.size() - 1
	if tick == _script_tick:
		return
	_script_tick = tick
	match tick:
		2: _tap(KEY_W, true)
		20: _tap(KEY_D, true)
		28: _tap(KEY_D, false)
		34:
			_tap(KEY_W, false)
			_tap(KEY_2, true)
		44: _tap(KEY_3, true)
		50: _press_mouse(overlay._map_area().get_center())
		55: _press_mouse(size_of_view() * Vector2(0.5, 0.42))
		60: _tap(KEY_F, true)
		70: _tap(KEY_F, true)
		74: _tap(KEY_L, true)
		90: get_tree().quit()


func size_of_view() -> Vector2:
	return get_viewport().get_visible_rect().size


func _tap(key: Key, down: bool) -> void:
	var event := InputEventKey.new()
	event.keycode = key
	event.pressed = down
	Input.parse_input_event(event)


func _press_mouse(at: Vector2) -> void:
	var event := InputEventMouseButton.new()
	event.button_index = MOUSE_BUTTON_LEFT
	event.pressed = true
	event.position = at
	Input.parse_input_event(event)


var _settling := 0

## Capturas em passos pedidos. Percorre a gravação sem saltos para acumular poeira e rastos.
func _shoot() -> void:
	if _shots.is_empty():
		get_tree().quit()
		return
	paused = false
	if cursor < _shots[0]:
		cursor = minf(_shots[0], cursor + (0.25 if _shots[0] - cursor < 30.0 else 2.0))
		return
	_settling += 1
	if _settling == 2:
		get_viewport().get_texture().get_image().save_png(ROOT + "work/shot-%s-%d-%04d.png" % [OS.get_environment("VV25_SHOT"), camera.view, _shots[0]])
		_shots.remove_at(0)
		_settling = 0


## Confirma que um salto na cronologia dá a mesma pose que a reprodução contínua e que não há motor.
func _check() -> void:
	var begun := Time.get_ticks_msec()
	set_process(false)
	var last := timeline.frames.size() - 1
	var seen := {}
	cursor = 0.0
	while cursor < last:
		show_state(0.016)
		if is_equal_approx(fmod(cursor, 37.0), 0.0):
			seen[cursor] = _fingerprint()
		cursor += 0.5
	var points := seen.keys()
	points.reverse()
	for point in points:
		cursor = point
		show_state(0.016)
		if _fingerprint() != seen[point]:
			printerr("A pose difere depois do salto para ", point)
			get_tree().quit(6)
			return
	if not pipe.is_empty() or recording != null:
		get_tree().quit(7)
		return
	if not _sweep():
		get_tree().quit(8)
		return
	print("MONTAGEM %d ms" % begun)
	print("CHECK ", points.size(), " posições, ", timeline.frames.size(), " passos, ", timeline.marks.size(), " eventos, completa ", timeline.complete)
	get_tree().quit()


## Resolve a suspensão numa grelha de poses, incluindo dunas, cratera, lajes e junto ao limite.
func _sweep() -> bool:
	var suspension = rover.suspension
	var gaps: Array[float] = []
	var limits := {"pitch": 0.0, "roll": 0.0, "rocker": 0.0, "bogie": 0.0, "iterations": 0}
	var elapsed := 0
	for i in 1500:
		var x := fposmod(i * 61.803, 175.0) - 87.5
		var z := fposmod(i * 38.197, 175.0) - 87.5
		suspension.steer([0.0, 0.357, -0.357][i % 3], 1.0 if i % 7 == 0 else 0.0)
		var start := Time.get_ticks_usec()
		suspension.solve(x, z, i * 0.7)
		elapsed += Time.get_ticks_usec() - start
		for gap in suspension.gaps:
			gaps.append(absf(gap) * 1000.0)
		limits.pitch = maxf(limits.pitch, absf(rad_to_deg(suspension.pitch)))
		limits.roll = maxf(limits.roll, absf(rad_to_deg(suspension.roll)))
		limits.rocker = maxf(limits.rocker, absf(rad_to_deg(suspension.rocker)))
		limits.bogie = maxf(limits.bogie, maxf(absf(rad_to_deg(suspension.bogies[0])), absf(rad_to_deg(suspension.bogies[1]))))
		limits.iterations = maxi(limits.iterations, suspension.iterations)
	gaps.sort()
	print("CONTACTO 1500 poses, erro p50 %.2f p99 %.2f máx %.2f mm, %.0f µs por pose, extremos %s" % [
		gaps[gaps.size() / 2], gaps[int(gaps.size() * 0.99)], gaps.back(), elapsed / 1500.0, limits])
	return gaps.back() < 15.0


func _fingerprint() -> String:
	var wheels := []
	for wheel in rover._wheels:
		wheels.append(var_to_str(wheel.global_transform))
	return "|".join(wheels) + var_to_str(rover.chassis.global_transform)
