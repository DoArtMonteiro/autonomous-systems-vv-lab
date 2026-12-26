extends Node3D
## Horizonte (M28). Condução e voo recreativos, em direto ou em reprodução. A escolha vem do Studio.

const Places := preload("res://scripts/m28_places.gd")
const ENGINE := "vv-horizon / modelos recreativos m28 / observações exatas"
const Quality := preload("res://scripts/m28_quality.gd")
const Timeline := preload("res://scripts/m28_timeline.gd")
const FlightTimeline := preload("res://scripts/m28_flight_timeline.gd")
const WheelsTimeline := preload("res://scripts/m28_wheels_timeline.gd")
const Catalogue := preload("res://scripts/m28_catalogue.gd")
const LIGHTS := ["day", "low", "night"]
const BODIES := {"roaz": "boat", "garajau": "boat", "caranguejo": "walker", "pelicano": "floatplane", "cabra": "bike", "marmota": "snowcat", "cegonha": "bush"}
## O guião de cada corpo dos veículos terrestres e os nomes das câmaras da roda e de bordo.
const GROUND := {"boat": "m31_boat", "walker": "m31_walker", "bike": "m32_bike", "snowcat": "m32_snowcat"}
const VIEWS := {"boat": ["Waterline", "Helm"], "walker": ["Legs", "Cabin"], "bike": ["Wheel", "Handlebars"], "snowcat": ["Track", "Cab"]}
## Encerra antes do limite de 900 s, que o motor aplica por si.
const SESSION_US := 895000000
const REPEAT := 30

## Pastas e executável desta instalação.
var root := Places.root()
var terrain := preload("res://scripts/m28_terrain.gd").new()
var world := preload("res://scripts/m28_world.gd").new()
var timeline
var camera: Camera3D
var overlay: Control
var rover
var tracks
var craft
var buggy
var course := preload("res://scripts/m28_course.gd").new()
var options: Control
var mission := preload("res://scripts/m28_mission.gd").new()
var mouse := Vector2(-1, -1)

var kind := ""
var live := false
var flying := false
var rolling := false
var vehicle := "rover"
## O que se move: "", "boat", "walker", "floatplane", "bush", "bike" ou "snowcat". Muda palavras, instrumentos e destinos.
var body := ""
var scenario := {}
var state := {}
var cursor := 0.0
var speed := 1.0
var paused := false
var light := "day"
var status := ""
var goal := Vector2.ZERO
var mode := "manual"
var failed := false
var legs := false
var exact := false
var wind := false
var right := false
var pipe := {}
var recording: FileAccess
var digest := HashingContext.new()
var latency := 0.0
var _lamps: Array[SpotLight3D] = []
var _tick := 0.1
var _advanced := 0
## O comando segue antes do fim do passo, para usar a leitura mais recente das teclas.
var _send_after := 75000
var _buffer := ""
var _waiting := false
var _matched := false
var _begun_us := 0
var _session_us := SESSION_US
var _sent := ""
## Só o ensaio de transporte o preenche, com `interpreter=`. O lançador nunca o passa.
var _interpreter := ""
var _sent_us := 0
var _received_us := 0
var _written := 0
var _last_us := 0
var _intervals := PackedFloat32Array()
var _replies := PackedFloat32Array()
var _shots := PackedInt32Array()
var _bench := Vector2i(0, 0)
var _load := Vector3.ZERO
## No ensaio: tempo dos guiões no último passo, contagem de compilações e imagens lentas.
var _script_us := 0
var _compiled := 0
var _stalls: Array[String] = []
var _scripts := PackedFloat32Array()
## Os dois primeiros passos trazem o tempo de carregamento e de compilação; não fazem avançar a reprodução.
var _held := 2


func _ready() -> void:
	set_process(false)
	set_process_unhandled_input(false)
	var token := OS.get_environment("VVLAB_DEV_LAUNCH")
	if RuntimeGuard._why != "" or token.is_empty() or DirAccess.rename_absolute(token, token + ".used") != OK \
			or ProjectSettings.get_setting("application/config/name") != "VV Lab Cinematic Dev":
		get_tree().quit(78)
		return
	var args := OS.get_cmdline_user_args()
	kind = args[0] if not args.is_empty() else ""
	Quality.read()
	for arg in args:
		if arg.begins_with("interpreter="):
			_interpreter = arg.trim_prefix("interpreter=")
		if Quality.PRESETS.has(arg):
			Quality.values = {"preset": arg, "frames": "livre", "scale": "auto"}
	if kind == "sweep":
		_sweep_worlds()
		return
	live = kind in ["live", "fixture"]
	var path := OS.get_environment("VV28_FILE").replace("\\", "/")
	var chosen: Variant = JSON.parse_string(OS.get_environment("VV28_CHOICE")) if live else _header(path)
	if not chosen is Dictionary or chosen.is_empty() or Catalogue.entry("vehicles", chosen.get("vehicle")).is_empty() \
			or not (live or kind in ["replay", "shots", "bench", "check"]) or (kind == "fixture" and _interpreter.is_empty()):
		printerr("Invalid choice or recording.")
		get_tree().quit(5)
		return
	vehicle = chosen.vehicle
	var engine: String = Catalogue.entry("vehicles", vehicle).engine
	flying = engine in ["flight", "rotor", "winged", "airship", "plane"]
	body = BODIES.get(vehicle, "")
	rolling = engine == "wheels"
	scenario = Catalogue.scenario(chosen.get("scenario"))
	if not terrain.load_world(str(chosen.get("world"))):
		printerr("World missing or damaged.")
		get_tree().quit(4)
		return
	timeline = FlightTimeline.new() if flying else WheelsTimeline.new() if rolling else Timeline.new()
	if flying:
		timeline.floats = body == "floatplane"
		timeline.taxis = body in ["floatplane", "bush"]
		timeline.unpowered = vehicle in ["libelinha", "pelicano", "cegonha"]
	elif rolling:
		timeline.body = body
	if not live and not timeline.open(path, terrain.sha):
		printerr(timeline.problem)
		get_tree().quit(5)
		return
	world.name = "Mundo"
	add_child(world)
	world.build(terrain)
	if not _build_vehicle(engine):
		printerr("Vehicle model missing or not the expected one.")
		get_tree().quit(4)
		return
	add_child(course)
	course.build(terrain, scenario, _tick, afloat())
	course.update(timeline.frames)
	mission.host = self
	add_child(mission)
	camera.terrain = terrain
	camera.far = 9000.0
	add_child(camera)
	Quality.apply(get_viewport())
	var layer := CanvasLayer.new()
	add_child(layer)
	overlay.host = self
	layer.add_child(overlay)
	overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	options = preload("res://scripts/m28_options.gd").new()
	options.visible = false
	options.changed.connect(_refresh)
	layer.add_child(options)
	options.set_anchors_and_offsets_preset(Control.PRESET_CENTER)
	if live:
		mode = chosen.get("mode", "manual")
		var spot: Dictionary = terrain.meta.sites[1 if scenario.id == "slope" else 0]
		goal = Vector2(spot.x, -spot.y) / 1000.0 if flying else Vector2(terrain.meta.goal[0], -terrain.meta.goal[1]) / 1000.0
		if afloat():
			goal = _sea_goal()
		if course.active():
			goal = course.next()
		# Em voo livre, o motor procura o ponto seguro mais próximo do clique e não o mais plano.
		exact = scenario.id in ["slope", "survey", "free"]
		timeline.free = scenario.id in Timeline.FREE
		failed = scenario.get("failure", false)
		light = scenario.get("light", "day")
	_prepare(args)
	_set_light(light)
	_refresh()
	set_process(true)
	set_process_unhandled_input(true)
	if kind == "check":
		_check()
	elif live:
		_start()


