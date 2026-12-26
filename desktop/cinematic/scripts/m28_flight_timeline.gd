extends "res://scripts/m28_timeline.gd"
## Cronologia do voo. Unidades do motor: milímetros, milésimos e leste-norte-cima.

const FLIGHT_STEPS := 18000
const FLIGHT_TICK := 0.05
const FLIGHT_PHASES := ["pilot", "ascent", "transit", "final", "landed", "tipped", "lost", "taxi"]
const FLIGHT_CAUSES := ["none", "failure", "fuel", "hard", "slide", "edge", "water"]
const FEET := ["stowed", "air", "ground", "slide", "broken"]
const LISTS := {"place": [3, 1500000], "attitude": [4, 1000100], "velocity": [3, 400000], "spin": [3, 60000],
	"gimbal": [2, 1000], "stroke": [4, 3000], "goal": [2, 1500000], "site": [2, 1500000], "touch": [2, 400000], "wind": [2, 60000]}
const SCALARS := {"throttle": 1000, "fuel": 1000, "legs": 1000, "height": 1500000, "slope": 20000, "margin": 1000000}


## Voou desde o último pouso.
var _aloft := false
## Hidroavião: toca e assenta na água, sem pernas.
var floats := false
## Avião que rola até ao destino depois de pousar.
var taxis := false
## A falha para o motor por completo, em vez de reduzir o impulso.
var unpowered := false


func steps() -> int:
	return FLIGHT_STEPS


## Campos do M28, ausentes nas gravações anteriores. Null se forem inválidos.
func _extra(raw: Dictionary) -> Variant:
	var verdict = raw.get("verdict", "none")
	var pending = raw.get("pending", false)
	var need = raw.get("need", 0)
	var tilt = raw.get("tilt", 0)
	if not verdict is String or verdict not in VERDICTS or typeof(pending) != TYPE_BOOL \
			or not _whole(need, 1000000) or need < 0 or not _whole(tilt, 1000) or tilt < 0:
		return null
	# Campos do M29, com o mesmo critério: ausentes, ficam neutros.
	var detour = raw.get("detour")
	var halted = raw.get("halted", false)
	var planning = raw.get("planning", false)
	var peak = raw.get("peak", [0, 0, 0, 0])
	var lean = raw.get("lean", 0)
	var struck = raw.get("struck", 0)
	if detour != null and not _list(detour, 2, 1500000) or typeof(halted) != TYPE_BOOL or typeof(planning) != TYPE_BOOL or not _list(peak, 4, 100000) \
			or not _whole(lean, 100000) or not _whole(struck, 400000):
		return null
	var travel: Array[float] = []
	for value in peak:
		travel.append(value / 1000.0)
	return {"verdict": verdict, "pending": pending, "need": need / 1000.0, "tilt": tilt / 1000.0,
		"detour": null if detour == null else Vector2(detour[0], -detour[1]) / 1000.0, "halted": halted, "planning": planning,
		"peak": travel, "lean": lean / 1000.0, "struck": struck / 1000.0}


func _travelling(frame: Dictionary) -> bool:
	return frame.phase != "landed" or frame.pending


func read(raw: Variant, light := "day", latency := 0.0) -> Dictionary:
	if not raw is Dictionary or raw.get("tick") != frames.size() or frames.size() > FLIGHT_STEPS:
		return {}
	for field in LISTS:
		if not _list(raw.get(field), LISTS[field][0], LISTS[field][1]):
			return {}
	for field in SCALARS:
		if not _whole(raw.get(field), SCALARS[field]):
			return {}
	if typeof(raw.get("failure")) != TYPE_BOOL or not raw.get("feet") is Array or raw.feet.size() != 4 \
			or not raw.feet.all(func(f): return f in FEET):
		return {}
	if not PILOTS.has(raw.get("mode")) or raw.get("phase") not in FLIGHT_PHASES or raw.get("cause") not in FLIGHT_CAUSES:
		return {}
	var q: Array = raw.attitude
	var turn := Quaternion(q[1], q[3], -q[2], q[0])
	if absf(turn.length() / 1e6 - 1.0) > 0.001:
		return {}
	var extra = _extra(raw)
	if extra == null:
		return {}
	var stroke: Array[float] = []
	for value in raw.stroke:
		stroke.append(value / 1000.0)
	var state := _aim({"tick": int(raw.tick), "position": _scene(raw.place), "attitude": turn.normalized(), "velocity": _scene(raw.velocity),
		"spin": Vector3(raw.spin[0], raw.spin[1], raw.spin[2]) / 1000.0, "throttle": raw.throttle / 1000.0,
		"gimbal": Vector2(raw.gimbal[0], raw.gimbal[1]) / 1000.0, "fuel": raw.fuel / 1000.0, "legs": raw.legs / 1000.0,
		"stroke": stroke, "feet": raw.feet, "height": raw.height / 1000.0, "mode": raw.mode, "phase": raw.phase, "cause": raw.cause,
		"goal": Vector2(raw.goal[0], -raw.goal[1]) / 1000.0, "site": Vector2(raw.site[0], -raw.site[1]) / 1000.0,
		"slope": raw.slope / 1000.0, "margin": raw.margin / 1000.0, "touch": Vector2(raw.touch[0], raw.touch[1]) / 1000.0,
		"failed": raw.failure, "wind": Vector2(raw.wind[0], -raw.wind[1]) / 1000.0, "light": light, "latency": latency})
	state.merge(extra)
	return state


