extends "res://scripts/m28_flight_timeline.gd"
## Cronologia dos veículos de quatro rodas. Partilha o referencial e a interpolação do voo.

const WHEEL_STEPS := 18000
const WHEEL_PHASES := ["driver", "cruise", "align", "back", "stuck", "arrived", "tipped"]
const WHEEL_CAUSES := ["none", "failure", "slope", "edge", "stone", "water"]
const ROWS := {"place": [3, 1500000], "attitude": [4, 1000100], "velocity": [3, 100000], "spin": [3, 30000],
	"wheel": [4, 60000], "travel": [4, 40000000], "stroke": [4, 1100], "goal": [2, 1500000]}
const CELLS := {"speed": 100000, "curve": 1000, "ground": 63, "slip": 1000, "grip": 1000, "grade": 20000, "cross": 20000,
	"sand": 1000, "attempts": 18000}


## O corpo muda o nome de alguns acontecimentos; nas lagartas, também o que conta como rodar no lugar.
var body := ""


func steps() -> int:
	return WHEEL_STEPS


## Campos do M31, só nos barcos e no andarilho. Null se forem inválidos.
func _motion(raw: Dictionary) -> Variant:
	var found := {}
	if raw.has("wind"):
		if not _list(raw.wind, 2, 60000):
			return null
		found.wind = Vector3(raw.wind[0], 0.0, -raw.wind[1]) / 1000.0
	if raw.has("trim"):
		if not _whole(raw.trim, 1000) or raw.trim < 0:
			return null
		found.trim = raw.trim / 1000.0
	if raw.has("feet"):
		if not raw.feet is Array or raw.feet.size() != 6 or not raw.feet.all(func(f): return _list(f, 3, 1500000)):
			return null
		found.feet = raw.feet.map(_scene)
	return found


## A cronologia do voo, de que esta deriva, conta como viagem tudo o que não está pousado.
func _travelling(frame: Dictionary) -> bool:
	return _driving(frame)


func read(raw: Variant, light := "day", latency := 0.0) -> Dictionary:
	if not raw is Dictionary or raw.get("tick") != frames.size() or frames.size() > WHEEL_STEPS:
		return {}
	for field in ROWS:
		if not _list(raw.get(field), ROWS[field][0], ROWS[field][1]):
			return {}
	for field in CELLS:
		if not _whole(raw.get(field), CELLS[field]):
			return {}
	if raw.ground < 0 or typeof(raw.get("traction_loss")) != TYPE_BOOL:
		return {}
	if not PILOTS.has(raw.get("mode")) or raw.get("phase") not in WHEEL_PHASES or raw.get("cause") not in WHEEL_CAUSES:
		return {}
	var q: Array = raw.attitude
	var turn := Quaternion(q[1], q[3], -q[2], q[0])
	if absf(turn.length() / 1e6 - 1.0) > 0.001:
		return {}
	var route = _route(raw)
	var motion = _motion(raw)
	if route == null or motion == null:
		return {}
	var state := {"tick": int(raw.tick), "position": _scene(raw.place), "attitude": turn.normalized(), "velocity": _scene(raw.velocity),
		"spin": Vector3(raw.spin[0], raw.spin[1], raw.spin[2]) / 1000.0, "speed": raw.speed / 1000.0, "curve": raw.curve / 1000.0,
		"wheels": _metres(raw.wheel), "travel": _metres(raw.travel), "stroke": _metres(raw.stroke), "ground": int(raw.ground),
		"slip": raw.slip / 1000.0, "grip": raw.grip / 1000.0, "grade": raw.grade / 1000.0, "cross": raw.cross / 1000.0,
		"sand": raw.sand / 1000.0, "attempts": int(raw.attempts), "mode": raw.mode, "phase": raw.phase, "cause": raw.cause,
		"goal": Vector2(raw.goal[0], -raw.goal[1]) / 1000.0, "failed": raw.traction_loss, "light": light, "latency": latency,
		"route": route, "unreachable": raw.get("unreachable") == true, "pivot": 0.0}
	state.merge(motion)
	return _aim(state)


func _metres(list: Array) -> Array[float]:
	var result: Array[float] = []
	for value in list:
		result.append(value / 1000.0)
	return result