## Barcos e hidroavião: destinos na água e partida do ancoradouro.
func afloat() -> bool:
	return body in ["boat", "floatplane"]


## Destino de partida na água: a terceira porta de boias, como no motor. O salto do hidroavião vai à
## primeira porta a mais de 380 m, e a descida acaba no ancoradouro.
func _sea_goal() -> Vector2:
	var points: Dictionary = Catalogue.points(terrain.meta.name)
	if not flying:
		return points.sea_gates[2]
	if scenario.id == "hop":
		for gate in points.sea_gates:
			if gate.distance_to(points.moor) > 380.0:
				return gate
	return points.moor


func _header(path: String) -> Dictionary:
	if path.get_base_dir() not in Places.shelves() and not path.begins_with(root + "demo-"):
		return {}
	return Timeline.header(path)


func _build_vehicle(engine: String) -> bool:
	if flying or rolling:
		_tick = 0.05
		_send_after = 34000
	if flying:
		var script: String = {"rotor": "m28_rotorcraft", "winged": "m28_winged", "airship": "m28_airship", "plane": "m31_floatplane"}.get(engine, "m28_craft")
		if vehicle == "libelinha":
			script = "m31_helicopter"
		if body == "bush":
			script = "m32_bush"
		craft = load("res://scripts/%s.gd" % script).new()
		if body == "floatplane":
			craft.world = world
		add_child(craft)
		if not craft.build(vehicle, terrain, world.look):
			return false
		camera = preload("res://scripts/m28_flight_camera.gd").new()
		camera.spec = craft.spec
		if craft.spec.has("seat"):
			camera.views[2] = {"floatplane": "Floats", "bush": "Wheels"}.get(body, "Skids")
			camera.views[3] = "Cockpit"
		camera.wide = {"garca": 11.0, "dirigivel": 24.0, "gannet": 13.0, "libelinha": 10.6, "pelicano": 14.6, "cegonha": 10.85}.get(vehicle, 0.0)
		camera.sun = world.sun.global_basis.z
		camera.reset()
		camera.yaw = 0.9
		var hud: String = {"floatplane": "m31_floatplane_hud", "bush": "m32_bush_hud", "": "m28_flight_hud"}[body]
		overlay = load("res://scripts/%s.gd" % ("m31_helicopter_hud" if vehicle == "libelinha" else hud)).new()
		return true
	if rolling:
		buggy = load("res://scripts/%s.gd" % GROUND.get(body, "m28_buggy")).new()
		add_child(buggy)
		if not buggy.build(vehicle):
			return false
		buggy.terrain = terrain
		buggy.dust = Color(world.look.dust as String)
		# O hovercraft, os barcos e o andarilho não deixam rodados.
		if not buggy.spec.has("hover") and buggy.spec.get("tracks", true):
			tracks = preload("res://scripts/m28_tracks.gd").new()
			add_child(tracks)
			var half := Vector2(buggy.spec.track, buggy.spec.wheelbase) / 2.0
			if body in ["bike", "snowcat"]:
				# O lugar registado é o centro de massa: os rastos ficam por baixo dele, no solo.
				tracks.drop = buggy.spec.centre
				tracks.churn = body == "snowcat"
			tracks.lay(terrain, buggy.spec.get("lanes", [Vector2(-half.x, -half.y), Vector2(half.x, -half.y), Vector2(-half.x, half.y), Vector2(half.x, half.y)]), buggy.spec.tyre)
			_tint_dust()
		camera = preload("res://scripts/m28_buggy_camera.gd").new()
		camera.spec = buggy.spec
		camera.reset()
		if body != "":
			camera.views[1] = VIEWS[body][0]
			camera.views[2] = VIEWS[body][1]
		overlay = load("res://scripts/%s.gd" % (GROUND[body] + "_hud" if GROUND.has(body) else "m28_wheels_hud")).new()
		return true
	rover = preload("res://scripts/m28_rover.gd").new()
	if not rover.build(terrain):
		return false
	add_child(rover)
	for side in [-1.0, 1.0]:
		var lamp := SpotLight3D.new()
		lamp.position = Vector3(0.36 * side, 1.35, 0.9)
		lamp.rotation = Vector3(deg_to_rad(-11.0), PI, 0.0)
		lamp.spot_range = 45.0
		lamp.spot_angle = 34.0
		lamp.spot_attenuation = 0.8
		lamp.light_color = Color("fff1da")
		lamp.light_energy = 7.0
		lamp.shadow_enabled = side > 0.0
		lamp.visible = false
		rover.chassis.add_child(lamp)
		_lamps.append(lamp)
	tracks = preload("res://scripts/m25_tracks.gd").new()
	add_child(tracks)
	tracks.build(terrain)
	_tint_dust()
	camera = preload("res://scripts/m28_camera.gd").new()
	overlay = preload("res://scripts/m28_hud.gd").new()
	return true


