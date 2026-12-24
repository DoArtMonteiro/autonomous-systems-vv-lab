extends "res://scripts/m25.gd"
## Custo por funcionalidade na cena do M25. Percorre o mesmo troço da demonstração em cada variante.

const VARIANTS := ["base", "sem_msaa", "sem_sombras", "sem_ssao", "sem_brilho", "sem_solo", "sem_pedras", "sem_hud", "escala_67"]
var _variant := -1
var _rows := {}
var _tick := 0


func _ready() -> void:
	super()
	RenderingServer.viewport_set_measure_render_time(get_viewport().get_viewport_rid(), true)
	_next()


func _next() -> void:
	_variant += 1
	if _variant == VARIANTS.size():
		for name_ in _rows:
			var r: Array = _rows[name_]
			var line := "%-12s" % name_
			for k in 4:
				var list: Array = r.map(func(v): return v[k])
				list.sort()
				line += "  %s p50 %.2f p95 %.2f" % [["quadro", "gpu", "cpu", "guião"][k], list[list.size() / 2], list[int(list.size() * 0.95)]]
			print(line)
		print("PRIMITIVAS ", RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_PRIMITIVES_IN_FRAME),
			" DESENHOS ", RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME))
		get_tree().quit()
		return
	var on: String = VARIANTS[_variant]
	get_viewport().msaa_3d = Viewport.MSAA_DISABLED if on == "sem_msaa" else Viewport.MSAA_4X
	get_viewport().scaling_3d_scale = 0.67 if on == "escala_67" else 1.0
	world.sun.shadow_enabled = on != "sem_sombras"
	world.environment.ssao_enabled = on != "sem_ssao"
	world.environment.glow_enabled = on != "sem_brilho"
	for item in world.get_children():
		if item is MultiMeshInstance3D:
			item.visible = on != "sem_pedras"
		elif item is MeshInstance3D:
			item.visible = on != "sem_solo"
	overlay.visible = on != "sem_hud"
	cursor = 300.0
	_tick = 0


func _process(_dt: float) -> void:
	var begun := Time.get_ticks_usec()
	super(1.0 / 144.0)
	var used := (Time.get_ticks_usec() - begun) / 1000.0
	_tick += 1
	if _tick > 30:
		var view := get_viewport().get_viewport_rid()
		_rows.get_or_add(VARIANTS[_variant], []).append([_intervals[-1], RenderingServer.viewport_get_measured_render_time_gpu(view),
			RenderingServer.viewport_get_measured_render_time_cpu(view), used])
	if _tick == 430:
		_next()
