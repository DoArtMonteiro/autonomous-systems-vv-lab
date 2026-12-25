extends "res://scripts/m23_world.gd"

const SCAN := "res://assets/cc0/ground/Ground079L/Ground079L"
const ROCK_BEDS := [
	[Vector2(0.0, 1.0), Vector2(0.18, 0.94), Vector2(0.37, 0.83), Vector2(0.45, 0.69),
		Vector2(0.57, 0.71), Vector2(0.66, 0.60), Vector2(0.81, 0.53),
		Vector2(0.85, 0.57), Vector2(0.97, 0.53), Vector2(1.0, 0.43)],
	[Vector2(0.0, 1.0), Vector2(0.24, 0.79), Vector2(0.45, 0.62), Vector2(0.50, 0.52),
		Vector2(0.66, 0.49), Vector2(0.71, 0.34), Vector2(0.88, 0.31), Vector2(1.0, 0.14)],
	[Vector2(0.0, 1.0), Vector2(0.38, 0.86), Vector2(0.76, 0.56), Vector2(1.0, 0.29)],
]

const BASIN_MATERIAL := """
shader_type spatial;

uniform sampler2D soil_color : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D soil_normal : hint_normal, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D soil_roughness : filter_linear_mipmap_anisotropic, repeat_enable;
varying vec3 world_p;

float grain(vec2 p) {
	vec2 q = fract(p * vec2(0.1031, 0.11369));
	q += dot(q, q.yx + 19.19);
	return fract(q.x * q.y);
}

float bed(vec2 p) {
	vec2 i = floor(p);
	vec2 t = smoothstep(vec2(0.0), vec2(1.0), fract(p));
	return mix(mix(grain(i), grain(i + vec2(1.0, 0.0)), t.x),
		mix(grain(i + vec2(0.0, 1.0)), grain(i + vec2(1.0)), t.x), t.y);
}

void vertex() {
	world_p = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 p = vec2(world_p.x, -world_p.z);
	float basin = 1.0 - smoothstep(0.67, 1.10, length((p - vec2(-15.0, 13.0)) / vec2(74.0, 110.0)));
	float plain = bed(p * 0.056);
	float apron = bed(p * 0.21 + plain * 0.75);
	float tile_blend = 0.24 + apron * 0.52;
	vec2 fine = p / 1.7;
	vec2 coarse = p / 6.1 + vec2(0.41, 0.73);
	vec3 soil = mix(texture(soil_color, fine).rgb, texture(soil_color, coarse).rgb, tile_blend);
	float scan_luma = dot(soil, vec3(0.2126, 0.7152, 0.0722));
	vec3 scree = mix(vec3(0.17, 0.084, 0.046), vec3(0.42, 0.24, 0.13), plain * 0.65 + apron * 0.35);
	vec3 salt = mix(vec3(0.36, 0.30, 0.23), vec3(0.65, 0.58, 0.47), plain * 0.58 + apron * 0.42);
	float crust = bed(p * 1.42 + plain * 0.72);
	float seams = 1.0 - smoothstep(0.008, 0.078, abs(crust - 0.45));
	float crest = sin(dot(p, vec2(3.1, -1.32)) + apron * 7.5);
	float rut_x = p.x - sin(-p.y * 0.035) * 2.1;
	float ruts = 1.0 - smoothstep(0.065, 0.24, abs(abs(rut_x) - 0.86));
	ruts *= smoothstep(-48.0, -28.0, p.y) * (1.0 - smoothstep(11.0, 21.0, p.y));
	ALBEDO = mix(scree * (1.0 + crest * 0.055), salt * (1.0 - seams * 0.16), basin);
	ALBEDO *= (0.74 + clamp(scan_luma * 1.45, 0.03, 0.48)) * (1.0 - ruts * 0.14);
	vec2 relief = mix(texture(soil_normal, fine).xy, texture(soil_normal, coarse).xy, tile_blend) * 2.0 - 1.0;
	vec3 world_relief = vec3(relief.x, 0.0, -relief.y);
	vec3 bump = mat3(VIEW_MATRIX) * world_relief;
	NORMAL = normalize(NORMAL + (bump - NORMAL * dot(bump, NORMAL)) * mix(0.64, 0.40, basin));
	ROUGHNESS = clamp(0.73 + texture(soil_roughness, fine).r * 0.23 + seams * basin * 0.05, 0.0, 1.0);
	SPECULAR = mix(0.24, 0.35, basin);
}
"""

