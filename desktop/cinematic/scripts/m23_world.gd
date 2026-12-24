extends Node3D

const GROUND_SHADER := """
shader_type spatial;

varying vec3 world_position;
varying vec3 world_normal;

float grain(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float noise_at(vec2 p) {
	vec2 cell = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(
		mix(grain(cell), grain(cell + vec2(1.0, 0.0)), f.x),
		mix(grain(cell + vec2(0.0, 1.0)), grain(cell + vec2(1.0, 1.0)), f.x), f.y
	);
}

void vertex() {
	world_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	world_normal = normalize(MODEL_NORMAL_MATRIX * NORMAL);
}

void fragment() {
	vec2 p = world_position.xz;
	float broad = noise_at(p * 0.037);
	float patches = noise_at(p * 0.21 + broad);
	float grit = noise_at(p * 15.0);
	float basin = 1.0 - smoothstep(0.68, 1.17, length((p - vec2(-15.0, -13.0)) / vec2(72.0, 109.0)) + 0.15 * broad);
	float ripples = sin(dot(p, vec2(3.2, 1.7)) + broad * 18.0 + patches * 1.8);
	float bed = noise_at(p * 0.72 + broad * 1.5);
	float seams = 1.0 - smoothstep(0.009, 0.065, abs(bed - 0.49));
	vec3 sand = mix(vec3(0.27, 0.115, 0.066), vec3(0.62, 0.33, 0.20), broad * 0.61 + patches * 0.30);
	vec3 salt = mix(vec3(0.44, 0.32, 0.26), vec3(0.76, 0.66, 0.51), broad * 0.66 + patches * 0.30);
	salt *= 1.0 - seams * 0.18;
	sand *= 1.0 + ripples * 0.063;
	float track_x = p.x - sin(p.y * 0.035) * 2.1;
	float track_pair = 1.0 - smoothstep(0.055, 0.24, abs(abs(track_x) - 0.86));
	float track = track_pair * smoothstep(-21.0, -11.0, p.y) * (1.0 - smoothstep(28.0, 48.0, p.y));
	ALBEDO = mix(sand, salt, basin) * (0.90 + grit * 0.18 - track * 0.18);
	ROUGHNESS = 0.95;
	if (abs(world_normal.y) < 0.45) {
		ALBEDO *= 0.78;
	}
}
"""

const STONE_SHADER := """
shader_type spatial;
varying vec3 p;
uniform vec3 deep_tone : source_color = vec3(0.24, 0.085, 0.09);
uniform vec3 light_tone : source_color = vec3(0.69, 0.36, 0.25);

void vertex() {
	p = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	float y = p.y + sin(p.x * 0.27 + p.z * 0.19) * 0.21 + p.x * 0.028;
	float beds = sin(y * 3.1 + sin(y * 0.81) * 2.0) * 0.15;
	float bands = smoothstep(-0.25, 0.12, sin(y * 1.04)) * 0.23;
	float worn = sin(p.x * 5.0 + sin(p.z * 4.0) * 3.1) * 0.045;
	float noise = fract(sin(dot(floor(p * 35.0), vec3(17.39, 93.25, 57.12))) * 43758.5453);
	ALBEDO = mix(deep_tone, light_tone, clamp(0.42 + beds + bands + worn + 0.11 * noise, 0.0, 1.0));
	ROUGHNESS = 0.91;
}
"""

const DUST_SHADER := """
shader_type spatial;
render_mode unshaded, cull_disabled, depth_draw_never, shadows_disabled;
uniform float phase = 0.0;

void fragment() {
	float x = UV.x * 23.0 - TIME * 0.58 + phase;
	float wisps = sin(x + sin(UV.y * 19.0 + x * 0.16) * 1.5);
	float veil = sin(UV.x * PI) * sin(UV.y * PI);
	ALBEDO = vec3(0.82, 0.63, 0.48);
	ALPHA = pow(max(wisps, 0.0), 3.0) * veil * 0.17;
}
"""

