extends Node3D
## Missão: o destino pedido, as paragens seguintes, o estado em palavras e as marcas no mundo.
## Em direto, é o único sítio que muda o objetivo enviado ao motor. Nada aqui altera a simulação.

## Segundos parado num destino antes de seguir para o próximo.
const DWELL := 3.0
## Segundos em que um destino recusado fica à vista.
const REFUSAL := 5.0
## Reserva que o motor junta a `need` antes de levantar (RESERVE em pilot.rs).
const RESERVE := 0.08
const TINT := Color("5fe3bb")
const PALE := Color("f4efe6")
const BAD := Color("ff5a44")
const TEXT := Color("f4efe6")
const SOFT := Color("f4efe6d8")
const GOOD := Color("9fd8c4")
const WARN := Color("ffb35c")

## Palavras de cada maneira de andar.
const WORDS := {
	"drive": {"verb": "drive", "third": "drives", "doing": "Driving", "you": "You are driving", "on": "drive on"},
	"fly": {"verb": "fly", "third": "flies", "doing": "Flying", "you": "You are flying", "on": "fly on"},
	"boat": {"verb": "sail", "third": "sails", "doing": "Under way", "you": "You have the helm", "on": "sail on"},
	"walker": {"verb": "walk", "third": "walks", "doing": "Walking", "you": "You are walking", "on": "walk on"},
	"bike": {"verb": "ride", "third": "rides", "doing": "Riding", "you": "You are riding", "on": "ride on"},
}

var host
## Paragens a seguir ao destino atual: {"at": Vector2, "n": número}.
var queue: Array[Dictionary] = []
var number := 1
## Ponto do terreno sob o rato, em direto.
var hover: Variant = null
var hover_note := ""
var hover_fine := true
## Etiquetas das marcas, para a camada de informação as desenhar.
var labels: Array[Dictionary] = []

var _target: Variant = null
## Passo em que o destino atual foi cumprido.
var _done := -1
## O utilizador sobrepôs-se ao objetivo do percurso.
var _override := false
## Há um pedido à espera da avaliação do motor.
var _sent := false
## O motor começou a planear esse pedido e ainda não o decidiu.
var _studied := false
## O pedido em curso é o regresso ao último destino aceite.
var _back := false
var _kept := Vector2.ZERO
var _kept_target: Variant = null
var _kept_done := -1
## Paragens e número antes de um clique simples, para uma recusa não as perder.
var _spare := []
## Há um pedido de "pousar aqui" por enviar. Vai uma vez, no próximo comando.
var halt := false
var _marks := {}
var _used := {}
var _paint := {}
var _probe := [Vector2(-1, -1), Transform3D()]


func word(key: String) -> String:
	return WORDS["fly" if host.flying else host.body if WORDS.has(host.body) else "drive"][key]


# --- Plano, só em direto ---

func begin(frame: Dictionary) -> void:
	# O avião de mato escolhe o destino de partida conforme as faixas que tem: a cena usa o do motor.
	if host.body == "bush" and not host.course.active():
		host.goal = frame.goal
	if host.scenario.id in host.timeline.FREE:
		# Sem destino: o voo repete o objetivo do motor e as rodas pedem o próprio lugar.
		host.goal = frame.goal if host.flying else Vector2(snappedf(frame.x, 0.001), snappedf(frame.z, 0.001))
		_kept = host.goal
	else:
		_target = host.goal
		_kept = frame.goal
		_sent = true


## O percurso de um cenário não muda o objetivo enquanto houver um pedido do utilizador por cumprir.
func busy() -> bool:
	return _override or not queue.is_empty()


func target() -> Variant:
	return _target


func edge() -> float:
	return host.terrain.limit - 2.0


func pick(at: Vector2, append := false) -> void:
	if maxf(absf(at.x), absf(at.y)) > edge():
		host.overlay.say("Outside the area", "Pick a point inside the world.", WARN)
		return
	var last: Dictionary = host.timeline.frames.back()
	if host.flying and last.phase in ["lost", "tipped"]:
		host.overlay.say("This vehicle cannot fly again", "Enter starts the session again.", WARN)
		return
	if host.flying and last.phase == "landed" and not last.get("pending", false) and Vector2(last.x, last.z).distance_to(at) <= reach():
		host.overlay.say("Already there", "Pick a point further away.", GOOD)
		return
	if append and _target != null and (_done < 0 or not queue.is_empty()):
		queue.append({"at": at, "n": (queue.back().n if not queue.is_empty() else number) + 1})
		return
	# Um pedido ainda em estudo conta como o anterior: se o novo for recusado, volta a ele.
	if _sent and not _back and host.flying and host.timeline.planning(last):
		_kept = host.goal
		_kept_target = _target
		_kept_done = -1
	_spare = [queue.duplicate(), number]
	number = number + 1 if append and _target != null else 1
	queue.clear()
	_override = host.course.active()
	_head(at)
	# No ar o motor avalia o planeio de imediato; só no chão o pedido espera pela reparação.
	if host.body in ["floatplane", "bush"] and last.get("failed", false) and last.phase in ["landed", "taxi"]:
		host.overlay.say("Destination not checked yet", "No power: it is checked after repair and may then be refused.", WARN)
	elif host.rolling and last.phase == "tipped" and host.mode != "auto":
		host.overlay.say({"boat": "Capsized", "bike": "Bike down"}.get(host.body, "Rolled over"), "Press T to set it upright.", WARN)
	elif host.mode == "manual" or (host.flying and host.mode == "assist"):
		host.overlay.say("Destination stored", "Press 3 and it %s there." % word("third"), GOOD)


