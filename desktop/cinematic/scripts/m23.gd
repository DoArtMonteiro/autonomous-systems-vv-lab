extends Node3D

const BASE := "D:/Dev/BuildCache/vv-play/m23/"
const REPLAY := "D:/Dev/Artifacts/vv-lab/m23/trial.jsonl"
const DIGEST := "6139d194bf03cb44323b9d89c64d3a9c61f427279812db6760994b618ef6c310"
var marks := {0:"Partida"}
var timeline := ProgressBar.new()
var annotation := Label.new()
const HOST := "D:/Dev/BuildCache/vv-m20-resume/studio-exec-check/debug/vv-play.exe"
const MODES := {"manual":"Manual","assist":"Assistido","auto":"Autónomo"}
const TRACK := [Vector3(-36,0,36),Vector3(-36,0,15),Vector3(-22,0,1),Vector3(0,0,-12),Vector3(0,0,-35)]
var world := preload("res://scripts/m23_world.gd").new()
var rover := preload("res://scripts/m23_rover.gd").new()
var camera := Camera3D.new()
var beacon := MeshInstance3D.new()
var hud := Label.new()
var help := Label.new()
var objective := Vector2i(8000,8000)
var mode := "manual"
var fault := false
var dusk := true
var free := false
var yaw := -0.55
var pitch := 0.32
var zoom := 8.5
var orbit := false
var clock := 0.0
var paused := false
var pipe := {}
var buffer := ""
var waiting := false
var last_reply := 0
var tick := -1
var target := TRACK[0]
var status := "Percurso de câmara • sem simulação"
var check := false
var run_kind := ""
var recording: FileAccess
var playback: Array = []
var cursor := 0.0
var speed := 1.0
var sent := {}
var started := false

var last_us := 0
var samples: Array[float] = []
var stage := 0
var events := []
var heading := 0.0
var live := false
var steering := false
var velocity := 0.0
var diagnostics := false
var sent_us := 0
var latency := 0.0
var flight := false
var incomplete := false
var locked := false
const ROOT := "D:/Dev/BuildCache/vv-play/m24/"

func _ready() -> void:
	var token := OS.get_environment("VVLAB_DEV_LAUNCH")
	if RuntimeGuard._why != "" or token.is_empty() or ProjectSettings.get_setting("application/config/name") != "VV Lab Cinematic Dev" or DirAccess.rename_absolute(token,token+".used") != OK:
		set_process(false)
		set_process_input(false)
		get_tree().quit(78)
		return
	run_kind = OS.get_cmdline_user_args()[0] if not OS.get_cmdline_user_args().is_empty() else ""
	check = run_kind == "check"
	live = run_kind in ["drive","mission"]
	if run_kind=="mission": mode = "auto"
	if run_kind=="inspect": paused = true; diagnostics = true
	if run_kind in ["explore","replay","inspect"]:
		_load_recording()
		if playback.is_empty():
			printerr("Gravação ausente ou inválida.")
			set_process(false)
			get_tree().quit(5)
			return
	add_child(world)
	add_child(rover)
	add_child(camera)
	rover.position = target
	camera.far = 600
	camera.fov = 62
	var mesh := CylinderMesh.new()
	mesh.top_radius = 0.13
	mesh.bottom_radius = 0.13
	mesh.height = 9
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.albedo_color = Color("46fff0")
	mesh.material = mat
	beacon.mesh = mesh
	add_child(beacon)
	var layer := CanvasLayer.new()
	add_child(layer)
	if not playback.is_empty():
		layer.add_child(timeline)
		timeline.show_percentage = false
		timeline.max_value = playback.size()-1
		timeline.mouse_filter = Control.MOUSE_FILTER_IGNORE
		timeline.modulate = Color("80f6dc")
	for label in [hud,help,annotation]:
		layer.add_child(label)
		label.add_theme_font_size_override("font_size",17)
		label.add_theme_constant_override("outline_size",6)
		label.add_theme_color_override("font_outline_color",Color(0.03,0.07,0.09,0.85))
		label.mouse_filter = Control.MOUSE_FILTER_IGNORE
	hud.position = Vector2(26,22)
	help.set_anchors_preset(Control.PRESET_BOTTOM_LEFT)
	help.position = Vector2(26,get_viewport().get_visible_rect().size.y-82)
	_update_camera(0)
	if run_kind in ["menu","menu-check"]:
		camera.position = rover.position+Vector3(-5,2.4,4)
		camera.look_at(rover.position+Vector3(-2,1,-2))
		layer.hide()
		beacon.hide()
		set_process(false)
		var menu := preload("res://scripts/m24_menu.gd").new()
		add_child(menu)
		menu.display(OS.get_cmdline_user_args().has("ready"))
		if run_kind=="menu-check":
			await RenderingServer.frame_post_draw
			get_viewport().get_texture().get_image().save_png(BASE+"menu.png")
			print("MENU OK")
			get_tree().quit()
	elif not live and not check and playback.is_empty() and run_kind!="fixture":
		set_process(false)
		get_tree().quit(78)