func _set_light(value: String) -> void:
	light = value
	world.set_light(light)
	if craft:
		craft.light(light == "night")
		camera.sun = world.sun.global_basis.z
	if buggy:
		buggy.light(light == "night")
	for lamp in _lamps:
		lamp.visible = light == "night"


## A poeira e os rastos tomam a cor do solo. Na Lua, a poeira cai depressa e não paira.
func _tint_dust() -> void:
	var soil := Color(world.look.crust[0] as String).lerp(Color(world.look.sand[0] as String), 0.4)
	tracks._material.shader = preload("res://shaders/m28_track.gdshader")
	tracks._material.set_shader_parameter("dark", soil.darkened(0.5))
	tracks._material.set_shader_parameter("light", soil.darkened(0.08))
	var color := Color(world.look.dust as String)
	for emitter in tracks._dust:
		var process: ParticleProcessMaterial = emitter.process_material
		process.color_ramp.gradient.set_color(0, Color(color, 0.18 if world.look.has("bare") else 0.40))
		process.color_ramp.gradient.set_color(1, Color(color, 0.0))
		if world.look.has("bare"):
			process.gravity = Vector3(0, -1.62, 0)
			process.damping_min = 0.0
			process.damping_max = 0.0
			process.scale_min = 0.2
			process.scale_max = 0.6
			emitter.lifetime = 1.2


func _prepare(args: PackedStringArray) -> void:
	if kind == "shots":
		light = timeline.frames[0].light
		for value in args.slice(1):
			if value.begins_with("c") and value.substr(1).is_valid_int():
				camera.view = int(value)
			elif value.begins_with("z"):
				camera.zoom = float(value.substr(1))
			elif value.begins_with("x") and value.substr(1).is_valid_float():
				# Desloca o enquadramento, para o veículo ficar fora do centro.
				camera.h_offset = float(value.substr(1))
			elif value.begins_with("y"):
				camera.yaw = deg_to_rad(float(value.substr(1)))
				camera._rest = 1e9
			elif value.begins_with("p"):
				camera.pitch = deg_to_rad(float(value.substr(1)))
			elif value == "limpo":
				overlay.visible = false
			elif value == "mapa":
				overlay.map_open = true
			elif value in LIGHTS:
				light = value
			elif value == "guia":
				overlay.guide = true
				overlay.details = true
			elif value == "opcoes":
				options.visible = true
			elif value.is_valid_int():
				_shots.append(int(value))
		paused = true
	if kind == "replay":
		# Início e câmara para filmar a reprodução com --write-movie.
		for value in args.slice(1):
			if value.begins_with("s") and value.substr(1).is_valid_int():
				cursor = float(value.substr(1))
			elif value.begins_with("c") and value.substr(1).is_valid_int():
				camera.view = int(value)
			elif value == "limpo":
				overlay.visible = false
	if kind in ["bench", "shots", "check"]:
		Quality.values.frames = "livre"
	if kind == "bench":
		var last: int = timeline.frames.size() - 1
		var from := maxi(0, last - int(17.0 / _tick)) if flying else int(last * 0.05)
		_bench = Vector2i(from, mini(last, from + int(10.0 / _tick)))
		for value in args:
			if value.begins_with("c"):
				camera.view = int(value)
		cursor = _bench.x
		RenderingServer.viewport_set_measure_render_time(get_viewport().get_viewport_rid(), true)


## Aplica as definições gráficas sem reiniciar a sessão.
func _refresh() -> void:
	Quality.apply(get_viewport())
	world.apply()
	if craft:
		craft.apply(Quality.current().detail)
	if tracks:
		for emitter in tracks._dust:
			emitter.amount = int(130 * lerpf(0.5, 1.0, Quality.current().detail))


# --- Sessão em direto ---

