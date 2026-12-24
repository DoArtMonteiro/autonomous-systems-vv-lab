extends PanelContainer
## Painel de definições gráficas, aberto durante a sessão.

const Quality := preload("res://scripts/m28_quality.gd")

signal changed


static func face(root: Control) -> void:
	var font := SystemFont.new()
	font.font_names = ["Bahnschrift", "Segoe UI", "Noto Sans"]
	var theme_ := Theme.new()
	theme_.default_font = font
	theme_.default_font_size = 17
	for entry in [["normal", "2a201ad8"], ["hover", "4a372ce8"], ["pressed", "f4efe6f0"], ["hover_pressed", "ffffff"], ["focus", "00000000"], ["disabled", "1c161380"]]:
		var box := StyleBoxFlat.new()
		box.bg_color = Color(entry[1])
		box.set_content_margin_all(10)
		box.content_margin_left = 16
		box.content_margin_right = 16
		if entry[0] == "focus":
			box.border_color = Color("9fd8c4")
			box.set_border_width_all(2)
		theme_.set_stylebox(entry[0], "Button", box)
	for state in ["font_pressed_color", "font_hover_pressed_color"]:
		theme_.set_color(state, "Button", Color("17120f"))
	theme_.set_color("font_color", "Button", Color("f4efe6"))
	theme_.set_color("font_color", "Label", Color("f4efe6"))
	var sheet := StyleBoxFlat.new()
	sheet.bg_color = Color("17120ff0")
	sheet.set_content_margin_all(24)
	theme_.set_stylebox("panel", "PanelContainer", sheet)
	root.theme = theme_


func _ready() -> void:
	face(self)
	var stack := VBoxContainer.new()
	stack.add_theme_constant_override("separation", 14)
	add_child(stack)
	var title := Label.new()
	title.text = "Graphics"
	title.add_theme_font_size_override("font_size", 26)
	stack.add_child(title)
	for row in Quality.ROWS:
		var line := HBoxContainer.new()
		line.add_theme_constant_override("separation", 4)
		var label := Label.new()
		label.text = row[1]
		label.custom_minimum_size.x = 200
		line.add_child(label)
		var group := ButtonGroup.new()
		for i in row[2].size():
			var button := Button.new()
			button.text = row[3][i]
			button.toggle_mode = true
			button.button_group = group
			button.button_pressed = Quality.values[row[0]] == row[2][i]
			button.focus_mode = Control.FOCUS_NONE
			button.pressed.connect(func():
				Quality.choose(row[0], row[2][i])
				changed.emit())
			line.add_child(button)
		stack.add_child(line)
	var note := Label.new()
	note.text = "Smooth lowers resolution, shadows and gravel. Quality keeps more detail in the distance.\nThese options never change the simulation or the recordings."
	note.add_theme_font_size_override("font_size", 14)
	note.modulate = Color(1, 1, 1, 0.75)
	stack.add_child(note)
