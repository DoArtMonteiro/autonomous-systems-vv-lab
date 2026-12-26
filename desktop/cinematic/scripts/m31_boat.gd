extends Node3D
## Barcos do M31: Roaz, semirrígida com dois motores fora de borda, e Garajau, veleiro de quilha.
## O motor dá a atitude do casco (adornamento, caimento e ondulação). A origem do modelo está na
## linha de água, a proa aponta para +z e x é bombordo. Ver scripts/cinematic/m31/boats.py.
## A pose depende só do estado. Borrifo, esteira e bater do pano são enfeites fora do `fingerprint`.

const SPECS := {
	# `centre`: altura do centro do motor sobre a linha de água. `tracks`: não deixa rodados.
	# `stern`, `bow`, `shoulder` e `beam` situam a esteira e o borrifo, no referencial do modelo.
	"roaz": {"wheelbase": 5.2, "track": 3.4, "radius": 0.3, "centre": 0.45, "sag": 0.42, "rear": 0.0, "top": 18.0, "tyre": 0.2,
		"travel": 1.0, "size": 2.0, "tracks": false, "lamp": Vector3(0.28, 2.45, -2.66), "seat": Vector3(0.31, 1.78, -0.90),
		"stern": -4.1, "bow": 2.3, "shoulder": 0.2, "beam": 2.9},
	"garajau": {"wheelbase": 4.4, "track": 3.2, "radius": 0.3, "centre": 0.10, "sag": 0.40, "rear": 0.0, "top": 6.5, "tyre": 0.2,
		"travel": 1.1, "size": 3.2, "tracks": false, "lamp": Vector3(0.0, 1.25, 3.3), "seat": Vector3(0.62, 1.60, -1.85),
		"stern": -3.5, "bow": 3.0, "shoulder": 1.8, "beam": 2.3},
}
## Luzes de navegação e de serviço: [posição no modelo, cor, alcance, energia].
const GLOWS := {
	"roaz": [[Vector3(0.68, 2.38, -2.70), "ff2418", 4.0, 0.9], [Vector3(-0.68, 2.38, -2.70), "1aff5c", 4.0, 0.9],
		[Vector3(0.0, 2.75, -2.75), "f4f7ff", 7.0, 0.8], [Vector3(0.0, 2.0, -1.4), "ffd9a6", 3.2, 0.7]],
	"garajau": [[Vector3(0.28, 1.43, 3.50), "ff2418", 3.0, 0.7], [Vector3(-0.28, 1.43, 3.50), "1aff5c", 3.0, 0.7],
		[Vector3(0.0, 10.55, 0.35), "f4f7ff", 8.0, 1.2], [Vector3(0.0, 1.75, -2.0), "ffd9a6", 3.0, 0.6],
		[Vector3(0.0, 5.9, 0.75), "ffe9c8", 7.0, 0.35]],
}
## Contorno do interior, por estações: (z, meia boca, borda, quilha) no referencial do modelo. Vai para
## o sombreador do mar, que não desenha água dentro do casco. No Roaz conta o vão entre os flutuadores,
## a qualquer altura; no Garajau, as linhas do casco (YACHT em boats.py).
const HULLS := {
	"roaz": [[-3.42, 0.95], [0.80, 0.95], [1.50, 0.95], [2.20, 0.86], [2.80, 0.73], [3.30, 0.55], [3.60, 0.38], [3.80, 0.19], [3.81, 0.0], [3.82, 0.0]],
	"garajau": [[-3.80, 0.860, 0.780, 0.100], [-3.20, 1.015, 0.740, -0.045], [-2.20, 1.170, 0.700, -0.255], [-1.00, 1.250, 0.690, -0.370],
		[0.00, 1.240, 0.700, -0.400], [1.20, 1.100, 0.740, -0.365], [2.20, 0.800, 0.810, -0.265], [3.00, 0.430, 0.890, -0.125],
		[3.45, 0.190, 0.940, 0.020], [3.66, 0.070, 0.965, 0.450]],
}
## Metade da janela, em volta da popa e da proa ao vento, em que a retranca passa de um bordo ao outro.
const GYBE := 0.175
## Escotas do veleiro: moitão da retranca, carro no convés, olhais da genoa e punho, em repouso.
const BOOM_BLOCK := Vector3(0.0, 1.755, -2.22)
const TRAVELLER := Vector3(0.0, 0.60, -2.22)
const JIB_CAR := Vector3(0.86, 0.866, 0.92)
const CLEW := Vector3(0.0, 1.98, 1.02)
const FORESTAY := Vector3(0.0, 0.943, -0.3327)
const SPRAY := Color("eef4f6")

