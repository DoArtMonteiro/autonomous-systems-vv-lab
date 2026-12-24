extends RefCounted
## Suspensão rocker-bogie como função da pose registada e do terreno.
##
## Seis contactos determinam seis graus de liberdade: altura, arfagem e rolamento do corpo,
## ângulo do diferencial e dois bogies. O resultado não depende do tempo nem de instantes
## anteriores, por isso a reprodução e os saltos na cronologia dão a mesma postura.
## Aproximação cinemática: não calcula forças, elasticidade nem perda de contacto.
##
## Referencial do veículo: x para a esquerda, y para cima, z em frente, como no modelo da NASA.

const RADIUS := 0.26375
const HALF_WIDTH := 0.2
const ROCKER := Vector3(0.80, 0.895, 0.215)
const BOGIE := Vector3(0.85, 0.665, -0.545)
const AXIS_X := 1.065
const AXIS_Y := 0.62
const WHEEL_X := 1.10
const FRONT := 1.0947
const MIDDLE := -0.09
const REAR := -1.1647
## Frente, meio e trás, primeiro à esquerda e depois à direita. A ordem do registo é FE FD ME MD TE TD.
const RECORD := [0, 2, 4, 1, 3, 5]
const ARC: Array[float] = [-0.225, -0.15, -0.075, 0.0, 0.075, 0.15, 0.225]
const TOLERANCE := 0.0008

var terrain

# Resultado da última resolução.
var height := 0.0
var pitch := 0.0
var roll := 0.0
var rocker := 0.0
var bogies: Array[float] = [0.0, 0.0]
var steering: Array[float] = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
var gaps: Array[float] = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
var hubs: Array[Vector3] = [Vector3.ZERO, Vector3.ZERO, Vector3.ZERO, Vector3.ZERO, Vector3.ZERO, Vector3.ZERO]
var iterations := 0


## Ângulo de cada roda (positivo à direita) para uma curvatura em 1/m e uma fração de rotação no lugar.
func steer(curvature: float, pivot: float) -> void:
	for side in 2:
		var right := -WHEEL_X if side == 0 else WHEEL_X
		for axle in 3:
			var along: float = [FRONT, MIDDLE, REAR][axle] - MIDDLE
			if axle == 1:
				steering[side * 3 + axle] = 0.0
				continue
			var arc := atan(curvature * along / (1.0 - curvature * right))
			var spin := -atan(along / right)
			steering[side * 3 + axle] = lerpf(arc, spin, pivot)


func body() -> Basis:
	return Basis(Vector3.BACK, roll) * Basis(Vector3.RIGHT, -pitch)


## Resolve a postura com o ponto de referência em (x, z) da cena e o rumo em radianos.
func solve(x: float, z: float, yaw: float, sink := 0.0) -> void:
	height = terrain.height(x, z)
	pitch = 0.0
	roll = 0.0
	rocker = 0.0
	bogies[0] = 0.0
	bogies[1] = 0.0
	var world := Basis(Vector3.UP, PI - yaw)
	for i in 14:
		iterations = i + 1
		if _measure(Vector3(x, 0.0, z), world, sink) < TOLERANCE:
			return
		_correct()


func _measure(origin: Vector3, world: Basis, sink: float) -> float:
	var frame := body()
	var worst := 0.0
	for side in 2:
		var mirror := Vector3(1 if side == 0 else -1, 1, 1)
		var swing := rocker if side == 0 else -rocker
		var arm := frame * Basis(Vector3.RIGHT, -swing)
		var pivot := frame * (ROCKER * mirror)
		var bogie := arm * Basis(Vector3.RIGHT, -bogies[side])
		var joint := pivot + arm * ((BOGIE - ROCKER) * mirror)
		for axle in 3:
			var index := side * 3 + axle
			var link := arm if axle == 0 else bogie
			var base := pivot if axle == 0 else joint
			var anchor := ROCKER if axle == 0 else BOGIE
			var along: float = [FRONT, MIDDLE, REAR][axle]
			var turn := Basis(Vector3.UP, -steering[index])
			var hub: Vector3
			if axle == 1:
				hub = base + link * ((Vector3(WHEEL_X, RADIUS, along) - anchor) * mirror)
			else:
				hub = base + link * ((Vector3(AXIS_X, AXIS_Y, along) - anchor) * mirror
					+ turn * (Vector3(WHEEL_X - AXIS_X, RADIUS - AXIS_Y, 0.0) * mirror))
			var place := origin + world * hub
			place.y += height
			hubs[index] = place
			var heading := world * (link * (turn * Vector3.BACK))
			var gap := place.y - support(place, heading) + sink
			gaps[index] = gap
			worst = maxf(worst, absf(gap))
	return worst


## Altura do centro da roda apoiada na envolvente do terreno, com três cortes na largura.
func support(place: Vector3, heading: Vector3) -> float:
	var flat := Vector2(heading.x, heading.z).normalized()
	var across := Vector2(-flat.y, flat.x)
	var best := -INF
	for offset in ARC:
		var lift := sqrt(RADIUS * RADIUS - offset * offset)
		for side: float in [-HALF_WIDTH, 0.0, HALF_WIDTH]:
			var p: Vector2 = Vector2(place.x, place.z) + flat * offset + across * side
			best = maxf(best, terrain.height(p.x, p.y) + lift)
	return best


func _correct() -> void:
	var lifts := [0.0, 0.0]
	var tilts := [0.0, 0.0]
	for side in 2:
		var front := -gaps[side * 3]
		var middle := -gaps[side * 3 + 1]
		var rear := -gaps[side * 3 + 2]
		var bogie := (middle - rear) / (MIDDLE - REAR)
		var joint := rear + bogie * (BOGIE.z - REAR)
		var arm := (front - joint) / (FRONT - BOGIE.z)
		tilts[side] = arm
		lifts[side] = joint + arm * (ROCKER.z - BOGIE.z)
		bogies[side] += bogie - arm
	var tilt: float = (tilts[0] + tilts[1]) / 2.0
	pitch += tilt
	rocker += (tilts[0] - tilts[1]) / 2.0
	roll += (lifts[0] - lifts[1]) / (2.0 * WHEEL_X)
	height += (lifts[0] + lifts[1]) / 2.0 - tilt * ROCKER.z
