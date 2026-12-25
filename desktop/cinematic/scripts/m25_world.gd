extends Node3D
## Cena do Horizonte: terreno comum ao motor, pedras digitalizadas (CC0), céu e luz.

const GROUND := "res://assets/cc0/ground/"
const ROCKS := "res://assets/cc0/rocks/"
const MODELS := ["namaqualand_boulder_03", "namaqualand_boulder_05", "namaqualand_boulder_06",
	"namaqualand_boulders_01"]
const TILE := 96

var terrain
var environment := Environment.new()
var sun := DirectionalLight3D.new()
var _sky := ShaderMaterial.new()


func build(source) -> void:
	terrain = source
	_atmosphere()
	_ground()
	_rocks()
	set_dusk(true)


func set_dusk(dusk: bool) -> void:
	sun.rotation_degrees = Vector3(-19.0, -62.0, 0.0) if dusk else Vector3(-47.0, -78.0, 0.0)
	sun.light_color = Color("#ffc48f") if dusk else Color("#fff0dc")
	sun.light_energy = 2.15 if dusk else 2.05
	_sky.set_shader_parameter("zenith", Color("#6a5d62") if dusk else Color("#8a7868"))
	_sky.set_shader_parameter("horizon", Color("#c99a7c") if dusk else Color("#d8bd9f"))
	_sky.set_shader_parameter("sun_haze", Color("#ffd3a1") if dusk else Color("#fff0d6"))
	environment.ambient_light_color = Color("#a8a2b8") if dusk else Color("#cfc4bd")
	environment.ambient_light_energy = 0.62 if dusk else 0.60
	environment.fog_light_color = Color("#c3967b") if dusk else Color("#d3b89b")
	environment.fog_density = 0.0019 if dusk else 0.0013


func _atmosphere() -> void:
	_sky.shader = preload("res://shaders/m25_sky.gdshader")
	var sky := Sky.new()
	sky.sky_material = _sky
	environment.background_mode = Environment.BG_SKY
	environment.sky = sky
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
	environment.tonemap_mode = Environment.TONE_MAPPER_AGX
	environment.tonemap_exposure = 1.12
	environment.adjustment_enabled = true
	environment.adjustment_contrast = 1.08
	environment.adjustment_saturation = 1.12
	environment.ssao_enabled = true
	environment.ssao_radius = 0.9
	environment.ssao_intensity = 2.1
	environment.fog_enabled = true
	environment.fog_sky_affect = 0.12
	environment.fog_sun_scatter = 0.30
	environment.fog_aerial_perspective = 0.35
	environment.glow_enabled = true
	environment.glow_intensity = 0.35
	environment.glow_bloom = 0.02
	var holder := WorldEnvironment.new()
	holder.environment = environment
	add_child(holder)
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 170.0
	sun.directional_shadow_split_1 = 0.055
	sun.directional_shadow_split_2 = 0.16
	sun.directional_shadow_split_3 = 0.42
	sun.directional_shadow_blend_splits = true
	# Sem penumbra variável: o filtro dela usa uma trama visível quando não há TAA.
	sun.light_angular_distance = 0.0
	sun.shadow_bias = 0.04
	sun.shadow_normal_bias = 1.2
	add_child(sun)


func _ground() -> void:
	var near := _material(true)
	var tile := _grid(TILE, terrain.step)
	var count: int = (terrain.size - 1) / TILE
	var length: float = TILE * terrain.step
	for row in count:
		for column in count:
			var item := MeshInstance3D.new()
			item.mesh = tile
			item.material_override = near
			item.position = Vector3(column * length - terrain.half, 0.0, terrain.half - row * length)
			item.custom_aabb = AABB(Vector3(0, -4, -length), Vector3(length, 14, length))
			add_child(item)
	var outer := MeshInstance3D.new()
	outer.mesh = _surroundings()
	outer.material_override = _material(false)
	add_child(outer)


