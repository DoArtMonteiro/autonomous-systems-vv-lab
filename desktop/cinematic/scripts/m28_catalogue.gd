extends RefCounted
## Veículos, mundos e cenários de catalogue28.json. O Studio e o lançador leem o mesmo ficheiro.

const FILE := "res://catalogue28.json"
const POINTS := "res://terrain/m28/points.json"
## Nomes de cenário nas gravações do M25 e do M26.
const FORMER := {"travessia": "traverse", "descida": "descent", "encosta": "slope", "salto": "hop"}

static var _data := {}


static func data() -> Dictionary:
	if _data.is_empty():
		_data = JSON.parse_string(FileAccess.get_file_as_string(FILE))
	return _data


static func entry(list: String, id: Variant) -> Dictionary:
	for item in data()[list]:
		if item.id == id:
			return item
	return {}


## Cenário do catálogo para uma escolha ou uma gravação antiga.
static func scenario(id: Variant) -> Dictionary:
	var found := entry("scenarios", FORMER.get(id, id))
	return found if not found.is_empty() else entry("scenarios", "traverse")


## Pontos de percurso de um mundo, em metros da cena.
static func points(world: String) -> Dictionary:
	var all = JSON.parse_string(FileAccess.get_file_as_string(POINTS)) if FileAccess.file_exists(POINTS) else null
	if not all is Dictionary or not all.get("worlds", all).has(world):
		return {}
	var raw: Dictionary = all.get("worlds", all)[world]
	var place := func(p: Array) -> Vector2: return Vector2(p[0], -p[1]) / 1000.0
	var found := {"gates": raw.gates.map(place), "summit": [place.call(raw.summit)], "survey": raw.survey.map(place),
		"water": raw.get("water", [])}
	# Só nos mundos navegáveis: ancoradouro, portas de boias e locais de amaragem.
	if raw.has("moor"):
		found.moor = place.call(raw.moor)
	for key in ["sea_gates", "sea_survey"]:
		if raw.has(key):
			found[key] = raw[key].map(place)
	return found