var spec := {}
var hubs: Array[Vector3] = [Vector3.ZERO, Vector3.ZERO, Vector3.ZERO, Vector3.ZERO]
var chassis := Node3D.new()
var lamps: Array[SpotLight3D] = []
var terrain
var dust := Color("eef4f6")
var _engines: Array[Node3D] = []
var _fans: Array[Node3D] = []
var _boom: Node3D
var _jib: Node3D
var _rudder: Node3D
## Posições de repouso, pela ordem de `_engines`, `_fans`, retranca e genoa.
var _rests := {}
var _sheets: Array[MeshInstance3D] = []
var _cloth: Array[ShaderMaterial] = []
var _glows: Array[OmniLight3D] = []
var _lenses: Array[StandardMaterial3D] = []
var _wake := MeshInstance3D.new()
var _wake_mesh := ImmediateMesh.new()
var _spray: Array[GPUParticles3D] = []
var _wash: GPUParticles3D
var _hull := PackedVector4Array()
var _last := Vector3.INF
var _seen := -1
var _idle := 0.0


func build(name_: String) -> bool:
	spec = SPECS.get(name_, {})
	if spec.is_empty():
		return false
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if doc.append_from_file("res://assets/m28/" + name_ + ".glb", state) != OK:
		return false
	var model := doc.generate_scene(state) as Node3D
	add_child(chassis)
	var sail := name_ == "garajau"
	var names := ["Chassis", "Boom", "Jib", "Rudder"] if sail else ["Chassis", "Outboard_0", "Outboard_1", "Fan_0", "Fan_1"]
	var parts := {}
	for part in names:
		var node := model.find_child(part, true, false) as Node3D
		if node == null:
			model.free()
			return false
		parts[part] = node
	for part in names:
		var node: Node3D = parts[part]
		node.get_parent().remove_child(node)
		node.owner = null
		chassis.add_child(node)
		_rests[part] = node.position
	model.free()
	if sail:
		_boom = parts.Boom
		_jib = parts.Jib
		_rudder = parts.Rudder
		_rig(_boom as MeshInstance3D, Vector3.UP)
		_rig(_jib as MeshInstance3D, FORESTAY.normalized())
		for i in 2:
			_sheets.append(_rope())
	else:
		_engines = [parts.Outboard_0, parts.Outboard_1]
		_fans = [parts.Fan_0, parts.Fan_1]
	_lights(name_, parts.Chassis as MeshInstance3D)
	_water_effects(sail)
	for row in HULLS[name_]:
		_hull.append(Vector4(row[0], row[1], row[2] if row.size() > 2 else -5.0, row[3] if row.size() > 2 else -6.0))
	return true


## Troca o material dos panos por um que bate ao vento. Os restantes ficam como vieram.
func _rig(part: MeshInstance3D, axis: Vector3) -> void:
	for i in part.mesh.get_surface_count():
		var from := part.get_active_material(i) as StandardMaterial3D
		if from == null or not from.resource_name.begins_with("sail"):
			continue
		var cloth := ShaderMaterial.new()
		cloth.shader = preload("res://shaders/m31_sail.gdshader")
		cloth.set_shader_parameter("albedo", from.albedo_color)
		cloth.set_shader_parameter("roughness", from.roughness)
		cloth.set_shader_parameter("metallic", from.metallic)
		cloth.set_shader_parameter("axis", axis)
		cloth.set_shader_parameter("albedo_map", from.albedo_texture)
		cloth.set_shader_parameter("rough_map", from.roughness_texture)
		if from.normal_enabled:
			cloth.set_shader_parameter("normal_map", from.normal_texture)
			cloth.set_shader_parameter("normal_depth", from.normal_scale)
		part.set_surface_override_material(i, cloth)
		_cloth.append(cloth)


func _rope() -> MeshInstance3D:
	var item := MeshInstance3D.new()
	var mesh := CylinderMesh.new()
	mesh.top_radius = 0.011
	mesh.bottom_radius = 0.011
	mesh.height = 1.0
	mesh.radial_segments = 6
	mesh.rings = 0
	var material := StandardMaterial3D.new()
	material.albedo_color = Color("d8d6cb")
	material.roughness = 0.9
	mesh.material = material
	item.mesh = mesh
	chassis.add_child(item)
	return item