func _start() -> void:
	if started or run_kind not in ["fixture","drive","mission"]:
		return
	started = true
	if run_kind == "fixture":
		pipe = OS.execute_with_pipe("C:/Python314/python.exe",["-I","-B",ProjectSettings.globalize_path("res://../studio/tests/m23_pipe.py")],false)
	elif live:
		var key := OS.get_environment("VV24_TOKEN")
		if key.length()!=64 or not key.is_valid_hex_number(false):
			status = "Credencial indisponível"
			return
		var output := ROOT+"recordings/"+Time.get_datetime_string_from_system().replace(":","-")+"-"+key.sha256_text().left(8)+".jsonl"
		if FileAccess.file_exists(output): return
		recording = FileAccess.open(output,FileAccess.WRITE)
		if not recording: return
		recording.store_line(JSON.stringify({"schema":"vv-recreational.v1","profile":OS.get_environment("VV24_PROFILE"),"session":run_kind,"scenario":"Travessia do Sal","engine":"vv-play ground-v2","scientific":false}))
		recording.flush()
		pipe = OS.execute_with_pipe(HOST,[key],false)
	if pipe.is_empty():
		status = "Motor indisponível"
		return
	paused = false
	waiting = true
	last_reply = Time.get_ticks_msec()
	status = "A validar a sessão…"

func _stop(reason: String) -> void:
	if not pipe.is_empty():
		pipe.stdio.close()
		pipe.stderr.close()
		pipe = {}
	status = reason
	paused = true
	buffer = ""
	tick = -1
	fault = false
	mode = "manual"

func _exit_tree() -> void:
	if recording:
		if tick>=0:
			samples.sort()
			var stats := {"end":tick,"frames":samples.size(),"gpu":RenderingServer.get_video_adapter_name(),"cpu":OS.get_processor_name(),"resolution":str(get_viewport().get_visible_rect().size)}
			if samples.size()>0:
				stats["median_ms"] = samples[samples.size()/2]
				stats["p95_ms"] = samples[int(samples.size()*0.95)]
			recording.store_line(JSON.stringify(stats))
		recording.close()
	_stop("Fim")

func _receive() -> void:
	var bytes: PackedByteArray = pipe.stdio.get_buffer(4096)
	buffer += bytes.get_string_from_utf8()
	if buffer.length() > 4096 or Time.get_ticks_msec()-last_reply > 5000 or not OS.is_process_running(pipe.pid):
		_stop("Sessão encerrada ou recusada")
		return
	if not buffer.contains("\n"):
		return
	var frame = JSON.parse_string(buffer)
	if not waiting or not frame is Dictionary or frame.get("tick",-2) != tick+1 or not frame.has_all(["x","y","distance_mm","traction_loss","requested_heading"]):
		_stop("Resposta inválida")
		return
	buffer = ""
	tick += 1
	if recording:
		latency = (Time.get_ticks_usec()-sent_us)/1000.0 if sent_us else 0.0
		if recording.get_position()>8384512:
			_stop("Limite da gravação")
			return
		recording.store_line(JSON.stringify({"frame":frame,"command":sent,"response_ms":latency,"dusk":dusk}))
		recording.flush()
	if recording and recording.get_error()!=OK:
		_stop("Falha na gravação")
		return
	if run_kind=="fixture": _exercise()
	_show_frame(frame)