func _material(inner: bool) -> ShaderMaterial:
	var material := ShaderMaterial.new()
	material.shader = preload("res://shaders/m25_ground.gdshader")
	material.set_shader_parameter("inner", inner)
	material.set_shader_parameter("heights", ImageTexture.create_from_image(terrain.height_image()))
	material.set_shader_parameter("sand_map", ImageTexture.create_from_image(terrain.sand_image()))
	for entry in [["crust", "Ground079L"], ["sand", "Ground093A"]]:
		for slot in [["color", "albedo"], ["normal", "normal_gl"], ["rough", "roughness"]]:
			material.set_shader_parameter(entry[0] + "_" + slot[0], _texture(GROUND + "%s/%s_%s.jpg" % [entry[1], entry[1], slot[1]]))
	return material


var _textures := {}

func _texture(path: String) -> Texture2D:
	if not _textures.has(path):
		var image := Image.load_from_file(path)
		image.generate_mipmaps()
		_textures[path] = ImageTexture.create_from_image(image)
	return _textures[path]


## Célula com a mesma diagonal da interpolação do motor. O sombreador coloca a altura.
func _grid(cells: int, step: float) -> ArrayMesh:
	var vertices := PackedVector3Array()
	var indices := PackedInt32Array()
	for j in cells + 1:
		for i in cells + 1:
			vertices.append(Vector3(i * step, 0.0, -j * step))
	var width := cells + 1
	for j in cells:
		for i in cells:
			var a := j * width + i
			indices.append_array([a, a + width, a + 1, a + 1, a + width, a + width + 1])
	return _mesh(vertices, PackedVector3Array(), indices)


func _surroundings() -> ArrayMesh:
	var n: int = terrain.outer_size
	var step: float = terrain.outer_step
	var middle := n / 2
	var edge := int(terrain.half / step)
	var vertices := PackedVector3Array()
	var normals := PackedVector3Array()
	var indices := PackedInt32Array()
	for j in n:
		for i in n:
			var reach := maxi(absi(i - middle), absi(j - middle))
			var y: float = terrain.outer_height(i, j)
			# A saia esconde as pequenas diferenças entre as duas resoluções.
			vertices.append(Vector3((i - middle) * step, y - (2.0 if reach < edge else 0.0), (middle - j) * step))
			var left: float = terrain.outer_height(maxi(i - 1, 0), j)
			var right: float = terrain.outer_height(mini(i + 1, n - 1), j)
			var down: float = terrain.outer_height(i, maxi(j - 1, 0))
			var up: float = terrain.outer_height(i, mini(j + 1, n - 1))
			normals.append(Vector3(left - right, 2.0 * step, up - down).normalized())
	for j in n - 1:
		for i in n - 1:
			if maxi(absi(i - middle), absi(j - middle)) < edge - 1 and maxi(absi(i + 1 - middle), absi(j + 1 - middle)) < edge - 1:
				continue
			var a := j * n + i
			indices.append_array([a, a + n, a + 1, a + 1, a + n, a + n + 1])
	return _mesh(vertices, normals, indices)


func _mesh(vertices: PackedVector3Array, normals: PackedVector3Array, indices: PackedInt32Array) -> ArrayMesh:
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = vertices
	if normals.is_empty():
		normals.resize(vertices.size())
		normals.fill(Vector3.UP)
	arrays[Mesh.ARRAY_NORMAL] = normals
	arrays[Mesh.ARRAY_INDEX] = indices
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return mesh


