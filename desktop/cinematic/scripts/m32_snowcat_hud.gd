extends "res://scripts/m28_wheels_hud.gd"
## Informação do limpa-neves: a velocidade de cada lagarta, se roda no lugar e o declive.


func _top() -> float:
	return host.buggy.spec.top


## Ao rodar no lugar, a velocidade média das lagartas é nula e o aviso de patinagem não diz nada.
func _drive(state: Dictionary) -> void:
	super._drive(state.merged({"slip": 0.0}, true) if state.pivot > 0.5 else state)


func _wheels(state: Dictionary) -> void:
	var spec: Dictionary = host.buggy.spec
	var centre := Vector2(360, size.y - 92)
	draw_rect(Rect2(centre - Vector2(10, 24), Vector2(20, 48)), FAINT)
	for i in 2:
		var side := -1.0 if i == 0 else 1.0
		var down := (int(state.ground) >> i & 5) != 0
		var belt := Rect2(centre.x + side * 24 - 7, centre.y - 36, 14, 72)
		draw_rect(belt, FAINT, false, 1.5)
		# A barra cresce para a frente ou para trás a partir do meio, com a velocidade da lagarta.
		var pace: float = clampf(state.wheels[i] / spec.top, -1.0, 1.0)
		var tint := WARN if not down or state.slip > 0.2 else GOOD
		draw_rect(Rect2(belt.position.x + 2, centre.y - maxf(0.0, pace) * 34.0, 10, maxf(2.0, absf(pace) * 34.0)), tint)
		_word(Vector2(belt.position.x - 13, centre.y + 52), "%.1f" % state.wheels[i], 13, SOFT, HORIZONTAL_ALIGNMENT_CENTER, 40)
	var at := Vector2(centre.x + 58, centre.y - 22)
	if state.ground == 0:
		_word(at, "Airborne", 14, GOOD)
		return
	_soil(at, state)
	if state.pivot > 0.5:
		_word(at + Vector2(0, 66), "Tracks opposed", 14, GOOD)


func _lines(state: Dictionary) -> Array:
	var up: Vector3 = state.attitude * Vector3.UP
	return ["Step %d   phase %s   cause %s" % [state.tick, state.phase, state.cause],
		"Position %.2f / %.2f m   heading %03d°" % [state.x, -state.z, posmod(roundi(rad_to_deg(state.yaw)), 360)],
		"Lean %.0f°   tracks %.2f / %.2f m/s   slip %.0f%%" % [rad_to_deg(up.angle_to(Vector3.UP)), state.wheels[0], state.wheels[1], state.slip * 100],
		"Track ends %.2f  %.2f  %.2f  %.2f m" % [state.stroke[0], state.stroke[1], state.stroke[2], state.stroke[3]]]


func _rows() -> Array:
	return [["W  S", "Accelerate, brake and reverse"], ["A  D", "Steer. When stopped, turn on the spot"], ["T", "Put it back on its tracks"],
		["1  2  3", "Manual, assisted, autonomous"], ["F", "Start or end a traction failure"]]