func _show_frame(frame: Dictionary) -> void:
	target = point(frame.x,frame.y)
	steering = frame.has("yaw_deg")
	if steering:
		heading = -deg_to_rad(float(frame.yaw_deg))
		velocity = frame.speed_mm_s/1000.0
	status = "Passo %d   •   %.2f / %.2f m   •   %d mm" % [tick,frame.x/1000.,frame.y/1000.,frame.distance_mm]
	if frame.traction_loss:
		status += "   •   Sem tração"
	elif frame.x == frame.goal_x and frame.y == frame.goal_y:
		status += "   •   Destino alcançado"
	elif frame.requested_heading != null:
		status += "   •   "+{"north":"Norte","south":"Sul","east":"Este","west":"Oeste"}.get(frame.requested_heading,"")
	last_reply = Time.get_ticks_msec()
	waiting = false

func direction() -> Vector2i:
	if (free and not live) or (not get_window().has_focus() and run_kind not in ["fixture","trial"]):
		return Vector2i.ZERO
	return Vector2i(int(Input.is_key_pressed(KEY_D))-int(Input.is_key_pressed(KEY_A)),int(Input.is_key_pressed(KEY_W))-int(Input.is_key_pressed(KEY_S)))

func _send() -> void:
	var axis := direction()
	var cmd := {"mode":mode,"dx":axis.x,"dy":axis.y,"goal_x":objective.x,"goal_y":objective.y,"traction_loss":fault}
	sent_us = Time.get_ticks_usec()
	sent = cmd
	pipe.stdio.store_string(JSON.stringify(cmd)+"\n")
	waiting = true

func point(x: float,y: float) -> Vector3:
	return Vector3(x-5000,0,5000-y)*0.009

func _input(e: InputEvent) -> void:
	if e is InputEventKey and e.pressed and not e.echo:
		match e.keycode:
			KEY_ESCAPE: get_tree().quit()
			KEY_F11: get_window().mode = Window.MODE_WINDOWED if get_window().mode == Window.MODE_FULLSCREEN else Window.MODE_FULLSCREEN
			KEY_UP: _jump(1)
			KEY_DOWN: _jump(-1)
			KEY_RIGHT when not playback.is_empty(): cursor = minf(playback.size()-1,cursor+10); paused = true
			KEY_LEFT when not playback.is_empty(): cursor = maxf(0,cursor-10); paused = true
			KEY_HOME when not playback.is_empty(): cursor = 0; paused = false
			KEY_TAB when not playback.is_empty(): speed = 0.5 if speed == 2.0 else speed*2
			KEY_I: diagnostics = not diagnostics
			KEY_C: free = not free
			KEY_R: free = false; yaw = -0.55; pitch = 0.32; zoom = 8.5
			KEY_L: dusk = not dusk; world.set_dusk(dusk)
			KEY_SPACE:
				if not playback.is_empty() and cursor>=playback.size()-1: cursor = 0
				paused = not paused
			KEY_1,KEY_2,KEY_3:
				if playback.is_empty() and tick >= 0: mode = MODES.keys()[e.keycode-KEY_1]
			KEY_F:
				if playback.is_empty() and tick >= 0: fault = not fault
	if e is InputEventMouseButton:
		if e.button_index == MOUSE_BUTTON_RIGHT: orbit = e.pressed
		if e.pressed and e.button_index == MOUSE_BUTTON_WHEEL_UP: zoom = maxf(4,zoom-1)
		if e.pressed and e.button_index == MOUSE_BUTTON_WHEEL_DOWN: zoom = minf(38,zoom+1)
		if playback.is_empty() and e.pressed and e.button_index == MOUSE_BUTTON_LEFT:
			var p = Plane(Vector3.UP,0).intersects_ray(camera.project_ray_origin(e.position),camera.project_ray_normal(e.position))
			if p != null and abs(p.x)<=45 and abs(p.z)<=45:
				objective = Vector2i(roundi(5000+p.x/0.009),roundi(5000-p.z/0.009))
	if e is InputEventMouseMotion and orbit:
		yaw -= e.relative.x*0.005
		pitch = clampf(pitch+e.relative.y*0.005, -1.2 if free else 0.05,1.48)

