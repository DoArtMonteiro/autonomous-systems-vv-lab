extends Node3D
## Veículos de voo. O corpo é um modelo; as pernas são desenhadas a partir do contacto que o motor calcula.
## Dimensões de src/bin/vv_horizon/flight.rs, em metros, a partir do plano da tubeira.

const Stage := preload("res://scripts/stage.gd")
## hinge e strut: [raio, altura] da dobradiça e do apoio do amortecedor.
const SPECS := {
	"foguetao": {"height": 42.0, "radius": 1.85, "centre": 13.5, "foot": 8.6, "drop": 1.7, "thrust": 2.4, "stroke": 0.95, "hinge": [1.95, 1.9],
		"strut": [1.9, 8.6], "beam": 0.16, "wide": 0.95, "pad": 0.62, "flame": 1.0, "reach": 26.0, "jets": 7},
	"saltador": {"height": 13.0, "radius": 1.15, "centre": 4.4, "foot": 3.2, "drop": 0.9, "thrust": 2.6, "stroke": 0.62, "hinge": [1.36, 1.75],
		"strut": [1.28, 5.2], "beam": 0.06, "wide": 0.24, "pad": 0.34, "flame": 0.36, "reach": 9.0, "jets": 1},
	"modulo": {"height": 6.6, "radius": 2.3, "centre": 2.5, "foot": 4.7, "drop": 1.1, "thrust": 2.2, "stroke": 0.70, "hinge": [2.30, 1.35],
		"strut": [2.36, 2.15], "beam": 0.075, "wide": 0.42, "pad": 0.46, "flame": 0.45, "reach": 8.0, "jets": 1},
	# As pernas fazem parte do modelo e sobem com o amortecedor.
	"lm": {"height": 6.9, "radius": 2.1, "centre": 2.6, "foot": 4.18, "drop": 0.45, "thrust": 2.2, "stroke": 0.75, "pad": 0.5,
		"flame": 0.42, "reach": 9.0, "jets": 1, "legs": ["Leg_NE", "Leg_NW", "Leg_SW", "Leg_SE"], "rake": 0.457},
	"gannet": {"height": 24.0, "radius": 2.2, "centre": 9.0, "foot": 4.8, "drop": 1.1, "thrust": 2.3, "stroke": 0.80, "hinge": [2.25, 2.0],
		"strut": [2.25, 4.4], "beam": 0.11, "wide": 0.55, "pad": 0.52, "flame": 0.8, "reach": 18.0, "jets": 1},
}
## Modelos derivados de fontes da NASA, fora do repositório. O resumo impede a troca de ficheiros.
const DERIVED := {
	"lm": "2a3f286c6159bbad966cce581f8b63f271e4d4fc48ed07bec98b07d78595f2b4",
	"ingenuity": "cc11c016177ae012bb7a9c89a9be68586097ccdf93b76a53f68d5ac3bbf55a8a",
}

var spec := {}
var rotor := false
## Gasta bateria e não combustível.
var electric := false
var fixed := false
var terrain
var airless := false
var feet: Array[Vector3] = [Vector3.ZERO, Vector3.ZERO, Vector3.ZERO, Vector3.ZERO]
var _body := Node3D.new()
var _engine := Node3D.new()
var _plume := {}
var _legs: Array[Dictionary] = []
var _pads: Array[Node3D] = []
var _lamp := SpotLight3D.new()
var _dust: GPUParticles3D
## Flapes do Gannet; `state.tilt` diz quanto estão abertos.
var _flaps: Array[Node3D] = []


