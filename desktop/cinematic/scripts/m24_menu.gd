extends CanvasLayer

const ROOT := "D:/Dev/BuildCache/vv-play/m24/"
var files := OptionButton.new()

func display(ready_to_drive: bool) -> void:
	var panel := PanelContainer.new()
	add_child(panel)
	var style := StyleBoxFlat.new()
	style.bg_color = Color("101b21e8")
	style.set_content_margin_all(30)
	panel.add_theme_stylebox_override("panel",style)
	var stack := VBoxContainer.new()
	stack.add_theme_constant_override("separation",10)
	panel.add_child(stack)
	panel.position = Vector2(48,55)
	var title := Label.new()
	title.text = "TRAVESSIA DO SAL"
	title.add_theme_font_size_override("font_size",32)
	stack.add_child(title)
	var info := Label.new()
	info.text = "M24    /    Rust   •   10 Hz   •   15 min" if ready_to_drive else "Condução bloqueada   •   Ver Aprovar.cmd"
	info.modulate = Color("89eddb")
	stack.add_child(info)
	for item in [["Condução livre",21],["Missão   /   Destino a nordeste",22],["Reprodução",23],["Investigação",24],["Sair",0]]:
		if item[1]==23:
			var names := DirAccess.get_files_at(ROOT+"recordings")
			names.reverse()
			for name in names:
				if name.ends_with(".jsonl"): files.add_item(name.trim_suffix(".jsonl"))
			files.add_item("M23")
			stack.add_child(files)
		var b := Button.new()
		b.text = item[0]
		b.custom_minimum_size = Vector2(330,45)
		b.disabled = item[1] in [21,22] and not ready_to_drive
		b.pressed.connect(choose.bind(item[1]))
		stack.add_child(b)
	files.grab_focus()

func choose(code: int) -> void:
	if code in [23,24]:
		var f := FileAccess.open(ROOT+"selected.txt",FileAccess.WRITE)
		if not f: return
		var name := files.get_item_text(files.selected)
		f.store_string(name if name=="M23" else name+".jsonl")
		f.close()
	get_tree().quit(code)
