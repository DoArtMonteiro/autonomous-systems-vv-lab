extends Node
## Capturas e medições dos mundos do M28, só com o terreno, a cena e uma câmara própria.
## Arranca apenas pelo lançador isolado. Argumentos:
##   shots <mundos> <luzes> <perfil> <pasta> [vistas]
##   bench <mundos> <luzes> <perfil>
##   frio <mundos> <luzes> <perfil>   primeiras imagens após o carregamento e compilações de sombreadores
##   cartaz <mundos> day <perfil> <pasta>   imagem de 1600 x 900 para a página Play, com um veículo
##   sombra <mundos> <luzes> <perfil> <pasta> <variantes>   veículo de perto a 1280 x 720, variando a sombra

const Terrain := preload("res://scripts/m28_terrain.gd")
const World := preload("res://scripts/m28_world.gd")
const Quality := preload("res://scripts/m28_quality.gd")
const SIZE := Vector2i(1920, 1080)

var _view: SubViewport
var _world: Node3D
var _terrain
var _camera: Camera3D


func _ready() -> void:
	var token := OS.get_environment("VVLAB_DEV_LAUNCH")
	if RuntimeGuard._why != "" or token.is_empty() or DirAccess.rename_absolute(token, token + ".used") != OK \
			or ProjectSettings.get_setting("application/config/name") != "VV Lab Cinematic Dev":
		get_tree().quit(78)
		return
	var args := OS.get_cmdline_user_args()
	if args.size() < 4:
		get_tree().quit(2)
		return
	Quality.values = {"preset": args[3], "frames": "livre", "scale": "auto"}
	for name_ in args[1].split(","):
		if not await _load(name_):
			printerr("Mundo ausente: ", name_)
			get_tree().quit(4)
			return
		for light in args[2].split(","):
			_light(light)
			# A radiância do céu, que a neblina usa, atualiza-se ao longo de várias imagens.
			for i in 60:
				await get_tree().process_frame
			if args[0] == "shots":
				await _shots(name_, light, args[4], args[5].split(",") if args.size() > 5 else PackedStringArray())
			elif args[0] == "sombra":
				await _shadows(name_, light, args[4], args[5].split(","))
			elif args[0] == "cartaz":
				await _poster(name_, args[4])
			elif args[0] == "frio":
				await _cold(name_)
			else:
				await _bench(name_, light)
		_view.queue_free()
		await get_tree().process_frame
	get_tree().quit()


func _load(name_: String) -> bool:
	var begun := Time.get_ticks_msec()
	_terrain = Terrain.new()
	if not _terrain.load_world(name_):
		return false
	_view = SubViewport.new()
	_view.size = {"cartaz": Vector2i(1600, 900), "sombra": Vector2i(1280, 720)}.get(OS.get_cmdline_user_args()[0], SIZE)
	_view.own_world_3d = true
	_view.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	add_child(_view)
	_world = World.new()
	_view.add_child(_world)
	_world.build(_terrain)
	_camera = Camera3D.new()
	_camera.fov = 58.0
	_camera.far = 9000.0
	_view.add_child(_camera)
	Quality.apply(_view)
	_world.apply()
	_aim(_views()["partida"])
	for i in 3:
		await get_tree().process_frame
	await RenderingServer.frame_post_draw
	print("CARGA ", name_, " ", Time.get_ticks_msec() - begun, " ms, desde o arranque ", Time.get_ticks_msec(), " ms, compilações ", _compiled())
	return true


func _light(light: String) -> void:
	if _world.has_method("set_light"):
		_world.set_light(light)
	else:
		_world.set_dusk(light == "low")