func _lights(name_: String, hull: MeshInstance3D) -> void:
	for side in ([-1.0, 1.0] if name_ == "roaz" else [1.0]):
		var lamp := SpotLight3D.new()
		lamp.position = Vector3(spec.lamp.x * side, spec.lamp.y, spec.lamp.z)
		lamp.rotation = Vector3(deg_to_rad(-9.0), PI, 0.0)
		lamp.spot_range = 70.0
		lamp.spot_angle = 24.0
		lamp.spot_attenuation = 0.8
		lamp.light_color = Color("fff1da")
		lamp.light_energy = 7.0 if name_ == "roaz" else 3.0
		lamp.visible = false
		chassis.add_child(lamp)
		lamps.append(lamp)
	for entry in GLOWS[name_]:
		var glow := OmniLight3D.new()
		glow.position = entry[0]
		glow.light_color = Color(entry[1] as String)
		glow.omni_range = entry[2]
		glow.light_energy = entry[3]
		glow.visible = false
		chassis.add_child(glow)
		_glows.append(glow)
	for i in (hull.mesh.get_surface_count() if hull else 0):
		var material := hull.get_active_material(i) as StandardMaterial3D
		if material and material.resource_name in ["lamp", "nav_red", "nav_green", "nav_white"]:
			var own := material.duplicate() as StandardMaterial3D
			hull.set_surface_override_material(i, own)
			_lenses.append(own)


func _water_effects(sail: bool) -> void:
	_wake.mesh = _wake_mesh
	_wake.top_level = true
	_wake.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var material := ShaderMaterial.new()
	material.shader = preload("res://shaders/m31_wake.gdshader")
	_wake.material_override = material
	add_child(_wake)
	for i in 2:
		_spray.append(_cloud(160 if sail else 320, 0.7, 0.45 if sail else 0.75))
	if not sail:
		_wash = _cloud(220, 0.8, 0.85)


func pose(state: Dictionary) -> void:
	var up: Vector3 = state.attitude * Vector3.UP
	position = state.position - up * spec.centre
	quaternion = state.attitude
	chassis.rotation.y = PI
	# Curvatura positiva vira a estibordo: os hélices e o bordo de fuga do leme vão para estibordo.
	var steer := clampf(atan(state.curve * spec.wheelbase), -0.6, 0.6)
	var turn := Basis(Vector3.UP, steer)
	if _rudder:
		_rudder.basis = turn
		_trim_sails(state)
	for i in _engines.size():
		var pivot: Vector3 = _rests["Outboard_%d" % i]
		var shaft: Vector3 = _rests["Fan_%d" % i] - pivot
		_engines[i].transform = Transform3D(turn, pivot)
		# Hélices contrarrotativos, como no modelo.
		var spin := fposmod(state.travel[i], TAU) * (-1.0 if i == 0 else 1.0)
		_fans[i].transform = Transform3D(turn * Basis(Vector3.BACK, spin), pivot + turn * shaft)
	var half := Vector2(spec.track, spec.wheelbase) / 2.0
	for i in 4:
		hubs[i] = chassis.global_transform * Vector3(half.x if i % 2 == 0 else -half.x, 0.0, half.y if i < 2 else -half.y)
	_effects(state)
	_dry()


## Diz ao mar onde está o casco. Só tem efeito se o sombreador do mar declarar estes parâmetros.
func _dry() -> void:
	var world = get_parent().get("world") if get_parent() else null
	var sea = world.get("_sea_material") if world != null else null
	if sea is ShaderMaterial:
		sea.set_shader_parameter("hull_inverse", chassis.global_transform.affine_inverse())
		sea.set_shader_parameter("hull_lines", _hull)
		sea.set_shader_parameter("hull_dry", true)
		touch(sea, chassis.global_transform, [Vector4(0.0, (spec.stern + spec.bow) / 2.0, spec.beam * 0.47, (spec.bow - spec.stern) / 2.0)])


## Contorno que o mar escurece e debrua de espuma.
static func touch(sea: ShaderMaterial, frame: Transform3D, shapes: Array) -> void:
	sea.set_shader_parameter("float_inverse", frame.affine_inverse())
	sea.set_shader_parameter("floats", PackedVector4Array(shapes))


