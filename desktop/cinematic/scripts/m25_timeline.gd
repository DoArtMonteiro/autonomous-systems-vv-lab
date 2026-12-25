extends RefCounted
## Estados da sessão. O direto e a reprodução usam esta mesma cronologia e a mesma interpolação.

const SCHEMA := "vv-recreational.v2"
const LIMIT := 8388608
const MAX_TICKS := 9000
const MODES := {"manual": "Manual", "assist": "Assistido", "auto": "Autónomo"}
const PHASES := ["driver", "cruise", "align", "hold", "back", "resume", "escape", "stuck", "arrived"]
const CAUSES := ["none", "failure", "slope", "edge", "stone", "rear"]
const RANGES := {"x_mm": 88000, "y_mm": 88000, "speed_mm_s": 12000, "drift_mm_s": 12000, "wheel_mm_s": 3000,
	"turn_mdeg_s": 200000, "curve": 358, "pivot": 1000, "slip": 1000, "grip": 1000, "grade": 5000, "cross": 5000,
	"sand": 1000, "attempts": 9000}

var frames: Array[Dictionary] = []
var marks := {}
var meta := {}
var complete := false
var problem := ""


## Valida um passo e converte-o para unidades da cena. Devolve um dicionário vazio se for inválido.
func parse(raw: Variant, dusk := true, latency := 0.0) -> Dictionary:
	if not raw is Dictionary or raw.get("tick") != frames.size() or frames.size() > MAX_TICKS:
		return {}
	for field in RANGES:
		if not _whole(raw.get(field), RANGES[field]):
			return {}
	for field in [["sway", 3, 3000], ["travel_mm", 6, 10000000], ["goal", 2, 86000]]:
		var list = raw.get(field[0])
		if not list is Array or list.size() != field[1]:
			return {}
		for value in list:
			if not _whole(value, field[2]):
				return {}
	if not _whole(raw.get("yaw_mdeg"), 359999) or raw.yaw_mdeg < 0 or typeof(raw.get("traction_loss")) != TYPE_BOOL:
		return {}
	if not MODES.has(raw.get("mode")) or raw.get("phase") not in PHASES or raw.get("cause") not in CAUSES:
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
		"goal": Vector2(raw.goal[0], -raw.goal[1]) / 1000.0, "failed": raw.traction_loss, "dusk": dusk, "latency": latency}


func _whole(value: Variant, limit: int) -> bool:
	return typeof(value) in [TYPE_INT, TYPE_FLOAT] and value == floor(value) and absf(value) <= limit


func append(frame: Dictionary) -> void:
	if not frames.is_empty():
		var before: Dictionary = frames.back()
		var labels := PackedStringArray()
		if before.mode != frame.mode:
			labels.append("Modo " + MODES[frame.mode].to_lower())
		if before.goal != frame.goal:
			labels.append("Novo destino")
		if before.failed != frame.failed:
			labels.append("Falha de tração" if frame.failed else "Fim da falha")
		if before.phase != frame.phase and frame.phase in ["hold", "resume", "escape", "stuck", "arrived"]:
			labels.append({"hold": "Paragem de segurança", "resume": "A retomar a rota", "escape": "A procurar saída", "stuck": "Sem caminho", "arrived": "Chegada"}[frame.phase])
		if before.cause != frame.cause and frame.cause in ["edge", "stone", "rear"]:
			labels.append({"edge": "Limite da área", "stone": "Pedra", "rear": "Pedra atrás"}[frame.cause])
		if not labels.is_empty():
			marks[frames.size()] = "  ·  ".join(labels)
	frames.append(frame)