func _start() -> void:
	_begun_us = Time.get_ticks_usec()
	status = "Starting the session"
	var synthetic := kind == "fixture"
	var key := OS.get_environment("VV28_TOKEN")
	var output := root + "work/fixture-" + vehicle + ".jsonl"
	if synthetic:
		if OS.get_cmdline_user_args().has("curta"):
			_session_us = 3000000
	elif key.length() != 64 or not key.is_valid_hex_number(false):
		_stop("This session has no launch permit")
		return
	else:
		output = root + "recordings/" + Time.get_datetime_string_from_system().replace(":", "-") + "-" + terrain.meta.name + "-" + vehicle + "-" + key.sha256_text().left(8) + ".jsonl"
		if FileAccess.file_exists(output):
			_stop("The recording already exists")
			return
	recording = FileAccess.open(output, FileAccess.WRITE)
	if recording == null:
		_stop("The recording could not be created")
		return
	digest.start(HashingContext.HASH_SHA256)
	_write(JSON.stringify({"schema": Timeline.FORMAT, "profile": "sem-perfil" if synthetic else OS.get_environment("VV28_PROFILE"), "session": kind,
		"world": terrain.meta.name, "vehicle": vehicle, "scenario": scenario.id, "engine": "nenhum, respostas fixas" if synthetic else ENGINE,
		"terrain": terrain.sha, "scientific": false, "synthetic": synthetic}))
	if synthetic:
		var extra := ["missao"] if OS.get_cmdline_user_args().has("missao") else []
		if OS.get_cmdline_user_args().has("lento"):
			extra.append("lento")
		if not extra.is_empty():
			# O guião não espera pelo ecrã nem pelo passo real.
			_send_after = 4000
			DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
			Engine.max_fps = 0
		pipe = OS.execute_with_pipe(_interpreter, ["-I", "-B", ProjectSettings.globalize_path("res://../../scripts/cinematic/m28/pipe.py"),
			"0" if OS.get_cmdline_user_args().has("outro") else terrain.sha] + extra, false)
	else:
		pipe = OS.execute_with_pipe(Places.engine(), [key], false)
	if pipe.is_empty():
		_stop("The engine did not start")
		return
	var setup := {"world": terrain.meta.name}
	if flying:
		setup.merge({"plane" if body in ["floatplane", "bush"] else "craft": vehicle, "scenario": scenario.start})
	elif rolling:
		setup.buggy = vehicle
	pipe.stdio.store_string(JSON.stringify(setup) + "\n")
	_waiting = true
	_received_us = Time.get_ticks_usec()


func _write(line: String) -> void:
	if recording == null:
		return
	var bytes := (line + "\n").to_utf8_buffer()
	if _written + bytes.size() > Timeline.ROOM - 4096:
		_stop("Recording limit reached")
		return
	recording.store_buffer(bytes)
	# Uma interrupção perde no máximo dois segundos.
	if timeline.frames.size() % int(2.0 / _tick) == 0:
		recording.flush()
	if recording.get_error() != OK:
		_stop("The recording could not be written")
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
		if reason != "Closed":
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


static func _spread(values: PackedFloat32Array, name_: String) -> Dictionary:
	var sorted := values.duplicate()
	sorted.sort()
	var result := {}
	if sorted.size() > 100:
		for q in [["p50", 0.5], ["p95", 0.95], ["p99", 0.99], ["max", 1.0]]:
			result[name_ + "_" + q[0] + "_ms"] = snappedf(sorted[int((sorted.size() - 1) * q[1])], 0.01)
	return result


func _summary() -> Dictionary:
	var result := {"frames": _intervals.size(), "gpu": RenderingServer.get_video_adapter_name(), "cpu": OS.get_processor_name(),
		"resolution": str(get_window().size), "scale": get_viewport().scaling_3d_scale, "preset": Quality.values.preset, "limit": Quality.values.frames}
	result.merge(_spread(_intervals, "frame"))
	result.merge(_spread(_replies, "reply"))
	return result


func _exit_tree() -> void:
	if timeline:
		_stop("Closed")


func _exchange() -> void:
	if pipe.is_empty():
		return
	var now := Time.get_ticks_usec()
	if now - _begun_us >= _session_us:
		_stop("The 15 minute session ended")
		return
	if not OS.is_process_running(pipe.pid):
		_receive()
		if not pipe.is_empty():
			_stop("The engine stopped or the approval was revoked")
		return
	if _waiting:
		_receive()
		# As respostas fixas vêm de um interpretador, que num PC carregado demora a arrancar.
		var patience := 20000000 if kind == "fixture" else 5000000
		if _waiting and now - _received_us > patience and now - _sent_us > patience:
			_stop("The engine did not answer")
	elif not paused and now - _received_us >= _send_after:
		_send()


func _receive() -> void:
	while true:
		var bytes: PackedByteArray = pipe.stdio.get_buffer(4096)
		_buffer += bytes.get_string_from_utf8()
		if bytes.size() < 4096 or _buffer.length() > 1048576:
			break
	if _buffer.length() > 1048576:
		_stop("Invalid answer from the engine")
		return
	var end := _buffer.find("\n")
	if end < 0:
		return
	var line := _buffer.left(end).strip_edges()
	_buffer = _buffer.substr(end + 1)
	var raw = JSON.parse_string(line)
	if raw is Dictionary and raw.has("error"):
		_stop(str(raw.error).trim_suffix("."))
		return
	if not _matched:
		if not raw is Dictionary or raw.get("terrain") != terrain.sha:
			_stop("The engine uses a different terrain")
			return
		_matched = true
		_receive()
		return
	var now := Time.get_ticks_usec()
	latency = (now - _sent_us) / 1000.0 if _sent_us else 0.0
	var frame: Dictionary = timeline.read(raw, light, latency)
	if not _waiting or frame.is_empty() or not _buffer.is_empty():
		_stop("Invalid answer from the engine")
		return
	if _sent_us:
		_replies.append(latency)
	# O registo guarda a linha do motor sem a converter.
	_write('{"frame":%s,"command":%s,"ms":%.2f,"light":"%s"}' % [line, _sent if _sent else "null", latency, light])
	timeline.append(frame)
	if frame.tick == 0:
		mission.begin(frame)
	else:
		mission.received(frame, int(frame.tick))
	_advance(frame.tick)
	_received_us = now
	_waiting = false
	if frame.tick == timeline.steps():
		_stop("Step limit reached")


## Depois de cumprir um objetivo, segue para o próximo. Em terra firme, espera três segundos.
func _advance(tick: int) -> void:
	course.update(timeline.frames)
	if course.reached.size() == _advanced or tick < course.reached[-1] + (60 if flying else 0):
		return
	_advanced = course.reached.size()
	if course.next() != null and not mission.busy():
		mission.follow(course.next())


