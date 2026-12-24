extends Node3D
## Rastos e poeira. Os rastos são função dos estados registados até ao cursor; a poeira é decorativa.

const Suspension := preload("res://scripts/m25_suspension.gd")
const LANES: Array[Vector2] = [Vector2(-1.10, -1.1647), Vector2(1.10, -1.1647), Vector2(-1.10, -0.09), Vector2(1.10, -0.09)]
const WIDTH := 0.46
const SPACING := 0.14
const CHUNK := 90

var terrain
var _material := ShaderMaterial.new()
var _lanes := []
var _built := -1
var _dust: Array[GPUParticles3D] = []


func build(source) -> void:
	terrain = source
	_material.shader = preload("res://shaders/m25_track.gdshader")
	for lane in LANES:
		_lanes.append({"offset": lane, "rows": [], "node": null, "last": null, "length": 0.0, "nodes": []})
	for i in 4:
		_dust.append(_emitter())


func clear() -> void:
	_built = -1
	for lane in _lanes:
		for node in lane.nodes:
			node.queue_free()
		lane.nodes = []
		lane.node = null
		lane.rows = []
		lane.last = null
		lane.length = 0.0


## Constrói até ao passo do cursor. Um recuo reconstrói desde o início.
func follow(frames: Array, cursor: float, current: Dictionary) -> void:
	var index := mini(int(cursor), frames.size() - 1)
	if index < _built:
		clear()
	while _built < index:
		_built += 1
		for lane in _lanes:
			_extend(lane, frames[_built])
	for lane in _lanes:
		_draw_lane(lane, current)


func _extend(lane: Dictionary, frame: Dictionary) -> void:
	var p := _place(lane.offset, frame)
	if lane.last == null:
		lane.last = p
		return
	var gap: float = lane.last.distance_to(p)
	if gap < SPACING:
		return
	var direction: Vector2 = (p - lane.last) / gap
	var count := int(gap / SPACING)
	for i in count:
		lane.length += SPACING
		lane.last += direction * SPACING
		lane.rows.append(_row(lane, lane.last, direction, frame))
		if lane.rows.size() >= CHUNK:
			_flush(lane, lane.rows)
			lane.node = null
			lane.rows = [lane.rows.back()]


func _place(offset: Vector2, frame: Dictionary) -> Vector2:
	var s := sin(frame.yaw)
	var c := cos(frame.yaw)
	return Vector2(frame.x + offset.x * c + offset.y * s, frame.z + offset.x * s - offset.y * c)


func _row(lane: Dictionary, at: Vector2, direction: Vector2, frame: Dictionary) -> Dictionary:
	var across := Vector2(-direction.y, direction.x) * WIDTH / 2.0
	var points := PackedVector3Array()
	for k in 5:
		var p := at + across * (k / 2.0 - 1.0)
		points.append(Vector3(p.x, terrain.height(p.x, p.y) + 0.006, p.y))
	# Em linha reta, as rodas do meio pisam o mesmo rasto e não o duplicam.
	var share := 1.0 if lane.offset.y < -1.0 else clampf(absf(frame.curve) * 7.0 + frame.pivot, 0.0, 1.0)
	var strength: float = share * (0.34 + 0.5 * terrain.sand(at.x, at.y))
	return {"points": points, "length": lane.length, "strength": strength}


func _draw_lane(lane: Dictionary, current: Dictionary) -> void:
	if lane.last == null or lane.rows.is_empty():
		return
	var p := _place(lane.offset, current)
	var gap: float = lane.last.distance_to(p)
	var rows: Array = lane.rows
	if gap > 0.03 and gap < 0.8:
		rows = rows.duplicate()
		var tail := _row(lane, p, (p - lane.last) / gap, current)
		tail.length = lane.length + gap
		rows.append(tail)
	_flush(lane, rows)


