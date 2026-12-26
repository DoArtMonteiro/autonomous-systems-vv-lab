extends RefCounted
## Onde estão o motor, a cache, os modelos e as gravações. O lançador diz (VV28_*) e retira os
## valores herdados; sem ele, é a árvore de desenvolvimento.

const DEV := "D:/Dev/BuildCache/vv-play/m32/"


static func root() -> String:
	var value := OS.get_environment("VV28_ROOT")
	return value.replace("\\", "/").trim_suffix("/") + "/" if value != "" else DEV


static func engine() -> String:
	var value := OS.get_environment("VV28_ENGINE")
	return value if value != "" else root() + "target/release/vv-horizon.exe"


static func cache() -> String:
	var value := OS.get_environment("VV28_CACHE")
	return value.replace("\\", "/").trim_suffix("/") + "/" if value != "" else root() + "cache/"


## Modelos derivados, fora do repositório: "rover", "lm" e "ingenuity".
static func model(name_: String) -> String:
	var given = JSON.parse_string(OS.get_environment("VV28_MODELS")) if OS.get_environment("VV28_MODELS") != "" else null
	if given is Dictionary and given.get(name_) is String:
		return given[name_]
	if name_ == "rover":
		return "D:/Dev/BuildCache/vv-play/m25/rover25.glb"
	return root() + name_ + "28.glb"


## Pastas de onde uma gravação pode ser aberta.
static func shelves() -> Array:
	var given = JSON.parse_string(OS.get_environment("VV28_SHELVES")) if OS.get_environment("VV28_SHELVES") != "" else null
	if given is Array:
		return given.map(func(p): return str(p).replace("\\", "/"))
	var found: Array = [root() + "recordings", root() + "work"]
	for old in ["m31", "m29", "m28", "m27", "m26", "m25"]:
		found.append("D:/Dev/BuildCache/vv-play/%s/recordings" % old)
	return found
