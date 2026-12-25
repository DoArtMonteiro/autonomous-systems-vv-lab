extends RefCounted
## Definições gráficas. Ficam em settings.json e não alteram a simulação nem as gravações.

static var FILE: String = preload("res://scripts/m28_places.gd").root() + "settings.json"
## Sombra "soft" 1 sem TAA desenha uma trama de pontos nas penumbras; o perfil Fluido usa sombra dura.
const PRESETS := {
	"fluido": {"scale": 0.77, "msaa": 0, "shadow": 2048, "reach": 70.0, "splits": 2, "soft": 0, "ssao": 0, "glow": false, "detail": 0.35, "lod": 0.6},
	"equilibrado": {"scale": 1.0, "msaa": 2, "shadow": 4096, "reach": 120.0, "splits": 4, "soft": 2, "ssao": 1, "glow": true, "detail": 0.7, "lod": 1.0},
	"qualidade": {"scale": 1.0, "msaa": 4, "shadow": 4096, "reach": 190.0, "splits": 4, "soft": 3, "ssao": 2, "glow": true, "detail": 1.0, "lod": 1.7},
}
const ROWS := [
	["preset", "Qualidade", ["fluido", "equilibrado", "qualidade"], ["Fluido", "Equilibrado", "Qualidade"]],
	["frames", "Imagens por segundo", ["sinc", "60", "120", "livre"], ["Ecrã", "60", "120", "Sem limite"]],
	["scale", "Resolução da cena", ["auto", "67", "85", "100"], ["Do perfil", "67%", "85%", "100%"]],
]

static var values := {"preset": "equilibrado", "frames": "sinc", "scale": "auto"}


static func read() -> void:
	var saved = JSON.parse_string(FileAccess.get_file_as_string(FILE)) if FileAccess.file_exists(FILE) else null
	if saved is Dictionary:
		for row in ROWS:
			if saved.get(row[0]) in row[2]:
				values[row[0]] = saved[row[0]]


static func choose(key: String, value: String) -> void:
	values[key] = value
	var file := FileAccess.open(FILE, FileAccess.WRITE)
	if file:
		file.store_string(JSON.stringify(values))


static func current() -> Dictionary:
	return PRESETS[values.preset]


## Aplica o que pertence à janela. A cena trata das sombras, do detalhe e do ambiente.
static func apply(view: Viewport) -> void:
	var p := current()
	view.scaling_3d_scale = p.scale if values.scale == "auto" else int(values.scale) / 100.0
	view.scaling_3d_mode = Viewport.SCALING_3D_MODE_FSR if view.scaling_3d_scale < 1.0 else Viewport.SCALING_3D_MODE_BILINEAR
	view.msaa_3d = {0: Viewport.MSAA_DISABLED, 2: Viewport.MSAA_2X, 4: Viewport.MSAA_4X}[p.msaa]
	view.screen_space_aa = Viewport.SCREEN_SPACE_AA_SMAA if p.msaa == 0 else Viewport.SCREEN_SPACE_AA_DISABLED
	RenderingServer.directional_shadow_atlas_set_size(p.shadow, true)
	RenderingServer.directional_soft_shadow_filter_set_quality(p.soft)
	RenderingServer.environment_set_ssao_quality([RenderingServer.ENV_SSAO_QUALITY_VERY_LOW, RenderingServer.ENV_SSAO_QUALITY_LOW,
		RenderingServer.ENV_SSAO_QUALITY_MEDIUM][p.ssao], true, 0.5, 2, 50, 300)
	DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_ENABLED if values.frames == "sinc" else DisplayServer.VSYNC_DISABLED)
	Engine.max_fps = int(values.frames) if values.frames in ["60", "120"] else 0


static func label() -> String:
	for row in ROWS:
		if row[0] == "preset":
			return row[3][row[2].find(values.preset)]
	return ""