## A abertura das velas segue o vento aparente; o bordo e o bater do pano seguem o vento real, com os
## limites do motor. A retranca passa de bordo numa janela estreita de rumos, sem memória.
func _trim_sails(state: Dictionary) -> void:
	var wind: Vector3 = state.get("wind", Vector3.ZERO)
	# No referencial do modelo, x > 0 é ar a ir para bombordo e z < 0 é vento pela proa.
	var model := (Basis(state.attitude as Quaternion) * Basis(Vector3.UP, PI)).inverse()
	var local := model * Vector3(wind.x - state.velocity.x, 0.0, wind.z - state.velocity.z)
	var true_wind := model * Vector3(wind.x, 0.0, wind.z)
	var pace := Vector2(local.x, local.z).length()
	var off := absf(atan2(local.x, -local.z)) if pace > 0.01 else 0.0
	var blowing := Vector2(true_wind.x, true_wind.z).length()
	var bearing := absf(atan2(true_wind.x, -true_wind.z)) if blowing > 0.01 else 0.0
	var lee := clampf(true_wind.x / maxf(blowing, 0.01) / sin(GYBE), -1.0, 1.0)
	lee *= 1.5 - 0.5 * lee * lee
	var blow := smoothstep(0.2, 1.5, pace)
	var trim := clampf(state.get("trim", 0.0), 0.0, 1.0)
	var sheeted := clampf((off - deg_to_rad(22.0)) * 0.52, deg_to_rad(3.0), deg_to_rad(75.0))
	# O nó só espelha; o achatamento a meio da passagem é do pano, para a retranca manter a grossura.
	var mirror := 1.0 if lee >= 0.0 else -1.0
	var belly := maxf(absf(lee), 0.05)
	for sail in [[_boom, "Boom", Vector3.UP, deg_to_rad(75.0)], [_jib, "Jib", FORESTAY.normalized(), deg_to_rad(60.0)]]:
		var most: float = sail[3]
		var angle := -lee * blow * lerpf(minf(off, most), minf(sheeted, most), trim)
		(sail[0] as Node3D).transform = Transform3D(Basis(sail[2] as Vector3, angle) * Basis.from_scale(Vector3(mirror, 1.0, 1.0)), _rests[sail[1]])
	# Bate quando a escota está folgada ou a proa vai mais metida no vento do que o motor deixa puxar.
	var slack := 1.0 - smoothstep(0.25, 0.75, trim)
	var luff := 1.0 - smoothstep(deg_to_rad(36.0), deg_to_rad(44.0), bearing)
	var shake := maxf(slack * (1.0 - smoothstep(deg_to_rad(75.0), deg_to_rad(110.0), off)), luff) * blow
	for cloth in _cloth:
		cloth.set_shader_parameter("shake", shake)
		cloth.set_shader_parameter("belly", belly)
	_stretch(_sheets[0], TRAVELLER, _boom.transform * (BOOM_BLOCK - _rests.Boom))
	var car := Vector3(JIB_CAR.x * (1.0 if lee >= 0.0 else -1.0), JIB_CAR.y, JIB_CAR.z)
	_stretch(_sheets[1], car, _jib.transform * (CLEW - _rests.Jib))


func _stretch(rope: MeshInstance3D, from: Vector3, to: Vector3) -> void:
	var line := to - from
	var long := line.length()
	rope.transform = Transform3D(Basis(Quaternion(Vector3.UP, line / long)) * Basis.from_scale(Vector3(1.0, long, 1.0)), from + line / 2.0)


