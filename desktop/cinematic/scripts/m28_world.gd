extends "res://scripts/m25_world.gd"
## Cena de um mundo do M28. O solo próximo usa a grelha do motor; em volta há duas grelhas exteriores
## lidas de <mundo>.vis.bin. Cada ladrilho escolhe o nível pelo erro de altura visto da câmara.
## O aspeto vem de m28_looks.gd e o detalhe de m28_quality.gd.
##
## Funções públicas: build(terrain), set_light("day"|"low"|"night"), set_dusk(bool), apply(),
## refresh(eye, focus), sea_level(at). `focus` é a posição do veículo: os ladrilhos junto dele ficam no nível
## mais fino. `sea_level(Vector2(x, z))` é a altura da água desenhada, ou -INF em terra.

const Looks := preload("res://scripts/m28_looks.gd")
const Quality := preload("res://scripts/m28_quality.gd")
const STONES := "res://assets/m28/rocks.glb"
const LAUNCH := "res://assets/m28/world/launch.glb"
const SCRUB := "res://assets/m28/world/scrub.glb"
const ISLES := "res://assets/m28/world/ilhas.glb"
## Ondulação do arquipélago: [amplitude, número de onda, frequência, desvio em radianos ao rumo do vento].
## São os números de m28_water.gdshader; a soma das amplitudes é de 0,108 m.
const SWELL := [[0.058, 0.21, 1.43, 0.0], [0.034, 0.37, 1.90, 0.61], [0.016, 0.53, 2.28, -0.87]]
## Meia largura densa da malha do mar, que acompanha a câmara, e passo dos vértices.
const SEA_NEAR := 300.0
const SEA_STEP := 3.0
static var CACHE: String = preload("res://scripts/m28_places.gd").cache()
## Distância mínima de cada nível simplificado, em metros, e erro tolerado por metro de distância.
const FLOOR: Array[float] = [14.0, 34.0, 80.0]
const TOLERANCE := 0.0032
const BLOCK := 32.0
const LIGHTS := {"day": ["light", "sky", "ambient", 0], "low": ["low", "dusk", "ambient_low", 1], "night": ["night", "dark", "ambient_night", 2]}

var look := {}
var low := false
var light_state := "day"
var _tiles: Array[Dictionary] = []
var _patches := {}
var _batches: Array[Dictionary] = []
var _eye := Vector3.INF
var _focus := Vector3.INF
var _bias := 1.0
var _fog := 0.0
var _level := 0.0
var _noise: Texture2D
var _seabed: Texture2D
var _scrub := PackedByteArray()
var _pebble := ShaderMaterial.new()
var _lamps: Array[Light3D] = []
var _glass: Array[BaseMaterial3D] = []
## Canais da serra na grelha do motor e alturas da grelha do meio.
var _variant: Shader
var _features := PackedByteArray()
var _mid := PackedFloat32Array()
var _mid_side := 0
var _mid_step := 1.0
## Arquipélago: mar em volta, alturas finas, pedras digitalizadas, balizas e o facho do farol.
var _sea_item: MeshInstance3D
var _sea_material: ShaderMaterial
var _bed_map: Texture2D
var _sea_clock := 0.0
var _boulders: Array = []
var _buoys: Array[Node3D] = []
var _beam: Node3D


func build(source) -> void:
	terrain = source
	look = Looks.of(terrain.meta.name)
	_level = terrain.height(0.0, 0.0)
	_atmosphere()
	_sky.shader = preload("res://shaders/m28_sky.gdshader")
	environment.fog_enabled = look.fog[0] > 0.0
	environment.fog_aerial_perspective = 0.75
	environment.fog_sky_affect = 0.0
	_noise = _noise_texture()
	_ground()
	_rocks()
	if terrain.meta.has("launch"):
		_sea()
		_structures()
		_vegetation()
	if terrain.meta.has("pads"):
		_huts()
	if look.has("sea"):
		_open_sea()
		_village()
		_shores()
		_island_scrub()
	if look.has("alpine"):
		_forest()
		if not look.has("sea"):
			_meadow()
	if look.has("arches"):
		_arches()
	set_light("day")
	apply()


## Três estados de luz. A noite deixa ver o relevo ao luar e dá utilidade aos faróis.
func set_light(state: String) -> void:
	if not LIGHTS.has(state):
		return
	light_state = state
	low = state == "low"
	var keys: Array = LIGHTS[state]
	var night := state == "night"
	var light: Array = look[keys[0]]
	sun.rotation_degrees = Vector3(light[0], light[1], 0.0)
	sun.light_color = Color(light[2] as String)
	sun.light_energy = light[3]
	var tones: Array = look[keys[1]]
	for i in 3:
		_sky.set_shader_parameter(["zenith", "horizon", "sun_haze"][i], Color(tones[i] as String))
	var haze: bool = look.has("haze")
	var planet: int = look.get("planet", 0)
	var moon: float = 0.0 if planet > 0 else (1.6 if look.has("veil") and look.veil > 0.0 else 0.0)
	_sky.set_shader_parameter("veil", look.veil * (0.35 if night else 1.0))
	_sky.set_shader_parameter("cumulus", look.get("cumulus", 0.0) * (0.55 if night else 1.0))
	_sky.set_shader_parameter("stars", 0.0 if haze else (1.0 if night else look.get("stars", 0.0)))
	_sky.set_shader_parameter("haze", 0.8 if haze else 0.0)
	_sky.set_shader_parameter("disc", 0.0 if haze else (moon if night else 9.0))
	_sky.set_shader_parameter("disc_tone", Color("dfe8ff") if night else Color(1.0, 0.98, 0.94))
	_sky.set_shader_parameter("planet", planet)
	if planet > 0:
		var day: Array = look.light
		_sky.set_shader_parameter("planet_at", Looks.EARTH if planet == 1 else Looks.JUPITER)
		_sky.set_shader_parameter("planet_radius", 0.030 if planet == 1 else 0.105)
		_sky.set_shader_parameter("planet_light", Basis.from_euler(Vector3(deg_to_rad(day[0]), deg_to_rad(day[1]), 0.0)).z)
	var ambient: Array = look[keys[2]]
	environment.ambient_light_color = Color(ambient[0] as String)
	environment.ambient_light_energy = ambient[1]
	environment.tonemap_exposure = 1.3 if night else 1.12
	environment.fog_light_color = Color(tones[1] as String)
	environment.fog_sun_scatter = 0.0 if night else 0.30
	_fog = look.fog[keys[3]]
	_eye = Vector3.INF
	for lamp in _lamps:
		lamp.visible = night
	for material in _glass:
		material.emission_energy_multiplier = 3.5 if night else 0.0
	if _beam:
		_beam.visible = night
	environment.fog_density = _fog


func set_dusk(on: bool) -> void:
	set_light("low" if on else "day")


## Aplica o perfil gráfico sem reconstruir a cena.
func apply() -> void:
	var p: Dictionary = Quality.current()
	_bias = p.lod
	_eye = Vector3.INF
	sun.directional_shadow_max_distance = p.reach
	sun.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_4_SPLITS if p.splits == 4 else DirectionalLight3D.SHADOW_PARALLEL_2_SPLITS
	sun.directional_shadow_split_1 = 0.055 if p.splits == 4 else 0.2
	# Com o enviesamento herdado (0,04 e 1,2), o solo ao sol ganha riscas e pontos de autossombra.
	# Com 0,1 de enviesamento, os pés finos já perdem a sombra de contacto.
	sun.shadow_bias = 0.06
	sun.shadow_normal_bias = 2.0
	environment.ssao_enabled = p.ssao > 0
	environment.glow_enabled = p.glow
	_pebble.set_shader_parameter("fade_start", 30.0 * p.lod)
	_pebble.set_shader_parameter("fade_end", 44.0 * p.lod)
	for batch in _batches:
		var near: float = batch.near * p.lod
		var far: float = batch.far * p.lod
		batch.node.visibility_range_begin = near
		batch.node.visibility_range_end = far if batch.far < 9000.0 else 0.0
		var share: float = maxf(p.detail, batch.least)
		batch.node.multimesh.visible_instance_count = -1 if batch.solid else maxi(1, int(batch.node.multimesh.instance_count * share))


## Escolhe o nível de cada ladrilho. Só recalcula quando a câmara ou o veículo se afastam dois metros.
func refresh(eye: Vector3, focus := Vector3.INF) -> void:
	if eye.distance_squared_to(_eye) < 4.0 and (focus == _focus or focus.distance_squared_to(_focus) < 4.0):
		return
	_eye = eye
	_focus = focus
	if _sea_item:
		# Passos inteiros da malha, para os vértices não deslizarem sobre as ondas.
		_sea_item.position = Vector3(snappedf(eye.x, SEA_STEP), 0.0, snappedf(eye.z, SEA_STEP))
	# Em altitude a neblina rareia, para o solo não desaparecer visto de cima.
	environment.fog_density = _fog / (1.0 + maxf(0.0, eye.y - _level) / (110.0 if look.has("haze") else 260.0))
	var shadows: float = sun.directional_shadow_max_distance
	for tile in _tiles:
		var away := Vector3(eye.x - clampf(eye.x, tile.low.x, tile.high.x), eye.y - clampf(eye.y, tile.low.y, tile.high.y),
			eye.z - clampf(eye.z, tile.low.z, tile.high.z)).length()
		var gap: float = away / _bias
		var level := 3
		while level > 0 and (gap < FLOOR[level - 1] or tile.errors[level - 1] > gap * TOLERANCE):
			level -= 1
		if level > 0 and focus.is_finite() and Vector2(focus.x - clampf(focus.x, tile.low.x, tile.high.x),
				focus.z - clampf(focus.z, tile.low.z, tile.high.z)).length_squared() < 196.0:
			level = 0
		if level != tile.level:
			tile.level = level
			tile.node.mesh = tile.meshes[level]
		if tile.inner:
			var cast: int = GeometryInstance3D.SHADOW_CASTING_SETTING_ON if level < 3 or away < shadows else GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			if tile.node.cast_shadow != cast:
				tile.node.cast_shadow = cast


# --- Terreno ---

