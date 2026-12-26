extends "res://scripts/m28_camera.gd"
## Câmaras do voo: perseguição, observador no solo, trem de pouso, descida e livre.

func _init() -> void:
	views = ["Chase", "Ground observer", "Landing gear", "Descent", "Free", "Destination"]
	order = [0, 5, 1, 2, 3, 4]
	free_view = 4


var spec := {}
## Envergadura ou comprimento, nos veículos muito mais largos do que altos.
var wide := 0.0
var sun := Vector3.UP
var _spot := Vector2.INF
var _post := Vector3.ZERO
var _last := Vector3.ZERO
var _hidden := 0.0


func reset() -> void:
	view = 0
	pitch = 0.16
	zoom = 1.0
	_ready_once = false


func follow(craft: Node3D, state: Dictionary, keys: Vector3, dt: float) -> void:
	var instant := not _ready_once
	_ready_once = true
	var size: float = maxf(spec.height, wide * 0.55)
	var base: Vector3 = craft.position - craft.basis.y * spec.centre
	var middle: Vector3 = base + craft.basis.y * size * 0.5
	# A perseguição acompanha o deslocamento sem atraso, a qualquer velocidade. Um salto na
	# cronologia é demasiado grande para contar como deslocamento.
	var moved := craft.position - _last
	_last = craft.position
	if not instant and view in [0, 5] and moved.length() < 12.0:
		position += moved
		_focus += moved if view == 0 else Vector3.ZERO
	# Perto do solo, o enquadramento desce para as pernas.
	var low := 1.0 - smoothstep(size * 0.3, size * 2.5, state.height)
	match view:
		1:
			var spot := _watch(middle, state, dt)
			if instant or not spot.is_equal_approx(_spot):
				_spot = spot
				_hidden = 0.0
				_post = _choose_post(size)
				instant = true
			position = _post
			var gap := maxf(_post.distance_to(middle), 1.0)
			var wanted := clampf(rad_to_deg(2.0 * atan(size * (0.95 + 0.35 * (1.0 - low)) / gap)), 9.0, 62.0)
			fov = wanted if instant else lerpf(fov, wanted, 1.0 - exp(-1.6 * dt))
			var target := base.lerp(middle, 0.86)
			_focus = target if instant else _focus.lerp(target, 1.0 - exp(-7.0 * dt))
			look_at(_focus)
		2:
			var out := Vector3(sun.x, 0.0, sun.z).normalized().rotated(Vector3.UP, 0.62)
			var eye: Vector3 = base + out * (spec.foot * 2.3 + 1.5) + Vector3.UP * (0.8 + size * 0.03 - spec.drop)
			eye.y = maxf(eye.y, terrain.surface(eye.x, eye.z) + 0.55)
			_glide(eye, base + Vector3.UP * (size * 0.05 - spec.drop * 0.4), 14.0, dt, instant)
			fov = 54
		3 when spec.has("seat"):
			position = base + craft.basis * (spec.seat as Vector3)
			look_at(position + craft.basis * Vector3(0.0, -0.08, -1.0), craft.basis.y)
			fov = 74
		3:
			var out := craft.basis * Vector3(0.0, 0.0, 1.0)
			position = base + craft.basis.y * size * 0.42 + out * (spec.radius + 0.35 + size * 0.02)
			look_at(base - craft.basis.y * size * 0.25 + out * spec.radius * 0.9, -out)
			fov = 72
		4:
			roam(keys, dt, 30.0)
		5:
			_arrival(middle, state.site, state.yaw, size, zoom, dt)
		_:
			_rest -= dt
			var pace := Vector2(state.velocity.x, state.velocity.z).length()
			# Em percursos longos, a câmara vai atrás. Só em autónomo, porque as teclas seguem a câmara.
			if state.mode == "auto" and pace > 2.5 and not orbiting and _rest <= 0.0:
				yaw = lerp_angle(yaw, atan2(state.velocity.x, -state.velocity.z), 1.0 - exp(-0.9 * dt * smoothstep(2.5, 8.0, pace)))
			var target := middle.lerp(base + craft.basis.y * size * 0.22, low * 0.8)
			_focus = target if instant else _focus.lerp(target, 1.0 - exp(-8.0 * dt))
			var radius := (size * lerpf(1.75, 1.15, low) + minf(7.0, 1.4 + size * 1.6) + minf(pace * 0.2, size)) * zoom
			var eye := _focus + Vector3(-sin(yaw) * cos(pitch), sin(pitch), cos(yaw) * cos(pitch)) * radius
			for i in 5:
				var p := eye.lerp(_focus, i / 6.0)
				eye.y = maxf(eye.y, eye.y + (terrain.surface(p.x, p.z) + minf(1.2, 0.3 + size * 0.3) - p.y) * (1.0 + i / 6.0))
			_glide(eye, _focus, 10.0, dt, instant)
			position.y = maxf(position.y, terrain.surface(position.x, position.z) + 0.35)
			fov = 50


