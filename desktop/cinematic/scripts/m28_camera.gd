extends "res://scripts/m25_camera.gd"
## Câmaras do veículo de rodas nos mundos do M28. A livre percorre toda a área.

var views := ["Chase", "Suspension", "Mast", "Free", "Destination"]
## Ordem da tecla C. A vista de chegada vem logo a seguir à perseguição.
var order := [0, 4, 1, 2, 3]
var free_view := 3
## Direção da vista de chegada. O foco das outras vistas é um ponto do mundo, não uma direção.
var _way := Vector3.FORWARD


func cycle() -> void:
	view = order[(order.find(view) + 1) % order.size()]
	_ready_once = view == free_view
	if view == free_view:
		yaw = -rotation.y
		pitch = -rotation.x


func follow(rover: Node3D, state: Dictionary, keys: Vector3, dt: float) -> void:
	if view == 3:
		_ready_once = true
		roam(keys, dt, 14.0)
	elif view == 4:
		_arrival(rover.position + Vector3.UP, state.goal, state.yaw, 2.6, 1.0, dt)
	else:
		super.follow(rover, state, keys, dt)


## Vista de chegada: atrás do veículo, com ele e o destino no mesmo enquadramento.
func _arrival(craft: Vector3, goal: Vector2, heading: float, size: float, wider: float, dt: float) -> void:
	var instant := not _ready_once
	_ready_once = true
	var mark := Vector3(goal.x, terrain.surface(goal.x, goal.y), goal.y)
	var line := Vector2(mark.x - craft.x, mark.z - craft.z)
	var gap := line.length()
	var ahead := Vector3(sin(heading), 0.0, -cos(heading))
	if gap > 0.01:
		# Sobre o destino, a direção mantém-se a do veículo, para a vista não rodar de repente.
		# Interpolação linear, porque direções quase opostas ou iguais não têm eixo de rotação estável.
		ahead = ahead.lerp(Vector3(line.x, 0.0, line.y) / gap, smoothstep(size, size * 4.0, gap)).normalized()
	# Com um veículo pequeno, a câmara não se afasta tanto que ele desapareça.
	var back := maxf(size * 2.6 + 3.0, minf(gap * 0.22, size * 9.0 + 5.0))
	var high := maxf(size * 1.1 + 2.0, minf(gap * 0.20, size * 6.0 + 3.0))
	# Um pouco ao lado, para um veículo alto não tapar o local de pouso.
	var eye := craft + (Vector3.UP * high - ahead * back + ahead.cross(Vector3.UP) * size * 0.4) * wider
	# Para ver o destino por cima do relevo, a câmara sobe só até um limite; o veículo tem prioridade.
	var ceiling := eye.y + high * 0.4 * wider
	for seen in [mark + Vector3.UP * 0.5, craft]:
		for i in range(0, 10):
			var p := eye.lerp(seen, i / 12.0)
			var short: float = terrain.surface(p.x, p.z) + 0.8 - p.y
			if short > 0.0:
				eye.y += short / (1.0 - i / 12.0)
		if seen != craft:
			eye.y = minf(eye.y, ceiling)
	position = eye if instant else position.lerp(eye, 1.0 - exp(-4.0 * dt))
	position.y = maxf(position.y, terrain.surface(position.x, position.z) + 0.6)
	# Enquadra a parte de baixo e de trás do veículo, que de outro modo ficaria cortada.
	var near := (craft - (Vector3.UP + ahead) * size * 0.3 - position).normalized()
	var far := (mark - position).normalized()
	# O veículo pesa um pouco mais, para ficar acima dos instrumentos do fundo.
	var way := (near * 1.3 + far).normalized()
	_way = way if instant else _way.lerp(way, 1.0 - exp(-6.0 * dt)).normalized()
	look_at(position + _way * 100.0)
	var wanted := clampf(rad_to_deg(near.angle_to(far)) * 1.6 + 10.0, 42.0, 78.0)
	fov = wanted if instant else lerpf(fov, wanted, 1.0 - exp(-3.0 * dt))


func roam(keys: Vector3, dt: float, pace: float) -> void:
	rotation = Vector3(-pitch, -yaw, 0.0)
	var reach: float = terrain.half - 2.0
	var next := position + basis * keys * dt * pace * (3.0 if Input.is_key_pressed(KEY_SHIFT) else 1.0)
	next = next.clamp(Vector3(-reach, -200, -reach), Vector3(reach, 700, reach))
	next.y = maxf(next.y, terrain.surface(next.x, next.z) + 0.4)
	position = next
	fov = 58