const OUTCROP_MATERIAL := """
shader_type spatial;

varying vec3 world_p;
varying vec4 face_tint;

void vertex() {
	world_p = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	face_tint = COLOR;
}

void fragment() {
	vec3 p = world_p;
	float warped = p.y + p.x * 0.058 - p.z * 0.036 + sin(p.z * 0.094 + p.x * 0.14) * 0.22;
	float bed_phase = warped * 0.72 + sin(warped * 0.25) * 0.45;
	float strata = smoothstep(-0.49, 0.34, sin(bed_phase) + sin(bed_phase * 2.3) * 0.34);
	float joint = abs(sin(warped * 1.84 + sin(warped * 0.74) * 0.51));
	float silt = 1.0 - smoothstep(0.045, 0.29, joint);
	float lamina = sin(warped * 16.3 + sin(dot(p.xz, vec2(0.29, 0.23))) * 0.82);
	lamina *= 1.0 - smoothstep(0.13, 0.48, fwidth(warped * 16.3));
	float fissure = abs(sin(p.x * 0.82 - p.z * 0.29 + p.y * 0.15 + sin(p.x * 0.37)));
	float cleft = 1.0 - smoothstep(0.045, 0.16, fissure);
	float weathering = sin(dot(p, vec3(0.74, 0.29, 0.68))) * sin(dot(p, vec3(0.24, 0.88, -0.51)));
	vec3 iron = vec3(0.25, 0.074, 0.037);
	vec3 sandstone = vec3(0.55, 0.29, 0.152);
	vec3 clay = vec3(0.14, 0.082, 0.084);
	ALBEDO = mix(iron, sandstone, strata * 0.80 + 0.10);
	ALBEDO = mix(ALBEDO, clay, silt * 0.62 + cleft * 0.17);
	ALBEDO *= face_tint.rgb * (0.98 + weathering * 0.12 + lamina * 0.085);
	vec3 shear = vec3(cleft * 0.55, cos(bed_phase) * 0.15 + lamina * 0.13, weathering * 0.10);
	vec3 bump = mat3(VIEW_MATRIX) * shear;
	NORMAL = normalize(NORMAL + bump - NORMAL * dot(bump, NORMAL));
	ROUGHNESS = 0.82 + silt * 0.12;
	SPECULAR = 0.24;
	AO = 1.0 - silt * 0.18 - cleft * 0.15;
}
"""


func set_dusk(enabled: bool) -> void:
	super.set_dusk(enabled)
	if _sun == null:
		return
	_sun.rotation_degrees = Vector3(-13.0, -131.0, 0.0) if enabled else Vector3(-49.0, -131.0, 0.0)
	_sun.light_color = Color("#ffc18b") if enabled else Color("#fff1da")
	_sun.light_energy = 1.72 if enabled else 1.25
	_environment.ambient_light_color = Color("#acb9dd") if enabled else Color("#ceddf3")
	_environment.ambient_light_energy = 0.55 if enabled else 0.67
	_environment.fog_light_color = Color("#c4a4a2") if enabled else Color("#cfdae4")
	_environment.fog_density = 0.0022 if enabled else 0.00155


func _make_atmosphere() -> void:
	super._make_atmosphere()
	_environment.ssao_enabled = true
	_environment.ssao_radius = 1.9
	_environment.ssao_intensity = 1.30
	_environment.ssao_power = 1.22
	_environment.fog_sky_affect = 0.19
	_environment.fog_sun_scatter = 0.33
	_sun.directional_shadow_max_distance = 230.0
	_sun.light_angular_distance = 0.85