## Cada vista é [posição, alvo, deslocamento para a segunda imagem].
func _views() -> Dictionary:
	var start := Vector2(_terrain.meta.start[0], -_terrain.meta.start[1]) / 1000.0
	var goal := Vector2(_terrain.meta.goal[0], -_terrain.meta.goal[1]) / 1000.0
	var ahead := (goal - start).normalized()
	var steep := Vector2.ZERO
	var peak := Vector2.ZERO
	var worst := 2.0
	var top := -1e9
	var reach := int(minf(_terrain.limit - 8.0, 150.0))
	for x in range(-reach, reach, 3):
		for z in range(-reach, reach, 3):
			var up: float = _terrain.normal(x, z, 1.5).y
			if up < worst:
				worst = up
				steep = Vector2(x, z)
			var h: float = _terrain.height(x, z)
			if h > top:
				top = h
				peak = Vector2(x, z)
	var normal: Vector3 = _terrain.normal(steep.x, steep.y, 1.5)
	var down := Vector2(normal.x, normal.z).normalized()
	var along := down.orthogonal()
	var views := {}
	views["partida"] = [_at(start - ahead * 8.0, 2.4), _at(start + ahead * 30.0, 1.0), Vector2(ahead * 1.5)]
	views["raso"] = [_at(start, 0.45), _at(start + ahead.rotated(1.1) * 25.0, 0.2), Vector2(ahead.rotated(1.1) * 1.5)]
	views["parede"] = [_at(steep + down * 20.0, 3.0), _at(steep, 1.0), Vector2(along * 2.0)]
	views["rasante"] = [_at(steep + down * 4.0 - along * 10.0, 1.6), _at(steep + along * 12.0, 1.6), Vector2(along * 1.5)]
	views["crista"] = [_at(peak, 3.0), _at(peak - peak.normalized() * 90.0, -6.0), Vector2(-peak.normalized() * 2.0)]
	var centre: float = _terrain.height(0.0, 0.0)
	views["alto120"] = [Vector3(30.0, centre + 120.0, 170.0), Vector3(0.0, centre, -10.0), Vector2(0.0, -4.0)]
	views["alto300"] = [Vector3(start.x, centre + 300.0, start.y), Vector3(start.x + 200.0, centre + 230.0, start.y - 500.0), Vector2(4.0, -10.0)]
	views["zenite"] = [Vector3(40.0, centre + 260.0, 60.0), Vector3(30.0, centre, 0.0), Vector2(4.0, 0.0)]
	# Alturas sobre o solo, para trás e contra o Sol.
	var sun: Vector3 = _world.sun.global_basis.z
	var toward := Vector3(sun.x, 0.0, sun.z).normalized()
	for high in [60, 200, 500]:
		var eye := _at(start, high)
		views["a%d" % high] = [eye, eye + Vector3(ahead.x, -0.35, ahead.y) * 100.0, Vector2(ahead * 4.0)]
		views["sol%d" % high] = [eye, eye + (toward + Vector3(0.0, -0.22, 0.0)) * 100.0, Vector2(4.0, 0.0)]
	var back := _at(start, 60.0)
	views["tras"] = [back, back - Vector3(ahead.x, 0.25, ahead.y) * 100.0, Vector2(-ahead * 4.0)]
	views["solchao"] = [_at(start, 2.5), _at(start, 2.5) + toward * 100.0, Vector2(2.0, 0.0)]
	if _terrain.meta.has("water"):
		# Na margem do lago e sobre o rio.
		var lake: Array = _terrain.meta.water[0]
		var middle := Vector2(lake[0] + lake[2], -(lake[1] + lake[3])) / 2000.0
		views["lago"] = [_at(middle + Vector2(130.0, 40.0), 5.0), _at(middle, 0.0), Vector2(-3.0, 0.0)]
		views["vau"] = [_at(Vector2(-95.0, -112.0), 8.0), _at(Vector2(-150.0, -152.0), 0.0), Vector2(-2.0, -1.0)]
		var pad: Array = _terrain.meta.pads[0]
		var spot := Vector2(pad[0], -pad[1]) / 1000.0
		views["cabana"] = [_at(spot + Vector2(-28.0, 26.0), 10.0), _at(spot + Vector2(8.0, -4.0), 2.0), Vector2(2.0, 0.0)]
	if _terrain.meta.name == "noctis":
		# Os quatro arcos, vistos do lado de dentro.
		var number := 0
		for spot in [Vector2(-250.0, -830.0), Vector2(850.0, 120.0), Vector2(-840.0, 330.0), Vector2(310.0, 905.0)]:
			var from: Vector2 = spot - spot.normalized() * 260.0
			var low_: float = _world._beyond(spot.x, spot.y)
			views["arco%d" % number] = [Vector3(from.x, 150.0, from.y), Vector3(spot.x, 30.0, spot.y), Vector2.ZERO]
			number += 1
	var edge: float = _terrain.half - 30.0
	views["borda"] = [_at(Vector2(edge - 25.0, 20.0), 9.0), _at(Vector2(edge + 60.0, -30.0), 0.0), Vector2(2.0, 0.0)]
	views["sul"] = [_at(Vector2(0.0, 40.0), 12.0), Vector3(-150.0, centre + 4.0, 600.0), Vector2(0.0, 2.0)]
	views["norte"] = [_at(Vector2(0.0, -40.0), 12.0), Vector3(120.0, centre + 4.0, -600.0), Vector2(0.0, -2.0)]
	views["leste"] = [_at(Vector2(60.0, 0.0), 25.0), Vector3(700.0, centre, 120.0), Vector2(2.0, 0.0)]
	return views