## Distância a partir da qual um veículo pousado levanta, tal como no motor.
func reach() -> float:
	return clampf(2.0 * host.craft.spec.foot, 1.0, 6.0)


## Remove a última paragem. Sem paragens, desiste do destino e para onde está.
func remove_last() -> void:
	if not queue.is_empty():
		queue.pop_back()
	elif _target != null:
		if _done < 0:
			here()
		_target = null
		_done = -1
		_override = false


## Pousar ou parar no ponto atual do terreno.
func here() -> void:
	var frame: Dictionary = host.timeline.frames.back()
	var at := Vector2(frame.x, frame.z)
	if host.flying:
		# O motor escolhe o solo seguro por baixo do ponto onde consegue parar: não volta atrás
		# e não recusa água ou encosta, porque procura mais longe.
		halt = true
		queue.clear()
		_spare = []
		_target = null
		_kept_target = null
		_kept = host.goal
		_done = -1
		_sent = false
		_override = host.course.active()
		number = 1
		return
	if absf(frame.speed) > 0.3:
		# Um veículo em andamento precisa de travar. Sem esta folga, passa o ponto e volta atrás.
		# A travagem é a que o motor planeia: limitada pela aderência e pela gravidade do mundo.
		var meta: Dictionary = host.terrain.meta
		var grip: Array = meta.get("grip", [700, 500])
		var slowing := minf(0.55 * minf(grip[0], grip[1]) / 1000.0 * meta.gravity_mm_s2 / 1000.0, 2.4)
		var lead: float = frame.speed * absf(frame.speed) / (2.0 * slowing) + 1.25 * signf(frame.speed)
		at += Vector2(sin(frame.yaw), -cos(frame.yaw)) * lead
	pick(at.snappedf(0.001).clamp(-Vector2.ONE * edge(), Vector2.ONE * edge()))


func home() -> void:
	if host.afloat():
		pick(preload("res://scripts/m28_catalogue.gd").points(host.terrain.meta.name).moor)
		return
	pick(Vector2(host.terrain.meta.start[0], -host.terrain.meta.start[1]) / 1000.0)


## Próximo objetivo do percurso do cenário.
func follow(at: Vector2) -> void:
	_head(at)


func _head(at: Vector2) -> void:
	_target = at
	_done = -1
	_aim(at)


## O motor só avalia um objetivo que muda. Repetir o mesmo ponto desloca-o 2 mm.
func _aim(at: Vector2) -> void:
	if at.distance_to(host.goal) < 0.0015:
		at.x -= 0.002 if at.x > 0.0 else -0.002
	host.goal = at
	halt = false # Um destino novo anula uma paragem ainda por enviar.
	_sent = true
	_studied = false
	_back = false


## Chamada com cada passo recebido do motor, já junto à cronologia.
func received(frame: Dictionary, tick: int) -> void:
	if frame.goal.distance_to(host.goal) >= 0.0015:
		return # Resposta a um comando anterior ao último pedido.
	if _sent:
		if host.timeline.planning(frame):
			_studied = true
			return # Espera pela decisão.
		_sent = false
		# O motor largou o planeamento sem o decidir, por uma avaria a meio.
		var dropped: bool = _studied and frame.get("verdict", "none") == "none" and not frame.get("pending", false) and not frame.get("halted", false)
		_studied = false
		if dropped:
			_drop(tick)
			return
		if host.timeline.WHY.has(frame.get("verdict", "none")):
			if not _back:
				_refused(tick)
			return
		_kept = host.goal
		_spare = []
		if not _back:
			_kept_target = _target
			_kept_done = -1
	elif _target != null and _done < 0 and not frame.get("pending", true) and host.timeline.WHY.has(frame.get("verdict", "none")):
		# Recusa tardia, por exemplo depois de reparar o motor: não há destino anterior a repor.
		_drop(tick)
	if _target != null and _done < 0 and _reached(frame):
		_done = tick
		_kept_done = tick
	elif _target == null and _override and _done < 0 and frame.get("halted", false) and frame.get("phase") == "landed":
		_done = tick # Depois de "pousar aqui", o percurso do cenário continua.
	if _done < 0 or (tick - _done) * host._tick < DWELL:
		return
	if not queue.is_empty():
		var next: Dictionary = queue.pop_front()
		number = next.n
		_head(next.at)
	elif _override and host.course.active() and host.course.next() != null:
		_override = false
		_head(host.course.next())


