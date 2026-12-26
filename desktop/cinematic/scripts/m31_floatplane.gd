extends "res://scripts/m28_winged.gd"
## Pelicano: hidroavião de flutuadores. `state.tilt` traz os flapes e `state.gimbal` os ailerons e o leme
## de profundidade. A origem do modelo está na linha de água. Dimensões de src/bin/vv_horizon/plane.rs.
## A esteira e o borrifo são os dos barcos; são enfeites e não entram no `fingerprint`.

const Boat := preload("res://scripts/m31_boat.gd")
const PLANES := {
	"pelicano": {"height": 3.9, "radius": 0.9, "centre": 1.9, "foot": 2.6, "drop": 0.3, "stroke": 0.75, "pad": 0.05,
		"flame": 0.6, "reach": 9.0, "span": 1.32, "thrust": 1.0, "pairs": [], "blur": 0.10, "pods": [], "fuelled": true,
		"seat": Vector3(-0.31, 2.30, -0.66), "lamp": Vector3(-5.55, 2.761, -0.648), "beacon": Vector3(0.0, 3.919, 5.508),
		"marks": [["ff2a18", Vector3(-7.334, 2.785, 0.05), 4.0], ["20ff60", Vector3(7.334, 2.785, 0.05), 4.0], ["eef2ff", Vector3(0.0, 1.53, 5.438), 4.0]]},
}
## Deflexões máximas, em radianos.
const AILERON := 0.35
const ELEVATOR := 0.40
const FLAP := 0.60
const RUDDER := 0.35

## Mundo desenhado, de que a esteira lê a altura da água.
var world
var _parts := {}
var _propeller: Node3D
var _prop_disc: MeshInstance3D
var _water := Boat.new()
var _second := SpotLight3D.new()


func _frames() -> Dictionary:
	return PLANES


func build(name_: String, ground, look: Dictionary) -> bool:
	if not super.build(name_, ground, look):
		return false
	for part in ["Flap_L", "Flap_R", "Aileron_L", "Aileron_R", "Elevator", "Rudder", "WaterRudder_L", "WaterRudder_R"]:
		_parts[part] = _body.find_child(part, true, false) as Node3D
		if _parts[part] == null:
			return false
	_propeller = _body.find_child("Propeller", true, false) as Node3D
	if _propeller == null:
		return false
	_prop_disc = _disc(_propeller)
	_prop_disc.rotation.x = PI / 2.0
	# Faróis de asa: apontam para a frente e um pouco para baixo.
	_second.spot_range = 160.0
	_second.spot_angle = 16.0
	_second.light_energy = 9.0
	_second.light_color = _lamp.light_color
	_second.visible = false
	_second.position = spec.lamp * Vector3(-1.0, 1.0, 1.0)
	_second.rotation = Vector3(deg_to_rad(-7.0), 0.0, 0.0)
	_body.add_child(_second)
	_lamp.spot_range = _second.spot_range
	_lamp.spot_angle = _second.spot_angle
	_lamp.light_energy = _second.light_energy
	_lamp.rotation = _second.rotation
	_water.spec = {"centre": 0.0, "stern": -3.6, "bow": 3.1, "shoulder": 2.2, "beam": 3.6}
	_water.top_level = true
	_water.add_child(_water.chassis)
	_water._water_effects(false)
	add_child(_water)
	return true


func pose(state: Dictionary, clock: float, running: bool) -> void:
	super.pose(state, clock, running)
	var floating: int = state.feet.filter(func(f): return f in ["ground", "slide"]).size()
	_water.position = state.position - basis.y * spec.centre
	_water.quaternion = state.attitude
	_water.chassis.rotation.y = PI
	var sea = world.get("_sea_material") if world != null else null
	if sea is ShaderMaterial:
		Boat.touch(sea, _water.global_transform, [Vector4(-1.45, -0.25, 0.42, 3.3), Vector4(1.45, -0.25, 0.42, 3.3)])
	var ahead: Vector3 = basis * Vector3.FORWARD
	_water._effects({"speed": maxf(0.0, state.velocity.dot(ahead)), "ground": 1 if floating >= 2 else 0, "curve": 0.0, "tick": state.tick})


func _animate(state: Dictionary, clock: float) -> void:
	var turning: bool = state.throttle > 0.02
	_propeller.rotation.z = -fposmod(clock * SPIN, TAU) if turning else 0.5
	_prop_disc.visible = turning
	_flash.visible = turning and fposmod(clock, 1.3) < 0.09
	# Rodar em +x baixa o bordo de fuga.
	for side in ["L", "R"]:
		(_parts["Flap_" + side] as Node3D).rotation.x = clampf(state.get("tilt", 0.0), 0.0, 1.0) * FLAP
	(_parts.Aileron_L as Node3D).rotation.x = state.gimbal.x * AILERON
	(_parts.Aileron_R as Node3D).rotation.x = -state.gimbal.x * AILERON
	(_parts.Elevator as Node3D).rotation.x = -state.gimbal.y * ELEVATOR
	# O motor não dá o leme de direção: desenha-se a deflexão que a rotação sobre a vertical pede.
	var yaw := clampf(-state.spin.z * 2.0, -1.0, 1.0) * RUDDER
	for part in ["Rudder", "WaterRudder_L", "WaterRudder_R"]:
		(_parts[part] as Node3D).rotation.y = yaw


## O sopro do hélice vai para trás.
func _wash(_state: Dictionary) -> float:
	return 0.0


func light(on: bool) -> void:
	super.light(on)
	_second.visible = on


func fingerprint() -> String:
	var text := super.fingerprint() + var_to_str(_propeller.global_transform)
	for part in _parts.values():
		text += var_to_str(part.global_transform)
	return text