func _make_ground() -> void:
	super._make_ground()
	var material := _shader(BASIN_MATERIAL)
	material.set_shader_parameter("soil_color", _texture(SCAN + "_albedo.jpg"))
	material.set_shader_parameter("soil_normal", _texture(SCAN + "_normal_gl.jpg"))
	material.set_shader_parameter("soil_roughness", _texture(SCAN + "_roughness.jpg"))
	var basin := get_node("SaltBasin") as MeshInstance3D
	basin.material_override = material
	_scatter()


func _make_landmarks() -> void:
	var rock := _shader(OUTCROP_MATERIAL)
	var escarpments := _rock_surface()
	_outcrop(escarpments, Vector2(-105, -79), Vector3(43, 29, 30), 0.31, 0)
	_outcrop(escarpments, Vector2(-87, -106), Vector3(27, 38, 22), 0.78, 0)
	_outcrop(escarpments, Vector2(-78, -61), Vector3(19, 17, 21), 0.37, 1)
	_outcrop(escarpments, Vector2(-70, -89), Vector3(11, 23, 12), 1.16, 1)
	_outcrop(escarpments, Vector2(-140, -41), Vector3(42, 23, 36), 0.80, 0)
	_outcrop(escarpments, Vector2(-125, 45), Vector3(43, 21, 33), 1.06, 1)
	_place(escarpments.commit(), rock, Vector3.ZERO).name = "WesternEscarpment"

	var buttes := _rock_surface()
	_outcrop(buttes, Vector2(-60, -165), Vector3(38, 17, 18), 0.21, 1)
	_outcrop(buttes, Vector2(-22, -178), Vector3(30, 13, 16), 0.68, 0)
	_outcrop(buttes, Vector2(32, -222), Vector3(58, 23, 24), 0.39, 0)
	_outcrop(buttes, Vector2(94, -228), Vector3(25, 30, 18), 0.57, 1)
	_outcrop(buttes, Vector2(84, -132), Vector3(30, 18, 19), 1.90, 1)
	_outcrop(buttes, Vector2(105, -148), Vector3(32, 24, 17), 1.75, 0)
	_outcrop(buttes, Vector2(123, 80), Vector3(38, 19, 24), 0.92, 0)
	_outcrop(buttes, Vector2(8, 151), Vector3(58, 14, 30), 0.78, 1)
	_place(buttes.commit(), rock, Vector3.ZERO).name = "DistantButtes"

	var scree := _rock_surface()
	_talus(scree, Vector2(-83, -82), Vector2(29, 42), 1.08, 79)
	_talus(scree, Vector2(-115, -24), Vector2(38, 50), 2.26, 50)
	_talus(scree, Vector2(-97, 37), Vector2(34, 39), 0.70, 59)
	_talus(scree, Vector2(78, -112), Vector2(31, 30), 1.78, 56)
	_talus(scree, Vector2(98, 63), Vector2(36, 41), 2.56, 49)
	_place(scree.commit(), rock, Vector3.ZERO).name = "TalusAndAlluvialFans"


func _rock_surface() -> SurfaceTool:
	var surface := SurfaceTool.new()
	surface.begin(Mesh.PRIMITIVE_TRIANGLES)
	surface.set_smooth_group(-1)
	return surface


func _outcrop(surface: SurfaceTool, center: Vector2, dimensions: Vector3, phase: float, profile: int) -> void:
	var rings: Array[PackedVector3Array] = []
	var beds: Array = ROCK_BEDS[profile]
	var sides := 7 if profile == 2 else 13
	var footing := _height(center.x, center.y)
	for level in range(beds.size()):
		var bed: Vector2 = beds[level]
		var ring := PackedVector3Array()
		for i in range(sides):
			var angle := TAU * float(i) / float(sides) + phase + 0.13 * sin(i * 6.7 + phase)
			var flank := 1.0 + 0.20 * sin(i * 2.3 + phase) + 0.10 * cos(i * 0.72 + phase)
			var erosion := 1.0 + 0.14 * sin(i * 3.32 + level * 0.71) * bed.x
			var offset := Vector2(cos(angle) * dimensions.x, sin(angle) * dimensions.z) * bed.y * flank * erosion
			offset += Vector2(-0.27, 0.17) * Vector2(dimensions.x, dimensions.z) * bed.x * bed.x
			var p := center + offset
			var crown := footing + dimensions.y * bed.x
			var y := crown - offset.x * 0.058 + offset.y * 0.036
			y += dimensions.y * bed.x * (0.068 * sin(i * 1.46 + phase))
			if level == 0:
				y = _height(p.x, p.y) - clampf(dimensions.y * 0.29, 0.03, 3.6)
			ring.append(Vector3(p.x, y, p.y))
		rings.append(ring)
	_face_rings(surface, rings, sides, phase)