func build(name_: String, ground, look: Dictionary) -> bool:
	spec = SPECS[name_]
	fixed = spec.has("legs")
	terrain = ground
	airless = terrain.meta.air_g_m3 <= 0.0
	add_child(_body)
	if name_ == "foguetao":
		# O modelo do primeiro andar já existia. As pernas recolhidas dele ficam escondidas.
		var holder := Node3D.new()
		holder.rotation.z = PI / 2.0
		_body.add_child(holder)
		var made: Dictionary = Stage.build(holder)
		if made.model == null:
			return false
		for part in made.model.find_children("Legs*", "", true, false):
			part.visible = false
		made.plume.queue_free()
		made.light.queue_free()
	else:
		var model := _load(name_)
		if model == null:
			return false
		_body.add_child(model)
		for leg in spec.get("legs", []):
			_pads.append(model.find_child(leg, true, false))
		for i in 4:
			var flap := model.find_child("Flap_%d" % i, true, false) as Node3D
			if flap:
				_flaps.append(flap)
	_body.position.y = -spec.centre
	_body.add_child(_engine)
	_engine.scale = Vector3.ONE * spec.flame
	_plume = Stage.build_plume(_engine)
	for i in range(1, 7):
		_plume.jets[i].visible = spec.jets == 7
		_plume.eglows[i].visible = spec.jets == 7
	_plume.light.omni_range = 90.0 * spec.flame + 12.0
	if airless:
		# Sem atmosfera, o jato expande-se e perde brilho.
		_engine.scale *= Vector3(2.0, 1.0, 2.0)
		_plume.outer_mat.set_shader_parameter("intensity", 0.45)
		_plume.core_mat.set_shader_parameter("intensity", 0.7)
		_plume.core_mat.set_shader_parameter("diamonds", 0.0)
	if _pads.is_empty():
		for i in 4:
			_legs.append(_leg())
	_finish(look)
	return true


func _load(name_: String) -> Node3D:
	var file: String = preload("res://scripts/m28_places.gd").model(name_) if DERIVED.has(name_) else "res://assets/m28/" + name_ + ".glb"
	if DERIVED.has(name_) and FileAccess.get_sha256(file) != DERIVED[name_]:
		return null
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	return doc.generate_scene(state) as Node3D if doc.append_from_file(file, state) == OK else null


## Poeira e farol de aterragem. O marcador do destino é de m28_mission.gd.
func _finish(look: Dictionary) -> void:
	_dust = _cloud(Color(look.dust as String))
	add_child(_dust)
	_lamp.rotation.x = -PI / 2.0
	_lamp.position = Vector3(0.0, spec.centre * 0.35 - 0.1, -spec.radius * 1.15)
	_lamp.spot_range = 40.0 + spec.height * 6.0
	_lamp.spot_angle = 38.0
	_lamp.light_energy = 6.0 + spec.height * 0.8
	_lamp.light_color = Color("fff1da")
	_lamp.visible = false
	_body.add_child(_lamp)


func light(on: bool) -> void:
	_lamp.visible = on


static func _paint(color: Color, metal: float, rough: float) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.metallic = metal
	material.roughness = rough
	return material


func _leg() -> Dictionary:
	var carbon := _paint(Color(0.075, 0.078, 0.085), 0.25, 0.46)
	var steel := _paint(Color(0.68, 0.69, 0.71), 0.95, 0.26)
	var leg := {"shell": _part(_panel(), carbon), "left": _part(_tube(1.0, 0.75), carbon), "right": _part(_tube(1.0, 0.75), carbon),
		"sleeve": _part(_tube(1.0, 1.0), carbon), "rod": _part(_tube(0.62, 0.62), steel), "collar": _part(_tube(1.25, 1.25), steel),
		"ankle": _part(SphereMesh.new(), steel)}
	(leg.ankle.mesh as SphereMesh).radius = 1.0
	(leg.ankle.mesh as SphereMesh).height = 2.0
	var pad := CylinderMesh.new()
	pad.top_radius = 0.72
	pad.bottom_radius = 1.0
	pad.height = 0.34
	pad.radial_segments = 28
	leg.pad = _part(pad, _paint(Color(0.34, 0.35, 0.36), 0.7, 0.45))
	return leg


func _part(mesh: Mesh, material: Material) -> MeshInstance3D:
	var item := MeshInstance3D.new()
	item.mesh = mesh
	item.material_override = material
	_body.add_child(item)
	return item