## Campos que os rastos e a poeira partilham com o veículo de seis rodas.
func _aim(state: Dictionary) -> Dictionary:
	state = super._aim(state)
	state.wheel = (state.wheels[0] + state.wheels[1] + state.wheels[2] + state.wheels[3]) / 4.0
	state.turn = -state.spin.z
	# Lagartas em sentidos contrários: roda no lugar, embora a velocidade média seja quase nula.
	if body == "snowcat":
		state.pivot = 1.0 if state.wheels[0] * state.wheels[1] < 0.0 and minf(absf(state.wheels[0]), absf(state.wheels[1])) > 0.2 else 0.0
	return state


func append(frame: Dictionary) -> void:
	if frames.is_empty():
		_log(frame)
	else:
		var before: Dictionary = frames.back()
		var labels := _common(before, frame)
		if before.failed != frame.failed:
			labels.append(_failure(frame.failed))
		if before.phase != frame.phase and frame.phase == "arrived" and asked(frames.size()):
			events.append({"tick": frames.size(), "kind": "arrived", "miss": Vector2(frame.x, frame.z).distance_to(frame.goal)})
		if before.phase != frame.phase and frame.phase in ["back", "stuck", "arrived", "tipped"] and (frame.phase != "arrived" or asked(frames.size())):
			labels.append({"back": "Backing up", "stuck": "No way through", "arrived": "Arrived", "tipped": _toppled()}[frame.phase])
		if before.phase == "tipped" and frame.phase != "tipped":
			labels.append("Picked up" if body == "bike" else "Righted")
		if before.cause != frame.cause and frame.cause in ["edge", "stone", "water"]:
			labels.append({"edge": "Edge of the area", "stone": "Hit a rock", "water": "Shallow water" if body == "boat" else "Water's edge"}[frame.cause])
		if not labels.is_empty():
			marks[frames.size()] = "  ·  ".join(labels)
	frames.append(frame)


func _toppled() -> String:
	return {"boat": "Capsized", "bike": "Bike down"}.get(body, "Rolled over")


func _failure(failed: bool) -> String:
	if body == "boat":
		return "Power reduced" if failed else "Power restored"
	return "Traction lost" if failed else "Traction restored"


func at(cursor: float) -> Dictionary:
	var last := frames.size() - 1
	var index := clampi(int(cursor), 0, last)
	var a := frames[index]
	var t := cursor - index
	if t <= 0.0:
		return a.duplicate()
	if index == last:
		var ahead := a.duplicate()
		var late := minf(t, AHEAD) * FLIGHT_TICK
		# No solo, a altura segue o terreno e não a velocidade vertical.
		ahead.position += (a.velocity if a.ground == 0 else Vector3(a.velocity.x, a.velocity.y * 0.6, a.velocity.z)) * late
		var rolled: Array[float] = []
		for i in 4:
			rolled.append(a.travel[i] + a.wheels[i] * late)
		ahead.travel = rolled
		return _aim(ahead)
	var b := frames[index + 1]
	var mixed := (a if t < 0.5 else b).duplicate()
	mixed.position = _curve(a.position, b.position, a.velocity, b.velocity, t)
	mixed.attitude = a.attitude.slerp(b.attitude, t)
	for field in ["velocity", "spin", "speed", "curve", "slip", "grip", "grade", "cross", "sand"]:
		mixed[field] = lerp(a[field], b[field], t)
	for field in ["wheels", "travel", "stroke"]:
		var values: Array[float] = []
		for i in 4:
			values.append(lerpf(a[field][i], b[field][i], t))
		mixed[field] = values
	for field in ["wind", "trim"]:
		if a.has(field) and b.has(field):
			mixed[field] = lerp(a[field], b[field], t)
	if a.has("feet") and b.has("feet"):
		var feet := []
		for i in 6:
			feet.append((a.feet[i] as Vector3).lerp(b.feet[i], t))
		mixed.feet = feet
	return _aim(mixed)


## Hermite entre dois passos. Um salto de posição, como o de endireitar o veículo, não se interpola.
func _curve(a: Vector3, b: Vector3, from: Vector3, to: Vector3, t: float) -> Vector3:
	if a.distance_to(b) > (from.length() + to.length()) * FLIGHT_TICK + 0.25:
		return a if t < 0.5 else b
	var u := t * t
	var v := u * t
	return (2 * v - 3 * u + 1) * a + (v - 2 * u + t) * FLIGHT_TICK * from + (3 * u - 2 * v) * b + (v - u) * FLIGHT_TICK * to