func _send() -> void:
	var command := {"mode": mode, "goal": [roundi(goal.x * 1000), roundi(-goal.y * 1000)]}
	var axis := controls()
	if flying:
		# As teclas seguem a direção da câmara; o motor recebe leste e norte.
		var push := Vector2(axis.x, axis.y).rotated(-camera.yaw).limit_length(1.0)
		if body in ["floatplane", "bush"]:
			# No avião, o manche é o do piloto: para a frente baixa o nariz, para o lado inclina a asa.
			push = Vector2(axis.x, axis.y)
			axis.w = -axis.w
		command.merge({"lean": [roundi(push.x * 1000), roundi(push.y * 1000)], "lift": roundi(axis.z * 1000), "turn": roundi(axis.w * 1000),
			"legs": legs, "exact": exact, "failure": failed, "wind": wind, "stop": mission.halt})
		mission.halt = false
	else:
		command.merge({"steer": roundi(axis.x * 1000), "throttle": roundi(axis.y * 1000), "traction_loss": failed})
		if rolling:
			command.right = right
			right = false
	_sent = JSON.stringify(command)
	_sent_us = Time.get_ticks_usec()
	pipe.stdio.store_string(_sent + "\n")
	_waiting = true


## Teclado ou comando de jogo: x lateral, y em frente, z impulso, w rotação. Sem foco, não há comandos.
func controls() -> Vector4:
	if not live or mode == "auto" or options.visible or not (get_window().has_focus() or kind == "fixture"):
		return Vector4.ZERO
	var axis := Vector4(_down(KEY_D) - _down(KEY_A), _down(KEY_W) - _down(KEY_S), _down(KEY_SHIFT) - _down(KEY_CTRL), 0.0)
	if flying and camera.view != 4:
		axis.w = _down(KEY_Q) - _down(KEY_E)
	if not Input.get_connected_joypads().is_empty():
		var pad: int = Input.get_connected_joypads()[0]
		axis.x += _stick(pad, JOY_AXIS_LEFT_X)
		var push := Input.get_joy_axis(pad, JOY_AXIS_TRIGGER_RIGHT) - Input.get_joy_axis(pad, JOY_AXIS_TRIGGER_LEFT)
		push = push if absf(push) > 0.05 else 0.0
		if flying:
			axis.y -= _stick(pad, JOY_AXIS_LEFT_Y)
			axis.z += push
			axis.w -= _stick(pad, JOY_AXIS_RIGHT_X)
		else:
			axis.y += push
	return axis.clamp(-Vector4.ONE, Vector4.ONE)


func _stick(pad: int, which: JoyAxis) -> float:
	var value := Input.get_joy_axis(pad, which)
	return signf(value) * maxf(0.0, (absf(value) - 0.15) / 0.85)


func _down(key: Key) -> int:
	return int(Input.is_key_pressed(key))


# --- Interação ---

func engine_kind() -> String:
	return Catalogue.entry("vehicles", vehicle).engine


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		_press(event.keycode)
	elif event is InputEventMouseButton:
		match event.button_index:
			MOUSE_BUTTON_RIGHT:
				camera.orbiting = event.pressed
			MOUSE_BUTTON_WHEEL_UP when event.pressed:
				_zoom(-1.0)
			MOUSE_BUTTON_WHEEL_DOWN when event.pressed:
				_zoom(1.0)
			MOUSE_BUTTON_LEFT when event.pressed:
				mouse = event.position
				_click(event.position, event.shift_pressed or event.alt_pressed)
	elif event is InputEventMouseMotion:
		mouse = event.position
		if camera.orbiting:
			camera.drag(event.relative)


func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_MOUSE_EXIT:
		mouse = Vector2(-1, -1)


func _zoom(way: float) -> void:
	camera.zoom = clampf(camera.zoom * (1.0 + 0.1 * way), 0.35, 5.0) if flying else clampf(camera.zoom + 0.7 * way, 4.2 * minf(1.0, camera.spec.get("size", 1.0) if rolling else 1.0), 40.0)


func _press(key: Key) -> void:
	match key:
		KEY_ESCAPE:
			if options.visible or overlay.map_open:
				options.visible = false
				overlay.map_open = false
			else:
				get_tree().quit()
		KEY_ENTER, KEY_KP_ENTER:
			if live:
				get_tree().quit(REPEAT)
		KEY_G:
			options.visible = not options.visible
		KEY_F11:
			var full := get_window().mode == Window.MODE_FULLSCREEN
			get_window().mode = Window.MODE_WINDOWED if full else Window.MODE_FULLSCREEN
		KEY_H:
			overlay.guide = not overlay.guide
		KEY_I:
			overlay.details = not overlay.details
		KEY_M:
			overlay.map_open = not overlay.map_open
		KEY_BACKSPACE, KEY_N, KEY_B:
			if not live:
				_cannot()
			elif not pipe.is_empty() and not timeline.frames.is_empty():
				if key == KEY_BACKSPACE:
					mission.remove_last()
				elif key == KEY_N:
					mission.here()
				else:
					mission.home()
		KEY_C:
			camera.cycle()
		KEY_R:
			camera.reset()
		KEY_L:
			_set_light(LIGHTS[(LIGHTS.find(light) + 1) % 3])
		KEY_SPACE:
			if not live and cursor >= timeline.frames.size() - 1:
				cursor = 0.0
			paused = not paused
		KEY_1, KEY_2, KEY_3:
			if live:
				mode = timeline.PILOTS.keys()[key - KEY_1]
				overlay.hush()
		KEY_F:
			if live:
				failed = not failed
		KEY_T:
			legs = not legs
			right = true
		KEY_P:
			exact = not exact
		KEY_V:
			wind = not wind
		KEY_TAB:
			if not live:
				speed = {0.25: 0.5, 0.5: 1.0, 1.0: 2.0, 2.0: 4.0, 4.0: 0.25}[speed]
		KEY_HOME:
			_seek(0)
		KEY_RIGHT:
			_seek(int(cursor) + int(1.0 / _tick))
		KEY_LEFT:
			_seek(int(cursor) - int(1.0 / _tick))
		KEY_UP:
			_seek(timeline.next_mark(int(cursor), 1))
		KEY_DOWN:
			_seek(timeline.next_mark(int(cursor), -1))