const MESH_HALF := 264
const MESH_STEP := 3

var _sky: ShaderMaterial
var _sun: DirectionalLight3D
var _environment: Environment
var _dusk := true


func _ready() -> void:
	_make_atmosphere()
	_make_ground()
	_make_landmarks()
	_make_survey_station()
	_make_dust()


func set_dusk(enabled: bool) -> void:
	_dusk = enabled
	if _sun == null:
		return
	_sun.rotation_degrees = Vector3(-8.5, -151.0, 0.0) if enabled else Vector3(-47.5, -151.0, 0.0)
	_sun.light_color = Color("#ffc18c") if enabled else Color("#fff1da")
	_sun.light_energy = 1.42 if enabled else 1.08
	_sky.set_shader_parameter("zenith", Color("#273753") if enabled else Color("#315e9d"))
	_sky.set_shader_parameter("horizon", Color("#b37e76") if enabled else Color("#c2d6e5"))
	_sky.set_shader_parameter("sun_haze", Color("#ffcf9f") if enabled else Color("#fff1db"))
	_sky.set_shader_parameter("ground", Color("#795d62") if enabled else Color("#aa9485"))
	_environment.ambient_light_color = Color("#a5a9d2") if enabled else Color("#c4d6ee")
	_environment.ambient_light_energy = 0.58 if enabled else 0.70
	_environment.fog_light_color = Color("#bd918c") if enabled else Color("#c8d6e0")
	_environment.fog_density = 0.0031 if enabled else 0.00165


func _make_atmosphere() -> void:
	_sky = ShaderMaterial.new()
	_sky.shader = preload("res://shaders/sky.gdshader")
	_sky.set_shader_parameter("cloud_cover", 0.46)
	_sky.set_shader_parameter("cumulus_height", 840.0)
	_sky.set_shader_parameter("cirrus_height", 3200.0)
	var sky := Sky.new()
	sky.sky_material = _sky
	_environment = Environment.new()
	_environment.background_mode = Environment.BG_SKY
	_environment.sky = sky
	_environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	_environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	_environment.tonemap_white = 4.0
	_environment.fog_enabled = true
	_environment.fog_sky_affect = 0.13
	_environment.fog_sun_scatter = 0.23
	var atmosphere := WorldEnvironment.new()
	atmosphere.environment = _environment
	add_child(atmosphere)
	_sun = DirectionalLight3D.new()
	_sun.name = "Sun"
	_sun.shadow_enabled = true
	_sun.directional_shadow_max_distance = 195.0
	_sun.light_angular_distance = 0.75
	add_child(_sun)
	set_dusk(_dusk)


func _dune(x: float, z: float, center: Vector2, height: float, reach: Vector2) -> float:
	var p := Vector2(x, z) - center
	p.x += sin(p.y * 0.045) * 11.0
	var ridge := maxf(0.0, 1.0 - absf(p.x) / reach.x)
	return height * ridge * ridge * exp(-pow(p.y / reach.y, 2.0))


func _height(x: float, z: float) -> float:
	var margin := smoothstep(54.0, 79.0, maxf(absf(x), absf(z)))
	var rolling := sin(x * 0.035 + z * 0.022) * sin(z * 0.042) * 1.35
	var dunes := _dune(x, z, Vector2(69.0, -98.0), 10.0, Vector2(30, 65))
	dunes += _dune(x, z, Vector2(95.0, -63.0), 12.0, Vector2(34, 64))
	dunes += _dune(x, z, Vector2(127.0, -108.0), 19.0, Vector2(55, 75))
	dunes += _dune(x, z, Vector2(169.0, -127.0), 26.0, Vector2(70, 91))
	dunes += _dune(x, z, Vector2(99.0, 85.0), 9.0, Vector2(42, 55))
	dunes += _dune(x, z, Vector2(-49.0, 101.0), 8.0, Vector2(55, 39))
	return margin * (rolling + dunes)