## Tubo unitário ao longo de +y, com a base na origem.
func _tube(low: float, high: float) -> ArrayMesh:
	var shape := CylinderMesh.new()
	shape.bottom_radius = low
	shape.top_radius = high
	shape.height = 1.0
	shape.radial_segments = 16
	shape.rings = 1
	var arrays := shape.get_mesh_arrays()
	for i in arrays[Mesh.ARRAY_VERTEX].size():
		arrays[Mesh.ARRAY_VERTEX][i].y += 0.5
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return mesh


## Carenagem da perna: larga na dobradiça e estreita no pé, com nervura exterior.
func _panel() -> ArrayMesh:
	var tool := SurfaceTool.new()
	tool.begin(Mesh.PRIMITIVE_TRIANGLES)
	var rows := []
	for k in 9:
		var t := k / 8.0
		var w := lerpf(1.0, 0.22, pow(t, 0.8))
		rows.append([Vector3(-w, t, 0.0), Vector3(-w * 0.55, t, 0.34), Vector3(w * 0.55, t, 0.34), Vector3(w, t, 0.0), Vector3(0.0, t, -0.10)])
	tool.set_smooth_group(-1)
	for k in 8:
		for i in 5:
			var j := (i + 1) % 5
			for p in [rows[k][i], rows[k + 1][i], rows[k][j], rows[k][j], rows[k + 1][i], rows[k + 1][j]]:
				tool.add_vertex(p)
	tool.generate_normals()
	return tool.commit()


## Estica uma peça unitária entre dois pontos. `side` orienta a largura.
func _span(item: MeshInstance3D, a: Vector3, b: Vector3, wide: float, deep: float, side: Vector3) -> void:
	var along := b - a
	var length := maxf(along.length(), 0.001)
	var y := along / length
	var z := side.cross(y).normalized()
	item.transform = Transform3D(Basis(y.cross(z) * wide, y * length, z * deep), a)


func pose(state: Dictionary, clock: float, running: bool) -> void:
	position = state.position
	quaternion = state.attitude
	var up := basis.y
	# Recolhidos, dobram para o lado de fora da barriga.
	for flap in _flaps:
		flap.rotation.y = signf(flap.position.x) * (1.0 - state.tilt) * 1.25
	var open: float = state.legs * state.legs * (3.0 - 2.0 * state.legs)
	for i in 4:
		if _pads.is_empty():
			_pose_leg(i, open, state.stroke[i], state.feet[i])
		else:
			_pose_pad(i, state.stroke[i], state.feet[i])
	# Jato: para no solo e segue a inclinação da tubeira.
	_engine.quaternion = Quaternion(Vector3.UP, Vector3(state.gimbal.x, 1.0, -state.gimbal.y).normalized())
	var nozzle: Vector3 = position - up * spec.centre
	var clear: float = maxf(0.2, (nozzle.y - terrain.surface(nozzle.x, nozzle.z)) / maxf(up.y, 0.2))
	var length: float = spec.reach * (0.35 + 0.65 * state.throttle) * (1.35 if airless else 1.0) if state.throttle > 0.03 else 0.0
	Stage.set_plume(_plume, length / spec.flame, clock, clear / spec.flame, state.throttle)
	_plume.light.shadow_enabled = false
	_plume.light.light_energy *= 0.5 + 0.5 * state.throttle
	_sweep(nozzle - up * clear, state.throttle * clampf(1.15 - clear / (spec.reach * 1.5), 0.0, 1.0), running)


func _sweep(hit: Vector3, force: float, running: bool) -> void:
	_dust.global_transform = Transform3D(Basis(Quaternion(Vector3.UP, terrain.normal(hit.x, hit.z))), Vector3(hit.x, terrain.surface(hit.x, hit.z) + 0.15, hit.z))
	_dust.emitting = running and force > 0.04
	_dust.amount_ratio = clampf(force * 1.6, 0.05, 1.0)
	_dust.speed_scale = 1.0 if running else 0.0