func _seek(index: int) -> void:
	if live or camera.view == (4 if flying else 3):
		return
	cursor = clampf(index, 0, timeline.frames.size() - 1)
	paused = true


func _click(at: Vector2, append := false) -> void:
	if timeline.frames.is_empty():
		return
	if not live:
		var place: float = overlay.scrub(at)
		if place >= 0.0:
			_seek(roundi(place * (timeline.frames.size() - 1)))
		elif overlay.map_point(at) != null or not (overlay.map_open or overlay.blocked(at)) and mission.ground(at) != null:
			_cannot()
		return
	var target = overlay.map_point(at)
	if target == null and not overlay.map_open and not overlay.blocked(at):
		target = mission.ground(at)
	if target == null:
		return
	if pipe.is_empty():
		overlay.say("Session ended", "Enter starts a new one.", overlay.WARN)
		return
	mission.pick(target, append)


## Uma demonstração ou uma reprodução não respondem a destinos novos.
func _cannot() -> void:
	var kind_ := "Scripted demonstration" if timeline.meta.get("synthetic", false) else "Replay"
	overlay.say(kind_ + ". It cannot respond to a new destination.", "Start a live session to %s there." % mission.word("verb"), overlay.WARN)


# --- Ciclo ---

func _process(dt: float) -> void:
	var begun := Time.get_ticks_usec()
	_frame(dt)
	_script_us = Time.get_ticks_usec() - begun


func _frame(dt: float) -> void:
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
	var latest: float = timeline.frames.size() - 1.0
	if live:
		if not paused:
			# Segue cerca de meio passo atrás do motor. Se a resposta se atrasar, a cronologia prevê.
			var lag := latest - cursor
			var pace := clampf(1.0 + (lag - 0.65) * 0.25, 0.85, 1.3)
			cursor = clampf(cursor + dt / _tick * pace, latest - 3.0, latest + (Timeline.AHEAD if not pipe.is_empty() else 0.0))
	elif kind == "shots":
		_shoot()
	elif _held > 0:
		_held -= 1
	elif not paused:
		cursor = minf(latest, cursor + dt / _tick * speed)
	show_state(1.0 if kind == "shots" else dt)
	if kind == "bench" and cursor >= _bench.y:
		_report()


func show_state(dt: float) -> void:
	state = timeline.at(cursor)
	if not live:
		goal = state.goal
		mode = state.mode
		if state.light != light and kind != "shots":
			_set_light(state.light)
	var running: bool = not paused and (live or cursor < timeline.frames.size() - 1)
	var keys := Vector3(_down(KEY_RIGHT) - _down(KEY_LEFT), _down(KEY_E) - _down(KEY_Q), _down(KEY_DOWN) - _down(KEY_UP))
	if flying:
		craft.pose(state, cursor * _tick, running)
		camera.follow(craft, state, keys, dt)
	elif rolling:
		buggy.pose(state)
		if tracks:
			tracks.follow(timeline.frames, cursor, state)
			tracks.kick(buggy.hubs, buggy.spec.radius, state, running)
		camera.follow(buggy, state, keys, dt)
	else:
		rover.pose(state)
		tracks.follow(timeline.frames, cursor, state)
		tracks.dust(rover.suspension, state, running)
		camera.follow(rover, state, keys, dt)
	course.show_progress(cursor)
	mission.show_state(state, cursor)
	world.refresh(camera.global_position, state.position if flying or rolling else Vector3(state.x, 0.0, state.z))
	overlay.queue_redraw()


func _measure() -> void:
	var now := Time.get_ticks_usec()
	if _last_us and _intervals.size() < 400000 and (not paused or kind == "bench"):
		_intervals.append((now - _last_us) / 1000.0)
		if kind == "bench":
			_stall(_intervals[-1])
			_scripts.append(_script_us / 1000.0)
			_load += Vector3(RenderingServer.viewport_get_measured_render_time_gpu(get_viewport().get_viewport_rid()),
				RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_PRIMITIVES_IN_FRAME) / 1e6,
				RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME))
	_last_us = now


## Regista o que acompanhou uma imagem lenta: guiões, desenho no processador e na placa e
## compilações de sombreadores, para separar as causas.
func _stall(interval: float) -> void:
	var compiled := 0
	for monitor in [Performance.PIPELINE_COMPILATIONS_CANVAS, Performance.PIPELINE_COMPILATIONS_MESH, Performance.PIPELINE_COMPILATIONS_SURFACE,
			Performance.PIPELINE_COMPILATIONS_DRAW, Performance.PIPELINE_COMPILATIONS_SPECIALIZATION]:
		compiled += int(Performance.get_monitor(monitor))
	if interval > 33.0 and _stalls.size() < 40:
		var view := get_viewport().get_viewport_rid()
		_stalls.append("%d: %.0f ms (scripts %.1f, render cpu %.1f, gpu %.1f, compiled %d)" % [_intervals.size() - 1, interval, _script_us / 1000.0,
			RenderingServer.viewport_get_measured_render_time_cpu(view), RenderingServer.viewport_get_measured_render_time_gpu(view), compiled - _compiled])
	_compiled = compiled