func _scene(v: Array) -> Vector3:
	return Vector3(v[0], v[2], -v[1]) / 1000.0


## Campos planos que o mapa partilha com o veículo de rodas.
func _aim(state: Dictionary) -> Dictionary:
	var ahead: Vector3 = state.attitude * Vector3.FORWARD
	state.x = state.position.x
	state.z = state.position.z
	state.yaw = atan2(ahead.x, -ahead.z)
	return state


func append(frame: Dictionary) -> void:
	# Distância rolada com rodas no solo, para as rodas desenhadas rodarem o mesmo ao rever.
	var roll: float = 0.0 if frames.is_empty() else frames.back().roll
	if _count(frame, ["ground", "slide"]) > 0:
		roll += (frame.attitude * Vector3.FORWARD).dot(frame.velocity) * FLIGHT_TICK
	frame.roll = roll
	var up: bool = frame.height > 0.6 and _count(frame, ["ground", "slide"]) == 0
	# Um avião que ainda vai rolar até ao destino não acabou de pousar, mesmo que pare um instante.
	var landed: bool = _aloft and frame.phase == "landed" and not (taxis and frame.get("pending", false) and not frame.failed)
	var took_off := up and not _aloft and not frames.is_empty()
	_aloft = (_aloft or up) and not landed
	if frames.is_empty():
		_log(frame)
	else:
		var before: Dictionary = frames.back()
		var labels := _common(before, frame)
		if before.failed != frame.failed:
			labels.append(("Engine out" if unpowered else "Thrust reduced") if frame.failed else "Engine restored" if unpowered else "Thrust restored")
		if _count(before, ["ground", "slide"]) == 0 and _count(frame, ["ground", "slide"]) > 0:
			labels.append("On the water" if floats else "Touchdown")
		if _count(before, ["broken"]) < _count(frame, ["broken"]):
			labels.append("Leg broken")
		if took_off:
			events.append({"tick": frames.size(), "kind": "takeoff", "from": Vector2(frame.x, frame.z).distance_to(frame.site)})
			labels.append("Took off")
		if landed:
			events.append({"tick": frames.size(), "kind": "landed", "miss": Vector2(frame.x, frame.z).distance_to(frame.site), "touch": frame.touch,
				"peak": frame.get("peak", []), "lean": frame.get("lean", 0.0), "slope": frame.slope, "margin": frame.margin})
			labels.append("Moored" if floats else "Landed")
		if not before.get("halted", false) and frame.get("halted", false):
			labels.append("Destination dropped")
		if before.get("detour") == null and frame.get("detour") != null:
			labels.append("Diverting")
		if before.phase != frame.phase and frame.phase in ["tipped", "lost"]:
			labels.append("Capsized" if floats and frame.phase == "tipped" else "Tipped over" if frame.phase == "tipped" else "Came down in the water" if frame.cause == "water" else "Vehicle lost")
		if not labels.is_empty():
			marks[frames.size()] = "  ·  ".join(labels)
	frames.append(frame)


static func _count(frame: Dictionary, states: Array) -> int:
	return frame.feet.filter(func(f): return f in states).size()


func at(cursor: float) -> Dictionary:
	var last := frames.size() - 1
	var index := clampi(int(cursor), 0, last)
	var a := frames[index]
	var t := cursor - index
	if t <= 0.0:
		return a.duplicate()
	if index == last:
		var state := a.duplicate()
		var late := minf(t, AHEAD) * FLIGHT_TICK
		state.position += a.velocity * late
		state.height += a.velocity.y * late
		return _aim(state)
	var b := frames[index + 1]
	var mixed := (a if t < 0.5 else b).duplicate()
	var u := t * t
	var v := u * t
	mixed.position = (2 * v - 3 * u + 1) * a.position + (v - 2 * u + t) * FLIGHT_TICK * a.velocity \
		+ (3 * u - 2 * v) * b.position + (v - u) * FLIGHT_TICK * b.velocity
	mixed.attitude = a.attitude.slerp(b.attitude, t)
	for field in ["velocity", "spin", "throttle", "gimbal", "fuel", "legs", "height", "wind", "tilt", "roll"]:
		mixed[field] = lerp(a[field], b[field], t)
	var stroke: Array[float] = []
	for i in 4:
		stroke.append(lerpf(a.stroke[i], b.stroke[i], t))
	mixed.stroke = stroke
	return _aim(mixed)
