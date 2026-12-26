extends "res://scripts/m25_timeline.gd"
## Cronologia do veículo de seis rodas no M28. Aceita também as gravações do M25.

const FORMAT := "vv-recreational.v3"
const ROOM := 25165824
const STEPS := 9000
const TICK := 0.1
const PILOTS := {"manual": "Manual", "assist": "Assisted", "auto": "Autonomous"}
const LIGHTS := ["day", "low", "night"]
## Passos que o direto pode prever quando a resposta do motor se atrasa.
const AHEAD := 1.2
const FIELDS := {"x_mm": 1500000, "y_mm": 1500000, "speed_mm_s": 20000, "drift_mm_s": 20000, "wheel_mm_s": 4000,
	"turn_mdeg_s": 250000, "curve": 358, "pivot": 1000, "slip": 1000, "grip": 1000, "grade": 6000, "cross": 6000,
	"sand": 1000, "attempts": 9000}
## Cenários que começam sem destino.
const FREE := ["free", "free-drive"]
const VERDICTS := ["none", "accepted", "moved", "steep", "range", "water", "far", "crowded", "land"]
const WHY := {"steep": "too steep there", "range": "not enough left to get there", "water": "that is water",
	"far": "beyond its range", "crowded": "no room to set down there", "land": "it can only alight on open water"}

var free := false
## Pedidos, recusas, descolagens e chegadas, por ordem de passo. O direto, a reprodução e os saltos leem o mesmo.
var events: Array[Dictionary] = []
## Percurso reduzido para o mapa. O número de pontos não cresce com a duração da sessão.
var trail := PackedVector2Array()
var trail_ticks := PackedInt32Array()
var _spacing := 1.0
var _asked_at := -1
var _accepted := Vector2.INF
var _deciding := {} # Pedido cujo percurso o motor ainda está a planear.
var _refusing := false

## Lê o cabeçalho, para escolher o mundo e o veículo antes de abrir o resto.
static func header(path: String) -> Dictionary:
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null or file.get_length() > ROOM:
		return {}
	var head = JSON.parse_string(file.get_line())
	if not head is Dictionary or head.get("scientific") != false:
		return {}
	if head.get("schema") == SCHEMA:
		head.merge({"world": "sal", "vehicle": "rover"}, true)
	elif head.get("schema") != FORMAT:
		return {}
	return head


func steps() -> int:
	return STEPS


func read(raw: Variant, light := "day", latency := 0.0) -> Dictionary:
	if not raw is Dictionary or raw.get("tick") != frames.size() or frames.size() > STEPS:
		return {}
	for field in FIELDS:
		if not _whole(raw.get(field), FIELDS[field]):
			return {}
	if not (_list(raw.get("sway"), 3, 5000) and _list(raw.get("travel_mm"), 6, 10000000) and _list(raw.get("goal"), 2, 1500000)):
		return {}
	if not _whole(raw.get("yaw_mdeg"), 359999) or raw.yaw_mdeg < 0 or typeof(raw.get("traction_loss")) != TYPE_BOOL:
		return {}
	if not MODES.has(raw.get("mode")) or raw.get("phase") not in PHASES or raw.get("cause") not in CAUSES + ["water"]:
		return {}
	var route = _route(raw)
	if route == null:
		return {}
	var travel: Array[float] = []
	for value in raw.travel_mm:
		travel.append(value / 1000.0)
	return {"tick": int(raw.tick), "x": raw.x_mm / 1000.0, "z": -raw.y_mm / 1000.0, "yaw": deg_to_rad(raw.yaw_mdeg / 1000.0),
		"speed": raw.speed_mm_s / 1000.0, "drift": raw.drift_mm_s / 1000.0, "wheel": raw.wheel_mm_s / 1000.0,
		"turn": deg_to_rad(raw.turn_mdeg_s / 1000.0), "curve": raw.curve / 1000.0, "pivot": raw.pivot / 1000.0,
		"sway": Vector3(raw.sway[0], raw.sway[1], raw.sway[2]) / 1000.0, "travel": travel,
		"slip": raw.slip / 1000.0, "grip": raw.grip / 1000.0, "grade": raw.grade / 1000.0, "cross": raw.cross / 1000.0,
		"sand": raw.sand / 1000.0, "attempts": int(raw.attempts), "mode": raw.mode, "phase": raw.phase, "cause": raw.cause,
		"goal": Vector2(raw.goal[0], -raw.goal[1]) / 1000.0, "failed": raw.traction_loss, "light": light, "latency": latency,
		"route": route, "unreachable": raw.get("unreachable") == true}