## As pedras grandes ocupam as posições do ficheiro e bloqueiam o veículo no motor.
## O cascalho é decorativo e fica abaixo de 8 cm.
func _rocks() -> void:
	var meshes: Array[Mesh] = []
	for model in MODELS:
		var doc := GLTFDocument.new()
		var state := GLTFState.new()
		if doc.append_from_file(ROCKS + model + "/" + model + ".glb", state) != OK:
			continue
		var scene := doc.generate_scene(state)
		var item := scene.find_children("*", "MeshInstance3D", true, false)[0] as MeshInstance3D
		for i in item.mesh.get_surface_count():
			var material := item.mesh.surface_get_material(i) as BaseMaterial3D
			if material:
				# Aproxima a pedra da paleta do terreno.
				material.albedo_color = Color(1.02, 1.0, 1.08)
				material.metallic_specular = 0.25
		meshes.append(item.mesh)
		scene.free()
	var groups := {}
	for stone in terrain.stones:
		var mesh := meshes[stone.kind % 2]
		var box := mesh.get_aabb()
		# A maior dimensão horizontal coincide com o diâmetro usado na colisão.
		var scale_: float = 2.0 * stone.radius / maxf(box.size.x, box.size.z)
		var basis_ := Basis(Vector3.UP, stone.yaw).scaled(Vector3.ONE * scale_)
		var p: Vector3 = stone.position - Vector3.UP * (0.16 * box.size.y * scale_)
		groups.get_or_add(mesh, []).append(Transform3D(basis_, p))
	for i in 900:
		var angle := i * 2.39996323
		var spread := sqrt((i + 0.5) / 900.0)
		var x := cos(angle) * spread * 118.0
		var z := sin(angle) * spread * 118.0
		if maxf(absf(x), absf(z)) > 88.0:
			continue
		var size := 0.05 + 0.07 * pow(fposmod(i * 0.618034, 1.0), 2.0)
		var mesh := meshes[1 + i % 3]
		var box := mesh.get_aabb()
		var scale_ := size / box.size.y
		var up: Vector3 = terrain.normal(x, z)
		var basis_ := Basis(Quaternion(Vector3.UP, up)) * Basis(Vector3.UP, angle * 3.0).scaled(Vector3.ONE * scale_)
		groups.get_or_add(mesh, []).append(Transform3D(basis_, Vector3(x, terrain.height(x, z) - size * 0.3, z)))
	for mesh in groups:
		_scatter(mesh, groups[mesh], 0.0)
	_pebbles()


func _pebbles() -> void:
	var shape := SphereMesh.new()
	shape.radius = 0.5
	shape.height = 1.0
	shape.radial_segments = 7
	shape.rings = 4
	var material := StandardMaterial3D.new()
	material.vertex_color_use_as_albedo = true
	material.roughness = 0.95
	shape.material = material
	var places := []
	for i in 26000:
		var cluster := float(i / 26)
		var angle := i * 2.39996
		var ring := 0.11 * (i % 26)
		var x := 87.0 * sin(cluster * 2.815) + cos(angle) * ring
		var z := 87.0 * cos(cluster * 1.178) + sin(angle) * ring
		if terrain.sand(x, z) > 0.72:
			continue
		var size := 0.02 + 0.075 * pow(0.5 + 0.5 * cos(i * 71.74), 4.0)
		var form := Basis(Vector3.UP, angle) * Basis(Vector3.RIGHT, 0.4 * sin(angle * 3.0)) * Basis.from_scale(
			Vector3(size, size * (0.42 + 0.2 * sin(i * 3.1)), size * (0.62 + 0.25 * sin(angle))))
		places.append(Transform3D(form, Vector3(x, terrain.height(x, z) + size * 0.08, z)))
	_scatter(shape, places, 55.0)


## Agrupa por blocos de 24 m para que a exclusão por câmara funcione.
func _scatter(mesh: Mesh, places: Array, distance: float) -> void:
	var blocks := {}
	for place in places:
		blocks.get_or_add(Vector2i((place.origin.x + 120) / 24, (place.origin.z + 120) / 24), []).append(place)
	for block in blocks.values():
		var many := MultiMesh.new()
		many.transform_format = MultiMesh.TRANSFORM_3D
		many.use_colors = distance > 0
		many.mesh = mesh
		many.instance_count = block.size()
		for i in block.size():
			many.set_instance_transform(i, block[i])
			if distance > 0:
				many.set_instance_color(i, Color("5a4234").lerp(Color("b08f70"), 0.5 + 0.49 * sin(i * 31.7)))
		var item := MultiMeshInstance3D.new()
		item.multimesh = many
		if distance > 0:
			item.visibility_range_end = distance
			item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		add_child(item)
