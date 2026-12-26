extends Node3D
## Objetivos de um cenário. O avanço calcula-se sobre os passos registados, por isso o direto e a
## reprodução mostram o mesmo resultado em qualquer instante. Não altera a simulação.

const Catalogue := preload("res://scripts/m28_catalogue.gd")
const NEXT := Color("9fd8c4")
const LATER := Color("f4efe6")
const GATE := 3.6
## Meia largura de uma porta de boias.
const SEA_GATE := 13.0

var kind := ""
var targets: Array[Vector2] = []
## Passo em que cada objetivo foi alcançado.
var reached := PackedInt32Array()
var begun := -1
var _tick := 0.1
var _sea := false
var _seen := 0
var _shown := -1
var _marks: Array[Node3D] = []
var _materials: Array[StandardMaterial3D] = []


## `sea`: os objetivos ficam na água, entre boias.
func build(terrain, scenario: Dictionary, tick: float, sea := false) -> void:
	kind = scenario.id
	_tick = tick
	_sea = sea
	var key: String = {"circuit": "gates", "summit": "summit", "survey": "survey"}.get(kind, "")
	var points: Dictionary = Catalogue.points(terrain.meta.name)
	if sea:
		key = {"gates": "sea_gates", "survey": "sea_survey"}.get(key, "")
	if key.is_empty() or not points.has(key):
		return
	targets.assign(points[key])
	for i in targets.size():
		var before: Vector2 = targets[i - 1] if i > 0 else points.moor if sea else Vector2(terrain.meta.start[0], -terrain.meta.start[1]) / 1000.0
		var mark := _buoys(targets[i], before) if sea and kind == "circuit" else _gate(terrain, targets[i], before) if kind == "circuit" else _beacon(terrain, targets[i])
		add_child(mark)
		_marks.append(mark)


func active() -> bool:
	return not targets.is_empty()


## Percorre os passos novos. Um passo só conta para o objetivo seguinte.
func update(frames: Array) -> void:
	if targets.is_empty():
		return
	while _seen < frames.size():
		var frame: Dictionary = frames[_seen]
		if begun < 0 and _moved(frame):
			begun = _seen
		if reached.size() < targets.size() and _holds(frame, targets[reached.size()]):
			reached.append(_seen)
		_seen += 1


func _moved(frame: Dictionary) -> bool:
	return absf(frame.speed) > 0.1 if frame.has("speed") else frame.velocity.length() > 0.2


func _holds(frame: Dictionary, target: Vector2) -> bool:
	var gap := target.distance_to(Vector2(frame.x, frame.z))
	if kind == "survey":
		return gap < (40.0 if _sea else 12.0) and frame.phase == "landed"
	if _sea:
		return gap < SEA_GATE + 2.0
	return gap < (GATE + 0.9 if kind == "circuit" else 6.5)


## Quantos objetivos estão cumpridos no instante mostrado.
func done(cursor: float) -> int:
	var count := 0
	for tick in reached:
		count += int(tick <= cursor)
	return count


## Próximo objetivo segundo o último passo recebido, ou null depois do último.
func next() -> Variant:
	return targets[reached.size()] if reached.size() < targets.size() else null


func clock(cursor: float) -> float:
	if begun < 0 or cursor < begun:
		return 0.0
	var last: float = reached[-1] if reached.size() == targets.size() else cursor
	return (minf(cursor, last) - begun) * _tick


static func time(seconds: float) -> String:
	return "%d:%04.1f" % [int(seconds) / 60, fmod(seconds, 60.0)]


func label(cursor: float) -> String:
	var count := done(cursor)
	var total := targets.size()
	match kind:
		"circuit":
			return "Gate %d of %d" % [mini(count + 1, total), total] if count < total else "Circuit complete"
		"summit":
			return "Climb to the summit" if count == 0 else "Summit reached"
	return "Site %d of %d" % [mini(count + 1, total), total] if count < total else "Survey complete"