func _flush(lane: Dictionary, rows: Array) -> void:
	if rows.size() < 2:
		return
	var vertices := PackedVector3Array()
	var uvs := PackedVector2Array()
	var colors := PackedColorArray()
	var indices := PackedInt32Array()
	for j in rows.size():
		var row: Dictionary = rows[j]
		vertices.append_array(row.points)
		for k in 5:
			uvs.append(Vector2(k / 4.0, row.length))
			colors.append(Color(row.strength, 0, 0))
			if j > 0 and k > 0:
				var a := j * 5 + k
				indices.append_array([a - 6, a - 5, a - 1, a - 1, a - 5, a])
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = vertices
	arrays[Mesh.ARRAY_TEX_UV] = uvs
	arrays[Mesh.ARRAY_COLOR] = colors
	arrays[Mesh.ARRAY_INDEX] = indices
	if lane.node == null:
		lane.node = MeshInstance3D.new()
		lane.node.mesh = ArrayMesh.new()
		lane.node.material_override = _material
		lane.node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		add_child(lane.node)
		lane.nodes.append(lane.node)
	lane.node.mesh.clear_surfaces()
	lane.node.mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)


func dust(suspension, state: Dictionary, running: bool) -> void:
	for i in 4:
		var emitter := _dust[i]
		var hub: Vector3 = suspension.hubs[[0, 3, 2, 5][i]]
		emitter.global_position = hub - Vector3.UP * 0.2
		var loose: float = 0.25 + 0.75 * terrain.sand(hub.x, hub.z)
		var effort: float = clampf(absf(state.speed) / 3.0, 0.0, 1.0) * 0.55 + state.slip * clampf(absf(state.wheel) / 1.5, 0.0, 1.0)
		emitter.emitting = running and effort * loose > 0.06
		emitter.amount_ratio = clampf(effort * loose, 0.05, 1.0)
		emitter.speed_scale = 1.0 if running else 0.0
		var back := Vector3(-sin(state.yaw), 0.0, cos(state.yaw)) * signf(state.wheel)
		(emitter.process_material as ParticleProcessMaterial).direction = back + Vector3.UP * (0.55 + state.slip * 0.4)


func _emitter() -> GPUParticles3D:
	var emitter := GPUParticles3D.new()
	emitter.amount = 130
	emitter.lifetime = 1.9
	emitter.local_coords = false
	emitter.emitting = false
	emitter.visibility_aabb = AABB(Vector3(-12, -3, -12), Vector3(24, 10, 24))
	var process := ParticleProcessMaterial.new()
	process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	process.emission_box_extents = Vector3(0.18, 0.02, 0.18)
	process.spread = 32.0
	process.initial_velocity_min = 0.25
	process.initial_velocity_max = 1.15
	process.gravity = Vector3(0.25, -0.45, 0.1)
	process.damping_min = 0.4
	process.damping_max = 0.9
	process.scale_min = 0.5
	process.scale_max = 1.5
	var growth := CurveTexture.new()
	growth.curve = Curve.new()
	growth.curve.add_point(Vector2(0, 0.25))
	growth.curve.add_point(Vector2(1, 1.0))
	process.scale_curve = growth
	var fade := GradientTexture1D.new()
	fade.gradient = Gradient.new()
	fade.gradient.set_color(0, Color(0.80, 0.62, 0.48, 0.42))
	fade.gradient.set_color(1, Color(0.82, 0.66, 0.53, 0.0))
	process.color_ramp = fade
	emitter.process_material = process
	var quad := QuadMesh.new()
	quad.size = Vector2(0.75, 0.75)
	var material := StandardMaterial3D.new()
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.billboard_mode = BaseMaterial3D.BILLBOARD_PARTICLES
	material.vertex_color_use_as_albedo = true
	material.shading_mode = BaseMaterial3D.SHADING_MODE_PER_VERTEX
	material.proximity_fade_enabled = true
	material.proximity_fade_distance = 0.4
	var puff := GradientTexture2D.new()
	puff.fill = GradientTexture2D.FILL_RADIAL
	puff.fill_from = Vector2(0.5, 0.5)
	puff.fill_to = Vector2(0.5, 0.0)
	puff.gradient = Gradient.new()
	puff.gradient.set_color(0, Color(1, 1, 1, 1))
	puff.gradient.set_color(1, Color(1, 1, 1, 0))
	material.albedo_texture = puff
	quad.material = material
	emitter.draw_pass_1 = quad
	emitter.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(emitter)
	return emitter