func _face_rings(surface: SurfaceTool, rings: Array[PackedVector3Array], sides: int, phase: float) -> void:
	for level in range(rings.size() - 1):
		var lower := rings[level]
		var upper := rings[level + 1]
		for i in range(sides):
			var j := (i + 1) % sides
			var stain := 0.91 + 0.11 * sin(i * 1.73 + phase) + 0.045 * cos(level * 1.6 + i * 0.25)
			_rock_face(surface, lower[i], upper[j], upper[i], stain)
			_rock_face(surface, lower[i], lower[j], upper[j], stain * 0.98)
	var crown := Vector3.ZERO
	for vertex in rings[-1]:
		crown += vertex
	crown /= float(sides)
	for i in range(sides):
		_rock_face(surface, crown, rings[-1][i], rings[-1][(i + 1) % sides], 1.08)


func _rock_face(surface: SurfaceTool, a: Vector3, b: Vector3, c: Vector3, stain: float) -> void:
	var normal := (c - a).cross(b - a).normalized()
	for vertex in [a, b, c]:
		surface.set_color(Color(stain, stain * 0.97, stain * 0.94))
		surface.set_normal(normal)
		surface.add_vertex(vertex)


func _talus(surface: SurfaceTool, center: Vector2, reach: Vector2, phase: float, count: int) -> void:
	for i in range(count):
		var angle := i * 2.39996323 + phase
		var spread := sqrt((float(i) + 0.5) / float(count))
		var p := center + Vector2(cos(angle), sin(angle)) * reach * spread
		if maxf(absf(p.x), absf(p.y)) < 51.0:
			continue
		var fraction := float((i * 17 + 3) % 29) / 28.0
		var scale := (0.15 + 3.0 * pow(fraction, 4.1)) * (1.0 - 0.72 * spread)
		var dimensions := Vector3(scale * (0.92 + 0.48 * absf(cos(i * 4.1))),
			scale * (0.37 + 0.45 * absf(sin(i * 2.7))), scale)
		_outcrop(surface, p, dimensions, angle, 2)

func _texture(path: String) -> Texture2D:
	var scan := Image.load_from_file(path)
	scan.generate_mipmaps()
	return ImageTexture.create_from_image(scan)

func _scatter() -> void:
	var shape := SphereMesh.new()
	shape.radial_segments = 6
	shape.rings = 3
	var pebble := StandardMaterial3D.new()
	pebble.vertex_color_use_as_albedo = true
	pebble.roughness = 0.96
	shape.material = pebble
	var bed := MultiMesh.new()
	bed.transform_format = MultiMesh.TRANSFORM_3D
	bed.use_colors = true
	bed.mesh = shape
	bed.instance_count = 16500
	for i in bed.instance_count:
		var j := float(i / 30)
		var a := i*2.39996
		var r := 0.082*(i%30)
		var x := 47.0*sin(j*2.815)+cos(a)*r
		var z := 47.0*cos(j*1.178)+sin(a)*r
		var k := 0.025+0.19*pow(0.5+0.5*cos(i*71.74),5)
		var scale_xyz := Vector3(k,k*0.32,k*(0.6+0.2*sin(a)))
		var basis_xyz := Basis(Vector3.UP,a)*Basis(Vector3.RIGHT,0.22*sin(a))*Basis.from_scale(scale_xyz)
		bed.set_instance_transform(i,Transform3D(basis_xyz,Vector3(x,-0.002,z)))
		bed.set_instance_color(i,Color("584339").lerp(Color("c9ac85"),0.5+0.49*sin(i*31.7)))
	var field := MultiMeshInstance3D.new()
	field.multimesh = bed
	add_child(field)
