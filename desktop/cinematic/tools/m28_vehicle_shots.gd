extends Node
## Capturas dos veículos do M28 com estados sintéticos, sem motor, e verificação dos pés, das rodas e
## da repetibilidade da pose. Arranca apenas pelo lançador isolado. Argumentos:
##   <veículo> <mundo> <luz> <pasta> <vista>...
## vista = nome:azimute:elevação:distância:altura:inclinação[:extra]  (altura 0 = pousado)
## Sem vistas, grava uma folha com várias. Com uma vista só, grava 1280x800 com esse nome.

const Terrain := preload("res://scripts/m28_terrain.gd")
const World := preload("res://scripts/m28_world.gd")
const Quality := preload("res://scripts/m28_quality.gd")
const CRAFTS := {"foguetao": "m28_craft", "saltador": "m28_craft", "modulo": "m28_craft", "lm": "m28_craft",
	"ingenuity": "m28_rotorcraft", "octo": "m28_rotorcraft", "quad": "m28_rotorcraft", "garca": "m28_winged", "dirigivel": "m28_airship"}
const SHEET := ["frente:0:6:1.0:0:0", "tresquartos:38:16:1.0:0:0", "lado:90:2:1.0:0:0", "atras:152:20:1.0:0:0",
	"raso:-40:-1:0.9:0:0", "cima:180:70:1.05:0:0", "baixo:35:-58:1.0:30:0", "baixoatras:200:-30:1.0:30:0",
	"meio:90:4:1.0:30:0.5", "cruzeiro:55:10:1.0:30:1", "declive:110:6:1.0:0:0:declive", "extremo:25:2:0.75:0:0:extremo"]

var _view: SubViewport
var _world: Node3D
var _terrain
var _camera := Camera3D.new()
var _rig
var _name := ""
var _wheels := false
var _spot := Vector2.ZERO
var _tilted := Vector2.ZERO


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
	_name = args[0]
	_wheels = not CRAFTS.has(_name)
	Quality.values = {"preset": "qualidade", "frames": "livre", "scale": "auto"}
	_terrain = Terrain.new()
	if not _terrain.load_world(args[1]):
		printerr("Mundo ausente")
		get_tree().quit(4)
		return
	var views := args.slice(4)
	var single := views.size() == 1
	_view = SubViewport.new()
	_view.size = Vector2i(1280, 800) if single else Vector2i(720, 480)
	_view.own_world_3d = true
	_view.msaa_3d = Viewport.MSAA_4X
	_view.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	add_child(_view)
	_world = World.new()
	_view.add_child(_world)
	_world.build(_terrain)
	_camera.far = 9000.0
	_camera.fov = 40.0
	_view.add_child(_camera)
	Quality.apply(_view)
	_world.apply()
	_world.set_light(args[2])
	if _wheels:
		_rig = preload("res://scripts/m28_buggy.gd").new()
		_view.add_child(_rig)
		if not _rig.build(_name):
			printerr("Modelo ausente")
			get_tree().quit(4)
			return
	else:
		_rig = load("res://scripts/%s.gd" % CRAFTS[_name]).new()
		_view.add_child(_rig)
		if not _rig.build(_name, _terrain, _world.look):
			printerr("Modelo ausente")
			get_tree().quit(4)
			return
	_rig.light(args[2] == "night")
	_spot = _level(false)
	_tilted = _level(true)
	_check()
	if views.is_empty():
		views = PackedStringArray(SHEET)
	var images: Array[Image] = []
	for text in views:
		var part := text.split(":")
		await _shot(part)
		images.append(_view.get_texture().get_image())
	DirAccess.make_dir_recursive_absolute(args[3])
	if single:
		images[0].save_jpg(args[3].path_join(views[0].get_slice(":", 0) + ".jpg"), 0.92)
	else:
		for page in ceili(images.size() / 6.0):
			var sheet := Image.create(2160, 960, false, images[0].get_format())
			for i in 6:
				if page * 6 + i < images.size():
					sheet.blit_rect(images[page * 6 + i], Rect2i(Vector2i.ZERO, _view.size), Vector2i((i % 3) * 720, (i / 3) * 480))
			sheet.save_png(args[3].path_join("%s-%s-%d.png" % [_name, args[2], page]))
	get_tree().quit()


## Ponto perto da partida: o mais plano, ou um com declive moderado.
func _level(sloped: bool) -> Vector2:
	var start := Vector2(_terrain.meta.start[0], -_terrain.meta.start[1]) / 1000.0
	var best := start
	var score := INF
	for x in range(-30, 31, 3):
		for z in range(-30, 31, 3):
			var p := start + Vector2(x, z)
			var up: float = _terrain.normal(p.x, p.y, 3.0).y
			var value := absf(up - 0.985) if sloped else 1.0 - up
			for stone in _terrain.stones:
				if Vector2(stone.position.x, stone.position.z).distance_to(p) < 6.0 + stone.radius:
					value += 0.05
			if value < score:
				score = value
				best = p
	return best