## Lugar observado: o de pouso quando está perto. Num trajeto longo, o observador fica onde o
## veículo passa e só muda de lugar quando o relevo ou a distância o escondem.
func _watch(middle: Vector3, state: Dictionary, dt: float) -> Vector2:
	var here := Vector2(middle.x, middle.z)
	if here.distance_to(state.site) < 60.0:
		return state.site
	var seen := _spot.is_finite() and _post.distance_to(middle) < 160.0
	for i in range(1, 12):
		var p := _post.lerp(middle, i / 12.0)
		seen = seen and p.y > terrain.surface(p.x, p.z)
	_hidden = 0.0 if seen else _hidden + dt
	if _spot.is_finite() and _hidden < 0.8:
		return _spot
	var next: Vector2 = here + (Vector2(state.velocity.x, state.velocity.z) * 2.5).limit_length(90.0)
	return state.site if next.distance_to(state.site) < 60.0 else next


## Ponto de observação com o sol de lado e o local de pouso à vista, sem relevo nem pedras à frente.
func _choose_post(size: float) -> Vector3:
	var best := Vector3.ZERO
	var most := -INF
	var ground := Vector3(_spot.x, terrain.surface(_spot.x, _spot.y), _spot.y)
	var away: float = size * 1.5 + spec.foot * 2.0 + minf(6.0, 1.5 + size)
	var bright := atan2(sun.x, sun.z)
	for k in 16:
		var angle := bright + TAU * k / 16.0
		for lift in [1.7, 4.0, 9.0]:
			var at := ground + Vector3(sin(angle), 0.0, cos(angle)) * away
			if maxf(absf(at.x), absf(at.z)) > terrain.half - 3.0:
				continue
			at.y = terrain.surface(at.x, at.z) + lift
			var clear := INF
			for side in [-1.0, 0.0, 1.0]:
				var target: Vector3 = ground + Vector3(cos(angle), 0.0, -sin(angle)) * side * spec.foot
				target.y = terrain.surface(target.x, target.z) + 0.6
				for i in range(0, 12):
					var p := at.lerp(target, i / 12.0)
					clear = minf(clear, p.y - terrain.surface(p.x, p.z))
			var line := Vector2(ground.x - at.x, ground.z - at.z)
			for stone in terrain.stones:
				var gap := Vector2(stone.position.x - at.x, stone.position.z - at.z)
				var along := clampf(gap.dot(line) / line.length_squared(), 0.0, 0.95)
				if gap.distance_to(line * along) < stone.radius + spec.foot * along + 0.8:
					var p := at.lerp(ground, along)
					clear = minf(clear, p.y - stone.position.y - stone.height)
			var score: float = minf(clear, 0.4) * 10.0 - absf(absf(angle_difference(bright, angle)) - 0.9) - 0.12 * lift - 0.03 * absf(at.y - ground.y)
			if score > most:
				most = score
				best = at
	return best