## Estado entre dois passos. Só depende dos dois registos vizinhos.
func at(cursor: float) -> Dictionary:
	var index := clampi(int(cursor), 0, frames.size() - 1)
	var a := frames[index]
	var t := cursor - index
	if index + 1 >= frames.size() or t <= 0.0:
		return _sink(a.duplicate())
	var b := frames[index + 1]
	var state := (a if t < 0.5 else b).duplicate()
	var from := _velocity(a)
	var to := _velocity(b)
	state.x = _hermite(a.x, b.x, from.x, to.x, t)
	state.z = _hermite(a.z, b.z, from.y, to.y, t)
	state.yaw = _hermite(a.yaw, a.yaw + angle_difference(a.yaw, b.yaw), a.turn * 0.1, b.turn * 0.1, t)
	for field in ["speed", "drift", "wheel", "turn", "curve", "pivot", "sway", "slip", "grip", "grade", "cross", "sand"]:
		state[field] = lerp(a[field], b[field], t)
	var travel: Array[float] = []
	for i in 6:
		travel.append(lerpf(a.travel[i], b.travel[i], t))
	state.travel = travel
	return _sink(state)


## Afundamento visual: até 12 mm na areia e mais 45 mm quando as rodas patinam.
func _sink(state: Dictionary) -> Dictionary:
	state.sink = 0.012 * state.sand + 0.045 * state.slip
	return state


func _velocity(frame: Dictionary) -> Vector2:
	var slope := 1.0 / sqrt(1.0 + frame.grade * frame.grade + frame.cross * frame.cross)
	var ahead: float = frame.speed * slope * 0.1
	var aside: float = frame.drift * 0.1
	return Vector2(ahead * sin(frame.yaw) + aside * cos(frame.yaw), aside * sin(frame.yaw) - ahead * cos(frame.yaw))


func _hermite(a: float, b: float, from: float, to: float, t: float) -> float:
	var gap := b - a
	# Uma paragem brusca não deve ultrapassar o ponto registado.
	if gap == 0.0:
		return a
	from = clampf(from / gap, 0.0, 3.0) * gap
	to = clampf(to / gap, 0.0, 3.0) * gap
	var u := t * t
	var v := u * t
	return (2 * v - 3 * u + 1) * a + (v - 2 * u + t) * from + (3 * u - 2 * v) * b + (v - u) * to


func next_mark(from: int, step: int) -> int:
	var index := from + step
	while index > 0 and index < frames.size() - 1 and not marks.has(index):
		index += step
	return clampi(index, 0, frames.size() - 1)


## Lê uma gravação sem iniciar o motor.
func open(path: String, terrain_sha: String) -> bool:
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null or file.get_length() > LIMIT:
		return _fail("Gravação ausente ou demasiado grande.")
	var bytes := file.get_buffer(file.get_length())
	var lines := bytes.get_string_from_utf8().split("\n")
	var head = JSON.parse_string(lines[0])
	if not head is Dictionary or head.get("schema") != SCHEMA or head.get("scientific") != false:
		return _fail("Formato de gravação desconhecido.")
	if head.get("terrain") != terrain_sha:
		return _fail("A gravação usa outro terreno.")
	meta = head
	var length := lines[0].to_utf8_buffer().size() + 1
	for i in range(1, lines.size()):
		if lines[i].is_empty():
			continue
		var decoder := JSON.new()
		var row = decoder.data if decoder.parse(lines[i]) == OK else null
		if row == null and i == lines.size() - 1:
			break # Linha final truncada por uma interrupção.
		if not row is Dictionary:
			return _fail("Linha %d inválida." % (i + 1))
		if row.has("end"):
			var context := HashingContext.new()
			context.start(HashingContext.HASH_SHA256)
			context.update(bytes.slice(0, length))
			if row.end != frames.size() - 1 or row.get("sha256") != context.finish().hex_encode():
				return _fail("A gravação foi alterada depois de concluída.")
			complete = true
			break
		var latency = row.get("ms", 0.0)
		var frame := parse(row.get("frame"), row.get("dusk") != false, latency if latency is float else 0.0)
		if frame.is_empty():
			return _fail("Passo %d inválido." % frames.size())
		append(frame)
		length += lines[i].to_utf8_buffer().size() + 1
	return true if frames.size() > 1 else _fail("Gravação sem passos.")


func _fail(reason: String) -> bool:
	problem = reason
	frames.clear()
	return false