## Borrifo de proa, água dos hélices e esteira, proporcionais à velocidade. Parado, nada.
func _effects(state: Dictionary) -> void:
	var fore: Vector3 = chassis.global_basis.z
	fore = Vector3(fore.x, 0.0, fore.z).normalized()
	var across := fore.cross(Vector3.UP)
	var pace := maxf(state.speed, 0.0) if int(state.ground) != 0 else 0.0
	var tick := int(state.get("tick", 0))
	if tick != _seen or not position.is_equal_approx(_last):
		_idle = 0.0
	# Um salto na cronologia leva consigo a água que estava no ar.
	var jumped := position.distance_to(_last) > 5.0
	_seen = tick
	_last = position
	_draw_wake(state, fore, pace)
	for i in 2:
		var side := 1.0 if i == 0 else -1.0
		# A planar, a proa sai da água e o borrifo nasce mais atrás.
		var from: float = spec.bow - (1.6 if _wash else 0.4) * smoothstep(5.0, 14.0, pace)
		var at := _spot(chassis.global_transform * Vector3(side * spec.beam * 0.46, 0.0, from), 0.12)
		var throw := -across * side * (0.12 * pace + 0.6) + Vector3.UP * (0.12 * pace + 0.6) + fore * pace * 0.65
		_emit(_spray[i], at, throw, clampf((pace - 2.0) / 12.0, 0.0, 1.0), jumped)
	if _wash:
		var at := _spot(chassis.global_transform * Vector3(0.0, 0.0, spec.stern - 0.3), 0.05)
		var throw := Vector3.UP * (1.0 + 0.22 * pace) + fore * pace * 0.35
		_emit(_wash, at, throw, clampf((pace - 1.5) / 12.0, 0.0, 1.0), jumped)


func _emit(emitter: GPUParticles3D, at: Vector3, throw: Vector3, amount: float, jumped: bool) -> void:
	var process := emitter.process_material as ParticleProcessMaterial
	# Cor de água: `dust` é a poeira do solo do mundo.
	process.color = SPRAY
	process.direction = throw.normalized()
	process.initial_velocity_min = throw.length() * 0.45
	process.initial_velocity_max = throw.length() * 1.15
	emitter.global_position = at
	if jumped:
		emitter.restart()
	emitter.emitting = amount > 0.0
	emitter.amount_ratio = clampf(amount * 1.5, 0.05, 1.0)


func _cloud(amount: int, lifetime: float, size: float) -> GPUParticles3D:
	var emitter := GPUParticles3D.new()
	emitter.top_level = true
	emitter.amount = amount
	emitter.lifetime = lifetime
	emitter.emitting = false
	emitter.visibility_aabb = AABB(Vector3(-30, -5, -30), Vector3(60, 20, 60))
	var process := ParticleProcessMaterial.new()
	process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	process.emission_box_extents = Vector3(0.25, 0.05, 0.25)
	process.spread = 26.0
	process.gravity = Vector3(0, -7.0, 0)
	process.scale_min = 0.25
	process.scale_max = 1.0
	var grow := CurveTexture.new()
	grow.curve = Curve.new()
	grow.curve.add_point(Vector2(0.0, 0.4))
	grow.curve.add_point(Vector2(1.0, 1.0))
	process.scale_curve = grow
	var fade := GradientTexture1D.new()
	fade.gradient = Gradient.new()
	fade.gradient.set_color(0, Color(1, 1, 1, 0.95))
	fade.gradient.set_color(1, Color(1, 1, 1, 0.0))
	fade.gradient.add_point(0.6, Color(1, 1, 1, 0.6))
	process.color_ramp = fade
	emitter.process_material = process
	var quad := QuadMesh.new()
	quad.size = Vector2.ONE * size
	var material := StandardMaterial3D.new()
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	material.vertex_color_use_as_albedo = true
	material.proximity_fade_enabled = true
	material.proximity_fade_distance = 0.08
	material.albedo_texture = _droplets()
	quad.material = material
	emitter.draw_pass_1 = quad
	add_child(emitter)
	return emitter


## Névoa rala com pingos finos: de perto lê-se como água atirada e não como bolas.
func _droplets() -> ImageTexture:
	const SIDE := 96
	var image := Image.create(SIDE, SIDE, false, Image.FORMAT_RGBA8)
	for y in SIDE:
		for x in SIDE:
			var away := Vector2(x, y).distance_to(Vector2.ONE * SIDE / 2.0) * 2.0 / SIDE
			image.set_pixel(x, y, Color(1, 1, 1, 0.28 * pow(maxf(0.0, 1.0 - away), 1.5)))
	var random := RandomNumberGenerator.new()
	random.seed = 31
	for i in 70:
		var centre := Vector2.from_angle(random.randf() * TAU) * sqrt(random.randf()) * SIDE * 0.42 + Vector2.ONE * SIDE / 2.0
		var radius := random.randf_range(0.8, 2.6)
		for y in range(int(centre.y - radius), int(centre.y + radius) + 2):
			for x in range(int(centre.x - radius), int(centre.x + radius) + 2):
				var cover := clampf(radius - Vector2(x, y).distance_to(centre) + 0.5, 0.0, 1.0)
				if cover > image.get_pixel(x, y).a:
					image.set_pixel(x, y, Color(1, 1, 1, cover))
	image.generate_mipmaps()
	return ImageTexture.create_from_image(image)