## O destino atual caiu: segue para a paragem seguinte ou para o percurso do cenário, se os houver.
func _drop(tick: int) -> void:
	_kept_target = null
	if not queue.is_empty() or _override and host.course.active():
		_done = tick
	else:
		_target = null
		_override = false


## Uma recusa mantém o destino anterior e não faz perder as paragens seguintes.
func _refused(tick: int) -> void:
	var moving: bool = _kept_target != null and _kept_done < 0
	_target = _kept_target
	_done = -1 if moving else tick
	if not _spare.is_empty():
		# As paragens marcadas depois do clique recusado ficam a seguir às que já havia.
		var later := queue.duplicate()
		queue.assign(_spare[0])
		number = _spare[1]
		_spare = []
		for stop in later:
			queue.append({"at": stop.at, "n": (queue.back().n if not queue.is_empty() else number) + 1})
	_aim(_kept)
	_back = true


func _reached(frame: Dictionary) -> bool:
	var here_ := Vector2(frame.x, frame.z)
	if host.flying:
		return frame.phase == "landed" and not frame.get("pending", false) and here_.distance_to(frame.site) < _close()
	return frame.phase == "arrived" or (frame.mode != "auto" and here_.distance_to(host.goal) < 3.0 and absf(frame.speed) < 0.3)


func _close() -> float:
	# O hidroavião para onde a corrida na água acaba.
	if host.body == "floatplane":
		return 45.0
	# O motor dá o destino por cumprido até 12 m do local (CAPTURE em pilot.rs).
	return maxf(13.0, 2.5 * host.craft.spec.foot) if host.flying else 4.0


# --- Estado em palavras ---

func _asked(cursor: float) -> bool:
	return host.timeline.asked(cursor) and (not host.live or _target != null or host.course.active()) and not host.state.get("halted", false)


func _refusal(cursor: float) -> Dictionary:
	var found: Dictionary = host.timeline.event(["refused"], cursor)
	return found if not found.is_empty() and (cursor - found.tick) * host._tick < REFUSAL else {}


## Distância que falta: pela rota, nas rodas, e em linha reta até ao local de pouso no ar.
func distance(state: Dictionary) -> float:
	var here_ := Vector2(state.x, state.z)
	if host.flying:
		return here_.distance_to(state.site)
	var route: PackedVector2Array = state.get("route", PackedVector2Array())
	if route.size() < 2 or state.mode == "manual":
		return here_.distance_to(state.goal)
	# Ponto da rota mais próximo, sobre os troços e não só nos vértices.
	var near := 1
	var foot := route[0]
	for i in range(1, route.size()):
		var p := Geometry2D.get_closest_point_to_segment(here_, route[i - 1], route[i])
		if here_.distance_squared_to(p) < here_.distance_squared_to(foot):
			near = i
			foot = p
	var total := here_.distance_to(foot) + foot.distance_to(route[near])
	for i in range(near + 1, route.size()):
		total += route[i - 1].distance_to(route[i])
	return total


## Velocidade média dos últimos dois segundos, para a hora de chegada não saltar.
func _pace(cursor: float) -> float:
	var frames: Array = host.timeline.frames
	var last := mini(int(cursor), frames.size() - 1)
	var first := maxi(0, last - int(2.0 / host._tick))
	var total := 0.0
	for i in range(first, last + 1):
		var frame: Dictionary = frames[i]
		total += Vector2(frame.velocity.x, frame.velocity.z).length() if frame.has("velocity") else absf(frame.speed)
	return total / (last - first + 1)


func _to_go(state: Dictionary, cursor: float, gap: float) -> String:
	var text := "%.0f m to go" % gap
	var pace := _pace(cursor)
	if pace > 0.7:
		var seconds := roundi(gap / pace)
		text += "  ·  %s" % ("%d s" % seconds if seconds < 100 else "%d min" % roundi(seconds / 60.0))
	return text