## Cabeçalho e blocos de <mundo>.vis.bin. Vazio quando falta ou está danificado.
func _scene_data() -> Dictionary:
	var data := FileAccess.get_file_as_bytes("res://terrain/m28/%s.vis.bin" % terrain.meta.name)
	if data.size() < 8 or data.slice(0, 4).get_string_from_ascii() != "VVV1":
		return {}
	var first := 8 + data.decode_u32(4)
	var parsed = JSON.parse_string(data.slice(8, first).get_string_from_utf8())
	if not parsed is Dictionary:
		return {}
	parsed["data"] = data
	parsed["first"] = first
	return parsed


func _block(scene: Dictionary, entry: Array) -> PackedByteArray:
	var from: int = scene.first + int(entry[0])
	return scene.data.slice(from, from + int(entry[1])).decompress(int(entry[2]), FileAccess.COMPRESSION_DEFLATE)


func _floats(bytes: PackedByteArray, from: int, count: int, unit: float) -> PackedFloat32Array:
	var out := PackedFloat32Array()
	out.resize(count)
	for k in count:
		out[k] = bytes.decode_s16(from + 2 * k) * unit
	return out


## Textura quadrada de um byte por amostra, com mapas mip.
func _bytes(data: PackedByteArray) -> Texture2D:
	var side := int(sqrt(data.size()))
	var image := Image.create_from_data(side, side, false, Image.FORMAT_R8, data)
	image.generate_mipmaps()
	return ImageTexture.create_from_image(image)


## Alturas e normais de uma grelha. As normais saem das mesmas alturas, por diferenças.
func _relief(heights: PackedFloat32Array, side: int, step: float) -> Array:
	var image := Image.create_from_data(side, side, false, Image.FORMAT_RF, heights.to_byte_array())
	var normals := image.duplicate() as Image
	normals.bump_map_to_normal_map(1.0 / step)
	normals.generate_mipmaps()
	image.generate_mipmaps()
	return [ImageTexture.create_from_image(image), ImageTexture.create_from_image(normals)]


func _noise_texture() -> Texture2D:
	var planes: Array[PackedByteArray] = []
	for i in 4:
		var source := FastNoiseLite.new()
		source.seed = 2710 + i
		source.noise_type = FastNoiseLite.TYPE_SIMPLEX_SMOOTH
		source.frequency = 1.0 / 16.0
		source.fractal_octaves = 3
		var image := source.get_seamless_image(256, 256)
		image.convert(Image.FORMAT_L8)
		planes.append(image.get_data())
	var mixed := PackedByteArray()
	mixed.resize(256 * 256 * 4)
	for k in 256 * 256:
		for i in 4:
			mixed[4 * k + i] = planes[i][k]
	var out := Image.create_from_data(256, 256, false, Image.FORMAT_RGBA8, mixed)
	out.generate_mipmaps()
	return ImageTexture.create_from_image(out)


## Sombra de contacto das pedras e das estruturas, em meio metro por amostra.
func _contact() -> Texture2D:
	var spacing := 0.5 if terrain.half < 300.0 else 1.0
	var side := int(2.0 * terrain.half / spacing) + 1
	var data := PackedByteArray()
	data.resize(side * side)
	data.fill(255)
	for stone in terrain.stones:
		if stone.kind == 105:
			continue
		var reach: float = 1.55 * stone.radius + spacing
		var centre := Vector2(stone.position.x + terrain.half, terrain.half - stone.position.z) / spacing
		var span := int(reach / spacing) + 1
		for j in range(maxi(0, int(centre.y) - span), mini(side, int(centre.y) + span + 2)):
			for i in range(maxi(0, int(centre.x) - span), mini(side, int(centre.x) + span + 2)):
				var d := Vector2(i, j).distance_to(centre) * spacing
				var t := smoothstep(0.55 * stone.radius, reach, d)
				data[j * side + i] = mini(data[j * side + i], int(255.0 * lerpf(0.50, 1.0, t)))
	return _bytes(data)


func _ground() -> void:
	var scene := _scene_data()
	if scene.is_empty():
		push_error("Falta a imagem do terreno: %s.vis.bin" % terrain.meta.name)
		return
	var inner: Dictionary = scene.layers[0]
	if inner.has("f"):
		_features = _block(scene, inner.f)
	if look.has("coast"):
		_scrub = _block(scene, inner.m)
	var fine := _floats(terrain.data, terrain._first, terrain.size * terrain.size, terrain.meta.unit_um / 1e6)
	var maps := _relief(fine, terrain.size, terrain.step)
	_bed_map = maps[0]
	var sands: Image = terrain.sand_image()
	sands.generate_mipmaps()
	var material := _layer_material(maps, ImageTexture.create_from_image(sands), _bytes(_block(scene, inner.m)),
		terrain.size, terrain.step, terrain.half)
	material.set_shader_parameter("contact_map", _contact())
	material.set_shader_parameter("contact_share", 1.0)
	if inner.has("f"):
		_alpine(material, _features)
	_layer(material, terrain.size, terrain.step, terrain.half, int(inner.tile), 0.0, inner.errors, fine, true)
	var hole: float = terrain.half
	for i in range(1, scene.layers.size()):
		var layer: Dictionary = scene.layers[i]
		var side := int(layer.size)
		var step: float = layer.step_mm / 1000.0
		var span := (side - 1) / 2.0 * step
		var heights := _floats(_block(scene, layer.h), 0, side * side, scene.unit_um / 1e6)
		var relief := _relief(heights, side, step)
		if i == 1:
			_seabed = relief[0]
			_mid = heights
			_mid_side = side
			_mid_step = step
		var outer := _layer_material(relief, _bytes(_block(scene, layer.s)), _bytes(_block(scene, layer.m)), side, step, span)
		if layer.has("f"):
			_alpine(outer, _block(scene, layer.f))
		_layer(outer, side, step, span, int(layer.tile), hole, layer.errors, heights, false)
		hole = span


## Ladrilhos de uma grelha, sem os que ficam cobertos pela grelha anterior.
func _layer(material: ShaderMaterial, side: int, step: float, span: float, cells: int, hole: float, errors: Array,
		heights: PackedFloat32Array, inner: bool) -> void:
	var key := "%d-%d" % [cells, int(step * 1000.0)]
	if not _patches.has(key):
		var levels: Array[ArrayMesh] = []
		for stride in [1, 2, 4, 8]:
			levels.append(_patch(cells, step, stride))
		_patches[key] = levels
	var count := (side - 1) / cells
	var length := cells * step
	var every := maxi(1, cells / 16)
	for row in count:
		for column in count:
			var west := column * length - span
			var south := span - row * length
			if hole > 0.0 and west >= -hole - 0.01 and west + length <= hole + 0.01 and south <= hole + 0.01 and south - length >= -hole - 0.01:
				continue
			# No arquipélago o fundo está sob um mar opaco: os ladrilhos todos submersos não se desenham.
			if look.has("sea") and _highest(heights, side, column * cells, row * cells, cells) < -1.5:
				continue
			var error: Array = errors[row * count + column]
			var bottom := 1e9
			var top := -1e9
			for j in range(0, cells + 1, every):
				for i in range(0, cells + 1, every):
					var h := heights[(row * cells + j) * side + column * cells + i]
					bottom = minf(bottom, h)
					top = maxf(top, h)
			# A saia cobre o maior desvio deste ladrilho e dos vizinhos.
			var drop := 0.0
			for offset in [Vector2i.ZERO, Vector2i(1, 0), Vector2i(-1, 0), Vector2i(0, 1), Vector2i(0, -1)]:
				var other := Vector2i(column, row) + offset as Vector2i
				if other.x >= 0 and other.y >= 0 and other.x < count and other.y < count:
					drop = maxf(drop, errors[other.y * count + other.x][3] / 100.0)
			drop += 0.3 + 0.6 * step
			var item := MeshInstance3D.new()
			item.material_override = material
			item.position = Vector3(west, 0.0, south)
			item.custom_aabb = AABB(Vector3(0, bottom - drop - 1.0, -length), Vector3(length, top - bottom + drop + 3.0, length))
			item.set_instance_shader_parameter("drop", drop)
			item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			add_child(item)
			_tiles.append({"node": item, "level": -1, "inner": inner, "meshes": _patches[key],
				"errors": [error[0] / 100.0, error[1] / 100.0, error[2] / 100.0],
				"low": item.position + Vector3(0, bottom, -length), "high": item.position + Vector3(length, top, 0)})


func _highest(heights: PackedFloat32Array, side: int, column: int, row: int, cells: int) -> float:
	var top := -1e9
	for j in range(row, row + cells + 1):
		for i in range(column, column + cells + 1):
			top = maxf(top, heights[j * side + i])
	return top


func _layer_material(maps: Array, sands: Texture2D, mask: Texture2D, side: int, step: float, span: float) -> ShaderMaterial:
	var material := ShaderMaterial.new()
	material.shader = preload("res://shaders/m28_ground.gdshader")
	# Os ramos das falésias e da serra só se compilam nos mundos que os usam.
	var defines := ""
	for entry in [["cliffs", "CLIFFS"], ["alpine", "ALPINE"]]:
		if look.has(entry[0]):
			defines += "\n#define " + entry[1]
	if not defines.is_empty():
		if _variant == null:
			_variant = Shader.new()
			_variant.code = material.shader.code.replace("render_mode diffuse_burley;", "render_mode diffuse_burley;" + defines)
		material.shader = _variant
	var tones := {"crust_low": look.crust[0], "crust_high": look.crust[1], "sand_low": look.sand[0], "sand_high": look.sand[1],
		"strata_low": look.strata[0], "strata_middle": look.strata[1], "strata_high": look.strata[2],
		"moss": look.get("moss", "000000"), "patch_tone": look.patch[0]}
	for tone in tones:
		material.set_shader_parameter(tone, Color(tones[tone] as String))
	var fields := {"SIZE": side, "STEP": step, "SPAN": span, "HALF": terrain.half, "patch_share": look.patch[1],
		"moss_share": 1.0 if look.has("moss") and not look.has("coast") else 0.0, "snow_line": look.get("snow", 100000.0),
		"bare": 1.0 if look.has("bare") else 0.0, "bedding": look.bedding, "ripples": look.get("ripples", 1.0),
		"ice": look.get("ice", 0.0), "coast": look.get("coast", 0.0), "mottle": look.get("mottle", 0.0),
		"heights": maps[0], "normals": maps[1], "sand_map": sands, "mask_map": mask, "noise_map": _noise}
	for field in fields:
		material.set_shader_parameter(field, fields[field])
	if terrain.meta.has("launch"):
		_pave(material)
	elif look.has("coast"):
		# Sem betão: as plataformas do sombreador vão para longe, ou pintavam um ponto na origem.
		var away := Vector4(1e6, 1e6, 0.0, 0.0)
		material.set_shader_parameter("pads", PackedVector4Array([away, away]))
		material.set_shader_parameter("apron", away)
	for entry in [["crust", "Ground079L"], ["sand", "Ground093A"]]:
		for slot in [["color", "albedo"], ["normal", "normal_gl"], ["rough", "roughness"]]:
			material.set_shader_parameter(entry[0] + "_" + slot[0], _texture(GROUND + "%s/%s_%s.jpg" % [entry[1], entry[1], slot[1]]))
	return material