## Ponto sobre a água desenhada. Sem mundo, ou sobre terra, fica na linha de água do casco.
func _spot(at: Vector3, above: float) -> Vector3:
	var world = get_parent().get("world") if get_parent() else null
	var level := position.y
	if world != null and world.has_method("sea_level"):
		var drawn: float = world.sea_level(Vector2(at.x, at.z))
		if is_finite(drawn):
			level = drawn
	return Vector3(at.x, level + above, at.z)


## A esteira sai do estado: o comprimento da velocidade e a curva da curvatura pedida. Não guarda
## história, por isso um salto na cronologia mostra logo a esteira do sítio novo.
func _draw_wake(state: Dictionary, fore: Vector3, pace: float) -> void:
	_wake_mesh.clear_surfaces()
	var strength := smoothstep(0.7, 6.0 if _wash else 4.0, pace)
	if strength <= 0.0:
		return
	var long := minf(pace * (4.5 if _wash else 5.5), 70.0)
	# Numa volta apertada a esteira não chega a dar a volta sobre si mesma.
	long = minf(long, 3.5 / maxf(absf(state.curve), 0.001))
	var heading := atan2(fore.x, -fore.z)
	# Água dos hélices ou do leme, e os dois braços que saem das amuras.
	_ribbon(heading, state.curve, spec.stern + 0.35, long, 0.0, 0.0, 0.75 if _wash else 0.45, 0.055, strength)
	for side in [-1.0, 1.0]:
		var reach: float = spec.shoulder - spec.stern + long * 0.6
		_ribbon(heading, state.curve, spec.shoulder, reach, side * spec.beam * 0.46, side * 0.30, 0.25, 0.035, strength * 0.55)


## Faixa que recua desde `start` (no eixo do casco) e se afasta `drift` metros por metro.
func _ribbon(heading: float, curve: float, start: float, long: float, offset: float, drift: float, half: float, grow: float, strength: float) -> void:
	const ROWS := 36
	var at := chassis.global_transform * Vector3(0.0, 0.0, start)
	_wake_mesh.surface_begin(Mesh.PRIMITIVE_TRIANGLE_STRIP)
	for k in ROWS + 1:
		var share := float(k) / ROWS
		var back := long * share
		var past := heading - curve * back
		var right := Vector3(cos(past), 0.0, sin(past))
		# `offset` é positivo a bombordo.
		var centre := at - right * (offset + drift * back)
		var width := half + grow * back
		var density := strength * pow(1.0 - share, 1.3) * smoothstep(0.0, 0.06, share + 0.02)
		for edge in [-1.0, 1.0]:
			_wake_mesh.surface_set_color(Color(1, 1, 1, density))
			_wake_mesh.surface_set_uv(Vector2(edge, share))
			_wake_mesh.surface_add_vertex(_spot(centre + right * width * edge, 0.05))
		var step := long / ROWS
		var next := heading - curve * (back + step * 0.5)
		at -= Vector3(sin(next), 0.0, -cos(next)) * step
	_wake_mesh.surface_end()


## Em pausa o estado repete-se; a água fica parada no ar.
func _process(delta: float) -> void:
	_idle += delta
	var rate := 0.0 if _idle > 0.3 else 1.0
	for emitter in _spray:
		emitter.speed_scale = rate
	if _wash:
		_wash.speed_scale = rate


func light(on: bool) -> void:
	for lamp in lamps:
		lamp.visible = on
	for glow in _glows:
		glow.visible = on
	for material in _lenses:
		material.emission_energy_multiplier = 3.0 if on else 1.0


## Um barco não tem pontos de apoio no solo desenhado.
func gaps(_terrain, _state: Dictionary) -> Array[float]:
	return []


func fingerprint() -> String:
	var text := var_to_str(global_transform)
	var parts: Array[Node3D] = []
	parts.append_array(_engines)
	parts.append_array(_fans)
	parts.append_array(_sheets)
	if _rudder:
		parts.append_array([_boom, _jib, _rudder])
	for part in parts:
		text += var_to_str(part.global_transform)
	return text
