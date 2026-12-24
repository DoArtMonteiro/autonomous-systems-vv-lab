extends RefCounted
## Leitura do terreno comum ao motor. O formato está em scripts/cinematic/m25/terrain.py.
## Coordenadas da cena em metros: x a este, -z a norte. A interpolação replica a do Rust.

const FILE := "res://terrain/travessia25.bin"
const HEADER := 14

var data: PackedByteArray
var size := 0
var step := 0.25
var half := 96.0
var outer_size := 0
var outer_step := 3.0
var stones: Array[Dictionary] = []
var sha := ""
var _sand := 0


func open() -> bool:
	data = FileAccess.get_file_as_bytes(FILE)
	if data.size() < HEADER or data.slice(0, 4).get_string_from_ascii() != "VVT1":
		return false
	size = data.decode_u16(4)
	step = data.decode_u16(6) / 1000.0
	outer_size = data.decode_u16(8)
	outer_step = data.decode_u16(10) / 1000.0
	half = (size - 1) / 2.0 * step
	_sand = HEADER + size * size * 2
	var first := _sand + size * size + outer_size * outer_size * 2
	var count := data.decode_u16(12)
	if data.size() != first + count * 16:
		return false
	for i in count:
		var at := first + i * 16
		var x := data.decode_s32(at) / 1000.0
		var z := -data.decode_s32(at + 4) / 1000.0
		stones.append({"position": Vector3(x, height(x, z), z), "radius": data.decode_u16(at + 8) / 1000.0,
			"height": data.decode_u16(at + 10) / 1000.0, "yaw": deg_to_rad(data.decode_u16(at + 12)),
			"kind": data.decode_u16(at + 14)})
	sha = FileAccess.get_sha256(FILE)
	return true


func height(x: float, z: float) -> float:
	var u := clampf((x + half) / step, 0.0, size - 1.001)
	var v := clampf((half - z) / step, 0.0, size - 1.001)
	var i := int(u)
	var j := int(v)
	var f := u - i
	var g := v - j
	var at := HEADER + 2 * (j * size + i)
	var b := data.decode_s16(at + 2)
	var c := data.decode_s16(at + 2 * size)
	if f + g <= 1.0:
		var a := data.decode_s16(at)
		return (a + (b - a) * f + (c - a) * g) * 0.001
	var d := data.decode_s16(at + 2 * size + 2)
	return (d + (c - d) * (1.0 - f) + (b - d) * (1.0 - g)) * 0.001


func normal(x: float, z: float, reach := 0.5) -> Vector3:
	return Vector3(height(x - reach, z) - height(x + reach, z), 2.0 * reach,
		height(x, z - reach) - height(x, z + reach)).normalized()


func sand(x: float, z: float) -> float:
	var i := clampi(roundi((x + half) / step), 0, size - 1)
	var j := clampi(roundi((half - z) / step), 0, size - 1)
	return data[_sand + j * size + i] / 255.0


func outer_height(i: int, j: int) -> float:
	return data.decode_s16(_sand + size * size + 2 * (j * outer_size + i)) * 0.01


## Interseção de um raio com o relevo, por avanço e bisseção. Devolve null fora da área.
func intersect(origin: Vector3, direction: Vector3) -> Variant:
	var travelled := 0.0
	var previous := 0.0
	while travelled < 260.0:
		var p := origin + direction * travelled
		if absf(p.x) < half and absf(p.z) < half and p.y <= height(p.x, p.z):
			for i in 12:
				var middle := (previous + travelled) / 2.0
				p = origin + direction * middle
				if p.y <= height(p.x, p.z):
					travelled = middle
				else:
					previous = middle
			return origin + direction * travelled
		previous = travelled
		travelled += clampf((p.y - height(p.x, p.z)) * 0.4, 0.15, 3.0)
	return null


func height_image() -> Image:
	return Image.create_from_data(size, size, false, Image.FORMAT_RG8, data.slice(HEADER, _sand))


func sand_image() -> Image:
	return Image.create_from_data(size, size, false, Image.FORMAT_R8, data.slice(_sand, _sand + size * size))