## Plataformas, placa e estradas do cabeçalho, em coordenadas da cena.
func _pave(material: ShaderMaterial) -> void:
	var launch: Dictionary = terrain.meta.launch
	var pads := PackedVector4Array()
	for pad in launch.pads:
		pads.append(Vector4(pad[0], -pad[1], pad[2], pad[2]))
	var roads := PackedVector4Array()
	for road in launch.roads:
		for i in road.size() - 1:
			roads.append(Vector4(road[i][0], -road[i][1], road[i + 1][0], -road[i + 1][1]))
	material.set_shader_parameter("pads", pads)
	material.set_shader_parameter("roads", roads)
	material.set_shader_parameter("road_count", roads.size())
	var yard: Array = launch.apron
	material.set_shader_parameter("apron", Vector4(yard[0], -yard[1], yard[2], yard[3]))


## Distância ao betão ou ao asfalto, para não pôr cascalho nem matos em cima.
func _paved(x: float, z: float) -> float:
	if not terrain.meta.has("launch"):
		return 1e9
	var p := Vector2(x, -z)
	var launch: Dictionary = terrain.meta.launch
	var nearest := 1e9
	for box in [[launch.pads[0][0], launch.pads[0][1], launch.pads[0][2], launch.pads[0][2]],
			[launch.pads[1][0], launch.pads[1][1], launch.pads[1][2], launch.pads[1][2]], launch.apron]:
		nearest = minf(nearest, Vector2(maxf(0.0, absf(p.x - box[0]) - box[2]), maxf(0.0, absf(p.y - box[1]) - box[3])).length())
	for road in launch.roads:
		for i in road.size() - 1:
			var a := Vector2(road[i][0], road[i][1])
			var b := Vector2(road[i + 1][0], road[i + 1][1])
			nearest = minf(nearest, maxf(0.0, p.distance_to(Geometry2D.get_closest_point_to_segment(p, a, b)) - 3.2))
	return nearest


## As digitalizações de 4096 pixéis passam uma vez para 2048 pixéis comprimidos, com mapas mip.
## A cache só guarda pixéis e o lançador inclui-a no perfil.
func _texture(path: String) -> Texture2D:
	if _textures.has(path):
		return _textures[path]
	var normal := path.contains("normal")
	var saved := CACHE + path.get_file().get_basename() + "-" + FileAccess.get_sha256(path).left(12) + ".bin"
	var image := _cached(saved)
	if image == null:
		image = Image.load_from_file(path)
		image.resize(SIDE, SIDE, Image.INTERPOLATE_LANCZOS)
		image.generate_mipmaps(normal)
		image.compress(Image.COMPRESS_S3TC, Image.COMPRESS_SOURCE_NORMAL if normal else Image.COMPRESS_SOURCE_GENERIC)
		DirAccess.make_dir_recursive_absolute(CACHE)
		# O nome final só aparece com o ficheiro completo.
		var part := saved + ".%d" % OS.get_process_id()
		var file := FileAccess.open(part, FileAccess.WRITE)
		if file:
			file.store_32(image.get_format())
			file.store_buffer(image.get_data())
			file.flush()
			var written := file.get_error() == OK
			file.close()
			if written:
				DirAccess.rename_absolute(part, saved)
	_textures[path] = ImageTexture.create_from_image(image)
	return _textures[path]

const SIDE := 2048
const FORMATS := [Image.FORMAT_DXT1, Image.FORMAT_DXT5, Image.FORMAT_RGTC_R, Image.FORMAT_RGTC_RG]


func _cached(path: String) -> Image:
	var bytes := FileAccess.get_file_as_bytes(path) if FileAccess.file_exists(path) else PackedByteArray()
	if bytes.size() < 4 or bytes.decode_u32(0) not in FORMATS:
		return null
	var format := bytes.decode_u32(0) as Image.Format
	if bytes.size() != 4 + Image.create_empty(SIDE, SIDE, true, format).get_data_size():
		return null
	return Image.create_from_data(SIDE, SIDE, true, format, bytes.slice(4))


## Ladrilho com a diagonal da interpolação do motor e uma saia em volta (UV.x = 1).
func _patch(cells: int, step: float, stride: int) -> ArrayMesh:
	var n := cells / stride
	var gap := step * stride
	var width := n + 1
	var vertices := PackedVector3Array()
	var uvs := PackedVector2Array()
	var indices := PackedInt32Array()
	for j in width:
		for i in width:
			vertices.append(Vector3(i * gap, 0.0, -j * gap))
			uvs.append(Vector2.ZERO)
	for j in n:
		for i in n:
			var a := j * width + i
			indices.append_array([a, a + width, a + 1, a + 1, a + width, a + width + 1])
	var edge := PackedInt32Array()
	for i in n:
		edge.append(i)
	for j in n:
		edge.append(j * width + n)
	for i in n:
		edge.append(n * width + n - i)
	for j in n:
		edge.append((n - j) * width)
	var first := vertices.size()
	for at in edge:
		vertices.append(vertices[at])
		uvs.append(Vector2(1.0, 0.0))
	for k in edge.size():
		var next := (k + 1) % edge.size()
		indices.append_array([edge[k], edge[next], first + k, edge[next], first + next, first + k])
	var normals := PackedVector3Array()
	normals.resize(vertices.size())
	normals.fill(Vector3.UP)
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = vertices
	arrays[Mesh.ARRAY_NORMAL] = normals
	arrays[Mesh.ARRAY_TEX_UV] = uvs
	arrays[Mesh.ARRAY_INDEX] = indices
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return mesh


# --- Pedras e cascalho ---

func _model(path: String) -> Node:
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	return doc.generate_scene(state) if doc.append_from_file(path, state) == OK else null


func _rocks() -> void:
	var scene := _model(STONES)
	if scene == null:
		return
	var tint: Color = Color(look.strata[1] as String).lerp(Color(look.crust[1] as String), 0.5)
	if look.has("sea"):
		# Basalto: escuro, sem o verde da crosta.
		tint = Color(look.strata[1] as String)
	var icy := look.has("ice")
	var meshes := []
	var seen := {}
	for kind in 4:
		var levels: Array[Mesh] = []
		for level in 3:
			var item := scene.find_child("rock%d_%d" % [kind, level], true, false) as MeshInstance3D
			var material := item.mesh.surface_get_material(0) as BaseMaterial3D
			if material and not seen.has(material):
				seen[material] = true
				_mip(material, 0.0 if look.has("bare") else 0.18)
				material.metallic = 0.0
				if icy:
					# Blocos de gelo: só o relevo da digitalização, com brilho e um rebordo azulado.
					material.albedo_texture = null
					material.roughness_texture = null
					material.albedo_color = Color(0.58, 0.72, 0.84)
					material.roughness = 0.22
					material.metallic_specular = 0.6
					material.rim_enabled = true
					material.rim = 0.35
					material.rim_tint = 0.7
					material.emission_enabled = true
					material.emission = Color(0.03, 0.09, 0.15)
					material.emission_energy_multiplier = 0.25
				else:
					# A digitalização dá o detalhe e o mundo dá o tom.
					# Na costa as pedras são claras, roladas pelo mar.
					var lift := 2.7 if look.has("coast") else 1.8
					material.albedo_color = Color(tint.r * lift, tint.g * lift, tint.b * lift)
					material.metallic_specular = 0.25
			levels.append(item.mesh)
		meshes.append(levels)
	scene.free()
	_boulders = meshes
	var groups := {}
	for stone in terrain.stones:
		# A partir de 100 são colisores invisíveis das estruturas.
		if stone.kind >= 100:
			continue
		var kind: int = stone.kind % 2
		var box: AABB = meshes[kind][0].get_aabb()
		# A maior dimensão horizontal coincide com o diâmetro usado na colisão.
		var scale_: float = 2.0 * stone.radius / maxf(box.size.x, box.size.z)
		# Numa beira, a pedra assenta na altura média da base, para não ficar suspensa.
		var around := 0.0
		for i in 4:
			var spot: Vector3 = stone.position + Vector3(cos(i * PI / 2.0), 0.0, sin(i * PI / 2.0)) * stone.radius * 0.7
			around += terrain.height(spot.x, spot.z) / 4.0
		var p: Vector3 = stone.position
		p.y = minf(p.y, around) - (0.16 * box.size.y + box.position.y) * scale_
		groups.get_or_add(kind, []).append(Transform3D(Basis(Vector3.UP, stone.yaw).scaled(Vector3.ONE * scale_), p))
	for kind in groups:
		_batch(meshes[kind], groups[kind], [0.0, 26.0, 85.0, 9999.0], true)
	# Cascalho decorativo, abaixo de 12 cm. O motor ignora-o.
	var small := {}
	for i in 2600:
		var angle := i * 2.39996323
		var spread: float = sqrt((i + 0.5) / 2600.0) * minf(terrain.half, 192.0) * 1.35
		var x := cos(angle) * spread
		var z := sin(angle) * spread
		if maxf(absf(x), absf(z)) > terrain.half - 4.0 or _bare_spot(x, z):
			continue
		var size := 0.05 + 0.07 * pow(fposmod(i * 0.618034, 1.0), 2.0)
		var kind := 1 + i % 3
		var box: AABB = meshes[kind][0].get_aabb()
		var scale_ := size / box.size.y
		var basis_ := Basis(Quaternion(Vector3.UP, terrain.normal(x, z))) * Basis(Vector3.UP, angle * 3.0).scaled(Vector3.ONE * scale_)
		small.get_or_add(kind, []).append(Transform3D(basis_, Vector3(x, terrain.height(x, z) - (size * 0.25 + box.position.y * scale_), z)))
	for kind in small:
		_batch([meshes[kind][1], meshes[kind][2]], small[kind], [0.0, 14.0, 60.0], false)
	_pebbles()


