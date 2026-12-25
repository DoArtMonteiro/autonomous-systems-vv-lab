extends Camera3D
## Câmaras: perseguição, roda, mastro e livre. Só afetam a vista e não ficam na gravação.

const NAMES := ["Perseguição", "Suspensão", "Mastro", "Livre"]

var terrain
var view := 0
var yaw := 0.0
var pitch := 0.21
var zoom := 6.2
var orbiting := false
var _rest := 0.0
var _focus := Vector3.ZERO
var _ready_once := false


func reset() -> void:
	view = 0
	pitch = 0.21
	zoom = 6.2
	_rest = 0.0


func cycle() -> void:
	view = (view + 1) % NAMES.size()
	_ready_once = view == 3
	if view == 3:
		yaw = -rotation.y
		pitch = -rotation.x


func drag(motion: Vector2) -> void:
	yaw += motion.x * 0.005
	pitch = clampf(pitch + motion.y * 0.004, -1.3 if view == 3 else -0.1, 1.45)
	_rest = 3.5


func follow(rover: Node3D, state: Dictionary, keys: Vector3, dt: float) -> void:
	var instant := not _ready_once
	_ready_once = true
	match view:
		1:
			# Junto às rodas do lado esquerdo, a olhar para os braços articulados.
			var frame := Basis(Vector3.UP, PI - state.yaw)
			var eye := rover.position + frame * Vector3(3.3, 0.85, -1.5)
			eye.y = maxf(eye.y, terrain.height(eye.x, eye.z) + 0.35)
			_glide(eye, rover.position + frame * Vector3(0.5, 0.45, 0.05), 12.0, dt, instant)
			fov = 48
		2:
			var frame: Basis = rover.global_basis * rover.chassis.basis
			var eye := rover.position + frame * Vector3(-0.55, 2.35, 1.25)
			global_position = eye
			look_at(eye + frame * Vector3(0.0, -0.13, 1.0))
			fov = 68
		3:
			rotation = Vector3(-pitch, -yaw, 0.0)
			var next := position + basis * keys * dt * 14.0
			next = next.clamp(Vector3(-94, -5, -94), Vector3(94, 60, 94))
			next.y = maxf(next.y, terrain.height(next.x, next.z) + 0.4)
			position = next
			fov = 58
		_:
			_rest -= dt
			if not orbiting and _rest <= 0.0:
				var behind: float = state.yaw + clampf(state.turn, -0.6, 0.6) * 0.35
				yaw = lerp_angle(yaw, behind, 1.0 if instant else 1.0 - exp(-2.0 * dt))
			var ahead := Vector3(sin(state.yaw), 0.0, -cos(state.yaw)) * clampf(state.speed, -1.0, 3.0) * 0.32
			var focus := rover.position + Vector3.UP * 1.05 + ahead
			_focus = focus if instant else _focus.lerp(focus, 1.0 - exp(-9.0 * dt))
			var radius := zoom + absf(state.speed) * 0.35
			var eye := _focus + Vector3(-sin(yaw) * cos(pitch), sin(pitch), cos(yaw) * cos(pitch)) * radius
			# Uma crista entre a câmara e o veículo levanta a vista.
			for i in 5:
				var p := eye.lerp(_focus, i / 6.0)
				eye.y = maxf(eye.y, eye.y + (terrain.height(p.x, p.z) + 0.55 - p.y) * (1.0 + i / 6.0))
			_glide(eye, _focus, 10.0, dt, instant)
			fov = lerpf(fov, 50.0 + absf(state.speed) * 2.2, 1.0 if instant else 1.0 - exp(-2.0 * dt))


func _glide(eye: Vector3, target: Vector3, rate: float, dt: float, instant: bool) -> void:
	position = eye if instant else position.lerp(eye, 1.0 - exp(-rate * dt))
	look_at(target)