## Linha de missão no instante mostrado: título, detalhe, cor e avanço (-1 sem barra).
func report(state: Dictionary, cursor: float) -> Dictionary:
	var out := {"title": "", "detail": "", "tint": TEXT, "progress": -1.0}
	var line = host.timeline
	var live: bool = host.live
	var verb := word("verb")
	var floats: bool = host.body == "floatplane"
	var asked := _asked(cursor)
	var refusal := _refusal(cursor)
	var last: Dictionary = line.event(["accepted", "moved", "retarget"], cursor)
	if state.phase in ["tipped", "lost"]:
		out.title = "Vehicle lost" if state.phase == "lost" else "Capsized" if host.afloat() else "Tipped over" if host.flying else "Bike down" if host.body == "bike" else "Rolled over"
		out.tint = BAD
		if state.cause == "water":
			out.detail = "Came down in the water"
		elif host.flying and live:
			out.detail = "Enter starts again"
		return out
	if not refusal.is_empty():
		out.title = "Refused: " + line.WHY[refusal.reason]
		out.tint = BAD
		out.detail = "Keeping the previous destination" if state.get("planning", false) or asked and state.get("pending", true) else "Pick another spot"
		return out
	# Depois de uma recusa com um pedido anterior ainda em estudo, o passo continua a dizer `planning`.
	if host.flying and state.get("planning", false):
		out.title = "Planning the route"
		# Só se planeia com o avião parado.
		out.detail = "Once the plane stops" if Vector2(state.velocity.x, state.velocity.z).length() >= 0.5 else "Looking for a way there"
		return out
	var parked: bool = state.phase == "landed" if host.flying else state.phase == "arrived" or (state.mode == "manual" and absf(state.speed) < 0.3)
	if state.get("detour") != null and not parked:
		var waiting: bool = state.get("pending", false) and not state.get("halted", false)
		if state.failed and line.unpowered:
			out.title = "Coming down without the engine"
			out.detail = "Aiming for %s within reach" % ("open water" if floats else "firm ground")
			out.tint = WARN
			return out
		out.title = "Landing to refuel" if waiting else "Landing here"
		out.detail = "Not enough left to reach the destination. It flies on afterwards." if waiting else "Looking for open water below" if floats else "Looking for firm ground below"
		out.tint = WARN if waiting else TEXT
		return out
	if not asked and parked and host.flying and state.get("halted", false) and not line.event(["landed"], cursor).is_empty():
		out.title = "Down here" if floats else "Landed here"
		out.tint = GOOD
		out.detail = "" if not live else "The course goes on in a moment" if host.course.active() and host.course.next() != null else "Click another place to fly on" if state.mode == "auto" else "Click a place, then press 3 to fly there"
		return out
	if not asked:
		var still: bool = parked or (not host.flying and absf(state.speed) < 0.3)
		out.title = ("Moored" if host.afloat() else "Parked") + ", waiting for a destination" if still else word("you") if host.flying and state.mode != "auto" else "Landing here" if host.flying else "Stopping"
		out.detail = "Click anywhere to %s there" % verb if live else ""
		return out
	var gap := distance(state)
	var from: float = last.get("from", 0.0)
	if from > 1.0:
		out.progress = clampf(1.0 - gap / from, 0.0, 1.0)
	var fresh: bool = not last.is_empty() and last.kind == "retarget" and (cursor - last.tick) * host._tick < 2.5
	if host.flying:
		var pending: bool = state.get("pending", false)
		if state.phase == "landed":
			out.progress = -1.0
			if pending and state.mode != "auto":
				out.title = "Destination stored"
				out.detail = "Press 3 and it flies there  ·  %.0f m" % gap if live else "%.0f m away" % gap
			elif pending and state.failed and line.unpowered:
				out.title = "Down safely without the engine"
				# O motor só verifica o percurso com energia: depois da reparação ainda o pode recusar.
				out.detail = "%.0f m short  ·  press F; checked then, may be refused" % gap if live else "%.0f m short of the mark" % gap
			elif pending and leaves(state) > state.fuel:
				out.title = "Refuelling, leaves at %d%%" % ceili(leaves(state) * 100.0)
				out.detail = "%d%% on board  ·  %.0f m to fly" % [int(state.fuel * 100), gap]
				out.tint = WARN
				out.progress = clampf(state.fuel / maxf(leaves(state), 0.01), 0.0, 1.0)
			elif pending:
				out.title = "Preparing to take off"
				out.detail = "%.0f m to fly" % gap
			else:
				var down: Dictionary = line.event(["landed"], cursor)
				if not down.is_empty() and down.tick >= last.get("tick", 0):
					out.title = ("On the water, %.0f m from the mark" if floats else "Landed %.1f m from the mark") % down.miss
					out.tint = GOOD
				else:
					out.title = "Parked at the destination" if gap < _close() else "Parked"
				out.detail = ("Click another place to fly on" if state.mode == "auto" else "Click a place, then press 3") if live else ""
			return out
		if state.mode != "auto":
			out.title = word("you")
			out.detail = "%.0f m to the mark" % gap + ("  ·  press 3 and it flies there" if live else "")
			out.progress = -1.0
			return out
		out.title = "Retargeted" if fresh else {"ascent": "Taking off", "final": "Final approach", "taxi": "Taxiing" if host.body == "bush" else "Taxiing on the water"}.get(state.phase, "Flying")
		out.detail = _to_go(state, cursor, gap)
		if state.get("need", 0.0) > 0.0:
			out.detail += "  ·  needs %d%% %s" % [ceili(minf(state.need, 1.0) * 100.0), "battery" if host.craft.electric else "fuel"]
		return out
	var short: bool = state.get("unreachable", false)
	if state.phase == "stuck":
		out.title = "No way through"
		out.tint = WARN
		out.detail = "%.0f m from the mark" % gap
	elif parked and (state.phase == "arrived" or gap < 3.0):
		out.title = "Closest point reached" if short else "Arrived %.1f m from the mark" % Vector2(state.x, state.z).distance_to(state.goal)
		out.tint = WARN if short else GOOD
		out.detail = "Click another place to %s" % word("on") if live else ""
		out.progress = -1.0
	elif state.mode == "manual":
		out.title = "Destination stored" if parked else word("you")
		out.detail = "%.0f m to the mark" % gap + ("  ·  press 3 and it %s there" % word("third") if live else "")
		out.progress = -1.0
	else:
		out.title = "Retargeted" if fresh else "%s to the closest point" % word("doing") if short else word("doing")
		out.detail = _to_go(state, cursor, gap)
		if short:
			out.tint = WARN
	return out