## Perna que vem do modelo: sobe com o curso do amortecedor e o prato assenta no solo desenhado.
func _pose_pad(index: int, stroke: float, state: String) -> void:
	var out := Vector3([1, -1, -1, 1][index], 0, [-1, -1, 1, 1][index]) * sqrt(0.5)
	var rest: Vector3 = out * spec.foot - Vector3.UP * spec.drop
	# Haste telescópica (ML): o prato sobe o curso e recolhe segundo o eixo da escora.
	var rise: Vector3 = Vector3.UP - out * spec.get("rake", 0.0)
	var place := _body.to_global(rest + rise * stroke)
	if state in ["ground", "slide"]:
		var gap: float = terrain.height(place.x, place.z) - place.y
		stroke += gap / maxf(_body.global_basis.y.y, 0.5) if absf(gap) < 0.3 else 0.0
	_pads[index].position = rest + rise * stroke
	_pads[index].basis = Basis(out.cross(Vector3.UP), 0.35 if state == "broken" else 0.0)
	feet[index] = _pads[index].global_position


func _pose_leg(index: int, open: float, stroke: float, state: String) -> void:
	var leg := _legs[index]
	# Ordem do motor: nordeste, noroeste, sudoeste, sudeste. O norte da cena é -z.
	var out := Vector3([1, -1, -1, 1][index], 0, [-1, -1, 1, 1][index]) * sqrt(0.5)
	var side := Vector3(-out.z, 0.0, out.x)
	var hinge: Vector3 = out * spec.hinge[0] + Vector3.UP * spec.hinge[1]
	var rest: Vector3 = out * spec.foot - Vector3.UP * spec.drop
	var arm := rest - hinge
	var length := arm.length()
	var angle := atan2(arm.y, arm.dot(out))
	var foot := rest
	if state == "broken":
		angle += 0.75
		foot = hinge + (out * cos(angle) + Vector3.UP * sin(angle)) * length
	elif open < 1.0:
		angle = lerpf(deg_to_rad(88.0), angle, open)
		foot = hinge + (out * cos(angle) + Vector3.UP * sin(angle)) * length
	else:
		var place := _body.to_global(rest) + Vector3.UP * stroke
		if state in ["ground", "slide"]:
			# O motor dá o contacto; a arredondar ao milímetro, o prato assenta na malha desenhada.
			var level: float = terrain.height(place.x, place.z)
			place.y = level if absf(place.y - level) < 0.3 else place.y
		foot = _body.to_local(place)
	feet[index] = _body.to_global(foot)
	var beam: float = spec.beam
	var ankle := foot + (hinge - foot).normalized() * beam * 1.5 + Vector3.UP * beam
	_span(leg.shell, hinge, ankle, spec.wide * 0.8, beam * 2.6, side)
	_span(leg.left, hinge + side * spec.wide, ankle, beam, beam, side)
	_span(leg.right, hinge - side * spec.wide, ankle, beam, beam, side)
	var top: Vector3 = out * spec.strut[0] + Vector3.UP * spec.strut[1]
	var joint := hinge.lerp(ankle, 0.80)
	var gap := top.distance_to(joint)
	var reach := top.distance_to(hinge.lerp(rest, 0.80))
	var sleeve := minf(reach * 0.58, gap * 0.92)
	var middle := top + (joint - top) * (sleeve / maxf(gap, 0.01))
	_span(leg.sleeve, top, middle, beam * 0.95, beam * 0.95, side)
	_span(leg.collar, middle, middle + (joint - top).normalized() * beam * 0.8, beam * 0.95, beam * 0.95, side)
	_span(leg.rod, middle, joint, beam, beam, side)
	leg.ankle.transform = Transform3D(Basis.from_scale(Vector3.ONE * beam * 1.35), ankle)
	var level_up := Vector3.UP
	if state in ["ground", "slide"]:
		level_up = (_body.global_basis.inverse() * terrain.normal(feet[index].x, feet[index].z)).normalized()
	elif open < 1.0:
		level_up = (hinge - foot).normalized()
	leg.pad.transform = Transform3D(Basis(Quaternion(Vector3.UP, level_up)).scaled(Vector3(spec.pad, spec.pad * 0.8, spec.pad)), foot + level_up * spec.pad * 0.12)