## Rota do passo, ou a do passo anterior quando não muda. Null se for inválida.
func _route(raw: Dictionary) -> Variant:
	if not raw.has("route"):
		return frames.back().route if not frames.is_empty() else PackedVector2Array()
	if not raw.route is Array or raw.route.size() > 20000:
		return null
	var route := PackedVector2Array()
	for point in raw.route:
		if not _list(point, 2, 1500000):
			return null
		route.append(Vector2(point[0], -point[1]) / 1000.0)
	return route


## Já há um destino pedido no instante mostrado?
func asked(cursor: float) -> bool:
	return not free or (_asked_at >= 0 and cursor >= _asked_at)


## Último acontecimento de um dos tipos até ao instante mostrado.
func event(kinds: Array, cursor: float) -> Dictionary:
	for i in range(events.size() - 1, -1, -1):
		if events[i].tick <= cursor and events[i].kind in kinds:
			return events[i]
	return {}


func _travelling(frame: Dictionary) -> bool:
	return _driving(frame)


func _driving(frame: Dictionary) -> bool:
	return frame.phase in ["cruise", "align", "back", "resume", "escape", "hold"] and Vector2(frame.x, frame.z).distance_to(frame.goal) > 4.0


## Guarda o percurso e a avaliação de cada pedido. Chama-se antes de juntar o passo.
func _log(frame: Dictionary) -> String:
	var here := Vector2(frame.x, frame.z)
	if trail.is_empty() or trail[-1].distance_to(here) >= _spacing:
		trail.append(here)
		trail_ticks.append(frames.size())
		if trail.size() > 1200:
			for i in range(1, 600):
				trail[i] = trail[i * 2]
				trail_ticks[i] = trail_ticks[i * 2]
			trail.resize(600)
			trail_ticks.resize(600)
			_spacing *= 2.0
	if frames.is_empty():
		_accepted = frame.goal
		return ""
	var before: Dictionary = frames.back()
	var verdict: String = frame.get("verdict", "none")
	var refused := WHY.has(verdict)
	var changed: bool = frame.goal.distance_to(before.goal) >= 0.0005
	var waiting := planning(frame)
	var decided: bool = not _deciding.is_empty() and not waiting
	if not changed and not decided and not (refused and before.get("verdict", "none") != verdict):
		return ""
	# O motor largou o pedido sem resposta: avaria ou paragem.
	if decided and not changed and verdict == "none":
		_deciding = {}
		return ""
	# Parado no início, o próprio lugar não é um pedido.
	if free and _asked_at < 0 and Vector2(frames[0].x, frames[0].z).distance_to(frame.goal) < 2.0:
		_accepted = frame.goal
		return ""
	var travelling: bool = _travelling(before) if _deciding.is_empty() else _deciding.travelling
	if waiting:
		_deciding = {"travelling": travelling}
		return "Planning the route"
	_deciding = {}
	var entry := {"tick": frames.size(), "at": frame.goal, "from": here.distance_to(frame.goal)}
	if refused:
		_refusing = true
		events.append(entry.merged({"kind": "refused", "reason": verdict}))
		return "Refused: " + WHY[verdict]
	# Depois de uma recusa, o objetivo volta ao último aceite. Não é um pedido novo.
	var back: bool = _refusing and frame.goal.distance_to(_accepted) < 0.01
	_refusing = false
	_accepted = frame.goal
	if back:
		return ""
	if _asked_at < 0:
		_asked_at = frames.size()
	var kind := "retarget" if travelling else "moved" if verdict == "moved" else "accepted"
	events.append(entry.merged({"kind": kind}))
	if kind == "retarget" and verdict == "moved":
		return "Retargeted to safer ground"
	return {"retarget": "Retargeted", "moved": "Destination moved to safer ground", "accepted": "Destination accepted"}[kind]