## Carga com que o motor levanta.
func leaves(state: Dictionary) -> float:
	return minf(state.need + RESERVE, 0.99) if state.get("need", 0.0) > 0.0 else 0.0


## Paragens seguintes, numa linha.
func upcoming() -> String:
	if not host.live:
		return ""
	if queue.is_empty():
		return ""
	var before: Vector2 = _target if _target != null else host.goal
	var parts := PackedStringArray()
	for stop in queue.slice(0, 3):
		parts.append("%d: %.0f m" % [stop.n, before.distance_to(stop.at)])
		before = stop.at
	if queue.size() > 3:
		parts.append("+%d more" % (queue.size() - 3))
	return "Then  " + "   ".join(parts)


# --- Ponto sob o rato ---

## Altura do que se vê: o solo ou o mar, cujo fundo fica abaixo.
func _surface(x: float, z: float) -> float:
	return host.terrain.surface(x, z)


## Primeiro ponto do terreno na direção do rato, ou null. Passo mais largo com a distância.
func ground(at: Vector2) -> Variant:
	var terrain = host.terrain
	var origin: Vector3 = host.camera.project_ray_origin(at)
	var way: Vector3 = host.camera.project_ray_normal(at)
	var reach := 0.0
	var before := 0.0
	while reach < 3000.0:
		var p := origin + way * reach
		var over := 4.0
		if absf(p.x) < terrain.half and absf(p.z) < terrain.half:
			var h: float = p.y - _surface(p.x, p.z)
			if h <= 0.0:
				for i in 14:
					var middle := (before + reach) / 2.0
					var q := origin + way * middle
					if q.y <= _surface(q.x, q.z):
						reach = middle
					else:
						before = middle
				var found := origin + way * reach
				return Vector2(found.x, found.z)
			over = clampf(h * 0.4, 0.15 + reach * 0.004, 30.0)
		before = reach
		reach += over
	return null


## Água do mundo: cápsulas [ax, ay, bx, by, raio] em milímetros, nos eixos do motor.
func wet(at: Vector2) -> bool:
	if host.terrain.meta.get("sea", false) and host.terrain.height(at.x, at.y) < 0.0:
		return true
	for c in host.terrain.meta.get("water", []):
		var near := Geometry2D.get_closest_point_to_segment(at, Vector2(c[0], -c[1]) / 1000.0, Vector2(c[2], -c[3]) / 1000.0)
		if at.distance_to(near) < c[4] / 1000.0:
			return true
	return false