func _bare_spot(x: float, z: float) -> bool:
	if _wet(x, z) < 1.5:
		return true
	return terrain.meta.has("launch") and (_paved(x, z) < 1.0 or terrain.height(x, z) < 0.7)


func _mip(material: BaseMaterial3D, saturation: float) -> void:
	material.texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS_ANISOTROPIC
	for slot in [BaseMaterial3D.TEXTURE_ALBEDO, BaseMaterial3D.TEXTURE_NORMAL, BaseMaterial3D.TEXTURE_ROUGHNESS]:
		var texture := material.get_texture(slot)
		if texture:
			var image := texture.get_image()
			if slot == BaseMaterial3D.TEXTURE_ALBEDO:
				if image.is_compressed():
					image.decompress()
				image.adjust_bcs(1.0, 1.0, saturation)
			image.generate_mipmaps(slot == BaseMaterial3D.TEXTURE_NORMAL)
			material.set_texture(slot, ImageTexture.create_from_image(image))


func _pebbles() -> void:
	var shape := SphereMesh.new()
	shape.radius = 0.5
	shape.height = 1.0
	shape.radial_segments = 6
	shape.rings = 3
	_pebble.shader = preload("res://shaders/m28_world_pebble.gdshader")
	_pebble.set_shader_parameter("gloss", 0.14 if look.has("ice") else 0.03)
	shape.material = _pebble
	var places := []
	var reach := minf(terrain.half, 192.0) - 5.0
	for i in 34000:
		var cluster := float(i / 26)
		var angle := i * 2.39996
		var ring := 0.13 * (i % 26)
		var x := reach * sin(cluster * 2.815) + cos(angle) * ring
		var z := reach * cos(cluster * 1.178) + sin(angle) * ring
		if terrain.sand(x, z) > 0.72 or _bare_spot(x, z):
			continue
		var size := 0.02 + 0.085 * pow(0.5 + 0.5 * cos(i * 71.74), 4.0)
		var form := Basis(Vector3.UP, angle) * Basis(Vector3.RIGHT, 0.4 * sin(angle * 3.0)) * Basis.from_scale(
			Vector3(size, size * (0.42 + 0.2 * sin(i * 3.1)), size * (0.62 + 0.25 * sin(angle))))
		places.append(Transform3D(form, Vector3(x, terrain.height(x, z) + size * 0.08, z)))
	var dark := Color(look.strata[0] as String).darkened(0.2)
	var bright := Color(look.crust[1] as String)
	if look.has("ice"):
		dark = Color(look.crust[0] as String)
	_batch([shape], places, [0.0, 62.0], false, func(i): return dark.lerp(bright, 0.5 + 0.49 * sin(i * 31.7)))


# --- Base costeira ---

## Mar a sul, até ao horizonte. A malha é densa junto à costa e larga ao longe.
func _sea() -> void:
	var across := PackedFloat32Array([-7000, -3500, -1800, -1000, -620])
	for i in 161:
		across.append(-400.0 + i * 5.0)
	across.append_array(PackedFloat32Array([620, 1000, 1800, 3500, 7000]))
	var out := PackedFloat32Array()
	for i in 52:
		out.append(136.0 + i * 3.0)
	for i in 24:
		out.append(296.0 + i * 9.0)
	out.append_array(PackedFloat32Array([560, 700, 920, 1300, 2000, 3500, 7000]))
	var vertices := PackedVector3Array()
	var indices := PackedInt32Array()
	for z in out:
		for x in across:
			var at := Vector2(x, z).limit_length(7000.0)
			vertices.append(Vector3(at.x, 0.0, at.y))
	var width := across.size()
	for j in out.size() - 1:
		for i in width - 1:
			var a := j * width + i
			indices.append_array([a, a + 1, a + width, a + 1, a + width + 1, a + width])
	var material := ShaderMaterial.new()
	material.shader = preload("res://shaders/m28_water.gdshader")
	material.set_shader_parameter("seabed", _seabed)
	material.set_shader_parameter("noise_map", _noise)
	var item := MeshInstance3D.new()
	item.mesh = _mesh(vertices, PackedVector3Array(), indices)
	item.material_override = material
	item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	item.custom_aabb = AABB(Vector3(-7000, -1, 136), Vector3(14000, 2, 6900))
	add_child(item)


## Hangar, depósitos, torre e mastros, nas posições dos colisores do cabeçalho.
func _structures() -> void:
	var source := _model(LAUNCH)
	if source == null:
		return
	var launch: Dictionary = terrain.meta.launch
	var places := [["hangar", launch.hangar, 0.0], ["tank", launch.tank, 0.0], ["tower", launch.tower, 0.0]]
	for spot in launch.spheres:
		places.append(["sphere", spot, 0.0])
	for spot in launch.masts:
		var pad: Array = launch.pads[0] if spot[0] > 0.0 else launch.pads[1]
		places.append(["mast", spot, atan2(pad[0] - spot[0], -(pad[1] - spot[1]))])
	for entry in places:
		var model := source.find_child(entry[0], true, false) as Node3D
		if model == null:
			continue
		var item := model.duplicate() as Node3D
		item.position = Vector3(entry[1][0], terrain.height(entry[1][0], -entry[1][1]) - 0.05, -entry[1][1])
		item.rotation.y = entry[2]
		add_child(item)
		if entry[0] == "mast":
			var lamp := OmniLight3D.new()
			lamp.position = item.position + Vector3(0, 19.0, 0) + Vector3(sin(entry[2]), 0, cos(entry[2])) * 3.0
			lamp.omni_range = 46.0
			lamp.omni_attenuation = 0.7
			lamp.light_energy = 9.0
			lamp.light_color = Color("ffdfae")
			lamp.visible = false
			add_child(lamp)
			_lamps.append(lamp)
	for item in source.find_children("*", "MeshInstance3D", true, false):
		for i in item.mesh.get_surface_count():
			var material := item.mesh.surface_get_material(i) as BaseMaterial3D
			if material and material.resource_name.begins_with("lamp") and material not in _glass:
				material.emission_enabled = true
				material.emission = Color("ffd9a0")
				material.emission_energy_multiplier = 0.0
				_glass.append(material)
	source.free()


## Mato pintado no chão da costa, entre 0 e 1. A máscara tem o dobro do passo do terreno.
func _scrub_at(x: float, z: float) -> float:
	var side: int = (int(terrain.size) - 1) / 2 + 1
	var i := clampi(roundi((x + terrain.half) / (2.0 * terrain.step)), 0, side - 1)
	var j := clampi(roundi((terrain.half - z) / (2.0 * terrain.step)), 0, side - 1)
	return _scrub[j * side + i] / 255.0 if _scrub.size() == side * side else 0.0


## Matos e tufos baixos fora do betão e acima da praia. Não têm colisão.
func _vegetation() -> void:
	var source := _model(SCRUB)
	if source == null:
		return
	var meshes := {}
	for item in source.find_children("*", "MeshInstance3D", true, false):
		meshes[String(item.name)] = item.mesh
		for i in item.mesh.get_surface_count():
			var material := item.mesh.surface_get_material(i) as BaseMaterial3D
			if material:
				material.cull_mode = BaseMaterial3D.CULL_DISABLED
				material.roughness = 0.95
				material.metallic_specular = 0.15
	source.free()
	var bushes := {}
	var tufts := []
	for i in 26000:
		var angle := i * 2.39996323
		var spread: float = sqrt((i + 0.5) / 26000.0) * 250.0
		var x := cos(angle) * spread + 2.1 * sin(i * 7.3)
		var z := sin(angle) * spread + 2.1 * cos(i * 5.9)
		if maxf(absf(x), absf(z)) > terrain.half - 3.0 or _paved(x, z) < 3.0 or terrain.height(x, z) < 1.4:
			continue
		# Os matos juntam-se nas manchas que o chão pinta; fora delas há só tufos dispersos.
		var cover := _scrub_at(x, z)
		var sandy: float = terrain.sand(x, z)
		# Fora do mato há erva de duna na areia solta e tufos raros no resto.
		if cover < 0.3 and i % (9 if sandy > 0.6 else 37) != 0:
			continue
		var turn := Basis(Vector3.UP, angle * 3.7)
		var p := Vector3(x, terrain.height(x, z) - 0.04, z)
		if i % 4 == 0 and cover > 0.45 and sandy < 0.6:
			var kind := "bush%d" % (i % 3)
			bushes.get_or_add(kind, []).append(Transform3D(turn.scaled(Vector3.ONE * (0.55 + 0.75 * fposmod(i * 0.618, 1.0))), p))
		else:
			tufts.append(Transform3D(turn.scaled(Vector3.ONE * (0.8 + 0.9 * fposmod(i * 0.382, 1.0))), p))
	for kind in bushes:
		if meshes.has(kind):
			_batch([meshes[kind], meshes[kind + "_low"]], bushes[kind], [0.0, 32.0, 170.0], false, Callable(), true)
	if meshes.has("tuft"):
		_batch([meshes.tuft], tufts, [0.0, 70.0], false)


## Um MultiMesh por bloco e por nível, para a exclusão por câmara e por distância funcionar.
## `least` é a fração que o perfil Fluido conserva no mínimo.
func _batch(levels: Array, places: Array, ranges: Array, solid: bool, tint := Callable(), shade := false,
		size := BLOCK, least := 0.0) -> void:
	var blocks := {}
	for place in places:
		blocks.get_or_add(Vector2i(floori(place.origin.x / size), floori(place.origin.z / size)), []).append(place)
	for block in blocks.values():
		var buffer := PackedFloat32Array()
		for i in block.size():
			var t: Transform3D = block[i]
			buffer.append_array([t.basis.x.x, t.basis.y.x, t.basis.z.x, t.origin.x, t.basis.x.y, t.basis.y.y, t.basis.z.y, t.origin.y,
				t.basis.x.z, t.basis.y.z, t.basis.z.z, t.origin.z])
			if tint.is_valid():
				var c: Color = tint.call(i)
				buffer.append_array([c.r, c.g, c.b, 1.0])
		for level in levels.size():
			var many := MultiMesh.new()
			many.transform_format = MultiMesh.TRANSFORM_3D
			many.use_colors = tint.is_valid()
			many.mesh = levels[level]
			many.instance_count = block.size()
			many.buffer = buffer
			var item := MultiMeshInstance3D.new()
			item.multimesh = many
			if level == 2 or not (solid or shade and level == 0):
				item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			add_child(item)
			_batches.append({"node": item, "near": ranges[level], "far": ranges[level + 1], "solid": solid, "least": least})