func _report() -> void:
	var result := _summary()
	var mean := _load / maxf(1.0, _intervals.size())
	result.merge(_spread(_scripts, "script"))
	result.merge({"world": terrain.meta.name, "vehicle": vehicle, "view": camera.view, "gpu_mean_ms": snappedf(mean.x, 0.01), "mprims": snappedf(mean.y, 0.01),
		"draws": roundi(mean.z), "slow_over_16_7": Array(_intervals).filter(func(v): return v > 16.7).size(),
		"vram_mib": roundi(RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_VIDEO_MEM_USED) / 1048576.0)})
	print("BENCH ", JSON.stringify(result))
	print("LENTAS ", "; ".join(_stalls))
	get_tree().quit()


# --- Verificação sem motor ---

var _script_tick := -1

## Teclas e cliques reais, em passos fixos, para o ensaio de transporte.
func _exercise() -> void:
	var tick: int = timeline.frames.size() - 1
	if tick == _script_tick:
		return
	_script_tick = tick
	if OS.get_cmdline_user_args().has("missao"):
		_exercise_mission(tick)
		return
	match tick:
		2: _tap(KEY_W, true)
		12: _tap(KEY_SHIFT, true)
		20: _tap(KEY_D, true)
		28:
			_tap(KEY_D, false)
			_tap(KEY_SHIFT, false)
		34:
			_tap(KEY_W, false)
			_tap(KEY_2, true)
		44: _tap(KEY_3, true)
		50: _press_mouse(overlay._map_area().get_center())
		55: _press_mouse(get_viewport().get_visible_rect().size * Vector2(0.44, 0.66))
		60: _tap(KEY_F, true)
		62: _tap(KEY_T, true)
		64: _tap(KEY_V, true)
		66: _tap(KEY_P, true)
		70: _tap(KEY_F, true)
		74: _tap(KEY_L, true)
		90: get_tree().quit()


func _tap(key: Key, down: bool) -> void:
	var event := InputEventKey.new()
	event.keycode = key
	event.pressed = down
	Input.parse_input_event(event)


func _press_mouse(at: Vector2, shift := false, alt := false) -> void:
	var event := InputEventMouseButton.new()
	event.button_index = MOUSE_BUTTON_LEFT
	event.pressed = true
	event.position = at
	event.shift_pressed = shift
	event.alt_pressed = alt
	Input.parse_input_event(event)


var _stage := 0
var _since := 0

## Clica num ponto do mapa, em metros da cena, relativo à posição de partida.
func _map_click(offset: Vector2, shift := false, alt := false) -> void:
	var start: Vector3 = Vector3(timeline.frames[0].x, 0.0, timeline.frames[0].z)
	_press_mouse(overlay._on_map(overlay._map_area(), start.x + offset.x, start.z + offset.y), shift, alt)


func _snap(name_: String) -> void:
	if not OS.get_cmdline_user_args().has("fotos"):
		return
	await RenderingServer.frame_post_draw
	get_viewport().get_texture().get_image().save_png(root + "work/m-%s-%s-%d.png" % [name_, vehicle, int(get_viewport().get_visible_rect().size.x)])


func _say(label: String) -> void:
	var line: Dictionary = mission.report(timeline.frames.back(), timeline.frames.size() - 1.0)
	print("MISSAO ", label, " | ", line.title, " | ", line.detail, " | fila ", mission.queue.size(), " | ", overlay.said())


## Um clique sobrepõe-se ao percurso; cumprido o ponto clicado, o percurso continua.
func _exercise_course(tick: int) -> void:
	if _stage == 0 and tick >= 6:
		_map_click(Vector2(14, -26))
		_stage = 1
		_since = tick
	elif _stage == 1 and tick >= _since + 6 and not mission.busy():
		_say("retoma")
		_stage = 2
		_since = tick
	elif _stage == 2 and tick >= _since + 4:
		get_tree().quit()
	elif tick > 900:
		printerr("Guião parado no passo ", _stage)
		get_tree().quit(9)


## Um clique no rio: a marca avisa antes e a resposta recusa.
func _exercise_water(tick: int) -> void:
	var at := Vector2.INF
	for capsule in terrain.meta.water:
		if at == Vector2.INF and maxf(absf(capsule[0]), absf(capsule[1])) < terrain.limit * 1000.0 - 6000.0:
			at = Vector2(capsule[0], -capsule[1]) / 1000.0
	if _stage == 0 and tick >= 6:
		print("SOBRE ", mission._judge(at)[1])
		_press_mouse(overlay._on_map(overlay._map_area(), at.x, at.y))
		_stage = 1
		_since = tick
	elif _stage == 1 and tick >= _since + 8:
		_say("agua")
		_snap("agua")
		_stage = 2
		_since = tick
	elif _stage == 2 and tick >= _since + 4:
		get_tree().quit()
	elif tick > 900:
		printerr("Guião parado no passo ", _stage)
		get_tree().quit(9)