func _make_ground() -> void:
	var vertices := PackedVector3Array()
	var normals := PackedVector3Array()
	var triangles := PackedInt32Array()
	var grid := range(-MESH_HALF, MESH_HALF + 1, MESH_STEP)
	for z in grid:
		for x in grid:
			vertices.append(Vector3(x, _height(x, z), z))
			normals.append(Vector3(
				_height(x - 1, z) - _height(x + 1, z), 2.0,
				_height(x, z - 1) - _height(x, z + 1)
			).normalized())
	var width := grid.size()
	for row in range(width - 1):
		for column in range(width - 1):
			var i := row * width + column
			triangles.append_array([i, i + 1, i + width, i + 1, i + width + 1, i + width])
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = vertices
	arrays[Mesh.ARRAY_NORMAL] = normals
	arrays[Mesh.ARRAY_INDEX] = triangles
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	_place(mesh, _shader(GROUND_SHADER), Vector3.ZERO).name = "SaltBasin"
	var ground := StaticBody3D.new()
	ground.name = "BasinFloor"
	ground.position.y = -0.5
	var collider := CollisionShape3D.new()
	var shape := BoxShape3D.new()
	shape.size = Vector3(100.0, 1.0, 100.0)
	collider.shape = shape
	ground.add_child(collider)
	add_child(ground)


func _make_landmarks() -> void:
	var shale := _shader(STONE_SHADER)
	var distant := _shader(STONE_SHADER)
	distant.set_shader_parameter("deep_tone", Color("#492f45"))
	distant.set_shader_parameter("light_tone", Color("#a86e6f"))
	_mesa(Vector3(-32, 0, -163), Vector3(36, 13, 19), 1.2, distant)
	_mesa(Vector3(-10, 0, -204), Vector3(28, 19, 17), 3.0, distant)
	_mesa(Vector3(61, 0, -225), Vector3(65, 27, 22), 4.0, distant)
	_mesa(Vector3(139, 4, -244), Vector3(52, 33, 31), 2.5, distant)
	_mesa(Vector3(-97, -1, -113), Vector3(41, 28, 26), 0.2, shale)
	_mesa(Vector3(-74, -1, -83), Vector3(17, 18, 12), 2.9, shale)
	_mesa(Vector3(-55, -1, -97), Vector3(8, 15, 8), 3.8, shale)
	_mesa(Vector3(-125, -1, -51), Vector3(51, 24, 31), 1.3, shale)
	_mesa(Vector3(-133, -1, 51), Vector3(37, 26, 22), 4.4, shale)
	_mesa(Vector3(15, 0, 157), Vector3(53, 14, 33), 0.7, distant)
	for i in range(58):
		var angle := i * 2.39996323
		var distance := 64.0 + float((i * 13) % 66)
		var x := cos(angle) * distance
		var z := sin(angle) * distance
		if maxf(absf(x), absf(z)) < 55.0:
			continue
		var size := 0.37 + float((i * 29) % 32) * 0.075
		_mesa(Vector3(x, _height(x, z) - 0.26, z),
			Vector3(size * 1.45, size * 0.7, size), angle, shale)


func _mesa(center: Vector3, dimensions: Vector3, phase: float, material: Material) -> void:
	var surface := SurfaceTool.new()
	surface.begin(Mesh.PRIMITIVE_TRIANGLES)
	surface.set_smooth_group(-1)
	var rings: Array[PackedVector3Array] = []
	var levels := [0.0, 0.16, 0.37, 0.66, 0.87, 1.0]
	var widths := [1.0, 0.79, 0.64, 0.60, 0.56, 0.47]
	var sides := 13
	for level in range(levels.size()):
		var ring := PackedVector3Array()
		for i in range(sides):
			var a := TAU * float(i) / float(sides) + phase
			var edge := 1.0 + sin(a * 3.0 + phase) * 0.13 + cos(a * 5.0 + 1.2) * 0.11
			var radius: float = widths[level] * edge * (1.0 + sin(a * 7.0 + level) * 0.035)
			var y: float = levels[level] * (1.0 + sin(a * 2.0 + phase) * 0.055)
			ring.append(dimensions * Vector3(cos(a) * radius - y * 0.12, y, sin(a) * radius))
		rings.append(ring)
	for level in range(rings.size() - 1):
		for i in range(sides):
			var j := (i + 1) % sides
			var low := rings[level]
			var high := rings[level + 1]
			_triangle(surface, low[i], high[j], high[i])
			_triangle(surface, low[i], low[j], high[j])
	var crown := Vector3(-dimensions.x * 0.12, dimensions.y * 0.946, 0.0)
	for i in range(sides):
		_triangle(surface, crown, rings[-1][i], rings[-1][(i + 1) % sides])
	surface.generate_normals()
	_place(surface.commit(), material, center)


