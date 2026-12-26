extends "res://scripts/m25_tracks.gd"
## Rastos e poeira com a largura e a posição das rodas de cada veículo. No ar não deixa rasto.

var width := 0.46
## Altura do lugar registado sobre o solo, quando o veículo se inclina e o rasto não fica por baixo.
var drop := 0.0
## Lagartas: cada lado anda à sua velocidade e levanta neve mesmo a rodar no lugar.
var churn := false


func lay(source, lanes: Array, wide: float) -> void:
	width = wide
	terrain = source
	_material.shader = preload("res://shaders/m28_track.gdshader")
	for lane in lanes:
		_lanes.append({"offset": lane, "rows": [], "node": null, "last": null, "length": 0.0, "nodes": []})
	# Pneus mais largos do que os dos buggies levantam nuvens proporcionalmente maiores.
	var grow := maxf(1.0, wide / 0.32)
	# A mota levanta pouco, e as nuvens das lagartas não podem tapar o veículo.
	if drop > 0.0:
		grow = 1.2 if churn else 0.55
	for i in 4:
		var emitter := _emitter()
		(emitter.draw_pass_1 as QuadMesh).size *= grow
		(emitter.process_material as ParticleProcessMaterial).emission_box_extents *= grow
		emitter.visibility_aabb = AABB(emitter.visibility_aabb.position * grow, emitter.visibility_aabb.size * grow)
		_dust.append(emitter)


func _place(offset: Vector2, frame: Dictionary) -> Vector2:
	var at := super._place(offset, frame)
	if drop <= 0.0:
		return at
	var up: Vector3 = frame.attitude * Vector3.UP
	return at - Vector2(up.x, up.z) * drop


func _row(lane: Dictionary, at: Vector2, direction: Vector2, frame: Dictionary) -> Dictionary:
	var across := Vector2(-direction.y, direction.x) * width / 2.0
	var points := PackedVector3Array()
	for k in 5:
		var p := at + across * (k / 2.0 - 1.0)
		points.append(Vector3(p.x, terrain.height(p.x, p.y) + 0.006, p.y))
	var share := 1.0 if lane.offset.y < 0.0 else clampf(absf(frame.curve) * 7.0 + frame.pivot, 0.0, 1.0)
	if frame.get("ground", 15) == 0:
		share = 0.0
	return {"points": points, "length": lane.length, "strength": share * (0.34 + 0.5 * terrain.sand(at.x, at.y))}


## `hubs` são os centros das quatro rodas: frente esquerda e direita, trás esquerda e direita.
func kick(hubs: Array[Vector3], radius: float, state: Dictionary, running: bool) -> void:
	for i in 4:
		var emitter := _dust[i]
		var hub := hubs[i]
		emitter.global_position = hub - Vector3.UP * radius * 0.8
		var loose: float = 0.35 + 0.65 * terrain.sand(hub.x, hub.z)
		var pace: float = maxf(absf(state.speed), absf(state.wheels[i])) if churn else absf(state.speed)
		var effort: float = clampf(pace / (4.0 if churn else 9.0), 0.0, 1.0) * 0.8 + state.slip * clampf(absf(state.wheels[i]) / 3.0, 0.0, 1.0)
		var down := (int(state.ground) >> i & 1) == 1
		# Uma lagarta atira a neve por trás: a ponta da frente, no sentido em que anda, não levanta nada.
		if churn and absf(state.speed) > 0.3 and (i < 2) == (state.speed > 0.0):
			down = false
		# Na mota, as duas metades de cada pneu são o mesmo sítio: basta um emissor por roda.
		if drop > 0.0 and not churn and i % 2 == 1:
			down = false
		emitter.emitting = running and down and effort * loose > 0.05
		emitter.amount_ratio = clampf(effort * loose * 1.3, 0.05, 1.0)
		emitter.speed_scale = 1.0 if running else 0.0
		var back := Vector3(-sin(state.yaw), 0.0, cos(state.yaw)) * signf(state.wheels[i] if churn else state.wheel)
		var process := emitter.process_material as ParticleProcessMaterial
		process.direction = back + Vector3.UP * (0.6 + state.slip * 0.4)
		process.initial_velocity_max = 1.15 + absf(state.wheel) * 0.22