# --- Serra e mesas ---

func _alpine(material: ShaderMaterial, bytes: PackedByteArray) -> void:
	var side := int(sqrt(bytes.size() / 3.0))
	var image := Image.create_from_data(side, side, false, Image.FORMAT_RGB8, bytes)
	image.generate_mipmaps()
	material.set_shader_parameter("feature_map", ImageTexture.create_from_image(image))


## Canal da serra no ponto pedido: 0 água, 1 estrada, 2 floresta. Devolve `none` sem canais.
func _channel(x: float, z: float, at: int, none: float) -> float:
	if _features.is_empty():
		return none
	var side: int = terrain.size
	var i := clampi(roundi((x + terrain.half) / terrain.step), 0, side - 1)
	var j := clampi(roundi((terrain.half - z) / terrain.step), 0, side - 1)
	return _features[3 * (j * side + i) + at] / 255.0


## Distância à margem em metros, negativa dentro de água.
func _wet(x: float, z: float) -> float:
	if look.has("sea"):
		# No arquipélago a água é o que fica abaixo de zero: basta a cota.
		return (terrain.height(x, z) - 0.4) * 8.0
	return (_channel(x, z, 0, 1.0) - 0.5) * 16.0


func _flat(color: Color, rough: float, glow := 0.0) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.roughness = rough
	material.metallic_specular = 0.2
	if glow > 0.0:
		material.emission_enabled = true
		material.emission = Color("ffd9a0")
		material.emission_energy_multiplier = 0.0
		_glass.append(material)
	return material


func _part(parent: Node3D, mesh: Mesh, material: Material, at: Vector3, turn := Vector3.ZERO) -> MeshInstance3D:
	var item := MeshInstance3D.new()
	item.mesh = mesh
	item.material_override = material
	item.position = at
	item.rotation = turn
	parent.add_child(item)
	return item


func _box(size: Vector3) -> BoxMesh:
	var mesh := BoxMesh.new()
	mesh.size = size
	return mesh


func _lamp(at: Vector3, energy: float, reach: float) -> void:
	var lamp := OmniLight3D.new()
	lamp.position = at
	lamp.omni_range = reach
	lamp.omni_attenuation = 0.8
	lamp.light_energy = energy
	lamp.light_color = Color("ffdfae")
	lamp.visible = false
	add_child(lamp)
	_lamps.append(lamp)


## Plataformas com o H pintado e cabanas de montanha, nas posições do cabeçalho.
func _huts() -> void:
	var deck := _flat(Color("55585a"), 0.85)
	var paint := _flat(Color("d9d6c8"), 0.7)
	var rim := _flat(Color("c08a1e"), 0.7)
	var stone := _flat(Color("6d665c"), 0.95)
	var wood := _flat(Color("5a3a24"), 0.85)
	var roof := _flat(Color("7a2a20"), 0.6)
	var glass := _flat(Color("20242a"), 0.2, 1.0)
	var light := _flat(Color("d8c8a0"), 0.3, 1.0)
	for pad in terrain.meta.pads:
		var x: float = pad[0] / 1000.0
		var z: float = -pad[1] / 1000.0
		var radius: float = pad[2] / 1000.0 - 2.0
		var y: float = terrain.height(x, z)
		var disc := CylinderMesh.new()
		disc.top_radius = radius
		disc.bottom_radius = radius + 0.3
		disc.height = 0.12
		disc.radial_segments = 40
		disc.rings = 0
		_part(self, disc, deck, Vector3(x, y - 0.03, z))
		var ring := TorusMesh.new()
		ring.inner_radius = radius - 1.1
		ring.outer_radius = radius - 0.6
		ring.rings = 48
		ring.ring_segments = 4
		_part(self, ring, rim, Vector3(x, y + 0.02, z)).scale = Vector3(1.0, 0.12, 1.0)
		for bar in [[Vector3(-2.2, 0, 0), Vector3(1.1, 0.04, 7.0)], [Vector3(2.2, 0, 0), Vector3(1.1, 0.04, 7.0)],
				[Vector3.ZERO, Vector3(3.3, 0.04, 1.1)]]:
			_part(self, _box(bar[1]), paint, Vector3(x, y + 0.04, z) + bar[0])
		for k in 8:
			var a := k * PI / 4.0
			_part(self, _box(Vector3(0.25, 0.35, 0.25)), light, Vector3(x + cos(a) * radius, y + 0.15, z + sin(a) * radius))
		_lamp(Vector3(x, y + 7.0, z), 3.0, radius * 2.2)
	for hut in terrain.meta.get("huts", []):
		var x: float = hut.x / 1000.0
		var z: float = -hut.y / 1000.0
		var house := Node3D.new()
		house.position = Vector3(x, terrain.height(x, z) - 0.15, z)
		house.rotation.y = 0.35 + 0.002 * x
		add_child(house)
		_part(house, _box(Vector3(8.6, 1.4, 6.4)), stone, Vector3(0, 0.7, 0))
		_part(house, _box(Vector3(8.4, 2.4, 6.2)), wood, Vector3(0, 2.6, 0))
		var gable := PrismMesh.new()
		gable.size = Vector3(7.4, 2.7, 9.2)
		_part(house, gable, roof, Vector3(0, 5.15, 0), Vector3(0, PI / 2.0, 0))
		_part(house, _box(Vector3(0.8, 1.8, 0.8)), stone, Vector3(2.6, 5.6, -1.0))
		for side in [-1.0, 1.0]:
			for i in 3:
				_part(house, _box(Vector3(1.0, 0.9, 0.1)), glass, Vector3(-2.6 + i * 2.6, 2.75, side * 3.13))
		_lamp(house.position + Vector3(0, 3.0, 0) - house.basis.z * 5.0, 2.5, 16.0)


## Copa em cones sobrepostos, com tronco. `sides` e `tiers` dão os dois níveis de detalhe.
func _conifer(sides: int, tiers: int) -> ArrayMesh:
	var tool_ := SurfaceTool.new()
	tool_.begin(Mesh.PRIMITIVE_TRIANGLES)
	var dark := Color("182a14")
	var light := Color("34502a")
	if tiers > 1:
		for k in 5:
			var a := k * TAU / 5.0
			var b := (k + 1) * TAU / 5.0
			for p in [Vector3(cos(a) * 0.035, 0.0, sin(a) * 0.035), Vector3(cos(a) * 0.02, 0.45, sin(a) * 0.02),
					Vector3(cos(b) * 0.035, 0.0, sin(b) * 0.035), Vector3(cos(b) * 0.035, 0.0, sin(b) * 0.035),
					Vector3(cos(a) * 0.02, 0.45, sin(a) * 0.02), Vector3(cos(b) * 0.02, 0.45, sin(b) * 0.02)]:
				tool_.set_color(Color("2e2016"))
				tool_.set_normal(Vector3(p.x, 0.0, p.z).normalized())
				tool_.add_vertex(p)
	for tier in tiers:
		var part := float(tier) / tiers
		var bottom := 0.14 + 0.62 * part
		var top := minf(1.0, bottom + 0.86 / tiers + 0.16)
		if tier == tiers - 1:
			top = 1.0
		var radius := 0.24 * (1.0 - part * 0.66)
		for k in sides:
			var a := (k + 0.5 * tier) * TAU / sides
			var b := a + TAU / sides
			var ragged := 1.0 - 0.22 * float((k + tier) % 2)
			var p := [Vector3(cos(a) * radius * ragged, bottom, sin(a) * radius * ragged), Vector3(0.0, top, 0.0),
				Vector3(cos(b) * radius, bottom + 0.02, sin(b) * radius)]
			for i in 3:
				var v: Vector3 = p[i]
				tool_.set_color(light if i == 1 else dark.lerp(light, 0.25 * float((k + tier) % 3)))
				tool_.set_normal(Vector3(v.x, radius * 0.7 if i != 1 else 0.2, v.z).normalized())
				tool_.add_vertex(v)
	var mesh := tool_.commit()
	var material := StandardMaterial3D.new()
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	material.roughness = 0.95
	material.metallic_specular = 0.08
	material.cull_mode = BaseMaterial3D.CULL_DISABLED
	mesh.surface_set_material(0, material)
	return mesh