## Estimativa da cena sobre o ponto apontado. Quem decide é o motor.
func _judge(at: Vector2) -> Array:
	var terrain = host.terrain
	if maxf(absf(at.x), absf(at.y)) > edge():
		return [false, "outside the area"]
	if host.afloat():
		# O calado e o comprimento das corridas são do motor; aqui só se distingue terra de água.
		if not wet(at):
			return [false, "land, it needs open water" if host.flying else "land, will stop offshore"]
		return [true, "open water"]
	if wet(at):
		if host.rolling and host.buggy.spec.has("hover"):
			return [true, "open water, can hover there"]
		return [false, "water, cannot land" if host.flying else "water, will stop at the shore"]
	if not host.flying:
		var lean: float = rad_to_deg(acos(clampf(terrain.normal(at.x, at.y).y, -1.0, 1.0)))
		return [true, "%.0f° slope" % lean] if lean < 24.0 else [false, "%.0f° slope, may stop short" % lean]
	var spec: Dictionary = host.craft.spec
	var reach: float = spec.foot * sqrt(0.5)
	var h := []
	for k in [Vector2(1, -1), Vector2(-1, -1), Vector2(-1, 1), Vector2(1, 1)]:
		h.append(terrain.height(at.x + k.x * reach, at.y + k.y * reach))
	var span: float = 4.0 * reach
	var slope := Vector2((h[0] + h[3] - h[1] - h[2]) / span, (h[0] + h[1] - h[2] - h[3]) / span).length()
	var rough: float = absf(h[0] + h[2] - h[1] - h[3]) / 2.0 + maxf(0.0, terrain.height(at.x, at.y) - (h[0] + h[1] + h[2] + h[3]) / 4.0)
	var grip: Array = terrain.meta.get("grip", [700, 500])
	var steepest := minf(minf(0.75 * minf(grip[0], grip[1]) / 1000.0, 0.45 * reach / (spec.centre + spec.drop)), 0.28)
	var degrees := rad_to_deg(atan(slope))
	if slope + rough / spec.foot >= steepest or rough >= 0.1 + 0.05 * spec.foot:
		return [false, "%.0f° and uneven, may land nearby" % degrees]
	if _crowded(at):
		return [false, "tight spot, may land nearby"]
	return [true, "%.0f° slope, looks fine" % degrees]


## Falta de espaço, como no motor: pedras, limite da área e a envergadura do veículo.
func _crowded(at: Vector2) -> bool:
	var terrain = host.terrain
	var spec: Dictionary = host.craft.spec
	if maxf(absf(at.x), absf(at.y)) >= terrain.limit - spec.foot - 2.0:
		return true
	for stone in terrain.stones:
		if Vector2(stone.position.x, stone.position.z).distance_to(at) - stone.radius <= spec.foot + 1.0:
			return true
	var level: float = terrain.height(at.x, at.y)
	for far in {"garca": [5.0, 7.5], "dirigivel": [7.0, 12.0]}.get(host.vehicle, []):
		for i in 8:
			var p: Vector2 = at + Vector2.from_angle(TAU * i / 8.0) * far
			if terrain.height(p.x, p.y) - level >= 2.2:
				return true
	return false


func _hover() -> void:
	var at: Vector2 = host.mouse
	var blocked: bool = not host.live or host.pipe.is_empty() or host.options.visible or host.camera.orbiting \
			or at.x < 0.0 or host.overlay.blocked(at)
	if blocked or host.overlay.map_open:
		var spot: Variant = null if blocked else host.overlay.map_point(at)
		_show_hover(spot)
		_probe = [Vector2(-1, -1), Transform3D()]
		return
	if _probe[0] == at and _probe[1].is_equal_approx(host.camera.global_transform):
		return
	_probe = [at, host.camera.global_transform]
	_show_hover(ground(at))


func _show_hover(at: Variant) -> void:
	hover = at
	if at == null:
		return
	var verdict := _judge(at)
	hover_fine = verdict[0]
	var here_: Dictionary = host.state
	hover_note = "%.0f m  ·  %s" % [at.distance_to(Vector2(here_.x, here_.z)), verdict[1]]


# --- Marcas no mundo ---

func _size() -> float:
	if host.flying:
		return maxf(1.1, host.craft.spec.foot * 1.35)
	return host.buggy.spec.wheelbase * 0.85 if host.rolling else 2.2