func _update_camera(dt: float) -> void:
	var look := rover.position+Vector3.UP*1.1
	if free:
		camera.rotation = Vector3(-pitch,yaw,0)
		var v := Vector3(int(Input.is_key_pressed(KEY_RIGHT if live else KEY_D))-int(Input.is_key_pressed(KEY_LEFT if live else KEY_A)),int(Input.is_key_pressed(KEY_E))-int(Input.is_key_pressed(KEY_Q)),int(Input.is_key_pressed(KEY_DOWN if live else KEY_S))-int(Input.is_key_pressed(KEY_UP if live else KEY_W)))
		camera.position += camera.basis*v.normalized()*dt*16
		camera.position = camera.position.clamp(Vector3(-48,0.6,-48),Vector3(48,55,48))
	else:
		if steering and not orbit: yaw = lerp_angle(yaw,heading,1-exp(-4*dt))
		pitch = maxf(0.05,pitch)
		camera.position = look+Vector3(sin(yaw)*cos(pitch),sin(pitch),cos(yaw)*cos(pitch))*zoom
		camera.look_at(look)

func _process(dt: float) -> void:
	if live and tick>=0:
		var us := Time.get_ticks_usec()
		if last_us and samples.size()<300000: samples.append((us-last_us)/1000.0)
		last_us = us
		if not get_window().has_focus(): paused = true
		if pipe.is_empty() or not OS.is_process_running(pipe.pid):
			_stop("Motor desligado ou autorização revogada")
	if run_kind in ["fixture","drive","mission"] and not started:
		_start()
	if not playback.is_empty():
		if not paused: cursor = minf(playback.size()-1,cursor+dt*10*speed)
		var frame: Dictionary = playback[int(cursor)]
		mode = frame.mode
		latency = frame.get("response_ms",0.0)
		objective = Vector2i(frame.goal_x,frame.goal_y)
		tick = frame.tick
		_show_frame(frame)
		if run_kind == "replay":
			var now := Time.get_ticks_usec()
			if last_us and tick>5: samples.append((now-last_us)/1000.0)
			last_us = now
		if run_kind == "replay" and stage==0 and tick>=10:
			stage = 1
			_key(KEY_UP)
		elif run_kind == "replay" and stage==1 and paused:
			if tick != 16 or not pipe.is_empty():
				get_tree().quit(6)
				return
			stage = 2
			_key(KEY_TAB)
			_key(KEY_SPACE)
		if run_kind == "replay" and tick>=36 and stage==2:
			stage = 3
			get_viewport().get_texture().get_image().save_png(BASE+"replay.png")
		if cursor >= playback.size()-1: paused = true
		if run_kind == "replay" and cursor >= playback.size()-1:
			samples.sort()
			print("ms ",samples.size()," ",samples[samples.size()/2]," ",samples[int(samples.size()*0.95)])
			print("REPLAY ",tick," ",stage," ",speed," ",marks)
			if stage!=3 or speed!=2 or not pipe.is_empty():
				get_tree().quit(7)
				return
			get_tree().quit()
	elif pipe.is_empty():
		if started:
			hud.text = status+"   •   Esc para voltar"
			set_process(false)
			return
		if not paused:
			clock = minf(clock+dt,16)
			var i := mini(3,int(clock/4))
			target = TRACK[i].lerp(TRACK[i+1],clock/4-i)
			if clock >= 16: paused = true; clock = 0
	else:
		if waiting: _receive()
		if not pipe.is_empty() and not waiting and not paused and (live or tick < 80): _send()
	var prev := rover.position
	rover.position = prev.lerp(target,1-exp(-18*dt))
	var movement := rover.position-prev
	if movement.length()>0.0001:
		if not steering: heading = atan2(-movement.x,-movement.z)
		rover.rotation.y = lerp_angle(rover.rotation.y,heading,1-exp(-12*dt))
		rover.roll(movement.length()*(-1 if velocity<0 else 1))
	beacon.position = point(objective.x,objective.y)+Vector3.UP*4.5
	_update_camera(dt)
	var source: String = "RUST   /   "+MODES[mode] if tick>=0 else "ANIMAÇÃO DE TESTE"
	if live and tick<0: source = "A LIGAR AO MOTOR"
	if not playback.is_empty(): source = "REPRODUÇÃO RUST   /   "+MODES[mode]+"   ×"+str(speed)
	if live and tick>=0:
		source += "   /   %.2f m/s    •    I   Dados" % velocity
	if run_kind == "fixture": source = "TESTE DE TRANSPORTE"
	hud.text = "TRAVESSIA DO SAL    /    "+source+("   II" if paused else "")+"\n"+status+"\nDestino    %.2f / %.2f m" % [objective.x/1000.,objective.y/1000.]
	if run_kind=="inspect": hud.text = "INVESTIGAÇÃO   /   "+hud.text
	if diagnostics:
		hud.text += "\nOrientação %03d°    •    Resposta %.1f ms    •    %.1f imagens/s" % [posmod(roundi(-rad_to_deg(heading)),360),latency,Engine.get_frames_per_second()]
	if incomplete: hud.text += "    •    Registo incompleto"
	help.position.y = get_viewport().get_visible_rect().size.y-82
	help.text = (("Setas + Q/E   Voo livre" if live else "WASD + Q/E   Voo livre") if free else "C   Câmara livre")+"      R   Seguir      Botão direito   Rodar      Roda   Zoom      L   Luz\nClique   Destino      Espaço   Pausa      F11   Ecrã inteiro      Esc   Sair      "
	if not playback.is_empty():
		var area := get_viewport().get_visible_rect().size
		timeline.position = Vector2(26,area.y-109)
		timeline.size = Vector2(area.x-52,9)
		timeline.value = cursor
		annotation.position = Vector2(26,area.y-141)
		var label := ""
		for index in marks:
			if index<=tick: label = marks[index]
		annotation.text = "%04.1f / %.1f s     •     %s     •     ↑ ↓   Eventos" % [cursor/10,timeline.max_value/10,label]
		help.text = help.text.replace("Clique   Destino","← →   ±1 s      Home   Início      Tab   Velocidade")
	else:
		help.text += "1 Manual   2 Assistido   3 Auto    WASD   Conduzir    F   Tração" if tick>=0 else "Motor bloqueado"
	if check: _verify(dt)