## Copa larga e irregular sobre um tronco curto, para os vales quentes. Altura unitária.
func _crown(sides: int, rings: int) -> ArrayMesh:
	var tool_ := SurfaceTool.new()
	tool_.begin(Mesh.PRIMITIVE_TRIANGLES)
	var dark := Color("1c3014")
	var light := Color("4c6a28")
	for k in 4:
		var a := k * TAU / 4.0
		var b := (k + 1) * TAU / 4.0
		for p in [Vector3(cos(a) * 0.04, 0.0, sin(a) * 0.04), Vector3(cos(a) * 0.025, 0.4, sin(a) * 0.025),
				Vector3(cos(b) * 0.04, 0.0, sin(b) * 0.04), Vector3(cos(b) * 0.04, 0.0, sin(b) * 0.04),
				Vector3(cos(a) * 0.025, 0.4, sin(a) * 0.025), Vector3(cos(b) * 0.025, 0.4, sin(b) * 0.025)]:
			tool_.set_color(Color("33261a"))
			tool_.set_normal(Vector3(p.x, 0.0, p.z).normalized())
			tool_.add_vertex(p)
	# Três massas de folhagem, cada uma um elipsoide com o contorno quebrado por uma função fixa.
	for blob in [[Vector3(0.0, 0.66, 0.0), 0.36, 0.33], [Vector3(0.22, 0.48, 0.06), 0.24, 0.19], [Vector3(-0.19, 0.53, -0.12), 0.25, 0.2]]:
		var at := func(i: int, j: int) -> Array:
			var lat := PI * j / rings - PI / 2.0
			var lon := TAU * (i % sides) / sides + 0.4 * j
			var rough := 1.0 if j == 0 or j == rings else 0.82 + 0.36 * fposmod((i % sides) * 0.618 + j * 0.414 + blob[1], 1.0)
			var unit := Vector3(cos(lat) * cos(lon), sin(lat), cos(lat) * sin(lon))
			return [blob[0] + Vector3(unit.x * blob[1], unit.y * blob[2], unit.z * blob[1]) * rough, unit]
		for j in rings:
			for i in sides:
				for c in [[i, j], [i, j + 1], [i + 1, j], [i + 1, j], [i, j + 1], [i + 1, j + 1]]:
					var v: Array = at.call(c[0], c[1])
					tool_.set_color(dark.lerp(light, clampf(0.5 + 0.55 * v[1].y, 0.0, 1.0)))
					tool_.set_normal((v[1] + Vector3(0, 0.35, 0)).normalized())
					tool_.add_vertex(v[0])
	var mesh := tool_.commit()
	var material := StandardMaterial3D.new()
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	material.roughness = 0.95
	material.metallic_specular = 0.08
	material.cull_mode = BaseMaterial3D.CULL_DISABLED
	mesh.surface_set_material(0, material)
	return mesh


## Coníferas numa grelha de cinco metros, deslocadas por uma função fixa, só onde o canal de floresta deixa.
func _forest() -> void:
	# No arquipélago as copas são largas, baixas e juntas, com o tronco quase todo escondido.
	var isles := look.has("sea")
	var gap := 4.4 if isles else 5.2
	var places := []
	var reach: float = terrain.half - 6.0
	var count := int(2.0 * reach / gap)
	for j in count:
		for i in count:
			var n := j * count + i
			var x := -reach + i * gap + 3.4 * (fposmod(n * 0.6180339, 1.0) - 0.5) + 1.1 * sin(j * 2.3)
			var z := -reach + j * gap + 3.4 * (fposmod(n * 0.7548776, 1.0) - 0.5) + 1.1 * sin(i * 3.1)
			var wood := _channel(x, z, 2, 0.0)
			if wood < 0.15 or wood < fposmod(n * 0.5698403, 1.0) * 0.9 or _wet(x, z) < 3.0 or _channel(x, z, 1, 1.0) * 16.0 < 5.5:
				continue
			var y: float = terrain.height(x, z)
			if y > 165.0 + 30.0 * sin(x * 0.021) or terrain.normal(x, z, 2.0).y < 0.66:
				continue
			var tall := (5.0 + 7.5 * pow(fposmod(n * 0.3819661, 1.0), 1.6)) * (0.6 + 0.4 * wood) * (1.0 - 0.35 * smoothstep(110.0, 180.0, y))
			var size := Vector3(tall * 0.92, tall, tall * 0.92)
			var foot := y - 0.35
			if isles:
				size = Vector3(tall * 1.12, tall * 0.74, tall * 1.12)
				foot = y - 0.2 * tall
			places.append(Transform3D(Basis(Vector3.UP, n * 2.4).scaled(size), Vector3(x, foot, z)))
	# Uma ordem dispersa, para qualquer prefixo cobrir o bloco por igual no perfil Fluido.
	var order := range(places.size())
	order.sort_custom(func(a, b): return fposmod(a * 0.6180339, 1.0) < fposmod(b * 0.6180339, 1.0))
	var spread := order.map(func(k): return places[k])
	var kinds := [_crown(9, 6), _crown(5, 3)] if look.has("broadleaf") else [_conifer(8, 4), _conifer(5, 1)]
	_batch(kinds, spread, [0.0, 120.0, 1300.0], false, Callable(), true, 128.0, 0.55)


## Erva alta e arbustos do vale, com os mesmos modelos da costa. Não têm colisão.
func _meadow() -> void:
	var source := _model(SCRUB)
	if source == null:
		return
	var meshes := {}
	for item in source.find_children("*", "MeshInstance3D", true, false):
		meshes[String(item.name)] = item.mesh
		for i in item.mesh.get_surface_count():
			var material := item.mesh.surface_get_material(i) as BaseMaterial3D
			if material:
				material.cull_mode = BaseMaterial3D.CULL_DISABLED
				material.roughness = 0.95
				material.metallic_specular = 0.1
				# Verdes de vale no lugar dos tons secos do litoral.
				material.albedo_color = material.albedo_color.lerp(Color("39481c"), 0.6)
	source.free()
	var tufts := []
	var bushes := {}
	for i in 48000:
		# Grupos de vários tufos em volta de centros espalhados pelo vale.
		var cluster := float(i / 12)
		var centre := Vector2(250.0 * sin(cluster * 2.815) - 20.0, 330.0 * cos(cluster * 1.178))
		var angle := i * 2.39996323
		var x := centre.x + cos(angle) * (0.25 * (i % 12) + 0.3)
		var z := centre.y + sin(angle) * (0.25 * (i % 12) + 0.3)
		if _wet(x, z) < 1.2 or _channel(x, z, 1, 1.0) * 16.0 < 4.0 or _on_pad(x, z):
			continue
		var y: float = terrain.height(x, z)
		if y > 60.0:
			continue
		var turn := Basis(Vector3.UP, angle * 3.7)
		if i % 12 == 0 and (_channel(x, z, 2, 0.0) > 0.05 or _wet(x, z) < 12.0 or i % 96 == 0):
			var kind := "bush%d" % (i % 3)
			bushes.get_or_add(kind, []).append(Transform3D(turn.scaled(Vector3.ONE * (0.22 + 0.30 * fposmod(i * 0.618, 1.0))), Vector3(x, y - 0.05, z)))
		else:
			tufts.append(Transform3D(turn.scaled(Vector3.ONE * (0.55 + 0.6 * fposmod(i * 0.382, 1.0))), Vector3(x, y - 0.04, z)))
	for kind in bushes:
		if meshes.has(kind):
			_batch([meshes[kind], meshes[kind + "_low"]], bushes[kind], [0.0, 32.0, 210.0], false, Callable(), true, 64.0)
	if meshes.has("tuft"):
		_batch([meshes.tuft], tufts, [0.0, 80.0], false)


func _on_pad(x: float, z: float) -> bool:
	for pad in terrain.meta.get("pads", []):
		if Vector2(x - pad[0] / 1000.0, z + pad[1] / 1000.0).length() < pad[2] / 1000.0:
			return true
	return false


## Altura da grelha do meio, para objetos fora da área do motor.
func _beyond(x: float, z: float) -> float:
	var span := (_mid_side - 1) / 2.0 * _mid_step
	var i := clampi(roundi((x + span) / _mid_step), 0, _mid_side - 1)
	var j := clampi(roundi((span - z) / _mid_step), 0, _mid_side - 1)
	return _mid[j * _mid_side + i]


## Procura, a menos de cem metros, um topo de mesa nivelado, para o arco se recortar no céu e não ficar
## escondido num canhão.
## A base desce até ao ponto mais baixo sob os pés; o resto fica enterrado.
func _footing(near: Vector2, half_: float, thick: float, turn: float) -> Vector3:
	var best := Vector3(near.x, INF, near.y)
	var least := INF
	for j in range(-5, 6):
		for i in range(-5, 6):
			var at := near + Vector2(i, j) * 20.0
			if maxf(absf(at.x), absf(at.y)) - half_ < terrain.limit + 6.0:
				continue
			var high := -INF
			var low_ := INF
			for side in [-1.0, 1.0]:
				var foot := Vector3(side * half_, 0.0, 0.0).rotated(Vector3.UP, turn)
				for k in 9:
					var around := Vector3(k % 3 - 1, 0.0, k / 3 - 1) * thick * 1.6
					var h := _beyond(at.x + foot.x + around.x, at.y + foot.z + around.z)
					high = maxf(high, h)
					low_ = minf(low_, h)
			if high - low_ - 0.6 * low_ < least:
				least = high - low_ - 0.6 * low_
				best = Vector3(at.x, low_, at.y)
	return best


## Arcos de rocha para lá do limite de voo: só marcos visuais, que o motor não precisa de conhecer.
func _arches() -> void:
	var material := StandardMaterial3D.new()
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	material.roughness = 0.95
	material.metallic_specular = 0.1
	var tones := [Color(look.strata[0] as String), Color(look.strata[1] as String), Color(look.strata[2] as String)]
	# x, z, meia largura, altura, espessura e rumo.
	for arch in [[-250.0, -830.0, 46.0, 62.0, 10.0, 0.25], [850.0, 120.0, 34.0, 48.0, 8.0, 1.35], [-840.0, 330.0, 56.0, 74.0, 12.0, -1.1],
			[310.0, 905.0, 28.0, 40.0, 7.0, 0.1]]:
		var item := MeshInstance3D.new()
		item.mesh = _span(arch[2], arch[3], arch[4], arch[0], tones)
		item.material_override = material
		item.position = _footing(Vector2(arch[0], arch[1]), arch[2], arch[4], arch[5])
		item.rotation.y = arch[5]
		item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		add_child(item)


## Malha de um arco de rocha: meia largura, altura, espessura, fase do contorno e três tons de estrato.
func _span(half_: float, rise: float, thickness: float, phase: float, tones: Array) -> ArrayMesh:
	var tool_ := SurfaceTool.new()
	tool_.begin(Mesh.PRIMITIVE_TRIANGLES)
	const ALONG := 48
	const AROUND := 14
	var points := []
	for i in ALONG + 1:
		var t := float(i) / ALONG
		var angle := PI * t
		var spine := Vector3(-cos(angle) * half_, pow(sin(angle), 0.8) * rise - 8.0, 0.0)
		var out := Vector3(-cos(angle), sin(angle), 0.0)
		var thick: float = thickness * (1.0 + 0.9 * pow(absf(cos(angle)), 3.0) + 0.18 * sin(t * 37.0 + phase))
		for k in AROUND:
			var a := k * TAU / AROUND
			var rough := 1.0 + 0.22 * sin(3.0 * a + t * 23.0) + 0.14 * sin(5.0 * a - t * 61.0)
			points.append(spine + (out * cos(a) + Vector3.BACK * sin(a) * 0.75) * thick * rough)
	for i in ALONG:
		for k in AROUND:
			var a := i * AROUND + k
			var b := i * AROUND + (k + 1) % AROUND
			for at in [a, b, a + AROUND, b, b + AROUND, a + AROUND]:
				var v: Vector3 = points[at]
				var band := 0.5 + 0.5 * sin(v.y * 0.42 + 2.0 * sin(v.y * 0.13))
				tool_.set_color((tones[0] as Color).lerp(tones[1], band).lerp(tones[2], maxf(0.0, sin(v.y * 0.29 + 1.7)) * 0.5))
				tool_.add_vertex(v)
	tool_.generate_normals()
	return tool_.commit()


