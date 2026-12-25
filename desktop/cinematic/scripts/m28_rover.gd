extends "res://scripts/m25_rover.gd"
## O mesmo Perseverance do M25, com o modelo lido de onde esta instalação o tem.

const Places := preload("res://scripts/m28_places.gd")


func build(terrain) -> bool:
	suspension.terrain = terrain
	var file := Places.model("rover")
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	if FileAccess.get_sha256(file) != SHA or doc.append_from_file(file, state) != OK:
		return false
	var model := doc.generate_scene(state) as Node3D
	_polish(model)
	add_child(chassis)
	_mount(model, "Chassis", chassis, Vector3.ZERO)
	_bar = _mount(model, "Diff", chassis, Vector3.ZERO)
	for side in 2:
		var tag := "L" if side == 0 else "R"
		var arm := _mount(model, "Rocker_" + tag, chassis, Vector3.ZERO)
		var pivot := arm.position
		var bogie := _mount(model, "Bogie_" + tag, arm, pivot)
		var joint := bogie.position + pivot
		_rockers.append(arm)
		_bogies.append(bogie)
		for axle in 3:
			var name_ := ["F", "M", "R"][axle] + tag as String
			var link := arm if axle == 0 else bogie
			var base := pivot if axle == 0 else joint
			var index := side * 3 + axle
			if axle != 1:
				_steers[index] = _mount(model, "Steer_" + name_, link, base)
				base = base + _steers[index].position
				link = _steers[index]
			_wheels[index] = _mount(model, "Wheel_" + name_, link, base)
	model.free()
	return true
