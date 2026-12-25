extends "res://scripts/m23.gd"

var overlay := preload("res://scripts/m24_hud.gd").new()
var capture := false
var display_tick := 0
var audit_due := 0
var orbit_delay := 0.0
var follow_height := 1.05

func _ready() -> void:
	rover.free()
	rover = preload("res://scripts/m24_vehicle.gd").new()
	world.free()
	world = preload("res://scripts/m24_geology.gd").new()
	zoom = 5.2
	yaw = -0.8
	pitch = 0.24
	capture = OS.get_cmdline_user_args().has("capture")
	super._ready()
	if not is_inside_tree() or not hud.is_inside_tree(): return
	if live and OS.get_environment("VV24_ART")!=FileAccess.get_sha256(ROOT+"visual.json"):
		set_process(false)
		get_tree().quit(78)
		return
	camera.fov = 52
	beacon.hide()
	if run_kind in ["menu","menu-check"]:
		var credit := Label.new()
		credit.text = "PERSEVERANCE    /    NASA • JPL-Caltech     |     Visualização local"
		credit.position = Vector2(48,545)
		get_child(-1).add_child(credit)
		return
	hud.get_parent().hide()
	var ui := CanvasLayer.new()
	add_child(ui)
	ui.add_child(overlay)
	overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	overlay.host = self

func _input(e: InputEvent) -> void:
	if e is InputEventKey and e.pressed and not e.echo and e.keycode==KEY_H:
		overlay.guide = not overlay.guide
	if e is InputEventMouseMotion and orbit: orbit_delay = 3.0
	super._input(e)
	if e is InputEventKey and e.keycode==KEY_R:
		zoom = 5.2
		pitch = 0.24

func _update_camera(dt: float) -> void:
	if free:
		super._update_camera(dt)
		return
	orbit_delay -= dt
	if steering and not orbit and orbit_delay<=0:
		yaw = lerp_angle(yaw,heading,1-exp(-2.2*dt))
	pitch = maxf(0.06,pitch)
	var look := rover.position+Vector3.UP*follow_height
	var radius := zoom+absf(velocity)*0.45
	var desired := look+Vector3(sin(yaw)*cos(pitch),sin(pitch),cos(yaw)*cos(pitch))*radius
	camera.position = desired if dt==0 else camera.position.lerp(desired,1-exp(-13*dt))
	camera.look_at(look)

func _process(dt: float) -> void:
	if live and Time.get_ticks_msec()>=audit_due:
		audit_due = Time.get_ticks_msec()+250
		if FileAccess.get_sha256(ROOT+"visual.approved")!=OS.get_environment("VV24_SEAL") or FileAccess.get_sha256(ROOT+"visual.json")!=OS.get_environment("VV24_ART"):
			_stop("Autorização visual revogada")
			started = true
	super._process(dt)
	overlay.queue_redraw()
	if live and tick>=25+display_tick*40 and display_tick<4 and OS.get_environment("VV24_EVIDENCE")=="yes":
		get_viewport().get_texture().get_image().save_png(ROOT+"native-drive"+str(display_tick)+".png")
		display_tick += 1
	if capture and not live and tick>=display_tick:
		get_viewport().get_texture().get_image().save_png(ROOT+"science"+str(display_tick)+".png")
		display_tick+=25
		if display_tick>100: get_tree().quit()