# --- Arquipélago ---

## Mar até ao horizonte em todas as direções: a água da costa, com o fundo desenhado pelo sombreador.
## A malha acompanha a câmara; é densa até SEA_NEAR metros e larga daí em diante.
func _open_sea() -> void:
	var axis := PackedFloat32Array([-14000, -8000, -4500, -2600, -1500, -900, -540, -390])
	for i in int(2.0 * SEA_NEAR / SEA_STEP) + 1:
		axis.append(-SEA_NEAR + i * SEA_STEP)
	axis.append_array(PackedFloat32Array([390, 540, 900, 1500, 2600, 4500, 8000, 14000]))
	var width := axis.size()
	var vertices := PackedVector3Array()
	var indices := PackedInt32Array()
	for z in axis:
		for x in axis:
			vertices.append(Vector3(x, 0.0, z))
	for j in width - 1:
		for i in width - 1:
			var a := j * width + i
			indices.append_array([a, a + 1, a + width, a + 1, a + width + 1, a + width])
	var water := preload("res://shaders/m28_water.gdshader")
	var variant := Shader.new()
	variant.code = water.code.replace("render_mode diffuse_burley, cull_back;", "render_mode diffuse_burley, cull_back;\n#define SEA")
	_sea_material = ShaderMaterial.new()
	_sea_material.shader = variant
	var fields := {"seabed": _seabed, "SPAN": (_mid_side - 1) / 2.0 * _mid_step, "noise_map": _noise, "bed_map": _bed_map,
		"bed_half": terrain.half, "bed_step": terrain.step, "bed_side": float(terrain.size), "wind_way": _wind()}
	for field in fields:
		_sea_material.set_shader_parameter(field, fields[field])
	_sea_item = MeshInstance3D.new()
	_sea_item.mesh = _mesh(vertices, PackedVector3Array(), indices)
	_sea_item.material_override = _sea_material
	_sea_item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_sea_item.custom_aabb = AABB(Vector3(-14000, -1, -14000), Vector3(28000, 2, 28000))
	add_child(_sea_item)


## Para onde o vento sopra, em coordenadas da cena.
func _wind() -> Vector2:
	var wind: Array = terrain.meta.wind_mm_s
	return Vector2(wind[0], -wind[1]).normalized()


func _process(delta: float) -> void:
	if _sea_material == null:
		return
	_sea_clock = fmod(_sea_clock + delta, 3600.0)
	_sea_material.set_shader_parameter("sea_time", _sea_clock)
	for buoy in _buoys:
		var at := Vector2(buoy.position.x, buoy.position.z)
		buoy.position.y = sea_level(at)
		buoy.rotation.x = 0.07 * sin(_sea_clock * 1.7 + at.x)
		buoy.rotation.z = 0.06 * sin(_sea_clock * 1.3 + at.y)
	if _beam and _beam.visible:
		_beam.rotation.y = _sea_clock * 0.7


## Altura da água desenhada no ponto (x, z) da cena, para esteiras e salpicos, ou -INF em terra.
## No arquipélago segue a ondulação do sombreador (menos de 0,11 m); nos outros mundos é o nível médio.
func sea_level(at: Vector2) -> float:
	if look.has("sea"):
		var bed := _bed(at.x, at.y)
		if bed >= 0.0:
			return -INF
		var eye := get_viewport().get_camera_3d()
		var near := 1.0
		if eye:
			near = 1.0 - smoothstep(150.0, SEA_NEAR - 10.0, at.distance_to(Vector2(eye.global_position.x, eye.global_position.z)))
		var way := _wind()
		var height := 0.0
		for wave in SWELL:
			height += wave[0] * sin(way.rotated(wave[3]).dot(at) * wave[1] - _sea_clock * wave[2])
		return height * near * clampf(-bed * 0.6, 0.0, 1.0)
	if terrain.meta.has("launch"):
		return 0.0 if at.y > 136.0 and _bed(at.x, at.y) < 0.0 else -INF
	for c in terrain.meta.get("water", []):
		var close := Geometry2D.get_closest_point_to_segment(at, Vector2(c[0], -c[1]) / 1000.0, Vector2(c[2], -c[3]) / 1000.0)
		if at.distance_to(close) < c[4] / 1000.0:
			return terrain.height(at.x, at.y)
	return -INF


func _bed(x: float, z: float) -> float:
	if maxf(absf(x), absf(z)) < terrain.half:
		return terrain.height(x, z)
	var span := (_mid_side - 1) / 2.0 * _mid_step
	return _beyond(x, z) if maxf(absf(x), absf(z)) < span else -20.0


## Ponto do cabeçalho, em milímetros e com y a norte, para a cena.
func _spot(p: Array) -> Vector2:
	return Vector2(p[0], -p[1]) / 1000.0


func _place(source: Node, name_: String, at: Vector3, turn := 0.0) -> Node3D:
	var model := source.find_child(name_, true, false) as Node3D
	if model == null:
		return null
	var item := model.duplicate() as Node3D
	item.position = at
	item.rotation = Vector3(0.0, turn, 0.0)
	add_child(item)
	return item


## Aldeia, capela, cais, farol, balizas e botes, nas posições do cabeçalho.
func _village() -> void:
	var source := _model(ISLES)
	if source == null:
		push_error("Falta o modelo do arquipélago: " + ISLES)
		return
	var ground := func(p: Vector2, lift: float) -> Vector3: return Vector3(p.x, terrain.height(p.x, p.y) + lift, p.y)
	var houses: Array = terrain.meta.houses
	for i in houses.size():
		var spot := _spot(houses[i])
		_place(source, "house%d" % int(houses[i][3]), ground.call(spot, 0.0), deg_to_rad(houses[i][2]))
		if i % 3 == 0:
			_lamp(ground.call(spot + Vector2(0.0, 4.2), 2.6), 1.6, 12.0)
	var church: Array = terrain.meta.chapel
	_place(source, "chapel", ground.call(_spot(church), 0.0), deg_to_rad(church[2]))
	_lamp(ground.call(_spot(church) + Vector2(0.0, 6.5), 4.0), 2.0, 16.0)
	# O cais desenha-se para sul a partir da margem, com a cota zero no nível do mar.
	var shore := _spot(terrain.meta.pier[0])
	_place(source, "pier", Vector3(shore.x, 0.0, shore.y))
	for k in [1, 6, 11]:
		_lamp(Vector3(shore.x - 1.35, 3.8, shore.y + 1.0 + k * 3.05), 2.2, 13.0)
	var tower := _spot(terrain.meta.lighthouse)
	var foot: Vector3 = ground.call(tower, 0.0)
	_place(source, "lighthouse", foot)
	_lamp(foot + Vector3.UP * 15.8, 6.0, 40.0)
	_beam = _lantern(foot + Vector3.UP * 15.75)
	var tones := ["buoy_red", "buoy_green", "buoy_yellow"]
	for buoy in terrain.meta.buoys:
		var p := _spot(buoy)
		var item := _place(source, tones[int(buoy[2])], Vector3(p.x, 0.0, p.y))
		if item:
			_buoys.append(item)
	for boat in terrain.meta.dinghies:
		var item := _place(source, "dinghy", ground.call(_spot(boat), 0.05), deg_to_rad(boat[2]))
		if item:
			item.rotation.z = 0.12
	for item in source.find_children("*", "MeshInstance3D", true, false):
		for i in item.mesh.get_surface_count():
			var material := item.mesh.surface_get_material(i) as BaseMaterial3D
			if material and material.resource_name.begins_with("lamp") and material not in _glass:
				material.emission_enabled = true
				material.emission = Color("7a5426") if material.resource_name.begins_with("lamp_window") else Color("ffd9a0")
				material.emission_energy_multiplier = 0.0
				_glass.append(material)
	source.free()


## Dois fachos opostos, só à noite. Não iluminam o solo.
func _lantern(at: Vector3) -> Node3D:
	var beam := Node3D.new()
	beam.position = at
	var material := StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.blend_mode = BaseMaterial3D.BLEND_MODE_ADD
	material.vertex_color_use_as_albedo = true
	material.cull_mode = BaseMaterial3D.CULL_DISABLED
	material.disable_fog = true
	# Dois cones abertos que se apagam com a distância, para não mostrarem um bordo no fim.
	var tool_ := SurfaceTool.new()
	tool_.begin(Mesh.PRIMITIVE_TRIANGLES)
	for side in [-1.0, 1.0]:
		for k in 14:
			var ring := func(i: int, far: bool) -> Vector3:
				var turn := i * TAU / 14.0
				var radius := 6.0 if far else 0.35
				return Vector3(cos(turn) * radius, sin(turn) * radius, side * (120.0 if far else 1.0))
			for c in [[k, false], [k, true], [k + 1, false], [k + 1, false], [k, true], [k + 1, true]]:
				tool_.set_color(Color(1.0, 0.91, 0.68, 0.0 if c[1] else 0.055))
				tool_.add_vertex(ring.call(c[0], c[1]))
	var item := MeshInstance3D.new()
	item.mesh = tool_.commit()
	item.material_override = material
	item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	beam.add_child(item)
	beam.visible = false
	add_child(beam)
	return beam


