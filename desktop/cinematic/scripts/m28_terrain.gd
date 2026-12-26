extends "res://scripts/m25_terrain.gd"
## Leitura dos mundos do M28 (VVT2). O formato está em scripts/cinematic/m28/worlds.py.
## Mantém as funções do M25 que a suspensão, os rastos e a câmara usam.

const FOLDER := "res://terrain/m28/"
const NAMES := ["sal", "colinas", "desfiladeiro", "lua", "tita", "vulcao", "gelo", "costa", "serra", "noctis", "karst", "ilhas"]

var meta := {}
var limit := 88.0
## Há mar aberto: abaixo de zero vê-se a água e não o fundo.
var sea := false
var rings: Array[Dictionary] = []
var _first := 0
var _unit := 0.001


func load_world(world: String) -> bool:
	if world not in NAMES:
		return false
	var path := FOLDER + world + ".bin"
	data = FileAccess.get_file_as_bytes(path)
	if data.size() < 8 or data.slice(0, 4).get_string_from_ascii() != "VVT2":
		return false
	_first = 8 + data.decode_u32(4)
	var parsed = JSON.parse_string(data.slice(8, _first).get_string_from_utf8())
	if not parsed is Dictionary:
		return false
	meta = parsed
	# A base costeira é anterior ao campo `water`: o mar vem do ficheiro dos pontos, como no motor.
	if not meta.has("water"):
		meta.water = preload("res://scripts/m28_catalogue.gd").points(meta.name).get("water", [])
	sea = meta.get("sea", false) or meta.name == "costa"
	size = int(meta.size)
	step = meta.step_mm / 1000.0
	_unit = meta.unit_um / 1e6
	half = (size - 1) / 2.0 * step
	limit = meta.limit_mm / 1000.0
	_sand = _first + size * size * 2
	var at := _sand + size * size
	for ring in meta.rings:
		rings.append({"size": int(ring[0]), "step": ring[1] / 1000.0, "first": at})
		at += int(ring[0]) * int(ring[0]) * 2
	if data.size() != at + int(meta.stones) * 16:
		return false
	for i in int(meta.stones):
		var o := at + i * 16
		var x := data.decode_s32(o) / 1000.0
		var z := -data.decode_s32(o + 4) / 1000.0
		stones.append({"position": Vector3(x, height(x, z), z), "radius": data.decode_u16(o + 8) / 1000.0,
			"height": data.decode_u16(o + 10) / 1000.0, "yaw": deg_to_rad(data.decode_u16(o + 12)),
			"kind": data.decode_u16(o + 14)})
	sha = FileAccess.get_sha256(path)
	return true


func height(x: float, z: float) -> float:
	var u := clampf((x + half) / step, 0.0, size - 1.001)
	var v := clampf((half - z) / step, 0.0, size - 1.001)
	var i := int(u)
	var j := int(v)
	var f := u - i
	var g := v - j
	var at := _first + 2 * (j * size + i)
	var b := data.decode_s16(at + 2)
	var c := data.decode_s16(at + 2 * size)
	if f + g <= 1.0:
		var a := data.decode_s16(at)
		return (a + (b - a) * f + (c - a) * g) * _unit
	var d := data.decode_s16(at + 2 * size + 2)
	return (d + (c - d) * (1.0 - f) + (b - d) * (1.0 - g)) * _unit


## Altura do que se vê: o solo ou o mar.
func surface(x: float, z: float) -> float:
	return maxf(height(x, z), 0.0) if sea else height(x, z)


func ring_height(ring: Dictionary, i: int, j: int) -> float:
	return data.decode_s16(ring.first + 2 * (j * ring.size + i)) * 0.1


## Mais alcance do que no M25, porque a câmara de voo fica a centenas de metros.
func intersect(origin: Vector3, direction: Vector3) -> Variant:
	for k in 5:
		var hit = super.intersect(origin + direction * 250.0 * k, direction)
		if hit != null:
			return hit
	return null


func height_image() -> Image:
	return Image.create_from_data(size, size, false, Image.FORMAT_RG8, data.slice(_first, _sand))