func _at(p: Vector2, above: float) -> Vector3:
	return Vector3(p.x, _terrain.height(p.x, p.y) + above, p.y)


func _aim(view: Array, part := 0.0) -> void:
	var move := Vector3(view[2].x, 0.0, view[2].y) * part
	var eye: Vector3 = view[0] + move
	eye.y = maxf(eye.y, _terrain.height(eye.x, eye.z) + 0.35)
	_camera.look_at_from_position(eye, view[1] + move)
	_world.refresh(eye)


func _shots(name_: String, light: String, folder: String, only: PackedStringArray) -> void:
	DirAccess.make_dir_recursive_absolute(folder)
	var views := _views()
	for key in views:
		if not only.is_empty() and key not in only:
			continue
		# Duas imagens com a câmara deslocada revelam saltos de detalhe e cintilação.
		for part in 2:
			_aim(views[key], part)
			for i in 3:
				await get_tree().process_frame
			await RenderingServer.frame_post_draw
			if part == 0 or key in ["partida", "parede", "alto120"]:
				_view.get_texture().get_image().save_png(folder.path_join("%s-%s-%s%s.png" % [name_, light, key, "" if part == 0 else "-b"]))


## Percurso contínuo pelas vistas, com o mesmo número de imagens em qualquer máquina.
func _bench(name_: String, light: String) -> void:
	var views := _views()
	var keys := ["partida", "raso", "parede", "rasante", "crista", "borda", "sul", "alto120", "alto300"]
	var rid := _view.get_viewport_rid()
	RenderingServer.viewport_set_measure_render_time(rid, true)
	var intervals := PackedFloat32Array()
	var gpu := PackedFloat32Array()
	var load_ := Vector2.ZERO
	const PER := 240
	var last := 0
	for k in keys.size():
		var view: Array = views[keys[k]]
		for i in PER:
			var t := float(i) / PER
			# Avanço de oito comprimentos do deslocamento e rotação lenta.
			var move := Vector3(view[2].x, 0.0, view[2].y) * (t * 8.0)
			var eye: Vector3 = view[0] + move
			if view[0].y < 100.0:
				eye.y = maxf(eye.y, _terrain.height(eye.x, eye.z) + 0.35)
			var target: Vector3 = view[1] + move
			var turned: Vector3 = eye + (target - eye).rotated(Vector3.UP, (t - 0.5) * 0.9)
			_camera.look_at_from_position(eye, turned)
			_world.refresh(eye)
			await RenderingServer.frame_post_draw
			var now := Time.get_ticks_usec()
			if i > 8:
				intervals.append((now - last) / 1000.0)
				gpu.append(RenderingServer.viewport_get_measured_render_time_gpu(rid))
				load_ += Vector2(RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_PRIMITIVES_IN_FRAME) / 1e6,
					RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME))
			last = now
	var mean := 0.0
	for value in gpu:
		mean += value / gpu.size()
	intervals.sort()
	gpu.sort()
	load_ /= intervals.size()
	print("BENCH ", JSON.stringify({"world": name_, "light": light, "preset": Quality.values.preset, "frames": intervals.size(),
		"frame_p50": snappedf(intervals[intervals.size() / 2], 0.01), "frame_p95": snappedf(intervals[int(intervals.size() * 0.95)], 0.01),
		"frame_p99": snappedf(intervals[int(intervals.size() * 0.99)], 0.01), "gpu_mean": snappedf(mean, 0.01),
		"gpu_p95": snappedf(gpu[int(gpu.size() * 0.95)], 0.01), "mprims": snappedf(load_.x, 0.01), "draws": roundi(load_.y),
		"vram_mib": roundi(RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_VIDEO_MEM_USED) / 1048576.0)}))


## Compilações de condutas desde o arranque: malha, superfície, desenho e especialização.
func _compiled() -> Array:
	return [Performance.PIPELINE_COMPILATIONS_MESH, Performance.PIPELINE_COMPILATIONS_SURFACE,
		Performance.PIPELINE_COMPILATIONS_DRAW, Performance.PIPELINE_COMPILATIONS_SPECIALIZATION].map(
			func(m): return int(Performance.get_monitor(m)))