## Calhaus na rebentação, fragas no sopé das falésias, os rochedos e o arco de mar.
func _shores() -> void:
	var pier: Vector2 = _spot(terrain.meta.pier[0])
	var surf := {}
	var crags := [[], []]
	var reach: float = terrain.half - 8.0
	var count := int(2.0 * reach / 4.0)
	for j in count:
		for i in count:
			var n := j * count + i
			var x := -reach + i * 4.0 + 3.0 * (fposmod(n * 0.6180339, 1.0) - 0.5)
			var z := -reach + j * 4.0 + 3.0 * (fposmod(n * 0.7548776, 1.0) - 0.5)
			var h: float = terrain.height(x, z)
			if h < -0.6 or h > 3.5 or (absf(x - pier.x) < 16.0 and z > pier.y - 8.0 and z < pier.y + 70.0):
				continue
			var up: float = terrain.normal(x, z, 2.0).y
			var pick := fposmod(n * 0.5698403, 1.0)
			# Falésia: mais calhaus e fragas. Praia: um calhau de longe a longe.
			var cliff := up < 0.86
			if h > 0.4 and h < 3.5 and up < 0.66 and pick < 0.5 and not _boulders.is_empty():
				var span := 1.6 + 2.6 * fposmod(n * 0.3819661, 1.0)
				crags[n % 2].append(_crag(n % 2, Vector3(x, h, z), span, 1.0 + pick, n * 2.4))
			elif h < 0.8 and pick < (0.55 if cliff else 0.035) and not _boulders.is_empty():
				var kind := n % 2
				var box: AABB = _boulders[kind][1].get_aabb()
				var wide := 0.5 + 2.6 * pow(fposmod(n * 0.3819661, 1.0), 2.4) * (1.0 if cliff else 0.4)
				var scale_ := wide / maxf(box.size.x, box.size.z)
				surf.get_or_add(kind, []).append(Transform3D(Basis(Vector3.UP, n * 2.4).scaled(Vector3.ONE * scale_),
					Vector3(x, h - (0.28 * box.size.y + box.position.y) * scale_, z)))
	for kind in surf:
		_batch([_boulders[kind][1], _boulders[kind][2], _boulders[kind][2]], surf[kind], [0.0, 55.0, 420.0, 9999.0], true, Callable(), false, 64.0)
	for k in 2:
		if not crags[k].is_empty():
			_batch([_boulders[k][1], _boulders[k][2]], crags[k], [0.0, 110.0, 1600.0], true, Callable(), false, 96.0)
	var material := StandardMaterial3D.new()
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	material.roughness = 0.95
	material.metallic_specular = 0.1
	var a := _spot(terrain.meta.arch[0])
	var b := _spot(terrain.meta.arch[1])
	var tones := [Color(look.strata[0] as String), Color(look.strata[0] as String).lerp(Color(look.strata[1] as String), 0.6), Color(look.strata[1] as String)]
	# Rochedos e pilares do arco: fragas talhadas à volta do cone liso do relevo.
	var peaks := []
	for stack in terrain.meta.stacks:
		peaks.append([_spot(stack), stack[2] / 1000.0])
	for pillar in terrain.meta.arch:
		peaks.append([_spot(pillar), 8.0])
	for k in peaks.size():
		var rock := MeshInstance3D.new()
		rock.mesh = _stack(peaks[k][0], peaks[k][1], k, tones)
		rock.material_override = material
		add_child(rock)
	var arch := MeshInstance3D.new()
	arch.mesh = _span(a.distance_to(b) / 2.0, 9.0, 3.6, 1.3, tones)
	arch.material_override = material
	# O vão fica a mais de 14 m da água a meio, por cima do mastro do veleiro.
	arch.position = Vector3((a.x + b.x) / 2.0, 20.0, (a.y + b.y) / 2.0)
	arch.rotation.y = -(b - a).angle()
	add_child(arch)


## Malha de um rochedo: segue o cone do relevo com meio a três metros de folga, em gomos e degraus.
func _stack(centre: Vector2, radius: float, seed_: int, tones: Array) -> ArrayMesh:
	const AROUND := 22
	const LEVELS := 9
	var top := 0.0
	for i in 25:
		var p := centre + Vector2(i % 5 - 2, i / 5 - 2) * 1.5
		top = maxf(top, terrain.height(p.x, p.y))
	var rows := []
	for j in LEVELS + 1:
		var y := -2.0 if j == 0 else top * pow(float(j - 1) / (LEVELS - 1), 0.9)
		var row := PackedVector3Array()
		for k in AROUND:
			var way := Vector2.from_angle(k * TAU / AROUND)
			var r := 0.6
			while r < radius * 1.6 and terrain.height(centre.x + way.x * (r + 0.5), centre.y + way.y * (r + 0.5)) > y - 0.3:
				r += 0.5
			# Os gomos repetem-se em altura; os degraus variam de anel para anel.
			var flute := fposmod((k + seed_ * 3) * 0.618034, 1.0)
			var ledge := fposmod((k / 2 + j / 2 * 5 + seed_) * 0.754878, 1.0)
			r += 0.5 + 1.5 * flute * flute + 0.9 * ledge
			var lift := 0.0 if j == 0 else 1.4 * (fposmod((k * 7 + j * 3 + seed_) * 0.569840, 1.0) - 0.5)
			row.append(Vector3(centre.x + way.x * r, y + lift + (1.2 * flute if j == LEVELS else 0.0), centre.y + way.y * r))
		rows.append(row)
	var tool_ := SurfaceTool.new()
	tool_.begin(Mesh.PRIMITIVE_TRIANGLES)
	tool_.set_smooth_group(-1)
	var moss := Color(look.moss as String)
	for j in LEVELS:
		for k in AROUND:
			var n := (k + 1) % AROUND
			var shade := fposmod((k * 5 + j * 11 + seed_) * 0.381966, 1.0)
			var tone: Color = (tones[0] as Color).lerp(tones[1 + (j + seed_) % 2], shade * 0.8)
			tool_.set_color(tone)
			for v in [rows[j][k], rows[j][n], rows[j + 1][k], rows[j][n], rows[j + 1][n], rows[j + 1][k]]:
				tool_.add_vertex(v)
	var crown := Vector3(centre.x, top + 1.6, centre.y)
	for k in AROUND:
		tool_.set_color(moss.lerp(tones[1], fposmod(k * 0.618034, 1.0) * 0.6))
		for v in [rows[LEVELS][k], rows[LEVELS][(k + 1) % AROUND], crown]:
			tool_.add_vertex(v)
	tool_.generate_normals()
	return tool_.commit()


## Uma fraga com `span` metros de largura, esticada em altura, com o topo pouco acima do ponto dado.
func _crag(kind: int, at: Vector3, span: float, stretch: float, turn: float) -> Transform3D:
	var box: AABB = _boulders[kind][1].get_aabb()
	var wide := span / maxf(box.size.x, box.size.z)
	var high := wide * stretch
	at.y -= (box.position.y + 0.6 * box.size.y) * high
	return Transform3D(Basis(Vector3.UP, turn) * Basis.from_scale(Vector3(wide, high, wide)), at)


## Urze, erva e hortênsias das ilhas, com os modelos da costa. Não têm colisão.
func _island_scrub() -> void:
	var source := _model(SCRUB)
	if source == null:
		return
	var meshes := {}
	for item in source.find_children("*", "MeshInstance3D", true, false):
		meshes[String(item.name)] = item.mesh
		for i in item.mesh.get_surface_count():
			var material := item.mesh.surface_get_material(i) as BaseMaterial3D
			if material:
				material.cull_mode = BaseMaterial3D.CULL_DISABLED
				material.roughness = 0.95
				material.metallic_specular = 0.1
				material.albedo_color = material.albedo_color.lerp(Color("3a5220"), 0.55)
	source.free()
	var bushes := {}
	var tufts := []
	var flowers := []
	var village := _spot(terrain.meta.chapel)
	var reach: float = terrain.half - 8.0
	var count := int(2.0 * reach / 3.4)
	for j in count:
		for i in count:
			var n := j * count + i
			var x := -reach + i * 3.4 + 2.6 * (fposmod(n * 0.6180339, 1.0) - 0.5)
			var z := -reach + j * 3.4 + 2.6 * (fposmod(n * 0.7548776, 1.0) - 0.5)
			var h: float = terrain.height(x, z)
			if h < 0.9 or h > 150.0:
				continue
			var road := _channel(x, z, 1, 1.0) * 16.0
			if road < 3.2 or _on_pad(x, z) or terrain.normal(x, z, 1.5).y < 0.6:
				continue
			var pick := fposmod(n * 0.5698403, 1.0)
			var cover := _scrub_at(x, z)
			var near_village := Vector2(x, z).distance_to(village) < 100.0
			var turn := Basis(Vector3.UP, n * 3.7)
			var at := Vector3(x, h - 0.04, z)
			# Sebes de hortênsias ao longo das ruas, fora das paredes das casas.
			if near_village and road < 5.0 and pick < 0.4:
				var size := 0.6 + 0.4 * pick
				bushes.get_or_add("bush%d" % (n % 3), []).append(Transform3D(turn.scaled(Vector3.ONE * size), at))
				for k in 5:
					var a := k * 2.4 + n
					flowers.append(Transform3D(Basis.from_scale(Vector3.ONE * (0.55 + 0.35 * fposmod(k * 0.618, 1.0))),
						at + Vector3(cos(a) * 0.55 * size, (0.55 + 0.22 * fposmod(k * 0.382, 1.0)) * size, sin(a) * 0.55 * size)))
			elif cover > 0.45 and pick < 0.42 and not near_village:
				bushes.get_or_add("bush%d" % (n % 3), []).append(Transform3D(turn.scaled(Vector3.ONE * (0.5 + 1.5 * pick)), at))
			elif pick < (0.2 if cover < 0.45 else 0.5):
				tufts.append(Transform3D(turn.scaled(Vector3.ONE * (0.55 + 0.9 * fposmod(n * 0.382, 1.0))), at))
	for kind in bushes:
		if meshes.has(kind):
			_batch([meshes[kind], meshes[kind + "_low"]], bushes[kind], [0.0, 28.0, 190.0], false, Callable(), true, 64.0)
	if meshes.has("tuft"):
		_batch([meshes.tuft], tufts, [0.0, 70.0], false)
	var head := SphereMesh.new()
	head.radius = 0.13
	head.height = 0.2
	head.radial_segments = 6
	head.rings = 3
	head.material = _flat(Color("7d8fbe"), 0.9)
	_batch([head], flowers, [0.0, 55.0], false)
