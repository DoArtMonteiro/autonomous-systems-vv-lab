extends CanvasLayer
## Menu inicial. Devolve a escolha ao lançador pelo código de saída.

const ROOT := "D:/Dev/BuildCache/vv-play/m25/"

var _files := OptionButton.new()


func display(ready_to_drive: bool) -> void:
	var font := SystemFont.new()
	font.font_names = ["Bahnschrift", "Segoe UI", "Noto Sans"]
	var theme := Theme.new()
	theme.default_font = font
	theme.default_font_size = 18
	for entry in [["normal", "2a201ae0"], ["hover", "4a372ce8"], ["pressed", "5f4636ff"], ["focus", "00000000"], ["disabled", "1c161380"]]:
		var box := StyleBoxFlat.new()
		box.bg_color = Color(entry[1])
		box.set_content_margin_all(12)
		box.content_margin_left = 18
		if entry[0] == "focus":
			box.border_color = Color("9fd8c4")
			box.set_border_width_all(2)
		for type in ["Button", "OptionButton"]:
			theme.set_stylebox(entry[0], type, box)
	var stack := VBoxContainer.new()
	stack.theme = theme
	stack.add_theme_constant_override("separation", 8)
	stack.position = Vector2(64, 72)
	stack.custom_minimum_size.x = 380
	add_child(stack)
	_label(stack, "Horizonte", 52, Color("f4efe6"))
	_label(stack, "Travessia do Sal, à escala real", 19, Color("f4efe6c8"))
	_label(stack, "Condução autorizada. Sessões até 15 minutos." if ready_to_drive else "Condução por autorizar. Vê AprovarHorizonte25.cmd.",
		15, Color("9fd8c4") if ready_to_drive else Color("ffb35c"))
	stack.add_child(HSeparator.new())
	var first := _button(stack, "Conduzir", 21, not ready_to_drive)
	_button(stack, "Missão autónoma", 22, not ready_to_drive)
	var names := Array(DirAccess.get_files_at(ROOT + "recordings")).filter(func(n): return n.ends_with(".jsonl"))
	names.sort()
	names.reverse()
	for name_ in names:
		_files.add_item(name_.trim_suffix(".jsonl"))
	if names.is_empty():
		_files.add_item("Sem gravações")
		_files.disabled = true
	stack.add_child(_files)
	var replay := _button(stack, "Rever gravação", 23, names.is_empty())
	var demo := _button(stack, "Demonstração sintética, sem motor", 24, not FileAccess.file_exists(ROOT + "preview.jsonl"))
	_button(stack, "Sair", 0, false)
	(first if ready_to_drive else (demo if names.is_empty() else replay)).grab_focus()
	var credit := Label.new()
	credit.theme = theme
	credit.text = "Modelo Perseverance: NASA/JPL-Caltech, com suspensão separada para animação. Sem afiliação à NASA.\nModelo de condução recreativo. As gravações não são evidência científica."
	credit.add_theme_font_size_override("font_size", 14)
	credit.modulate = Color("f4efe6b0")
	credit.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_LEFT, Control.PRESET_MODE_MINSIZE, 40)
	add_child(credit)


func _label(parent: Control, value: String, px: int, tint: Color) -> void:
	var label := Label.new()
	label.text = value
	label.add_theme_font_size_override("font_size", px)
	label.add_theme_color_override("font_color", tint)
	label.add_theme_color_override("font_shadow_color", Color("120c0890"))
	parent.add_child(label)


func _button(parent: Control, value: String, code: int, disabled: bool) -> Button:
	var button := Button.new()
	button.text = value
	button.alignment = HORIZONTAL_ALIGNMENT_LEFT
	button.disabled = disabled
	button.pressed.connect(_choose.bind(code))
	parent.add_child(button)
	return button


func _choose(code: int) -> void:
	if code == 23:
		var file := FileAccess.open(ROOT + "selected.txt", FileAccess.WRITE)
		if file == null:
			return
		file.store_string(_files.get_item_text(_files.selected) + ".jsonl")
		file.close()
	get_tree().quit(code)


func _input(event: InputEvent) -> void:
	if event.is_action_pressed("ui_cancel"):
		get_tree().quit(0)