func _triangle(surface: SurfaceTool, a: Vector3, b: Vector3, c: Vector3) -> void:
	surface.add_vertex(a)
	surface.add_vertex(b)
	surface.add_vertex(c)


func _make_survey_station() -> void:
	var steel := _paint(Color("#303f49"))
	var board := _paint(Color("#243240"))
	var ochre := _paint(Color("#f4ac52"))
	var marker := Vector3(-17.5, 0.0, -52.8)
	for dx in [-1.14, 1.14]:
		_box(marker + Vector3(dx, 1.07, 0.0), Vector3(0.10, 2.14, 0.10), steel)
		_box(marker + Vector3(dx, 1.09, 0.0), Vector3(0.30, 0.10, 0.20), ochre)
	_box(marker + Vector3(0.0, 1.95, 0.0), Vector3(3.05, 0.69, 0.13), board)
	_box(marker + Vector3(0.0, 2.26, 0.069), Vector3(3.05, 0.07, 0.02), ochre)
	var label := Label3D.new()
	label.text = "SALINA DO NORTE"
	label.font_size = 95
	label.pixel_size = 0.0026
	label.modulate = Color("#fff0d6")
	label.outline_size = 0
	label.position = marker + Vector3(0, 1.93, 0.090)
	add_child(label)
	for z in [-54.0, -71.0, -88.0]:
		var y := _height(21.3, z)
		_box(Vector3(21.3, y + 0.51, z), Vector3(0.11, 1.03, 0.11), steel)
		_box(Vector3(21.3, y + 1.05, z), Vector3(0.37, 0.19, 0.14), ochre)
	_box(Vector3(-27.0, 0.72, -55.5), Vector3(0.14, 1.44, 0.13), steel)
	var solar := _box(Vector3(-27.0, 1.46, -55.5), Vector3(1.21, 0.09, 0.78), board)
	solar.rotation_degrees.x = 28.0


func _make_dust() -> void:
	for i in range(5):
		var material := _shader(DUST_SHADER)
		material.set_shader_parameter("phase", float(i) * 1.38)
		var strip := PlaneMesh.new()
		strip.size = Vector2(37.0 + i * 4.0, 7.0 + i)
		var x := -34.0 + i * 16.0
		var z := -36.0 - i * 6.0
		var wisps := _place(strip, material, Vector3(x, _height(x, z) + 0.15 + i * 0.03, z))
		wisps.rotation.y = -0.19
		wisps.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF


func _shader(code: String) -> ShaderMaterial:
	var material := ShaderMaterial.new()
	material.shader = Shader.new()
	material.shader.code = code
	return material


func _paint(color: Color) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.roughness = 0.73
	return material


func _box(center: Vector3, dimensions: Vector3, material: Material) -> MeshInstance3D:
	var mesh := BoxMesh.new()
	mesh.size = dimensions
	return _place(mesh, material, center)


func _place(mesh: Mesh, material: Material, center: Vector3) -> MeshInstance3D:
	var item := MeshInstance3D.new()
	item.mesh = mesh
	item.material_override = material
	item.position = center
	add_child(item)
	return item
