extends RefCounted
## Aspeto de cada mundo: luz, céu, neblina e paleta do solo. Ilustrativo, sem medidas de um local real.
## `light`, `low` e `night` são as três luzes: [elevação, rumo, cor, energia].
## `sky`, `dusk` e `dark` são os tons do céu nas mesmas luzes: zénite, horizonte e halo.

const EARTH := Vector3(-0.42, 0.29, -0.81)
const JUPITER := Vector3(0.62, 0.22, -0.75)

const LOOKS := {
	"sal": {
		"cliffs": true, "note": "Salt flats, low dunes and a worn crater.",
		"light": [-42.0, -78.0, "fff0dc", 2.1], "low": [-16.0, -62.0, "ffc48f", 2.25], "night": [-36.0, 35.0, "b7c2e8", 0.29],
		"sky": ["7d6d62", "d3b79a", "fff0d6"], "dusk": ["5c505a", "c4916f", "ffd3a1"], "dark": ["05060a", "17120f", "2a2533"], "veil": 0.35,
		"ambient": ["cabfb8", 0.56], "ambient_low": ["9d98b4", 0.56], "ambient_night": ["4a4c6c", 0.42], "fog": [0.00055, 0.00072, 0.0006],
		"crust": ["a8977f", "d0c0a8"], "sand": ["9d704f", "c29678"], "strata": ["86543f", "b88a6e", "cda990"],
		"patch": ["8f7560", 0.45], "bedding": 0.85, "dust": "d1a27e", "track": 1.0},
	"colinas": {
		"note": "Iron-rich ridges and valleys. You have to pick a pass.",
		"light": [-34.0, -128.0, "ffeeda", 2.3], "low": [-13.0, -150.0, "ffb884", 2.45], "night": [-30.0, -30.0, "b7c2e8", 0.40],
		"sky": ["74697a", "d2ad8c", "ffe9cc"], "dusk": ["4a425c", "b47c68", "ffc596"], "dark": ["05060a", "181110", "2c2231"], "veil": 0.55,
		"ambient": ["bfb4ba", 0.52], "ambient_low": ["9092b4", 0.54], "ambient_night": ["4b4a6a", 0.42], "fog": [0.00038, 0.00052, 0.00045],
		"crust": ["855f4c", "b48a6e"], "sand": ["95573c", "b87650"], "strata": ["5c3226", "935a42", "b07e62"],
		"patch": ["643c30", 0.8], "bedding": 0.55, "dust": "c98f69", "track": 1.0},
	"desfiladeiro": {
		"cliffs": true, "note": "A canyon floor between stepped walls, with a side valley up to a terrace.",
		"light": [-50.0, -100.0, "fff1de", 2.1], "low": [-27.0, -158.0, "ffcb98", 2.5], "night": [-52.0, -60.0, "b7c2e8", 0.40],
		"sky": ["7f7282", "d8b999", "fff0d8"], "dusk": ["54495e", "c29378", "ffd0a0"], "dark": ["05060a", "1a120f", "2e2532"], "veil": 0.30,
		"ambient": ["cdb6a8", 0.60], "ambient_low": ["a89ab0", 0.60], "ambient_night": ["514a66", 0.46], "fog": [0.00045, 0.0006, 0.0005],
		"crust": ["9c8069", "c6a88b"], "sand": ["a26745", "c58c60"], "strata": ["6e3426", "ac6847", "d6a47c"],
		"patch": ["8a5238", 0.5], "bedding": 1.0, "dust": "d29f78", "track": 1.0},
	"lua": {
		"note": "A lunar mare with craters and old massifs. One-sixth gravity and no air.",
		"light": [-24.0, -70.0, "fffaf2", 2.05], "low": [-9.0, -84.0, "fff7ec", 2.6], "night": [-17.0, -152.6, "a8c2ff", 0.62],
		"sky": ["000000", "000000", "000000"], "dusk": ["000000", "000000", "000000"], "dark": ["000000", "000000", "000000"], "veil": 0.0,
		"stars": 1.0, "planet": 1,
		"ambient": ["9a978f", 0.16], "ambient_low": ["8c8a86", 0.13], "ambient_night": ["4a5c84", 0.52], "fog": [0.0, 0.0, 0.0],
		"crust": ["5b5956", "7c7974"], "sand": ["55534f", "73706b"], "strata": ["55534f", "696661", "7a7771"],
		"patch": ["c4c1ba", 0.55], "bedding": 0.0, "ripples": 0.0, "dust": "a5a29b", "track": 1.3, "bare": true},
	"tita": {
		"note": "Long dunes under a thick orange haze.",
		"light": [-30.0, -110.0, "ffd08c", 1.1], "low": [-14.0, -135.0, "f0a35a", 0.85], "night": [-34.0, -40.0, "c08a54", 0.30],
		"sky": ["a86f2b", "c98d42", "e6ac60"], "dusk": ["6a421d", "96602a", "c98a45"], "dark": ["100904", "24160a", "3e2710"], "veil": 0.15, "haze": true,
		"ambient": ["cf9a5a", 0.66], "ambient_low": ["a26c3a", 0.60], "ambient_night": ["6e4a28", 0.46], "fog": [0.0030, 0.0038, 0.0034],
		"crust": ["8a7357", "b89c74"], "sand": ["55381f", "7a5533"], "strata": ["5c4630", "80633f", "998056"],
		"patch": ["33281f", 0.9], "bedding": 0.2, "mottle": 0.55, "dust": "a07a4c", "track": 0.9},
	"vulcao": {
		"note": "Lava lobes, moss and cinder cones below a snow-capped volcano.",
		"light": [-36.0, -150.0, "fff6e8", 2.4], "low": [-14.0, -118.0, "ffd2a0", 2.5], "night": [-38.0, 20.0, "bcd0ff", 0.60],
		"sky": ["356299", "aec6dc", "fff4e0"], "dusk": ["2f456f", "d6a68e", "ffd9a8"], "dark": ["030712", "0f1a2c", "26324a"], "veil": 0.85,
		"ambient": ["a0b4d0", 0.70], "ambient_low": ["8a98bc", 0.64], "ambient_night": ["41567f", 0.68], "fog": [0.00015, 0.00022, 0.0002],
		"crust": ["3d3a38", "5b5650"], "sand": ["35322f", "4d4741"], "strata": ["37322e", "544d46", "69625b"],
		"patch": ["221e1d", 0.85], "bedding": 0.15, "ripples": 0.15, "dust": "6e675f", "track": 0.8, "moss": "4a5230", "snow": 660.0},
	"gelo": {
		"note": "Broken ice plates and double ridges, with Jupiter low on the horizon.",
		"light": [-23.0, -95.0, "fff4ea", 1.9], "low": [-9.0, -112.0, "ffe0c4", 2.1], "night": [-12.8, 140.4, "ffd9b4", 0.27],
		"sky": ["000000", "010206", "203048"], "dusk": ["000000", "010104", "281c20"], "dark": ["000000", "000000", "0c0a0c"], "veil": 0.0,
		"stars": 1.0, "planet": 2,
		"ambient": ["7d9ac4", 0.34], "ambient_low": ["66779c", 0.30], "ambient_night": ["3a4c78", 0.42], "fog": [0.00012, 0.00012, 0.00012],
		"crust": ["9db4c6", "d6e4ee"], "sand": ["1d4258", "5b91ab"], "strata": ["6f92ae", "a9c8dc", "e2eff8"],
		"patch": ["6e3624", 0.9], "bedding": 0.0, "ripples": 0.0, "dust": "dbe8f0", "track": 0.7, "bare": true, "ice": 1.0},
	"costa": {
		"note": "A fictional coastal launch site: pads, service roads, dunes and open sea.",
		"light": [-44.0, 38.0, "fff3e0", 2.3], "low": [-10.0, 74.0, "ffbc84", 2.3], "night": [-34.0, -32.0, "c4d6ff", 0.40],
		"sky": ["2f66ad", "b4cde4", "fff2da"], "dusk": ["324a7c", "e5a983", "ffcf96"], "dark": ["040916", "152136", "33405c"], "veil": 0.45,
		"cumulus": 0.9,
		"ambient": ["a6bcda", 0.58], "ambient_low": ["93a0c4", 0.54], "ambient_night": ["34486e", 0.55], "fog": [0.00024, 0.00032, 0.00028],
		"crust": ["7d6c4c", "a38d66"], "sand": ["b59b70", "d0ba90"], "strata": ["665a4c", "85765f", "9e8d72"],
		"patch": ["5e6440", 0.42], "bedding": 0.2, "ripples": 0.55, "dust": "cbb487", "track": 1.0, "moss": "3f5227", "coast": 1.0},
	"serra": {
		"cliffs": true, "note": "A large alpine valley with a lake, a river, pine forest, mountain huts and snow above.",
		"light": [-38.0, 62.0, "fff4e2", 2.3], "low": [-21.0, 80.0, "ffc28c", 2.4], "night": [-40.0, -30.0, "c4d6ff", 0.50],
		"sky": ["2b64b0", "b6d0e8", "fff4e0"], "dusk": ["2c4272", "e0a687", "ffd09a"], "dark": ["040916", "121e34", "2c3854"], "veil": 0.35,
		"cumulus": 0.75,
		"ambient": ["a4bad8", 0.66], "ambient_low": ["8c9cc2", 0.62], "ambient_night": ["3a4e76", 0.60], "fog": [0.00018, 0.00026, 0.00022],
		"crust": ["55602f", "7f8446"], "sand": ["77726a", "9c968a"], "strata": ["55524e", "77726c", "938d84"],
		"patch": ["8a7c45", 0.45], "bedding": 0.25, "ripples": 0.0, "dust": "7f7655", "track": 0.8, "moss": "33481f",
		"snow": 190.0, "alpine": 1.0},
	"karst": {
		"cliffs": true, "note": "Limestone towers over a winding river, rice fields, bamboo and a ford between two hamlets.",
		"light": [-34.0, 48.0, "ffeccc", 2.1], "low": [-12.0, 74.0, "ffae72", 2.3], "night": [-38.0, -40.0, "c4d6ff", 0.46],
		"sky": ["4a86b8", "cfdcdc", "fff0d6"], "dusk": ["3a4a74", "eaa47c", "ffcf96"], "dark": ["050a14", "14232c", "2b3a48"], "veil": 0.55,
		"cumulus": 0.5,
		"ambient": ["b4c6c6", 0.70], "ambient_low": ["a8a0b4", 0.62], "ambient_night": ["3a4e70", 0.58], "fog": [0.00075, 0.00095, 0.00085],
		"crust": ["56682c", "85943f"], "sand": ["80704e", "a8986c"], "strata": ["6a6c66", "92938a", "b4b2a4"],
		"patch": ["b9c83c", 1.0], "bedding": 0.3, "ripples": 0.0, "dust": "8a805a", "track": 0.9, "moss": "2c451c",
		"alpine": 1.0, "broadleaf": true},
	# Arquipélago atlântico temperado. `sea` liga o mar em volta, a aldeia e a vegetação das ilhas.
	"ilhas": {
		"cliffs": true, "note": "A volcanic island, a sheltered bay, a village, a lighthouse and open sea all around.",
		"light": [-41.0, 34.0, "fff2dc", 2.3], "low": [-11.0, 68.0, "ffb47a", 2.45], "night": [-36.0, -28.0, "c4d6ff", 0.46],
		"sky": ["2f6cb4", "b9d3e6", "fff1d8"], "dusk": ["34467a", "eea878", "ffca90"], "dark": ["040916", "13223a", "2c3d5c"], "veil": 0.40,
		"cumulus": 0.7,
		"ambient": ["a9c0dc", 0.66], "ambient_low": ["9a98bc", 0.60], "ambient_night": ["36507c", 0.60], "fog": [0.00022, 0.00032, 0.00026],
		"crust": ["4c6a2c", "7f9440"], "sand": ["8d7a5c", "c2ac84"], "strata": ["2f2d2c", "514a44", "756a5e"],
		"patch": ["2e4420", 0.62], "bedding": 0.18, "ripples": 0.25, "dust": "a09070", "track": 0.9, "moss": "2b451a",
		"coast": 1.0, "alpine": 1.0, "broadleaf": true, "sea": true},
	"noctis": {
		"cliffs": true, "note": "A maze of canyon floors between layered mesas, with dune fields and dust in the air.",
		"light": [-33.0, -112.0, "ffead0", 2.25], "low": [-13.0, -128.0, "ffae78", 2.4], "night": [-34.0, -20.0, "b7c2e8", 0.42],
		"sky": ["7b6a6c", "d6a983", "ffe6c4"], "dusk": ["46405c", "b57560", "bcd0ea"], "dark": ["05060a", "1a100d", "2e2030"], "veil": 0.45,
		"ambient": ["c6b2ac", 0.56], "ambient_low": ["9c8fae", 0.58], "ambient_night": ["4e4866", 0.46], "fog": [0.00055, 0.00080, 0.00068],
		"crust": ["8c5a42", "bc8763"], "sand": ["8a4c33", "b06f4a"], "strata": ["612f22", "a65c3f", "cf9a72"],
		"patch": ["4a3430", 0.75], "bedding": 0.72, "dust": "cc9268", "track": 1.0, "arches": true},
}


static func of(world: String) -> Dictionary:
	return LOOKS[world]