## O avião planeia aos bocados: o destino mais recente está por decidir enquanto o passo disser
## `planning` sem veredicto. Uma recusa com `planning` já decidiu o mais recente.
static func planning(frame: Dictionary) -> bool:
	return frame.get("planning", false) and frame.get("verdict", "none") == "none"


func _common(before: Dictionary, frame: Dictionary) -> PackedStringArray:
	var labels := PackedStringArray()
	if before.mode != frame.mode:
		labels.append(PILOTS[frame.mode])
	var asked_ := _log(frame)
	if asked_ != "":
		labels.append(asked_)
	return labels


func append(frame: Dictionary) -> void:
	if frames.is_empty():
		_log(frame)
	else:
		var before: Dictionary = frames.back()
		var labels := _common(before, frame)
		if before.failed != frame.failed:
			labels.append("Traction lost" if frame.failed else "Traction restored")
		if before.phase != frame.phase and frame.phase == "arrived" and asked(frames.size()):
			events.append({"tick": frames.size(), "kind": "arrived", "miss": Vector2(frame.x, frame.z).distance_to(frame.goal)})
		if before.phase != frame.phase and frame.phase in ["hold", "resume", "escape", "stuck", "arrived"] and (frame.phase != "arrived" or asked(frames.size())):
			labels.append({"hold": "Safety stop", "resume": "Back on route", "escape": "Looking for a way out", "stuck": "No way through", "arrived": "Arrived"}[frame.phase])
		if before.cause != frame.cause and frame.cause in ["edge", "stone", "rear", "water"]:
			labels.append({"edge": "Edge of the area", "stone": "Rock ahead", "rear": "Rock behind", "water": "Water's edge"}[frame.cause])
		if not labels.is_empty():
			marks[frames.size()] = "  ·  ".join(labels)
	frames.append(frame)


func _list(value: Variant, count: int, limit: int) -> bool:
	return value is Array and value.size() == count and value.all(func(v): return _whole(v, limit))


## Para lá do último passo, prolonga o movimento em vez de parar a imagem.
func at(cursor: float) -> Dictionary:
	var last := frames.size() - 1.0
	var state := super.at(minf(cursor, last))
	var late := clampf(cursor - last, 0.0, AHEAD)
	if late > 0.0:
		var move := _velocity(state)
		state.x += move.x * late
		state.z += move.y * late
		state.yaw += state.turn * TICK * late
		for i in 6:
			state.travel[i] += state.wheel * TICK * late
	return state


func open(path: String, terrain_sha: String) -> bool:
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null or file.get_length() > ROOM:
		return _fail("The recording is missing or too large.")
	var bytes := file.get_buffer(file.get_length())
	var lines := bytes.get_string_from_utf8().split("\n")
	meta = header(path)
	if meta.is_empty():
		return _fail("Unknown recording format.")
	free = meta.get("scenario") in FREE
	# As alturas da Travessia do Sal são as do ficheiro do M25.
	if meta.get("terrain") != (FileAccess.get_sha256("res://terrain/travessia25.bin") if meta.schema == SCHEMA else terrain_sha):
		return _fail("The recording uses a different terrain.")
	var length := lines[0].to_utf8_buffer().size() + 1
	for i in range(1, lines.size()):
		if lines[i].is_empty():
			continue
		var decoder := JSON.new()
		var row = decoder.data if decoder.parse(lines[i]) == OK else null
		if row == null and i == lines.size() - 1:
			break # Linha final truncada por uma interrupção.
		if not row is Dictionary:
			return _fail("Line %d is not valid." % (i + 1))
		if row.has("end"):
			var context := HashingContext.new()
			context.start(HashingContext.HASH_SHA256)
			context.update(bytes.slice(0, length))
			if row.end != frames.size() - 1 or row.get("sha256") != context.finish().hex_encode():
				return _fail("The recording was changed after it ended.")
			complete = true
			break
		var latency = row.get("ms", 0.0)
		# Antes do M28, só havia duas luzes.
		var light: String = row.light if row.get("light") in LIGHTS else "day" if row.get("dusk") == false else "low"
		var frame := read(row.get("frame"), light, latency if latency is float else 0.0)
		if frame.is_empty():
			return _fail("Step %d is not valid." % frames.size())
		append(frame)
		length += lines[i].to_utf8_buffer().size() + 1
	return true if frames.size() > 1 else _fail("The recording has no steps.")