## Poeira varrida pelo jato. Efeito visual; no vácuo segue em linha reta e não forma nuvem.
func _cloud(color: Color) -> GPUParticles3D:
	var size: float = spec.flame
	var emitter := GPUParticles3D.new()
	emitter.top_level = true
	emitter.amount = 420
	emitter.lifetime = 1.1 if airless else 2.8
	emitter.emitting = false
	emitter.visibility_aabb = AABB(Vector3(-70, -10, -70), Vector3(140, 60, 140))
	var process := ParticleProcessMaterial.new()
	process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_SPHERE
	process.emission_sphere_radius = 1.4 * size + 0.3
	process.direction = Vector3.RIGHT
	process.spread = 180.0
	# Sem ar, o solo levantado segue trajetórias rasantes e não faz nuvem.
	process.flatness = 0.985 if airless else 0.93
	process.initial_velocity_min = (18.0 if airless else 9.0) * sqrt(size)
	process.initial_velocity_max = (46.0 if airless else 24.0) * sqrt(size)
	process.gravity = Vector3(0, -terrain.meta.gravity_mm_s2 / 1000.0 * (1.0 if airless else 0.04), 0)
	process.damping_min = 0.0 if airless else 5.0
	process.damping_max = 0.0 if airless else 9.0
	process.scale_min = 0.5
	process.scale_max = 1.5
	var growth := CurveTexture.new()
	growth.curve = Curve.new()
	growth.curve.add_point(Vector2(0, 0.22))
	growth.curve.add_point(Vector2(1, 1.0))
	process.scale_curve = growth
	var fade := GradientTexture1D.new()
	fade.gradient = Gradient.new()
	fade.gradient.set_color(0, Color(color, 0.0))
	fade.gradient.set_color(1, Color(color, 0.0))
	fade.gradient.add_point(0.08, Color(color, 0.30 if airless else 0.42))
	fade.gradient.add_point(0.45, Color(color, 0.16 if airless else 0.24))
	process.color_ramp = fade
	emitter.process_material = process
	var quad := QuadMesh.new()
	quad.size = Vector2.ONE * (2.6 if airless else 9.0) * sqrt(size)
	var material := StandardMaterial3D.new()
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	material.vertex_color_use_as_albedo = true
	material.shading_mode = BaseMaterial3D.SHADING_MODE_PER_VERTEX
	material.proximity_fade_enabled = true
	material.proximity_fade_distance = 1.5
	# Uma partícula colada à câmara cobria o ecrã com um disco.
	material.distance_fade_mode = BaseMaterial3D.DISTANCE_FADE_PIXEL_ALPHA
	material.distance_fade_min_distance = 2.0
	material.distance_fade_max_distance = 16.0
	var puff := GradientTexture2D.new()
	puff.fill = GradientTexture2D.FILL_RADIAL
	puff.fill_from = Vector2(0.5, 0.5)
	puff.fill_to = Vector2(0.5, 0.0)
	puff.gradient = Gradient.new()
	puff.gradient.set_color(0, Color.WHITE)
	puff.gradient.set_color(1, Color(1, 1, 1, 0))
	material.albedo_texture = puff
	quad.material = material
	emitter.draw_pass_1 = quad
	emitter.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	return emitter


func apply(detail: float) -> void:
	_plume.haze.visible = detail > 0.5
	_dust.amount = int(420 * lerpf(0.45, 1.0, detail))


func fingerprint() -> String:
	var text := var_to_str(global_transform)
	for part in _pads + _flaps:
		text += var_to_str(part.global_transform)
	for leg in _legs:
		text += var_to_str(leg.pad.global_transform) + var_to_str(leg.rod.global_transform)
	return text