## Escolher, encadear, recusar, pousar e voltar a partir, sempre por eventos de entrada.
func _exercise_mission(tick: int) -> void:
	if OS.get_cmdline_user_args().has("percurso"):
		_exercise_course(tick)
		return
	if OS.get_cmdline_user_args().has("agua"):
		_exercise_water(tick)
		return
	var waited := tick - _since
	var go := false
	match _stage:
		0:
			go = tick >= 6
			if go:
				_say("inicio")
				_snap("inicio")
				_tap(KEY_1, true)
		1:
			go = waited >= 2
			if go:
				_map_click(Vector2(14, -26))
		2:
			if waited == 1:
				_say("plano")
			go = waited >= 5
			if go:
				_say("manual")
				_snap("manual")
				_tap(KEY_3, true)
		3:
			go = waited >= 2
			if go:
				_map_click(Vector2(8, -48), true)
				_map_click(Vector2(40, -16), false, true)
				_tap(KEY_BACKSPACE, true)
		4:
			go = waited >= 3
			if go:
				_map_click(Vector2(40, -16), true)
				var motion := InputEventMouseMotion.new()
				motion.position = get_viewport().get_visible_rect().size * Vector2(0.60, 0.66)
				Input.parse_input_event(motion)
		5:
			go = waited >= 12
			if go:
				_say("fila")
				_snap("fila")
		6:
			go = mission.number == 2
			if go:
				_say("paragem2")
		7:
			go = waited >= 7
			if go:
				_map_click(Vector2(112, -20))
		8:
			go = waited >= 6
			if go:
				_say("recusa")
				_snap("recusa")
		9:
			# Nas rodas não há recusa: o clique substitui o plano e segue até ao ponto mais próximo.
			go = not flying or mission.number == 3
		10:
			go = mission.queue.is_empty() and timeline.event(["landed", "arrived"], tick).get("tick", 0) > _since + 4
			if go:
				_say("pousado")
		11:
			go = waited >= 8
			if go:
				_snap("pousado")
				_map_click(Vector2(-18, -10))
		12:
			go = waited >= 14
			if go:
				_say("outra")
				_snap("voo")
				_tap(KEY_N, true)
		13:
			go = timeline.event(["landed", "arrived"], tick).get("tick", 0) > _since
		14:
			go = waited >= 6
			if go:
				_say("fim")
				_tap(KEY_B, true)
		15:
			go = waited >= 8
			if go:
				_say("regresso")
				get_tree().quit()
	if go:
		_stage += 1
		_since = tick
	elif tick > 900:
		printerr("Guião parado no passo ", _stage)
		get_tree().quit(9)


var _settling := 0

## Capturas em passos pedidos. Percorre a gravação sem saltos para acumular poeira e rastos.
func _shoot() -> void:
	if _shots.is_empty():
		get_tree().quit()
		return
	paused = false
	if cursor < _shots[0]:
		cursor = minf(_shots[0], cursor + (0.3 if _shots[0] - cursor < 40.0 else 4.0))
		return
	_settling += 1
	if _settling == 3:
		get_viewport().get_texture().get_image().save_png(root + "work/shot-%s-%d-%04d.png" % [OS.get_environment("VV28_SHOT"), camera.view, _shots[0]])
		_shots.remove_at(0)
		_settling = 0


## Confirma que um salto na cronologia dá a mesma pose que a reprodução contínua e que não há motor.
func _check() -> void:
	set_process(false)
	var last: int = timeline.frames.size() - 1
	var seen := {}
	var gaps: Array[float] = []
	cursor = 0.0
	while cursor < last:
		show_state(0.016)
		if rolling:
			gaps.append_array(buggy.gaps(terrain, state))
		elif flying and craft.has_method("gaps"):
			gaps.append_array(craft.gaps(terrain, state))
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
	_click(overlay._map_area().get_center())
	_press(KEY_N)
	if not pipe.is_empty() or recording != null:
		get_tree().quit(7)
		return
	var kinds := PackedStringArray()
	for item in timeline.events:
		kinds.append(item.kind)
	print("CLIQUE ", overlay.said())
	print("MISSAO ", mission.report(timeline.at(last), last).title, " | ", ",".join(kinds))
	if not gaps.is_empty():
		gaps.sort()
		print("RODAS p50 %.0f p95 %.0f mm" % [gaps[gaps.size() / 2] * 1000.0, gaps[int(gaps.size() * 0.95)] * 1000.0])
	print("CHECK ", points.size(), " posições, ", timeline.frames.size(), " passos, ", timeline.marks.size(), " eventos, completa ", timeline.complete)
	get_tree().quit()


func _fingerprint() -> String:
	if flying:
		return craft.fingerprint()
	if rolling:
		return buggy.fingerprint()
	var text := var_to_str(rover.chassis.global_transform)
	for wheel in rover._wheels:
		text += var_to_str(wheel.global_transform)
	return text


## Resolve a suspensão numa grelha de poses em todos os mundos, onde o declive permite conduzir.
func _sweep_worlds() -> void:
	var good := true
	for name_ in terrain.NAMES:
		var ground = preload("res://scripts/m28_terrain.gd").new()
		if not ground.load_world(name_):
			get_tree().quit(4)
			return
		var suspension = preload("res://scripts/m25_suspension.gd").new()
		suspension.terrain = ground
		var gaps: Array[float] = []
		var span: float = ground.limit * 2.0
		var begun := Time.get_ticks_usec()
		for i in 1200:
			var x := fposmod(i * 61.803, span) - span / 2.0
			var z := fposmod(i * 138.197, span) - span / 2.0
			# Junto a uma parede, os seis contactos não têm solução e o motor também não planeia rotas.
			var steep := false
			for k in 8:
				steep = steep or ground.normal(x + 1.7 * cos(k * PI / 4.0), z + 1.7 * sin(k * PI / 4.0)).y < 0.84
			if steep:
				continue
			suspension.steer([0.0, 0.357, -0.357][i % 3], 1.0 if i % 7 == 0 else 0.0)
			suspension.solve(x, z, i * 0.7)
			for gap in suspension.gaps:
				gaps.append(absf(gap) * 1000.0)
		var spent := Time.get_ticks_usec() - begun
		gaps.sort()
		good = good and gaps.back() < 15.0
		print("CONTACTO %s %d poses, erro p50 %.2f p99 %.2f máx %.2f mm, %.0f µs por pose" % [name_, gaps.size() / 6, gaps[gaps.size() / 2],
			gaps[int(gaps.size() * 0.99)], gaps.back(), spent * 6.0 / gaps.size()])
	get_tree().quit(0 if good else 8)
