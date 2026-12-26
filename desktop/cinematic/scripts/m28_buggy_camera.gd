extends "res://scripts/m28_camera.gd"
## Câmaras dos veículos de quatro rodas: perseguição, roda, condutor e livre.

func _init() -> void:
	views = ["Chase", "Wheel", "Driver", "Free", "Destination"]


var spec := {}


func reset() -> void:
	super.reset()
	pitch = 0.20
	zoom = 5.4 * spec.get("size", 1.0)


func follow(vehicle: Node3D, state: Dictionary, keys: Vector3, dt: float) -> void:
	var instant := not _ready_once
	_ready_once = true
	var frame: Basis = vehicle.basis
	# Na mota, as câmaras de fora não se inclinam com ela.
	var level := Basis(Vector3.UP, -state.yaw) if spec.has("roll") else frame
	match view:
		1:
			# `side` é o sítio e o ponto de mira, quando a medida das rodas não dá um bom enquadramento.
			var side: Array = spec.get("side", [Vector3(-(spec.track * 0.5 + 0.75), 0.62, spec.wheelbase * 0.5 + 0.35),
				Vector3(-spec.track * 0.42, 0.42, -spec.wheelbase * 0.62)])
			var eye: Vector3 = vehicle.position + level * (side[0] as Vector3)
			eye.y = maxf(eye.y, terrain.surface(eye.x, eye.z) + 0.3)
			_glide(eye, vehicle.position + level * (side[1] as Vector3), 22.0, dt, instant)
			fov = 66
		2:
			# O assento está no referencial do modelo, que aponta para +z.
			var seat: Vector3 = spec.seat * Vector3(-1.0, 1.0, -1.0)
			position = vehicle.position + frame * seat
			# Quem vai de mota inclina-se, mas o horizonte só acompanha em parte, para não enjoar.
			look_at(position + frame * Vector3(0.0, -0.10, -1.0), Vector3.UP.slerp(frame.y.normalized(), spec.get("roll", 1.0)))
			fov = 74
		3:
			roam(keys, dt, 18.0)
		4:
			_arrival(vehicle.position + Vector3.UP * spec.size, state.goal, state.yaw, 3.0 * spec.size, 1.0, dt)
		_:
			_rest -= dt
			var pace := Vector2(state.velocity.x, state.velocity.z).length()
			if not orbiting and _rest <= 0.0:
				yaw = lerp_angle(yaw, state.yaw, 1.0 if instant else 1.0 - exp(-2.6 * dt))
			var ahead := Vector3(sin(state.yaw), 0.0, -cos(state.yaw)) * clampf(state.speed, -2.0, 14.0) * 0.12
			var focus: Vector3 = vehicle.position + Vector3.UP * 0.95 * spec.size + ahead
			# A altura segue mais devagar, para os ressaltos se verem no veículo e não na imagem.
			_focus = focus if instant else Vector3(lerpf(_focus.x, focus.x, 1.0 - exp(-14.0 * dt)),
				lerpf(_focus.y, focus.y, 1.0 - exp(-6.0 * dt)), lerpf(_focus.z, focus.z, 1.0 - exp(-14.0 * dt)))
			var radius := zoom + pace * 0.16
			var eye := _focus + Vector3(-sin(yaw) * cos(pitch), sin(pitch), cos(yaw) * cos(pitch)) * radius
			for i in 5:
				var p := eye.lerp(_focus, i / 6.0)
				eye.y = maxf(eye.y, eye.y + (terrain.surface(p.x, p.z) + 0.55 - p.y) * (1.0 + i / 6.0))
			_glide(eye, _focus, 14.0, dt, instant)
			fov = lerpf(fov, 52.0 + pace * 1.1, 1.0 if instant else 1.0 - exp(-2.0 * dt))