func _verify(dt: float) -> void:
	if clock>0.6: samples.append(dt*1000)
	if clock<1.0+stage*1.1: return
	events.append([str(rover.position),str(camera.position),str(objective),free,dusk])
	get_viewport().get_texture().get_image().save_png(BASE+"view%d.png"%stage)
	if stage==0:
		var click := InputEventMouseButton.new()
		click.button_index = MOUSE_BUTTON_LEFT
		click.pressed = true
		click.position = get_viewport().get_visible_rect().size*Vector2(0.6,0.48)
		Input.parse_input_event(click)
		var drag := InputEventMouseButton.new()
		drag.button_index = MOUSE_BUTTON_RIGHT
		drag.pressed = true
		Input.parse_input_event(drag)
		var motion := InputEventMouseMotion.new()
		motion.relative = Vector2(-230,48)
		Input.parse_input_event(motion)
	elif stage==1:
		for k in [KEY_C,KEY_L,KEY_W]:
			var key := InputEventKey.new()
			key.keycode = k
			key.pressed = true
			Input.parse_input_event(key)
	else:
		samples.sort()
		var ok: bool = free and not dusk and objective != Vector2i(8000,8000) and events[0][0]!=events[1][0] and events[1][1]!=events[2][1] and pipe.is_empty()
		var report := FileAccess.open(BASE+"native.json",FileAccess.WRITE)
		report.store_string(JSON.stringify({"ok":ok,"events":events,"engine":Engine.get_version_info().string,"gpu":RenderingServer.get_video_adapter_name(),"cpu":OS.get_processor_name(),"app":ProjectSettings.get_setting("application/config/name"),"frames":samples.size(),"median_ms":samples[samples.size()/2],"p95_ms":samples[int(samples.size()*0.95)]}))
		report.close()
		if ok: print("CHECK OK")
		get_tree().quit(0 if ok else 1)
	stage += 1