func show_progress(cursor: float) -> void:
	var count := done(cursor)
	if count == _shown:
		return
	_shown = count
	for i in _marks.size():
		var material := _materials[i]
		var tint := NEXT if i == count else LATER
		material.albedo_color = Color(tint, 0.95 if i == count else 0.30 if i > count else 0.12)
		material.emission_energy_multiplier = 2.4 if i == count else 0.25 if i > count else 0.0
		for column in _marks[i].find_children("Coluna", "", true, false):
			column.visible = i == count


func _glow() -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = Color(LATER, 0.4)
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.emission_enabled = true
	material.emission = NEXT
	material.roughness = 0.6
	_materials.append(material)
	return material


func _pole(radius: float, height: float, material: Material, at: Vector3) -> MeshInstance3D:
	var shape := CylinderMesh.new()
	shape.top_radius = radius
	shape.bottom_radius = radius
	shape.height = height
	shape.radial_segments = 14
	shape.material = material
	var item := MeshInstance3D.new()
	item.mesh = shape
	item.position = at + Vector3.UP * height * 0.5
	return item


## Dois postes com faixa iluminada, de través para quem chega do objetivo anterior.
func _gate(terrain, at: Vector2, before: Vector2) -> Node3D:
	var gate := Node3D.new()
	var across := (at - before).normalized().orthogonal() * GATE
	var steel := StandardMaterial3D.new()
	steel.albedo_color = Color(0.16, 0.17, 0.18)
	steel.metallic = 0.6
	steel.roughness = 0.5
	var glow := _glow()
	for side in [-1.0, 1.0]:
		var p: Vector2 = at + across * side
		var foot := Vector3(p.x, terrain.height(p.x, p.y) - 0.3, p.y)
		gate.add_child(_pole(0.07, 3.1, steel, foot))
		gate.add_child(_pole(0.11, 1.3, glow, foot + Vector3.UP * 1.9))
	return gate


## Duas boias altas com faixa iluminada: bombordo a vermelho e estibordo a verde para quem chega.
func _buoys(at: Vector2, before: Vector2) -> Node3D:
	var gate := Node3D.new()
	var across := (at - before).normalized().orthogonal() * SEA_GATE
	var glow := _glow()
	for side in [-1.0, 1.0]:
		var p: Vector2 = at + across * side
		var foot := Vector3(p.x, 0.0, p.y)
		var paint := StandardMaterial3D.new()
		paint.albedo_color = Color("b8231c") if side > 0.0 else Color("1c7a43")
		paint.roughness = 0.45
		var drum := _pole(0.95, 1.2, paint, foot - Vector3.UP * 0.55)
		(drum.mesh as CylinderMesh).radial_segments = 28
		gate.add_child(drum)
		var cone := _pole(0.62, 2.1, paint, foot + Vector3.UP * 0.65)
		(cone.mesh as CylinderMesh).top_radius = 0.16
		gate.add_child(cone)
		gate.add_child(_pole(0.22, 0.75, glow, foot + Vector3.UP * 2.75))
	return gate


## Coluna de luz fina sobre um ponto, visível de longe.
func _beacon(terrain, at: Vector2) -> Node3D:
	var mark := Node3D.new()
	var foot := Vector3(at.x, 0.0 if _sea else terrain.height(at.x, at.y), at.y)
	var glow := _glow()
	if kind == "summit":
		mark.add_child(_pole(0.05, 4.0, glow, foot - Vector3.UP * 0.2))
		var cloth := PrismMesh.new()
		cloth.size = Vector3(0.9, 1.5, 0.03)
		cloth.material = glow
		var flag := MeshInstance3D.new()
		flag.mesh = cloth
		flag.position = foot + Vector3(0.75, 3.3, 0.0)
		flag.rotation.z = -PI / 2.0
		mark.add_child(flag)
	var beam := StandardMaterial3D.new()
	beam.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	beam.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	beam.albedo_color = Color(NEXT, 0.16)
	beam.cull_mode = BaseMaterial3D.CULL_DISABLED
	beam.disable_fog = true
	var column := _pole(0.07 if kind == "survey" else 0.16, 60.0, beam, foot)
	column.name = "Coluna"
	column.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	mark.add_child(column)
	return mark
