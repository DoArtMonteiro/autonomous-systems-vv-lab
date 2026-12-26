"""Dados só de imagem dos mundos do M28. O motor não os lê e os .bin de worlds.py não mudam.

Para cada mundo escreve desktop/cinematic/terrain/m28/<mundo>.vis.bin com:
  - dois campos exteriores (3 m até 768 m e 12 m até 3072 m) com altura e areia;
  - a máscara própria de cada mundo nas três grelhas;
  - o erro de altura de cada ladrilho com um, dois ou três níveis de simplificação;
  - nos mundos com água, três canais: distância à água, distância à estrada e floresta.
As normais e a sombra das concavidades calculam-se na cena a partir das alturas.

Formato: "VVV1" | u32 comprimento | JSON | blocos zlib indicados no JSON. `--check` compara o conteúdo.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import sys
import zlib

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worlds  # noqa: E402
from worlds import cells, fbm, lattice, smooth, spiral  # noqa: E402

OUTPUT = worlds.OUTPUT
NAMES = list(worlds.WORLDS)
UNIT = 0.1
# Nome, passo, amostras por lado, largura do ladrilho em metros e faixa de transição.
OUTER = (("mid", 3.0, 513, None, 24.0), ("far", 12.0, 513, 768.0, 96.0))
# Na costa a terra vai até aos 6 km, perto de onde acaba o mar, para o horizonte não ter um degrau.
OUTER_COAST = (OUTER[0], ("far", 24.0, 513, 768.0, 96.0))
# Nos mundos grandes a grelha do motor já chega aos 768 m.
OUTER_LARGE = (("mid", 6.0, 513, 384.0, 48.0), ("far", 24.0, 513, 1536.0, 192.0))
INNER_CELLS = 64


def inner_of(name):
    data = (OUTPUT / f"{name}.bin").read_bytes()
    length, = struct.unpack_from("<I", data, 4)
    meta = json.loads(data[8:8 + length])
    n = meta["size"]
    height = np.frombuffer(data, "<i2", n * n, 8 + length).reshape(n, n) * (meta["unit_um"] / 1e6)
    sand = np.frombuffer(data, "u1", n * n, 8 + length + 2 * n * n).reshape(n, n) / 255
    first = len(data) - 16 * meta["stones"]
    rocks = [struct.unpack_from("<2i4H", data, first + 16 * i) for i in range(meta["stones"])]
    return meta, height, sand, rocks


def loosened(name, x, y):
    """Dunas de Titã e placas de Europa: fora da área conduzível as coordenadas deslocam-se cada vez mais,
    para o desenho não se repetir visto de cima. Junto à grelha do motor o desvio é nulo."""
    if name not in ("tita", "gelo"):
        return x, y
    grow = smooth(200, 520, np.hypot(x, y))
    size, reach = (430, 150) if name == "tita" else (190, 55)
    return (x + grow * reach * fbm(x, y, size, 3, 1101), y + grow * reach * fbm(x, y, size, 3, 1102))


def relief(name, x, y, step):
    if name == "lua":
        # As crateras finas do mar e as grandes do horizonte coexistem, para as duas grelhas coincidirem.
        z, sand = worlds.lua(x, y, min(step, 4.0))
        reach = np.hypot(x, y)
        for i, cx, cy in spiral(260, 3100, 1.1):
            r = 40 + 210 * (((i * 61) % 103) / 102) ** 3
            worlds.dig(x, y, z, cx, cy, r, r * 0.17, smooth(300, 520, reach))
        return z, sand
    z, sand = worlds.WORLDS[name]["make"](*loosened(name, x, y), step)
    if name == "tita":
        # Zonas largas de dunas mais baixas ou quase planas.
        calm = 1 - 0.7 * smooth(0.0, 0.3, fbm(x, y, 520, 2, 1103)) * smooth(230, 520, np.hypot(x, y))
        z, sand = z * calm, sand * (0.45 + 0.55 * calm)
    return z, sand


def mask(name, x, y, step):
    """Canal próprio de cada mundo, entre 0 e 1."""
    zero = np.zeros(x.shape)
    if step >= 3:
        x, y = loosened(name, x, y)
    if name == "gelo":
        edge, gap, _, ridges = worlds.ice(x, y)
        stain = 0.75 * smooth(gap + 1.3, 0.2, edge)
        if step < 3:
            thin, *_ = cells(x + 5 * fbm(x, y, 14, 2, 801), y + 5 * fbm(x, y, 14, 2, 802), 13, 803)
            stain = np.maximum(stain, 0.6 * smooth(0.55, 0.0, thin) * smooth(-0.05, 0.2, fbm(x, y, 40, 2, 804)))
        for across, _, half in ridges:
            s = np.abs(across)
            stain = np.maximum(stain, np.exp(-((s / (0.55 * half)) ** 2)))
            stain = np.maximum(stain, 0.45 * np.exp(-((s / (2.3 * half)) ** 4)) * np.clip(0.6 + 2 * fbm(x, y, 17, 2, 805), 0, 1))
        return stain
    if name == "lua":
        # Auréolas claras de ejeções nas crateras mais recentes.
        light = zero
        fresh = [(70, 62, 46), (34, -104, 33)]
        fresh += [(cx, cy, 2.2 + 13 * (((i * 61) % 103) / 102) ** 3.2) for i, cx, cy in spiral(230, 250, 0.4) if i % 9 == 4]
        fresh += [(cx, cy, 40 + 210 * (((i * 61) % 103) / 102) ** 3) for i, cx, cy in spiral(260, 3100, 1.1) if i % 8 == 3]
        for k, (cx, cy, r) in enumerate(fresh):
            cols = np.flatnonzero(np.abs(x[0] - cx) <= 3.2 * r)
            rows = np.flatnonzero(np.abs(y[:, 0] - cy) <= 3.2 * r)
            if not cols.size or not rows.size:
                continue
            box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
            px, py = x[box] - cx, y[box] - cy
            d = np.hypot(px, py) / r
            rays = 0.55 + 0.45 * np.cos(np.arctan2(py, px) * (7 + k % 5) + k)
            halo = np.exp(-(((d - 1.05) / 0.35) ** 2)) + 0.6 * np.clip(1 - (d - 1) / 2.2, 0, 1) * (d > 1) * rays
            light = light.copy()
            light[box] = np.maximum(light[box], np.clip(halo, 0, 1))
        return light
    if name == "vulcao":
        lobe = fbm(x + 30 * fbm(x, y, 60, 2, 15), y, 120, 3, 21)
        return smooth(0.02, 0.14, lobe)
    if name == "tita":
        return smooth(0.0, 0.24, fbm(x, y, 46, 3, 811)) * 0.8
    if name == "colinas":
        return smooth(0.02, 0.26, fbm(x, y, 58, 3, 812))
    if name == "desfiladeiro":
        return smooth(0.04, 0.3, fbm(x, y, 39, 3, 813))
    if name == "costa":
        # Moitas de várias dimensões, com o contorno deslocado e zonas largas quase limpas.
        wx = x + 18 * fbm(x, y, 60, 2, 815)
        wy = y + 18 * fbm(x, y, 60, 2, 816)
        region = smooth(-0.14, 0.16, fbm(wx, wy, 140, 3, 817))
        clumps = smooth(-0.02, 0.22, fbm(wx, wy, 23, 4, 814))
        return clumps * (0.2 + 0.8 * region)
    if name == "serra":
        # Zonas de prado mais seco e mais florido, só para o tom.
        return smooth(-0.04, 0.3, fbm(x, y, 63, 3, 1080))
    if name == "noctis":
        return smooth(0.0, 0.3, fbm(x, y, 84, 3, 1090))
    if name == "ilhas":
        # Mato de urze em manchas nas encostas e, no baixio, talhões separados por sebes escuras.
        clumps = smooth(0.0, 0.24, fbm(x + 12 * fbm(x, y, 40, 2, 1351), y, 31, 4, 1352))
        u, v = x * 0.90 + y * 0.44, y * 0.90 - x * 0.44
        u, v = u + 16 * fbm(x, y, 60, 3, 1353), v + 16 * fbm(x, y, 60, 3, 1354)
        edge = np.minimum((0.5 - np.abs((u / 34) % 1.0 - 0.5)) * 34, (0.5 - np.abs((v / 46) % 1.0 - 0.5)) * 46)
        farm = smooth(230, 130, np.hypot(x - 20, (y + 90) * 1.25))
        # As sebes têm falhas, para os talhões não desenharem uma quadrícula.
        hedge = smooth(2.6, 0.9, edge) * farm * smooth(-0.12, 0.08, fbm(x, y, 29, 2, 1355))
        return np.maximum(clumps * (1 - 0.85 * farm), 0.9 * hedge)
    if name == "karst":
        # Arrozais em manta de retalhos: cada campo com o seu verde e os muretes sem tinta.
        share, _ = worlds.karst_fields(x, y)
        u, v = x * 0.94 + y * 0.34, y * 0.94 - x * 0.34
        field = lattice(np.floor(u / 27).astype(int), np.floor(v / 39).astype(int), 1219)
        edge = np.minimum((0.5 - np.abs((u / 27) % 1.0 - 0.5)) * 27, (0.5 - np.abs((v / 39) % 1.0 - 0.5)) * 39)
        return share * (0.12 + 0.88 * field) * smooth(0.8, 2.6, edge)
    return zero


def features(name, x, y):
    """Água, estrada e floresta dos vales: 0,5 é a margem; cada unidade vale dezasseis metros."""
    if name == "ilhas":
        # Sem cápsulas: o canal da água fica sempre em seco, para o chão não pintar lagos.
        z, coast, _ = worlds.ilhas_base(x, y)
        road = worlds.ilhas_road_gap(x, y)
        return np.stack((np.ones(x.shape), np.clip(road / 16, 0, 1), worlds.ilhas_wood(x, y, z, coast, road)), axis=-1)
    if name == "karst":
        water = worlds.capsule_gap(x, y, worlds.KARST_WATER)
        return np.stack((np.clip(0.5 + water / 16, 0, 1), np.clip(worlds.karst_road_gap(x, y) / 16, 0, 1),
                         worlds.karst_wood(x, y)), axis=-1)
    water = worlds.capsule_gap(x, y, worlds.SERRA_WATER)
    road = np.full(x.shape, 1e9)
    for line in worlds.SERRA_ROAD:
        for a, b in zip(line, line[1:]):
            road = np.minimum(road, worlds.segment_gap(x, y, a, b))
    wx, wy = x + 9 * fbm(x, y, 40, 3, 1081), y + 9 * fbm(x, y, 40, 3, 1082)
    # Só há floresta três metros ou mais para dentro das cápsulas, para as copas não saírem delas.
    wood = smooth(-3, -13, np.maximum(worlds.capsule_gap(wx, wy, worlds.SERRA_FOREST), worlds.capsule_gap(x, y, worlds.SERRA_FOREST)))
    return np.stack((np.clip(0.5 + water / 16, 0, 1), np.clip(road / 16, 0, 1), wood), axis=-1)


def errors(z, tile):
    """Por ladrilho: percentil 98 do erro com passo 2, 4 e 8 e o maior erro, em centímetros."""
    count = (z.shape[0] - 1) // tile
    deviation = []
    for stride in (2, 4, 8):
        coarse = z[::stride, ::stride]
        at = np.arange(z.shape[0]) / stride
        i = np.minimum(at.astype(int), coarse.shape[0] - 2)
        f = at - i
        a, b = coarse[np.ix_(i, i)], coarse[np.ix_(i, i + 1)]
        c, d = coarse[np.ix_(i + 1, i)], coarse[np.ix_(i + 1, i + 1)]
        fx, fy = f[None, :], f[:, None]
        flat = np.where(fx + fy <= 1, a + (b - a) * fx + (c - a) * fy, d + (c - d) * (1 - fx) + (b - d) * (1 - fy))
        deviation.append(np.abs(flat - z))
    rows = []
    for j in range(count):
        for i in range(count):
            box = np.s_[j * tile:(j + 1) * tile + 1, i * tile:(i + 1) * tile + 1]
            rows.append([int(np.ceil(np.percentile(d[box], 98) * 100)) for d in deviation]
                        + [int(np.ceil(max(d[box].max() for d in deviation) * 100))])
    return rows


def build(name):
    meta, height, sand, _ = inner_of(name)
    n, step = meta["size"], meta["step_mm"] / 1000
    half = (n - 1) / 2 * step
    blobs, layers = [], []

    def blob(array):
        raw = array.tobytes()
        blobs.append(zlib.compress(raw, 9))
        return [len(blobs) - 1, len(raw)]

    def byte(values):
        return blob(np.rint(np.clip(values, 0, 1) * 63).astype("u1") * 4)

    def coarse(reach, size, gap):
        """Máscara numa grelha com o dobro do passo."""
        axis = np.arange((size - 1) // 2 + 1) * 2 * gap - reach
        x, y = np.meshgrid(axis, axis)
        return byte(mask(name, x, y, 2 * gap))

    def fields(reach, size, gap):
        if name == "ilhas" and reach > 2000:
            return None
        axis = np.arange(size) * gap - reach
        return blob(np.rint(features(name, *np.meshgrid(axis, axis)) * 255).astype("u1"))

    layers.append(dict(name="inner", size=n, step_mm=meta["step_mm"], tile=INNER_CELLS,
                       m=coarse(half, n, step), errors=errors(height, INNER_CELLS)))
    painted = "water" in meta or meta.get("sea")
    if painted:
        layers[0]["f"] = fields(half, n, step)

    previous = (half, step, height, sand)
    large = {"serra": OUTER_LARGE, "noctis": OUTER_LARGE, "karst": OUTER_LARGE, "ilhas": OUTER_LARGE, "costa": OUTER_COAST}
    for label, gap, size, tile_m, blend in large.get(name, OUTER):
        reach = (size - 1) / 2 * gap
        axis = np.arange(size) * gap - reach
        x, y = np.meshgrid(axis, axis)
        z, loose = relief(name, x, y, gap)
        inside, fine_step, fine_z, fine_sand = previous
        # A grelha anterior manda dentro da sua área e a diferença desvanece-se para fora.
        stride = round(gap / fine_step)
        first = round((reach - inside) / gap)
        last = size - 1 - first
        index = np.clip(np.arange(size), first, last)
        take = (index - first) * stride
        rows, cols = np.ix_(index, index)
        away = np.hypot(*(np.clip(np.abs(v) - inside, 0, None) for v in (x, y)))
        weight = smooth(blend, 0, away)
        for mine, theirs in ((z, fine_z), (loose, fine_sand)):
            mine += weight * (theirs[np.ix_(take, take)] - mine[rows, cols])
        tile = round((tile_m or half) / gap)
        layers.append(dict(name=label, size=size, step_mm=round(1000 * gap), tile=tile,
                           h=blob(np.rint(z / UNIT).clip(-32768, 32767).astype("<i2")),
                           s=byte(loose[::2, ::2]), m=coarse(reach, size, gap), errors=errors(z, tile)))
        channels = fields(reach, size, gap) if painted else None
        if channels:
            layers[-1]["f"] = channels
        previous = (reach, gap, z, loose)

    offsets = np.cumsum([0] + [len(b) for b in blobs])
    for layer in layers:
        for key in ("h", "s", "m", "f"):
            if key in layer:
                index, raw = layer[key]
                layer[key] = [int(offsets[index]), len(blobs[index]), raw]
    text = json.dumps(dict(world=name, unit_um=round(UNIT * 1e6), layers=layers), separators=(",", ":")).encode()
    return b"VVV1" + struct.pack("<I", len(text)) + text + b"".join(blobs)


def content(data):
    """Cabeçalho sem posições e blocos descomprimidos, para a comparação não depender do compressor."""
    length, = struct.unpack_from("<I", data, 4)
    head = json.loads(data[8:8 + length])
    parts = []
    for layer in head["layers"]:
        for key in ("h", "s", "m", "f"):
            if key in layer:
                offset, size, _ = layer[key]
                parts.append(zlib.decompress(data[8 + length + offset:8 + length + offset + size]))
                layer[key] = None
    return head, parts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("names", nargs="*", default=NAMES)
    args = parser.parse_args()
    code = 0
    with ThreadPoolExecutor(4) as pool:
        for name, data in zip(args.names, pool.map(build, args.names)):
            path = OUTPUT / f"{name}.vis.bin"
            if args.check:
                same = path.exists() and content(path.read_bytes()) == content(data)
                code |= not same
                print(name, "coincide" if same else "difere")
            else:
                path.write_bytes(data)
                print(name, len(data), "bytes")
    return code


if __name__ == "__main__":
    sys.exit(main())