## Primeiros segundos com a câmara a andar, como quem arranca uma sessão.
func _cold(name_: String) -> void:
	var view: Array = _views()["partida"]
	var last := Time.get_ticks_usec()
	var begun := last
	var before := _compiled()
	var slow := []
	var times := PackedFloat32Array()
	var i := 0
	while Time.get_ticks_usec() - begun < 8000000:
		var t := i / 900.0
		var eye: Vector3 = view[0] + Vector3(view[2].x, 0.0, view[2].y) * t * 30.0 + Vector3(0.0, t * 40.0, 0.0)
		var target: Vector3 = eye + (view[1] - view[0]).rotated(Vector3.UP, sin(t * 3.0) * 1.6)
		_camera.look_at_from_position(eye, target)
		_world.refresh(eye)
		await RenderingServer.frame_post_draw
		var now := Time.get_ticks_usec()
		var ms := (now - last) / 1000.0
		last = now
		times.append(ms)
		var after := _compiled()
		if ms > 10.0 and slow.size() < 30:
			var added := []
			for k in 4:
				added.append(after[k] - before[k])
			slow.append("%.1fs %.0fms %s" % [(now - begun) / 1e6, ms, added])
		before = after
		i += 1
	var early := 0
	var total := 0.0
	for k in times.size():
		total += times[k]
		if times[k] > 10.0 and total < 3200.0:
			early += 1
	times.sort()
	print("TEMPO ", name_, " imagens ", times.size(), ", p50 ", times[times.size() / 2], " ms, p99 ", times[int(times.size() * 0.99)],
		" ms, acima de 10 ms nos primeiros 3,2 s: ", early, ", compilações ", _compiled())
	print("LENTAS ", "; ".join(slow))


## Vista escolhida de cada mundo novo: câmara, alvo, modelo, posição, altura sobre o solo e rumo.
const POSTERS := {
	"serra": [Vector3(62.0, 34.0, 172.0), Vector3(-120.0, 8.0, 420.0), "garca", Vector2(38.0, 196.0), 26.0, 2.55],
	"noctis": [Vector3(-66.0, 4.2, 93.0), Vector3(-30.0, 9.0, -60.0), "dune", Vector2(-60.5, 82.0), -0.2, -0.75],
}


func _poster(name_: String, folder: String) -> void:
	var item: Array = POSTERS[name_]
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file("res://assets/m28/%s.glb" % item[2], state) == OK:
		var model := doc.generate_scene(state) as Node3D
		model.position = _at(item[3], item[4])
		model.rotation.y = item[5]
		_world.add_child(model)
	var eye: Vector3 = item[0] + Vector3(0.0, _terrain.height(item[0].x, item[0].z), 0.0)
	var target: Vector3 = item[1] + Vector3(0.0, _terrain.height(item[1].x, item[1].z), 0.0)
	_camera.look_at_from_position(eye, target)
	_world.refresh(eye, _at(item[3], 0.0))
	for i in 8:
		await get_tree().process_frame
	await RenderingServer.frame_post_draw
	DirAccess.make_dir_recursive_absolute(folder)
	_view.get_texture().get_image().save_jpg(folder.path_join("world-%s.jpg" % name_), 0.9)


## Veículo de perto no ponto de partida, para ver sombras. Variantes: base (o perfil), sem (sem sombra do Sol)
## e vies_<enviesamento>_<pela normal>[_<filtro>[_<desfoque>]].
func _shadows(name_: String, light: String, folder: String, variants: PackedStringArray) -> void:
	var item: String = {"serra": "garca", "sal": "mula"}.get(name_, "lrv")
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var start := Vector2(_terrain.meta.start[0], -_terrain.meta.start[1]) / 1000.0
	if doc.append_from_file("res://assets/m28/%s.glb" % item, state) == OK:
		var model := doc.generate_scene(state) as Node3D
		model.position = _at(start, 0.0)
		_world.add_child(model)
	DirAccess.make_dir_recursive_absolute(folder)
	var far_eye := _at(start + Vector2(5.5, 9.0), 4.0)
	var views := {"longe": [far_eye, _at(start, 0.8)], "perto": [_at(start + Vector2(3.2, 2.4), 1.0), _at(start, 0.35)]}
	var sun: DirectionalLight3D = _world.sun
	for variant in variants:
		Quality.apply(_view)
		_world.apply()
		sun.shadow_enabled = variant != "sem"
		sun.shadow_blur = 1.0
		if variant.begins_with("vies"):
			var values := variant.split("_")
			sun.shadow_bias = float(values[1])
			sun.shadow_normal_bias = float(values[2])
			if values.size() > 3:
				RenderingServer.directional_soft_shadow_filter_set_quality(int(values[3]))
			if values.size() > 4:
				sun.shadow_blur = float(values[4])
		for key in views:
			_camera.look_at_from_position(views[key][0], views[key][1])
			_world.refresh(views[key][0], _at(start, 0.0))
			for i in 8:
				await get_tree().process_frame
			await RenderingServer.frame_post_draw
			_view.get_texture().get_image().save_png(folder.path_join("%s-%s-%s-%s-%s.png" % [name_, light, Quality.values.preset, key, variant]))