func _load_recording() -> void:
	var source := OS.get_environment("VV24_FILE")
	if source.is_empty():
		source = REPLAY
		if FileAccess.get_sha256(REPLAY)!=DIGEST: return
	elif source.replace("\\","/").get_base_dir()!=ROOT+"recordings": return
	var file := FileAccess.open(source,FileAccess.READ)
	if not file or file.get_length()>8388608: return
	if source!=REPLAY:
		var meta = JSON.parse_string(file.get_line())
		if not meta is Dictionary or meta.get("schema")!="vv-recreational.v1" or meta.get("scientific")!=false: return
		incomplete = true
	var frames := []
	while file.get_position()<file.get_length():
		var decoder := JSON.new()
		var result := decoder.parse(file.get_line())
		var pair = decoder.data if result==OK else null
		if pair==null and file.get_position()==file.get_length() and incomplete: break
		if not pair is Dictionary: return
		if pair.has("end") and incomplete:
			if pair.end!=frames.size()-1 or file.get_position()!=file.get_length(): return
			incomplete = false
			break
		if not pair.get("frame") is Dictionary: return
		var frame: Dictionary = pair.frame
		if not frame.has_all(["tick","mode","x","y","goal_x","goal_y","distance_mm","traction_loss","requested_heading"]): return
		if source!=REPLAY:
			if typeof(frame.get("yaw_deg")) not in [TYPE_FLOAT,TYPE_INT] or typeof(frame.get("speed_mm_s")) not in [TYPE_FLOAT,TYPE_INT]: return
			if frame.yaw_deg<0 or frame.yaw_deg>=360 or abs(frame.speed_mm_s)>10000: return
		if frame.tick != frames.size() or not MODES.has(frame.mode) or frames.size()>9000: return
		for field in ["x","y","goal_x","goal_y","distance_mm"]:
			var v = frame[field]
			if typeof(v) not in [TYPE_INT,TYPE_FLOAT] or v<0 or v>10000 or v!=floor(v): return
		if not frames.is_empty():
			var prev: Dictionary = frames.back()
			var labels := PackedStringArray()
			if prev.mode!=frame.mode: labels.append(MODES[frame.mode])
			if prev.goal_x!=frame.goal_x or prev.goal_y!=frame.goal_y: labels.append("Novo destino")
			if prev.traction_loss!=frame.traction_loss: labels.append("Perda de tração" if frame.traction_loss else "Tração recuperada")
			if frame.x==frame.goal_x and frame.y==frame.goal_y and prev.distance_mm>0 and frame.distance_mm>0: labels.append("Chegada")
			if not labels.is_empty(): marks[frames.size()] = "  /  ".join(labels)
		if typeof(pair.get("response_ms")) in [TYPE_INT,TYPE_FLOAT]: frame.response_ms = pair.response_ms
		frames.append(frame)
	playback = frames
	if incomplete: print("RECOVERED ",frames.size())
	if playback.size()>0: rover.position = point(playback[0].x,playback[0].y)

func _key(k: Key, down := true) -> void:
	var event := InputEventKey.new()
	event.keycode = k
	event.pressed = down
	Input.parse_input_event(event)

func _exercise() -> void:
	if tick in [5,20,34,46,60,78]:
		get_viewport().get_texture().get_image().save_png(BASE+run_kind+str(tick)+".png")
		print(run_kind," ",tick," ",sent," ",rover.position," ",camera.position)
	match tick:
		1: _key(KEY_W)
		14:
			_key(KEY_W,false)
			_key(KEY_2)
		24:
			var click := InputEventMouseButton.new()
			click.button_index = MOUSE_BUTTON_LEFT
			click.pressed = true
			click.position = get_viewport().get_visible_rect().size*Vector2(0.73,0.40)
			Input.parse_input_event(click)
			_key(KEY_3)
		29: _key(KEY_L)
		32: _key(KEY_F)
		40: _key(KEY_F)
		45:
			_key(KEY_C)
			_key(KEY_D)
		56:
			_key(KEY_D,false)
			_key(KEY_R)
			_key(KEY_1)
			_key(KEY_D)
		71:
			_key(KEY_D,false)
			_key(KEY_3)
		80:
			print("END ",run_kind)
			get_tree().quit()

func _jump(step: int) -> void:
	if playback.is_empty(): return
	var next := int(cursor)+step
	while next>0 and next<playback.size()-1 and not marks.has(next):
		next += step
	cursor = clampi(next,0,playback.size()-1)
	paused = true