## Marcas do instante mostrado. A geometria só é refeita quando muda o ponto ou a escala.
func show_state(state: Dictionary, cursor: float) -> void:
	labels.clear()
	_used.clear()
	var here_ := Vector2(state.x, state.z)
	var base := _size()
	var spot := Vector2.INF
	var down: Variant = state.get("detour")
	if down == null and state.get("halted", false) and state.get("pending", false):
		down = state.site
	if down != null and state.phase not in ["lost", "tipped"]:
		_ring("divert", down, base, Color(WARN, 0.9))
		labels.append({"at": down, "text": "Refuelling stop" if state.get("pending", false) and not state.get("halted", false) else "Landing here", "tint": WARN, "lift": 1.6})
	var planning: bool = host.flying and host.timeline.planning(state)
	if (_asked(cursor) or planning) and state.phase not in ["lost", "tipped"]:
		var goal: Vector2 = host.goal
		spot = goal
		var route: PackedVector2Array = state.get("route", PackedVector2Array())
		var short: bool = state.get("unreachable", false) and route.size() > 0 and state.goal.distance_to(goal) < 0.002
		if host.flying and not planning and state.goal.distance_to(goal) < 0.002:
			spot = state.site
		elif short:
			spot = route[route.size() - 1]
		# Um pedido sobre o próprio veículo é aceite sem deslocar nada.
		var moved: bool = spot.distance_to(goal) > 1.0 and (state.get("pending", true) or state.get("verdict", "none") != "accepted")
		var gap := here_.distance_to(spot)
		var near := clampf((gap - base) / (base * 4.0), 0.0, 1.0)
		_ring("goal", spot, base, Color(TINT, lerpf(0.6, 1.0, near)))
		_beam("goal", spot, Color(TINT, near), 1.0)
		if moved:
			_ring("asked", goal, base * 0.55, Color(PALE, 0.85), true)
			_link("moved", goal, spot, Color(PALE, 0.8))
			labels.append({"at": goal, "text": "Out of reach" if short else "You pointed here", "tint": SOFT, "lift": 1.0})
		labels.append({"at": spot, "text": "Stop %d" % number if not queue.is_empty() else "Closest point" if short else ("Clearer water" if host.afloat() else "Safer ground") if moved else "Destination",
			"tint": GOOD, "lift": 2.0, "gap": gap, "main": true})
	var refusal := _refusal(cursor)
	if not refusal.is_empty():
		var fade := clampf((REFUSAL - (cursor - refusal.tick) * host._tick) / 1.2, 0.0, 1.0)
		_ring("refused", refusal.at, base, Color(BAD, fade))
		_cross("cross", refusal.at, base, Color(BAD, fade))
		_beam("refused", refusal.at, Color(BAD, fade), 0.6)
		labels.append({"at": refusal.at, "text": "Refused: " + host.timeline.WHY[refusal.reason], "tint": BAD, "lift": 2.0, "main": true})
	if host.live:
		var before := spot if spot != Vector2.INF else here_
		for i in queue.size():
			var stop: Dictionary = queue[i]
			_ring("stop%d" % i, stop.at, base * 0.7, Color(TINT, 0.75))
			_link("leg%d" % i, before, stop.at, Color(TINT, 0.5))
			labels.append({"at": stop.at, "text": str(stop.n), "tint": GOOD, "lift": 1.4, "stop": true})
			before = stop.at
		_hover()
		if hover != null and not host.overlay.map_open:
			_ring("hover", hover, base, Color(PALE, 0.7) if hover_fine else Color(WARN, 0.9), true)
	for key in _marks:
		_marks[key].node.visible = _used.has(key)


func _material(tint: Color) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.vertex_color_use_as_albedo = true
	material.vertex_color_is_srgb = true
	material.albedo_color = tint
	material.cull_mode = BaseMaterial3D.CULL_DISABLED
	material.disable_fog = true
	material.render_priority = 2
	return material


func _mark(key: String) -> Dictionary:
	if not _marks.has(key):
		var node := MeshInstance3D.new()
		node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		node.material_override = _material(Color.WHITE)
		add_child(node)
		_marks[key] = {"node": node, "made": []}
	_used[key] = true
	return _marks[key]


func _fade(mark: Dictionary, alpha: float) -> void:
	(mark.node.material_override as StandardMaterial3D).albedo_color.a = alpha


## Distância à câmara em degraus, para a espessura só mudar quando vale a pena.
func _step(at: Vector2) -> float:
	var p := Vector3(at.x, _surface(at.x, at.y), at.y)
	return pow(2.0, roundf(log(maxf(4.0, host.camera.global_position.distance_to(p))) / log(2.0) * 3.0) / 3.0)


func _on_ground(p: Vector2, lift: float) -> Vector3:
	return Vector3(p.x, _surface(p.x, p.y) + lift, p.y)


func _band(tool: SurfaceTool, centre: Vector2, inner: float, outer: float, lift: float, tint: Color, dashed: bool) -> void:
	var count := 96
	for k in count:
		if dashed and k % 8 > 4:
			continue
		var a := Vector2.from_angle(TAU * k / count)
		var b := Vector2.from_angle(TAU * (k + 1) / count)
		tool.set_color(tint)
		for p in [a * inner, a * outer, b * inner, b * inner, a * outer, b * outer]:
			tool.add_vertex(_on_ground(centre + p, lift))