func _state(spot: Vector2, height: float, tilt: float, extreme: bool, clock := 3.0, side := 1.0) -> Dictionary:
	var ground: float = _terrain.height(spot.x, spot.y)
	if _wheels:
		var spec: Dictionary = _rig.spec
		var normal: Vector3 = _terrain.normal(spot.x, spot.y, spec.wheelbase / 2.0)
		var attitude := Quaternion(Vector3.UP, normal) if height == 0.0 else Quaternion.IDENTITY
		var up := attitude * Vector3.UP
		var stroke: Array[float] = []
		var turns: Array[float] = []
		for i in 4:
			var rise: float = spec.sag
			if extreme:
				rise = spec.travel if i in [0, 3] else 0.0
			elif height > 0.0:
				rise = 0.0
			else:
				var at := attitude * Vector3([-1, 1, -1, 1][i] * spec.track / 2.0, 0.0, [-1, -1, 1, 1][i] * spec.wheelbase / 2.0)
				var p := Vector3(spot.x, ground, spot.y) + at
				rise = clampf(spec.sag + (_terrain.height(p.x, p.z) - p.y) / up.y, 0.0, spec.travel)
			stroke.append(rise)
			turns.append(clock * 0.6)
		return {"position": Vector3(spot.x, ground + height, spot.y) + up * spec.centre, "attitude": attitude,
			"curve": {"lrv": 0.32, "mula": 0.30}.get(_name, 0.18) * side if extreme else 0.0, "stroke": stroke, "travel": turns, "ground": 0 if height > 0.0 else 15}
	var spec: Dictionary = _rig.spec
	var reach: float = spec.foot * sqrt(0.5)
	var soil: Array[float] = []
	for i in 4:
		soil.append(_terrain.height(spot.x + [1, -1, -1, 1][i] * reach, spot.y + [-1, -1, 1, 1][i] * reach))
	var high: float = soil.max()
	var rest: float = spec.stroke * (1.0 if extreme else 0.18)
	var nozzle: float = high + spec.drop - rest
	var stroke: Array[float] = []
	var feet := []
	for i in 4:
		stroke.append(rest if height == 0.0 else 0.0)
		feet.append("air" if height > 0.0 else "ground")
		if height == 0.0:
			stroke[i] = clampf(soil[i] - (nozzle - spec.drop), 0.0, spec.stroke)
	if height > 0.0:
		nozzle = ground + spec.drop + height
	return {"position": Vector3(spot.x, nozzle + spec.centre, spot.y), "attitude": Quaternion.IDENTITY, "stroke": stroke, "feet": feet,
		"throttle": 0.65 if height > 0.0 else 0.0, "gimbal": Vector2.ZERO, "legs": 1.0, "tilt": tilt, "site": spot, "height": height}


func _pose(state: Dictionary, clock: float) -> void:
	if _wheels:
		_rig.pose(state)
	else:
		_rig.pose(state, clock, false)


## Contacto dos pés ou das rodas e pose igual depois de um salto.
func _check() -> void:
	for spot in [_spot, _tilted]:
		var state := _state(spot, 0.0, 0.0, false)
		_pose(state, 3.0)
		var gaps := []
		if _wheels:
			for gap in _rig.gaps(_terrain, state):
				gaps.append(snappedf(gap * 1000.0, 0.1))
		else:
			for foot in _rig.feet:
				gaps.append(snappedf((foot.y - _terrain.height(foot.x, foot.z)) * 1000.0, 0.1))
		print("CONTACTO ", _name, " declive ", snappedf(rad_to_deg(acos(_terrain.normal(spot.x, spot.y, 3.0).y)), 0.1), " graus, folga mm ", gaps)
	_pose(_state(_spot, 12.0, 0.35, false), 7.35)
	var first: String = _rig.fingerprint()
	_pose(_state(_tilted, 0.0, 1.0, true, 90.0), 91.7)
	_pose(_state(_spot, 12.0, 0.35, false), 7.35)
	print("REPETE ", _name, " ", "sim" if _rig.fingerprint() == first else "NAO")
	var triangles := 0
	for item in _rig.find_children("*", "MeshInstance3D", true, false):
		var mesh: Mesh = item.mesh
		if mesh is ArrayMesh:
			for i in mesh.get_surface_count():
				triangles += mesh.surface_get_array_index_len(i) / 3
	print("TRIANGULOS ", _name, " ", triangles)


func _shot(part: PackedStringArray) -> void:
	var height := float(part[4])
	var extra := part[6] if part.size() > 6 else ""
	var spot := _tilted if extra == "declive" else _spot
	var state := _state(spot, height, float(part[5]), extra.begins_with("extremo"), 3.0, -1.0 if extra.get_slice("@", 0).ends_with("-") else 1.0)
	_pose(state, 3.04)
	var box := AABB()
	var first := true
	for item in _rig.find_children("*", "MeshInstance3D", true, false):
		if not item.visible or item.mesh == null or item.mesh is QuadMesh or item.top_level:
			continue
		var node: Node3D = item
		var shown := true
		while node != _rig:
			shown = shown and node.visible
			node = node.get_parent()
		if not shown or item.mesh is CylinderMesh and item.mesh.height > 20.0:
			continue
		var found: AABB = item.global_transform * item.get_aabb()
		box = found if first else box.merge(found)
		first = false
	var centre := box.get_center()
	var radius := box.size.length() / 2.0
	if "@" in extra:
		# Pormenor: alvo no referencial do veículo (m); a distância passa a ser o raio enquadrado.
		var at := extra.get_slice("@", 1).split_floats(",")
		centre = _rig.global_transform * Vector3(at[0], at[1], at[2])
		radius = 1.0
	var yaw := deg_to_rad(float(part[1]))
	var pitch := deg_to_rad(float(part[2]))
	var away := radius / sin(deg_to_rad(_camera.fov) / 2.0) * float(part[3]) * 0.92
	var eye := centre + Vector3(sin(yaw) * cos(pitch), sin(pitch), -cos(yaw) * cos(pitch)) * away
	eye.y = maxf(eye.y, _terrain.height(eye.x, eye.z) + 0.25)
	_camera.look_at_from_position(eye, centre)
	_world.refresh(eye, state.position)
	for i in 8:
		await get_tree().process_frame
	await RenderingServer.frame_post_draw