## Anel assente no terreno, com orla escura para se ler sobre gelo, sal e betão.
func _ring(key: String, at: Vector2, base: float, tint: Color, dashed := false) -> void:
	var mark := _mark(key)
	var far := _step(at)
	var radius := maxf(base, far * 0.012)
	var width := maxf(radius * 0.085, far * 0.0012)
	# A transparência vai no material: muda a cada imagem na aproximação e não refaz a malha.
	_fade(mark, tint.a)
	tint.a = 1.0
	var made := [at, radius, tint, dashed]
	if mark.made == made:
		return
	mark.made = made
	var lift := minf(0.05 + far * 0.0008, 0.8)
	var shade := Color(0.05, 0.03, 0.02, 0.55)
	var tool := SurfaceTool.new()
	tool.begin(Mesh.PRIMITIVE_TRIANGLES)
	_band(tool, at, radius - width * 0.9, radius + width * 1.9, lift * 0.7, shade, dashed)
	_band(tool, at, radius, radius + width, lift, tint, dashed)
	if not dashed:
		_band(tool, at, 0.0, width * 2.4, lift * 0.7, shade, false)
		_band(tool, at, 0.0, width * 1.4, lift, tint, false)
		_band(tool, at, radius * 0.62, radius * 0.62 + width * 0.35, lift, Color(tint, 0.55), false)
	mark.node.mesh = tool.commit()


func _strip(tool: SurfaceTool, from: Vector2, to: Vector2, half: float, lift: float, tint: Color, dash: float) -> void:
	var length := from.distance_to(to)
	if length < 0.1:
		return
	var along := (to - from) / length
	var side := along.orthogonal() * half
	var count := clampi(ceili(length / dash), 1, 600)
	for k in count:
		if k % 2 == 1:
			continue
		var a := from + along * (length * k / count)
		var b := from + along * (length * (k + 1) / count)
		tool.set_color(tint)
		for p in [a - side, a + side, b - side, b - side, a + side, b + side]:
			tool.add_vertex(_on_ground(p, lift))


func _link(key: String, from: Vector2, to: Vector2, tint: Color) -> void:
	var mark := _mark(key)
	var far := _step((from + to) / 2.0)
	_fade(mark, tint.a)
	tint.a = 1.0
	var made := [from, to, far, tint]
	if mark.made == made:
		return
	mark.made = made
	var half := maxf(0.04, far * 0.0012)
	var lift := minf(0.07 + far * 0.001, 1.0)
	var dash := maxf(0.6, far * 0.012)
	var tool := SurfaceTool.new()
	tool.begin(Mesh.PRIMITIVE_TRIANGLES)
	_strip(tool, from, to, half * 2.4, lift * 0.7, Color(0.05, 0.03, 0.02, 0.35), dash)
	_strip(tool, from, to, half, lift, tint, dash)
	mark.node.mesh = tool.commit()


func _cross(key: String, at: Vector2, base: float, tint: Color) -> void:
	var mark := _mark(key)
	var far := _step(at)
	var radius := maxf(base, far * 0.012) * 0.62
	_fade(mark, tint.a)
	tint.a = 1.0
	var made := [at, radius, tint]
	if mark.made == made:
		return
	mark.made = made
	var half := maxf(radius * 0.07, far * 0.0014)
	var tool := SurfaceTool.new()
	tool.begin(Mesh.PRIMITIVE_TRIANGLES)
	for turn in [PI / 4.0, -PI / 4.0]:
		var arm := Vector2.from_angle(turn) * radius
		_strip(tool, at - arm, at + arm, half, minf(0.08 + far * 0.001, 1.0), tint, radius * 2.0)
	mark.node.mesh = tool.commit()


## Coluna de luz fina, legível de longe e quase invisível quando o veículo chega.
func _beam(key: String, at: Vector2, tint: Color, tall: float) -> void:
	var mark := _mark("beam_" + key)
	var node: MeshInstance3D = mark.node
	if node.mesh == null:
		var tool := SurfaceTool.new()
		tool.begin(Mesh.PRIMITIVE_TRIANGLES)
		for k in 16:
			var a := Vector2.from_angle(TAU * k / 16.0)
			var b := Vector2.from_angle(TAU * (k + 1) / 16.0)
			for p in [[a, 0], [a, 1], [b, 0], [b, 0], [a, 1], [b, 1]]:
				tool.set_color(Color(1, 1, 1, 0.0 if p[1] == 1 else 0.85))
				tool.add_vertex(Vector3(p[0].x, p[1], p[0].y))
		node.mesh = tool.commit()
	var far := _step(at)
	var radius := maxf(0.07, far * 0.0022)
	var height := clampf(far * 0.14, _size() * 5.0, 140.0) * tall
	node.transform = Transform3D(Basis.from_scale(Vector3(radius, height, radius)), _on_ground(at, 0.0))
	(node.material_override as StandardMaterial3D).albedo_color = tint
