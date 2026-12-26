"""Gera os mundos do Horizonte M28. Todos são ilustrativos: nenhum reproduz dados de um local real.

O relevo é uma função fechada das coordenadas, com o ruído de rede por hash inteiro do M25 e sem
gerador pseudoaleatório. Um mundo novo é uma função de relevo e uma entrada em WORLDS.
Formato (little-endian):

  "VVT2" | u32 comprimento | JSON | n*n i16 alturas em `unit_um` | n*n u8 fração de areia
  por anel: m*m i16 alturas em 0,1 m | pedras x (2 i32 mm, 4 u16: raio_mm, altura_mm, rumo_graus, tipo)
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import struct
import sys

import numpy as np

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "m25"))
import terrain as m25  # noqa: E402
from terrain import lattice, smooth  # noqa: E402

OUTPUT = HERE.parents[3] / "desktop/cinematic/terrain/m28"
TILE = 64
GOLDEN = 2.39996323


TURNS = np.array([(np.cos(a), np.sin(a)) for a in np.arange(32) * np.pi / 16])


def noise(x, y, size, salt):
    """Ruído de gradiente, com a grelha rodada em cada oitava para não alinhar o relevo com os eixos."""
    a = salt * 1.13
    u = (x * np.cos(a) - y * np.sin(a)) / size + salt * 0.37
    v = (x * np.sin(a) + y * np.cos(a)) / size - salt * 0.71
    i, j = np.floor(u), np.floor(v)
    f, g = u - i, v - j
    # Os gradientes calculam-se uma vez por nó da grelha e não por amostra.
    i0, j0 = i.min(), j.min()
    ni, nj = np.meshgrid(np.arange(i0, i.max() + 2), np.arange(j0, j.max() + 2))
    turn = TURNS[(lattice(ni, nj, salt) * 31.999).astype(np.int8)]
    tu, tv, width = turn[..., 0].ravel(), turn[..., 1].ravel(), ni.shape[1]
    base = (j - j0).astype(np.int32) * width + (i - i0).astype(np.int32)

    def corner(di, dj):
        at = base + dj * width + di
        return tu.take(at) * (f - di) + tv.take(at) * (g - dj)

    p, q = f**3 * (f * (f * 6 - 15) + 10), g**3 * (g * (g * 6 - 15) + 10)
    low, high = corner(0, 0), corner(0, 1)
    low, high = low + (corner(1, 0) - low) * p, high + (corner(1, 1) - high) * p
    return (low + (high - low) * q) * 0.72


def fbm(x, y, size, octaves, salt):
    return sum(noise(x, y, size / 2**k, salt + k) / 2**k for k in range(octaves))


def ridged(x, y, size, octaves, salt):
    """Cristas: cada oitava só pesa onde a anterior já é alta, o que deixa os vales lisos."""
    total, weight, share = 0, 1.0, 1.0
    for k in range(octaves):
        n = (1 - np.clip(np.abs(noise(x, y, size / 2**k, salt + k)) * 2.6, 0, 1)) ** 2
        total = total + share * weight * n
        weight = np.clip(n * 1.7, 0, 1)
        share *= 0.5
    return total


def mountains(x, y, reach, near, far, height, salt, size=1100):
    """Cordilheira do horizonte. As cristas são deslocadas por ruído de baixa frequência."""
    wx = x + 260 * fbm(x, y, 900, 2, salt + 50)
    wy = y + 260 * fbm(x, y, 900, 2, salt + 60)
    broad = np.clip(0.42 + 1.1 * fbm(x, y, 1700, 2, salt + 70), 0, 1)
    return smooth(near, far, reach) * height * broad * (0.25 + 0.85 * ridged(wx, wy, size, 6, salt))


def dig(x, y, z, cx, cy, radius, depth, gain=1.0):
    """Soma uma cratera só na zona que ela altera."""
    cols, rows = (np.flatnonzero(np.abs(v - c) <= 2.2 * radius) for v, c in ((x[0], cx), (y[:, 0], cy)))
    if cols.size and rows.size:
        box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        z[box] += crater(x[box], y[box], cx, cy, radius, depth) * (gain if np.isscalar(gain) else gain[box])


def crater(x, y, cx, cy, radius, depth, salt=0):
    r = np.hypot(x - cx, y - cy) / radius
    if salt:
        r = r * (1 + 0.10 * fbm(x, y, radius * 0.9, 2, salt))
    bowl = -depth * np.clip(1 - r**2, 0, 1) ** 1.1
    rim = 0.30 * depth * np.where(r < 1, np.exp(-(((r - 1) / 0.16) ** 2)), np.exp(-(((r - 1) / 0.42) ** 2)))
    return bowl + rim


def spiral(count, spread, phase=0.0):
    for i in range(count):
        a, q = i * GOLDEN + phase, np.sqrt((i + 0.5) / count)
        yield i, spread * q * np.cos(a), spread * q * np.sin(a)


def slabs(x, y, z, items):
    """Lajes meio enterradas: obrigam a suspensão a articular."""
    for i, cx, cy in items:
        size = 0.6 + 0.9 * ((i * 37) % 101) / 100
        reach = size * 1.25
        cols = np.flatnonzero(np.abs(x[0] - cx) <= reach)
        rows = np.flatnonzero(np.abs(y[:, 0] - cy) <= reach)
        if not cols.size or not rows.size:
            continue
        box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        px, py, a = x[box] - cx, y[box] - cy, i * GOLDEN
        d = np.hypot(px * np.cos(a) + py * np.sin(a), 1.5 * (py * np.cos(a) - px * np.sin(a)))
        z[box] += (0.08 + 0.14 * ((i * 53) % 97) / 96) * smooth(reach, size * 0.45, d)


def flatten(x, y, z, sites):
    """Clareiras de partida e de pouso: a altura tende para a do centro."""
    for cx, cy, inner, outer in sites:
        d = np.hypot(x - cx, y - cy)
        level = z.ravel()[np.argmin(d)] if d.min() < 40 else 0
        t = smooth(outer, inner, d)
        z = z + t * 0.92 * (level - z)
    return z


def sal(x, y, step):
    z, sand = m25.landscape(x, y)
    reach = np.hypot(x, y)
    return z + mountains(x, y, reach, 420, 1900, 330, 410), sand


def colinas(x, y, step):
    reach = np.hypot(x, y)
    wx, wy = x + 26 * fbm(x, y, 95, 2, 11), y + 26 * fbm(x, y, 95, 2, 21)
    z = 34 * fbm(wx, wy, 165, 3, 31) + 7 * ridged(wx, wy, 120, 2, 41) * smooth(-0.3, 0.3, fbm(x, y, 170, 2, 46))
    z = z + 0.7 * fbm(x, y, 17, 2, 51)
    low = smooth(3, -7, z)
    sand = np.clip(0.12 + 0.75 * low + 0.9 * fbm(x, y, 30, 3, 71), 0, 1)
    if step < 1:
        z = z + sand * 0.04 * np.sin(2 * np.pi * (x * 0.8 + y * 0.6 + 1.3 * fbm(x, y, 9, 2, 91)) / 2.3)
        z = z + (1 - sand) * 0.16 * fbm(x, y, 3.6, 3, 101)
    return z + mountains(x, y, reach, 260, 1500, 620, 110), sand


def desfiladeiro(x, y, step):
    reach = np.hypot(x, y)
    middle = 46 * np.sin(y / 74) + 17 * np.sin(y / 31 + 1.3) - 20
    half = 27 + 11 * np.sin(y / 53 + 0.8) + 7 * np.sin(y / 23)
    d = np.abs(x - middle) - half + 34 * fbm(x, y, 58, 4, 11) + 5 * fbm(x, y, 9, 2, 16)
    # Vale lateral que abre a oeste e dá acesso a um terraço.
    side = np.hypot(y - 58 - 24 * np.sin(x / 47), np.clip(x + 20, 0, None)) - 15 + 0.25 * np.clip(-150 - x, 0, 200) + 26 * fbm(x, y, 44, 3, 26)
    d = np.where(x < middle, np.minimum(d, side), d)
    wall = 0.23 * np.clip(d + 7, 0, 8)
    for start, rise, width in ((1, 11, 3.2), (9, 7, 2.6), (17, 13, 4.0), (28, 8, 3.0), (38, 11, 4.5)):
        wall = wall + rise * smooth(start, start + width, d) + 0.10 * np.clip(d - start - width, 0, 6)
    z = wall - 26 + 1.1 * fbm(x, y, 38, 2, 31) + 0.35 * fbm(x, y, 11, 2, 41)
    floor = smooth(3, -5, d)
    sand = np.clip(floor * (0.30 + 1.1 * fbm(x, y, 26, 3, 71)) + 0.12, 0, 1)
    if step < 1:
        z = z + floor * sand * 0.04 * np.sin(2 * np.pi * (y + 1.4 * fbm(x, y, 9, 2, 91)) / 2.2)
        z = z + (1 - sand) * 0.15 * fbm(x, y, 3.6, 3, 101)
    away = smooth(290, 520, reach)
    z = z + away * 26 * fbm(x, y, 260, 4, 121)
    for k, (cx, cy, r, h) in enumerate(((700, 500, 210, 150), (-640, 720, 260, 190), (-900, -300, 230, 130),
                                        (520, -860, 300, 210), (1500, 200, 420, 260), (-1700, 900, 500, 300),
                                        (150, 1500, 380, 240), (-300, -1700, 460, 270))):
        z = z + smooth(300, 420, reach) * m25.mesa(x, y, (cx, cy), (r, r * 0.8), h, 200 + 10 * k)
    return z, sand


def lua(x, y, step):
    reach = np.hypot(x, y)
    z = 15 * fbm(x, y, 230, 3, 11) + 1.6 * fbm(x, y, 42, 2, 21)
    for cx, cy, r, depth in ((70, 62, 46, 9.5), (-96, 74, 27, 5.6), (34, -104, 33, 6.8), (-128, -118, 38, 7.0)):
        z = z + crater(x, y, cx, cy, r, depth, 31)
    if step < 5:
        for i, cx, cy in spiral(230, 250, 0.4):
            r = 2.2 + 13 * (((i * 61) % 103) / 102) ** 3.2
            dig(x, y, z, cx, cy, r, r * (0.13 + 0.10 * ((i * 17) % 11) / 10))
    else:
        for i, cx, cy in spiral(260, 3100, 1.1):
            r = 40 + 210 * (((i * 61) % 103) / 102) ** 3
            dig(x, y, z, cx, cy, r, r * 0.17, smooth(300, 520, reach))
    sand = np.clip(0.55 + 0.7 * fbm(x, y, 28, 3, 71), 0, 1)
    if step < 1:
        z = z + 0.10 * fbm(x, y, 3.1, 3, 101)
    # Maciços arredondados: sem erosão por água ou vento não há vales encaixados.
    for k, (cx, cy, r, h) in enumerate(((-1500, 1300, 1100, 820), (300, 2300, 1200, 700), (1900, 700, 1000, 900),
                                        (1500, -1700, 1200, 620), (-2100, -700, 900, 560), (-500, -2200, 1100, 500))):
        q = np.hypot(x - cx, y - cy) / r * (1 + 0.55 * fbm(x, y, r * 0.9, 4, 300 + 10 * k))
        z = z + smooth(260, 700, reach) * h * np.clip(1 - q**2, 0, 1) ** 1.9 * (1 + 0.30 * fbm(x, y, 420, 5, 400))
    return z, sand


def tita(x, y, step):
    reach = np.hypot(x, y)
    u = x * 0.94 + y * 0.34 + 17 * fbm(x, y, 190, 2, 11)
    v = y * 0.94 - x * 0.34
    phase = (u / 96) % 1.0
    # Dunas longitudinais assimétricas, com o topo ondulado e passagens baixas.
    ridge = np.where(phase < 0.62, smooth(0.16, 0.62, phase), smooth(0.92, 0.62, phase))
    row = np.floor(u / 96)
    tall = 10.5 * (0.62 + 0.38 * np.sin(v / 47 + row * 2.1)) * (1 + 0.5 * fbm(x, y, 70, 2, 21))
    z = ridge**1.15 * tall + 1.4 * fbm(x, y, 120, 2, 31)
    sand = np.clip(smooth(0.04, 0.24, ridge) + 0.6 * fbm(x, y, 18, 2, 71), 0, 1)
    if step < 1:
        z = z + sand * 0.05 * np.sin(2 * np.pi * (v + 1.6 * fbm(x, y, 11, 2, 91)) / 2.4)
        z = z + (1 - sand) * 0.15 * fbm(x, y, 3.2, 3, 101)
    return z + mountains(x, y, reach, 500, 2200, 260, 210, 1200), sand


def vulcao(x, y, step):
    reach = np.hypot(x, y)
    z = 0.035 * np.clip(y, -400, 400) + 12 * fbm(x, y, 140, 3, 11)
    # Escoadas de lava: lobos com bordo abrupto e superfície áspera.
    lobe = fbm(x + 30 * fbm(x, y, 60, 2, 15), y, 120, 3, 21)
    # O bordo da escoada alterna entre degraus e rampas por onde se consegue subir.
    lava = smooth(0.05, 0.10 + 0.34 * smooth(-0.05, 0.18, fbm(x, y, 75, 2, 27)), lobe)
    z = z + lava * (2.2 + 1.7 * ridged(x, y, 17, 3, 31))
    for cx, cy, r, h in ((104, 88, 62, 34), (-120, -40, 34, 17), (30, -140, 27, 12)):
        q = np.hypot(x - cx, y - cy) / r * (1 + 0.10 * fbm(x, y, r * 0.7, 3, 41))
        z = z + h * np.clip(np.minimum(1.25 * (1 - q), 0.98 - 0.55 * (1 - np.clip(q / 0.24, 0, 1))), 0, None)
    sand = np.clip(0.75 - 0.72 * lava + 0.6 * fbm(x, y, 24, 3, 71), 0, 1)
    if step < 1:
        z = z + (1 - sand) * 0.24 * fbm(x, y, 3.4, 3, 101) + sand * 0.05 * fbm(x, y, 2.2, 2, 111)
    # Vulcão composto a norte, com encostas côncavas, e serras baixas em redor.
    q = np.hypot(x + 420, y - 2150) / 1750 * (1 + 0.07 * fbm(x, y, 420, 3, 501))
    cone = 1180 * np.clip(1 - q, 0, 1) ** 1.75
    gullies = 1 + 0.30 * (ridged(x, y, 300, 4, 511) - 0.5) * np.clip(1.1 - q, 0, 1)
    z = z + smooth(230, 500, reach) * np.minimum(cone * gullies, 1000 + 30 * fbm(x, y, 90, 2, 521))
    return z + mountains(x, y, reach, 520, 2100, 240, 310), sand


def cells(x, y, size, salt):
    """Células de Voronoi sobre uma grelha com pontos deslocados. Devolve a distância à fronteira
    com a célula vizinha, o vetor desde o centro da célula e os índices dela."""
    u, v = x / size, y / size
    i, j = np.floor(u), np.floor(v)
    first = np.full(x.shape, np.inf)
    second = first.copy()
    near = [np.zeros(x.shape) for _ in range(4)]
    other = [np.zeros(x.shape) for _ in range(2)]
    for dj in (-1, 0, 1):
        for di in (-1, 0, 1):
            a, b = i + di, j + dj
            px, py = a + 0.12 + 0.76 * lattice(a, b, salt), b + 0.12 + 0.76 * lattice(a, b, salt + 1)
            d = (u - px) ** 2 + (v - py) ** 2
            best = d < first
            next_ = ~best & (d < second)
            other = [np.where(best, n, np.where(next_, new, o)) for n, o, new in zip(near[:2], other, (px, py))]
            second = np.where(best, first, np.where(next_, d, second))
            near = [np.where(best, new, n) for n, new in zip(near, (px, py, a, b))]
            first = np.minimum(first, d)
    px, py, a, b = near
    edge = (second - first) / (2 * np.maximum(np.hypot(other[0] - px, other[1] - py), 1e-6)) * size
    return edge, (u - px) * size, (v - py) * size, a, b


# Cristas duplas de Europa: rumo do normal, afastamento, altura, meia separação e passagem.
RIDGES = ((0.79, -46.0, 3.8, 7.2, 28.0), (0.35, 74.0, 2.7, 6.2, -40.0), (2.30, 8.0, 2.3, 6.0, 64.0),
          (1.45, -122.0, 4.2, 8.4, 0.0), (0.95, 390.0, 14.0, 17.0, 0.0), (2.65, -560.0, 18.0, 22.0, 0.0),
          (1.90, 900.0, 24.0, 30.0, 0.0))


def ice(x, y):
    """Geometria das placas e das cristas de Europa, partilhada pelo relevo e pela máscara da cena."""
    wx, wy = x + 11 * fbm(x, y, 46, 2, 611), y + 11 * fbm(x, y, 46, 2, 621)
    edge, dx, dy, a, b = cells(wx, wy, 44, 631)
    gap = 0.9 + 1.7 * np.clip(0.5 + 1.6 * fbm(x, y, 60, 2, 641), 0, 1)
    raft = (lattice(a, b, 651) - 0.5) * 1.1 + (lattice(a, b, 652) - 0.5) * 0.085 * dx + (lattice(a, b, 653) - 0.5) * 0.085 * dy
    ridges = []
    for k, (turn, offset, height, half, gate) in enumerate(RIDGES):
        across = x * np.cos(turn) + y * np.sin(turn) - offset + (7 + 0.6 * half) * fbm(x, y, 110 + 8 * half, 2, 661 + 10 * k)
        along = y * np.cos(turn) - x * np.sin(turn)
        tall = height * np.clip(0.72 + 1.3 * fbm(x, y, 70 + 3 * half, 2, 662 + 10 * k), 0.15, 1.2)
        # Uma passagem baixa em cada crista próxima.
        if height < 8:
            tall = tall * (1 - 0.82 * np.exp(-(((along - gate) / 11) ** 2)))
        ridges.append((across, tall, half))
    return edge, gap, raft, ridges


def gelo(x, y, step):
    reach = np.hypot(x, y)
    edge, gap, raft, ridges = ice(x, y)
    closed = smooth(gap + 5.5, gap, edge)
    z = raft * (1 - closed) + (-0.55 + 0.22 * fbm(x, y, 7, 2, 671)) * closed
    # Bordo partido e levantado de cada placa.
    z = z + 0.42 * np.exp(-(((edge - gap - 4.2) / 1.5) ** 2)) * np.clip(0.4 + 2 * fbm(x, y, 13, 2, 681), 0, 1)
    z = z + 2.6 * fbm(x, y, 190, 3, 691)
    band = 0
    for across, tall, half in ridges:
        s = np.abs(across)
        z = z + tall * (np.exp(-(((s - half) / (0.66 * half)) ** 2)) - 0.14 * np.exp(-((s / (0.5 * half)) ** 2)))
        band = np.maximum(band, np.exp(-((s / (2.4 * half)) ** 4)))
    sand = np.clip(0.85 * closed + 1.1 * fbm(x, y, 31, 3, 701) + 0.18 - 0.6 * band, 0, 1)
    if step < 1:
        z = z + (1 - sand) * 0.13 * fbm(x, y, 3.1, 3, 711) + sand * 0.035 * fbm(x, y, 2.2, 2, 721)
    return z + mountains(x, y, reach, 420, 2200, 130, 730, 900), sand


# Base de lançamento fictícia da Terra. Metros, x a este e y a norte; o mar fica a sul.
LAUNCH = {
    "level": 3.2,
    "pads": [(56.0, 40.0, 20.0), (-62.0, 6.0, 17.0)],
    "roads": [[(-132.0, 96.0), (-62.0, 72.0), (-62.0, 23.0)], [(-62.0, 72.0), (6.0, 72.0), (36.0, 48.0)],
              [(6.0, 72.0), (-20.0, 98.0)], [(6.0, 72.0), (58.0, 92.0), (92.0, 96.0)], [(76.0, 46.0), (86.0, 46.0)]],
    "apron": (-31.0, 108.0, 24.0, 18.0),
    "hangar": (-31.0, 114.0),
    "spheres": [(102.0, 104.0), (118.0, 94.0)],
    "tank": (104.0, 120.0),
    "tower": (88.0, 46.0),
    "masts": [(28.0, 14.0), (84.0, 14.0), (28.0, 68.0), (80.0, 70.0), (-87.0, 30.0), (-37.0, -18.0)],
    # Talude de contenção com face plana a 15 graus, virada a este.
    "berm": (-104.0, -126.0, -10.0, 42.0, 6.0),
}


def box_gap(x, y, cx, cy, hx, hy):
    """Distância a um retângulo alinhado com os eixos, zero no interior."""
    return np.hypot(np.clip(np.abs(x - cx) - hx, 0, None), np.clip(np.abs(y - cy) - hy, 0, None))


def segment_gap(x, y, a, b):
    ax, ay, dx, dy = *a, b[0] - a[0], b[1] - a[1]
    t = np.clip(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy), 0, 1)
    return np.hypot(x - ax - t * dx, y - ay - t * dy)


def shoreline(x):
    return -167 + 7 * np.sin(x / 61) + 4 * np.sin(x / 23 + 1.7) + 16 * np.sin(x / 270 + 0.4)


def paved(x, y):
    """Distância ao betão mais próximo: plataformas, estradas e a placa do hangar."""
    d = box_gap(x, y, *LAUNCH["apron"])
    for cx, cy, half in LAUNCH["pads"]:
        d = np.minimum(d, box_gap(x, y, cx, cy, half, half))
    for road in LAUNCH["roads"]:
        for a, b in zip(road, road[1:]):
            d = np.minimum(d, np.clip(segment_gap(x, y, a, b) - 3.2, 0, None))
    return d


def costa(x, y, step):
    reach = np.hypot(x, y)
    inland = y - shoreline(x)
    level = LAUNCH["level"]
    plain = level + 0.9 * fbm(x, y, 85, 3, 711) + 0.14 * fbm(x, y, 13, 2, 712)
    # Cordão de dunas baixas atrás da praia.
    belt = smooth(14, 27, inland) * smooth(84, 48, inland)
    dunes = belt * np.clip(0.35 + 1.7 * fbm(x, y, 34, 3, 721), 0, None) * (1.4 + 1.1 * ridged(x, y * 1.8, 26, 2, 731))
    land = 0.10 * np.clip(inland, 0, 15) + (plain - 1.5) * smooth(8, 30, inland) + dunes
    sea = -0.055 * np.clip(-inland, 0, 45) - 5.5 * smooth(14, 80, -inland) - 9 * smooth(80, 600, -inland)
    z = np.where(inland > 0, land, sea)
    # Terraplenagem sob o betão e o talude.
    flat = smooth(9, 1.5, paved(x, y))
    for cx, cy in [*LAUNCH["spheres"], LAUNCH["tank"], LAUNCH["tower"], *LAUNCH["masts"]]:
        flat = np.maximum(flat, smooth(14, 6, np.hypot(x - cx, y - cy)))
    z = z + flat * (level - z)
    east, west, south, north, rise = LAUNCH["berm"]
    face = np.clip((east - x) / (rise / 0.27), 0, 1) * np.clip((x - west + 4) / 14, 0, 1)
    ends = smooth(south - 9, south, y) * smooth(north + 9, north, y)
    base = z + smooth(12, 2, box_gap(x, y, (east + west) / 2, (south + north) / 2, (east - west) / 2, (north - south) / 2)) * (level - z)
    z = base + rise * face * ends
    worn = smooth(1.5, 6, paved(x, y))
    sand = np.clip(smooth(52, 22, inland) + 0.9 * belt * smooth(0.1, 1.2, dunes) + 0.7 * fbm(x, y, 27, 3, 741) + 0.12, 0, 1) * worn
    if step < 1:
        z = z + worn * (1 - flat) * (sand * 0.035 * fbm(x, y, 2.4, 2, 751) + (1 - sand) * 0.07 * fbm(x, y, 3.3, 3, 752))
    hills = mountains(x, y, reach, 420, 1900, 190, 760, 1000) * smooth(160, 620, y)
    return z + hills + smooth(230, 600, y) * 9 * fbm(x, y, 260, 3, 771), sand


def launch_site():
    """Posições para o cabeçalho e os colisores circulares das estruturas: (x, y, raio, altura, rumo, tipo)."""
    hx, hy = LAUNCH["hangar"]
    items = [(hx + dx, hy + dy, 8.0, 12.0, 0, 101) for dx in (-10.0, 0.0, 10.0) for dy in (-4.0, 5.0)]
    items += [(x, y, 5.6, 11.0, 0, 102) for x, y in LAUNCH["spheres"]]
    items.append((*LAUNCH["tank"], 3.8, 14.0, 0, 103))
    items.append((*LAUNCH["tower"], 5.6, 42.0, 0, 104))
    items += [(x, y, 0.7, 22.0, 0, 105) for x, y in LAUNCH["masts"]]
    return [(round(x * 1000), round(y * 1000), round(r * 1000), round(h * 1000), a, k) for x, y, r, h, a, k in items]


# --- Mundos grandes (cerca de 1,5 km) ---
# Água, floresta e outras zonas são listas de cápsulas [x1, y1, x2, y2, raio], em metros aqui e em
# milímetros no cabeçalho. A água é a própria superfície do relevo: o motor vê um plano e deve recusá-lo.


def capsule_gap(x, y, capsules):
    """Distância com sinal à união das cápsulas: negativa no interior."""
    best = np.full(np.shape(x), 1e9)
    for ax, ay, bx, by, r in capsules:
        dx, dy = bx - ax, by - ay
        t = np.clip(((x - ax) * dx + (y - ay) * dy) / max(dx * dx + dy * dy, 1e-9), 0, 1)
        best = np.minimum(best, np.hypot(x - ax - t * dx, y - ay - t * dy) - r)
    return best


def valley(y):
    """Eixo do vale da serra."""
    return 60 * np.sin(y / 330) + 25 * np.sin(y / 140 + 1) - 25 * np.sin(1)


def river_x(y):
    return valley(y) - 188 + 20 * np.sin(y / 61) + 9 * np.sin(y / 23 + 2)


def river_level(y):
    """Superfície da água: horizontal no lago e a descer devagar para sul."""
    return 0.006 * np.clip(y + 300, 0, None) - 0.006 * np.clip(-500 - y, 0, None)


def serra_water():
    lake = [(float(valley(-330)) - 120, -335.0, float(valley(-470)) - 55, -470.0, 92.0),
            (float(valley(-400)) - 70, -390.0, float(valley(-400)) + 30, -415.0, 62.0)]
    river = []
    # O vau, entre 130 e 160 m a norte, é a única passagem a pé enxuto: o rio não consta da lista aí.
    for low, high in ((-960, -470), (-335, 130), (168, 960)):
        nodes = np.linspace(low, high, int(np.ceil((high - low) / 24)) + 1)
        river += [(float(river_x(a)), float(a), float(river_x(b)), float(b), 7.0) for a, b in zip(nodes, nodes[1:])]
    return lake + river


def serra_shore(water):
    """Enseadas e pontas em volta do lago, para a margem não ser um arco de círculo."""
    found = []
    for i in range(26):
        u, v = (float(lattice(np.array(i), np.array(k), 978)) for k in (1, 2))
        ax, ay, bx, by, radius = water[0 if i < 20 else 1]
        along = (i * 0.618034) % 1.0
        turn = i * GOLDEN
        reach = radius - 6 + 14 * v
        x, y = ax + (bx - ax) * along + reach * np.cos(turn), ay + (by - ay) * along + reach * np.sin(turn)
        found.append((float(x), float(y), float(x + 9 * np.cos(turn)), float(y + 9 * np.sin(turn)), 7 + 17 * u))
    return found


SERRA_WATER = serra_water()
SERRA_WATER += serra_shore(SERRA_WATER)


def rounded(line, parts=5):
    """Curva de Catmull-Rom que passa pelos pontos, para a estrada não fazer esquinas."""
    p = [line[0], *line, line[-1]]
    out = [line[0]]
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        for k in range(1, parts + 1):
            t = k / parts
            out.append(tuple(round(0.5 * (2 * b[i] + (c[i] - a[i]) * t + (2 * a[i] - 5 * b[i] + 4 * c[i] - d[i]) * t * t
                                          + (3 * b[i] - a[i] - 3 * c[i] + d[i]) * t**3), 2) for i in (0, 1)))
    return tuple(out)
# Cabanas com plataforma para aeronaves: nome, plataforma (x, y, raio) e cabana (x, y).
SERRA_HUTS = (("Valley Hut", (96.0, 150.0, 15.0), (128.0, 162.0)),
              ("Ridge Hut", (405.0, -70.0, 15.0), (436.0, -62.0)),
              ("Lake Hut", (-425.0, -300.0, 15.0), (-455.0, -290.0)))
SERRA_ROAD = (((150.0, -760.0), (128.0, -560.0), (86.0, -400.0), (70.0, -240.0), (96.0, -90.0), (132.0, 40.0),
               (124.0, 122.0), (118.0, 150.0), (108.0, 250.0), (70.0, 380.0), (96.0, 560.0), (60.0, 760.0)),
              ((128.0, 52.0), (40.0, 100.0), (-60.0, 138.0), (-150.0, 147.0), (-215.0, 144.0)))
SERRA_ROAD = tuple(rounded(line) for line in SERRA_ROAD)
SERRA_START, SERRA_SITE = (-55.0, -75.0), (96.0, 150.0)
# Clareira na orla da floresta, com o declive do destino de encosta.
SERRA_SLOPE = (189.0, -102.0)


def serra_base(x, y):
    """Vale glaciar em U, com vertentes, cristas e um vale lateral a leste."""
    cx = valley(y)
    half = 225 + 28 * np.sin(y / 210) - 45 * smooth(320, 720, np.abs(y))
    side = np.where(x < cx, -1.0, 1.0)
    d = np.abs(x - cx) - half + 34 * fbm(x, y, 190, 3, 910)
    q = np.clip(d / 430, 0, None)
    wall = 235 * q**1.55 / (1 + 0.16 * q**2)
    # Vale suspenso a leste, que abre a vertente.
    gap = np.exp(-(((y - 265 - 0.34 * (x - cx - half)) / 105) ** 2)) * (side > 0)
    wall = wall * (1 - 0.55 * gap)
    # Degraus de rocha a meia encosta, que aparecem e desaparecem.
    band = fbm(x, y, 330, 3, 915)
    wall = wall + 30 * smooth(0.36, 0.43, q + 0.16 * fbm(x, y, 95, 3, 916)) * smooth(-0.04, 0.12, band)
    rough = smooth(0.02, 0.55, q)
    crags = ridged(x + 60 * fbm(x, y, 240, 2, 920), y, 290, 4, 930)
    wall = wall + rough * (50 * crags - 24) + smooth(0.0, 0.3, q) * 11 * fbm(x, y, 105, 3, 940)
    floor = river_level(y) + 1.5 + 2.2 * np.clip(fbm(x, y, 92, 3, 950) + 0.2, 0, None) + 0.28 * fbm(x, y, 15, 2, 951)
    return floor + wall, q


def level_at(base, x, y):
    return float(base(np.array([[x]]), np.array([[y]]))[0].item())


def serra(x, y, step):
    reach = np.hypot(x, y)
    z, q = serra_base(x, y)
    for _, (px, py, radius), (hx, hy) in SERRA_HUTS:
        level = level_at(serra_base, px, py)
        t = smooth(radius + 42, radius + 5, np.hypot(x - px, y - py))
        t = np.maximum(t, smooth(30, 11, np.hypot(x - hx, y - hy)))
        z = z + t * (level - z)
    for sx, sy in (SERRA_START,):
        z = z + smooth(30, 14, np.hypot(x - sx, y - sy)) * (level_at(serra_base, sx, sy) - z)
    road = np.full(x.shape, 1e9)
    for line in SERRA_ROAD:
        for a, b in zip(line, line[1:]):
            road = np.minimum(road, segment_gap(x, y, a, b))
    z = z - 0.12 * smooth(4.2, 2.2, road)
    wet = capsule_gap(x, y, SERRA_WATER)
    water = river_level(y)
    # As margens descem até à água em cerca de dez metros. A água fica exatamente plana.
    z = water + (z - water) * np.where(wet > 0, 0.06 * smooth(0.0, 1.5, wet) + 0.94 * smooth(0.5, 13, wet), 0.0)
    z = z + mountains(x, y, reach, 830, 2600, 620, 960, 1350)
    scree = smooth(0.18, 0.42, q) * smooth(1.15, 0.6, q) * smooth(-0.02, 0.2, fbm(x, y, 70, 3, 970))
    gravel = smooth(9, 1.0, wet) * (wet > 0)
    sand = np.clip(np.maximum(scree, gravel) + 0.35 * fbm(x, y, 34, 3, 971), 0, 1)
    sand = np.where(road < 3.2, 0.25, sand)
    if step < 2:
        z = z + np.where(wet > 3, 0.10 * fbm(x, y, 4.5, 2, 972) * smooth(3.0, 6.0, road), 0.0) * smooth(0.02, 0.25, q)
    return z, sand


def serra_forest():
    """Manchas de coníferas nas vertentes baixas, afastadas das cabanas, da estrada, da partida e da água."""
    keep = [(px, py, radius + 45) for _, (px, py, radius), _ in SERRA_HUTS] + [(*SERRA_START, 80), (*SERRA_SLOPE, 38)]
    keep += [(*np.add(a, np.subtract(b, a) * t), 9) for line in SERRA_ROAD for a, b in zip(line, line[1:])
             for t in np.linspace(0, 1, int(np.hypot(*np.subtract(b, a)) / 12) + 2)]
    found = []
    for i in range(220):
        u, v, w = (float(lattice(np.array(i), np.array(k), 977)) for k in (1, 2, 3))
        y = -740 + 1480 * ((i * 0.618034) % 1.0)
        side = 1 if i % 2 else -1
        half = 225 + 28 * np.sin(y / 210) - 45 * float(smooth(320, 720, abs(y)))
        x = float(valley(y)) + side * (half - 26 + 215 * u**1.3)
        radius, length = 17 + 25 * v, 20 + 55 * w
        slant = float(valley(y + 10) - valley(y - 10)) / 20
        a, b = (x - slant * length / 2, y - length / 2), (x + slant * length / 2, y + length / 2)
        capsule = (float(a[0]), float(a[1]), float(b[0]), float(b[1]), radius)
        if max(abs(x), abs(y)) > 735 or capsule_gap(np.array(x), np.array(y), SERRA_WATER) < radius + 6:
            continue
        if any(float(capsule_gap(np.array(px), np.array(py), [capsule])) < r for px, py, r in keep):
            continue
        found.append(capsule)
    return found


SERRA_FOREST = serra_forest()

# Noctis: rede de canhões entre mesas, com uma bacia central. Mesas da bacia: x, y, raio, altura.
NOCTIS_BUTTES = ((188.0, -62.0, 24.0, 27.0), (-192.0, 104.0, 34.0, 44.0), (-20.0, 232.0, 46.0, 22.0),
                 (-70.0, -222.0, 30.0, 58.0), (262.0, 168.0, 52.0, 70.0))
# Agulhas de rocha: fazem parte do relevo, por isso o motor conhece-as.
NOCTIS_SPIRES = ((206.0, 118.0, 7.0, 34.0), (219.0, 101.0, 5.5, 25.0), (-214.0, -128.0, 8.0, 41.0),
                 (-228.0, -108.0, 5.0, 22.0), (96.0, -252.0, 6.5, 30.0))
NOCTIS_RAMP = ((78.0, 236.0), (-20.0, 232.0))
NOCTIS_START, NOCTIS_SITE = (-85.0, -80.0), (112.0, 108.0)


def noctis(x, y, step):
    reach = np.hypot(x, y)
    wx = x + 95 * fbm(x, y, 260, 3, 1010) + 11 * fbm(x, y, 42, 2, 1011)
    wy = y + 95 * fbm(x, y, 260, 3, 1012) + 11 * fbm(x, y, 42, 2, 1013)
    edge, _, _, a, b = cells(wx, wy, 225, 1020)
    half = 17 + 30 * np.clip(0.5 + 1.7 * fbm(x, y, 380, 2, 1021), 0, 1)
    bay = smooth(330, 225, reach + 40 * fbm(x, y, 120, 2, 1022))
    d = edge - half - 210 * bay
    pick = lattice(a, b, 1023)
    tall = np.where(lattice(a, b, 1024) < 0.14, 0.0, 22 + 90 * pick**1.4)
    broken = d + 17 * fbm(x, y, 58, 3, 1025) + 5 * fbm(x, y, 14, 2, 1026)

    def stepped(d, tall):
        return tall * (0.16 * np.clip((d + 17) / 17, 0, 1) ** 1.5 + 0.38 * smooth(0, 4.5, d) + 0.05 * np.clip((d - 4.5) / 9, 0, 1)
                       + 0.41 * smooth(13.5, 19, d))

    z = stepped(broken, tall)
    # Algumas mesas têm um segundo andar, recuado.
    crown = broken - 30 - 12 * fbm(x, y, 71, 2, 1028)
    z = z + np.where(lattice(a, b, 1029) > 0.58, 9 + 17 * pick, 0.0) * (tall > 0) * (0.3 * smooth(-9, 0, crown) + 0.7 * smooth(0, 6, crown))
    top = smooth(19, 30, broken) * (tall > 0)
    z = z + top * (0.35 * fbm(x, y, 40, 2, 1027))
    for k, (cx, cy, radius, height) in enumerate(NOCTIS_BUTTES):
        r = np.hypot(x - cx, y - cy)
        inside = radius - r + 4.5 * fbm(x, y, 28, 3, 1030 + k) * smooth(radius * 0.4, radius * 0.8, r)
        z = np.maximum(z, stepped(inside, height))
    for k, (cx, cy, radius, height) in enumerate(NOCTIS_SPIRES):
        r = np.hypot(x - cx, y - cy) * (1 + 0.22 * fbm(x, y, 6, 2, 1040 + k))
        z = np.maximum(z, height * (0.82 * smooth(radius, radius * 0.45, r) + 0.18 * smooth(radius * 2.6, radius, r)))
    # Rampa única para o topo da mesa baixa a norte.
    (ax, ay), (bx, by) = NOCTIS_RAMP
    t = np.clip((ax - x) / (ax - bx - 30), 0, 1)
    across = smooth(17, 8, np.abs(y - ay - (by - ay) * t))
    ramp = across * 22.0 * t * (x > bx) * (x < ax + 6)
    z = np.maximum(z, ramp)
    floor = smooth(1.5, 0.2, z)
    u = x * 0.91 + y * 0.42 + 21 * fbm(x, y, 130, 2, 1050) + 6 * fbm(x, y, 31, 2, 1055)
    phase = (u / 33) % 1.0
    crest = np.where(phase < 0.68, smooth(0.1, 0.68, phase), smooth(0.99, 0.68, phase))
    field = smooth(-0.03, 0.17, fbm(x, y, 190, 3, 1051))
    for sx, sy in (NOCTIS_START, NOCTIS_SITE):
        field = field * smooth(14, 40, np.hypot(x - sx, y - sy))
    dune = crest * field * floor * (1.1 + 1.2 * np.clip(0.5 + 2 * fbm(x, y, 57, 2, 1052), 0, 1))
    z = z + dune + 1.1 * np.clip(fbm(x, y, 120, 3, 1053) + 0.25, 0, None) * floor + 0.12 * fbm(x, y, 9, 2, 1054) * floor
    for sx, sy in (NOCTIS_START, NOCTIS_SITE):
        level = 1.1 * max(float(fbm(np.array([[sx]]), np.array([[sy]]), 120, 3, 1053).item()) + 0.25, 0)
        z = z + smooth(28, 13, np.hypot(x - sx, y - sy)) * (level - z)
    sand = np.clip(floor * (0.25 + field * (0.5 + crest)) + 0.45 * fbm(x, y, 29, 3, 1060), 0, 1)
    if step < 2:
        z = z + (1 - sand) * (1 - top) * 0.14 * fbm(x, y, 5.0, 2, 1061)
    return z + mountains(x, y, reach, 1500, 3800, 330, 1070, 1500), sand


def slope_site(axis, height, near, degrees, reach, dry=None):
    """Ponto a menos de `reach` de `near` com o declive num raio de 9 m mais próximo do pedido."""
    gap = axis[1] - axis[0]
    k = int(9 / gap)
    keep = np.flatnonzero(np.abs(axis - near[0]) <= reach), np.flatnonzero(np.abs(axis - near[1]) <= reach)
    i, j = np.meshgrid(keep[0][::2], keep[1][::2])
    east, west, north, south = height[j, i + k], height[j, i - k], height[j + k, i], height[j - k, i]
    angle = np.degrees(np.arctan(np.hypot(east - west, north - south) / (2 * k * gap)))
    bend = np.abs(east + west - 2 * height[j, i]) + np.abs(north + south - 2 * height[j, i])
    cost = np.abs(angle - degrees) * 3 + bend * 14 + np.hypot(axis[i] - near[0], axis[j] - near[1]) * 0.05
    if dry is not None:
        cost = np.where(capsule_gap(axis[i], axis[j], dry) < 25, np.inf, cost)
    best = np.unravel_index(np.argmin(cost), cost.shape)
    return float(axis[i[best]]), float(axis[j[best]])


def scattered(count, small, large, spread, keep, axis, height, phase, water=()):
    """Pedras numa espiral até `spread` metros, fora da água, das zonas reservadas e das paredes."""
    steep = slope_map(height, axis[1] - axis[0])
    rows = []
    for i, x, y in spiral(count, spread, phase):
        if max(abs(x), abs(y)) > 730:
            continue
        radius = small + (large - small) * (((i * 61) % 103) / 102) ** 2.6
        if any(np.hypot(x - a, y - b) < c + radius for a, b, c in keep):
            continue
        if water and capsule_gap(np.array(x), np.array(y), water) < radius + 4:
            continue
        at = np.searchsorted(axis, [y, x])
        if steep[at[0], at[1]] > 0.55:
            continue
        rows.append((round(x * 1000), round(y * 1000), round(radius * 1000), round(radius * 1150),
                     int(np.degrees(i * GOLDEN)) % 360, i % 5))
    return rows


# Rio das Torres: rio meandrante à cota zero, com um vau, lagoas, arrozais e torres de calcário.


def karst_x(y):
    return 70 * np.sin(y / 173 + 0.6) + 34 * np.sin(y / 71)


def karst_water():
    river = []
    # O vau, à volta de y = 0, é a passagem a pé enxuto: o rio não consta da lista aí.
    for low, high in ((-960, -22), (18, 960)):
        nodes = np.linspace(low, high, int(np.ceil((high - low) / 22)) + 1)
        river += [(float(karst_x(a)), float(a), float(karst_x(b)), float(b), 13.0) for a, b in zip(nodes, nodes[1:])]
    side = ((-640.0, 250.0), (-470.0, 215.0), (-330.0, 262.0), (-190.0, 232.0), (-96.0, 190.0),
            (float(karst_x(168)), 168.0))
    river += [(*a, *b, 8.0) for a, b in zip(side, side[1:])]
    ponds = [(196.0, -168.0, 232.0, -196.0, 34.0), (232.0, -196.0, 262.0, -158.0, 26.0),
             (-238.0, -212.0, -214.0, -246.0, 30.0)]
    return river + ponds


KARST_WATER = karst_water()
KARST_START, KARST_SITE, KARST_SLOPE = (-132.0, -62.0), (150.0, 96.0), (-206.0, 40.0)
KARST_PADS = (("Ferry House", (-128.0, -30.0, 15.0), (-158.0, -18.0)),
              ("Paddy Hamlet", (168.0, 128.0, 15.0), (198.0, 142.0)),
              ("South Landing", (118.0, -262.0, 15.0), (146.0, -276.0)))
KARST_ROAD = (((-640.0, -150.0), (-380.0, -128.0), (-240.0, -80.0), (-140.0, -52.0), (-40.0, -12.0),
               (39.0, -2.0), (110.0, 8.0), (148.0, 62.0), (150.0, 112.0), (196.0, 220.0), (178.0, 420.0),
               (230.0, 760.0)),
              ((110.0, 8.0), (126.0, -90.0), (104.0, -248.0), (60.0, -430.0), (96.0, -760.0)))
KARST_ROAD = tuple(rounded(line) for line in KARST_ROAD)


def karst_road_gap(x, y):
    gap = np.full(x.shape, 1e9)
    for line in KARST_ROAD:
        for a, b in zip(line, line[1:]):
            gap = np.minimum(gap, segment_gap(x, y, a, b))
    return gap


def karst_clear(x, y):
    """0 nas clareiras, na estrada e nas margens; 1 onde podem nascer torres."""
    open_ = smooth(14, 62, capsule_gap(x, y, KARST_WATER)) * smooth(10, 34, karst_road_gap(x, y))
    for cx, cy, radius in [pad for _, pad, _ in KARST_PADS] + [(*KARST_START, 46), (*KARST_SITE, 46), (*KARST_SLOPE, 14)]:
        open_ = open_ * smooth(radius + 8, radius + 48, np.hypot(x - cx, y - cy))
    return open_


def karst_towers(x, y):
    """Torres de calcário numa grelha perturbada, com paredes quase a pique e topo arredondado.
    Devolve a altura e a parte do solo que é sopé ou topo."""
    size = 118.0
    ci, cj = np.floor(x / size), np.floor(y / size)
    jag = 7.5 * fbm(x, y, 36, 3, 1205)
    z, cover = np.zeros(x.shape), np.zeros(x.shape)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            i, j = (ci + di).astype(int), (cj + dj).astype(int)
            # As torres juntam-se em maciços e deixam corredores abertos.
            here = lattice(i, j, 1201) < 0.62 + 0.9 * noise((i + 0.5) * size, (j + 0.5) * size, 470, 1209)
            cx = (i + 0.18 + 0.64 * lattice(i, j, 1202)) * size
            cy = (j + 0.18 + 0.64 * lattice(i, j, 1206)) * size
            radius = 19 + 33 * lattice(i, j, 1203)
            tall = radius * (1.0 + 1.25 * lattice(i, j, 1204))
            d = np.hypot(x - cx, (y - cy) * (0.75 + 0.5 * lattice(i, j, 1207))) + jag
            flank = smooth(radius, radius * 0.40, d)
            dome = 1.0 - 0.24 * np.clip(d / radius, 0, 1) ** 2
            # Um segundo cume, encostado, para cada torre ter o seu recorte.
            turn = 6.2832 * lattice(i, j, 1217)
            e = np.hypot(x - cx - 0.72 * radius * np.cos(turn), y - cy - 0.72 * radius * np.sin(turn)) + jag
            shoulder = (0.45 + 0.4 * lattice(i, j, 1218)) * smooth(0.68 * radius, 0.2 * radius, e)
            z = np.where(here, np.maximum(z, tall * np.maximum(flank * dome, shoulder)), z)
            cover = np.where(here, np.maximum(cover, smooth(radius * 1.5, radius * 0.7, np.minimum(d, e + 0.4 * radius))), cover)
    open_ = karst_clear(x, y)
    return z * open_, cover * open_


def karst_fields(x, y):
    """Arrozais junto ao rio: parte plana e muretes de uma grelha rodada."""
    wet = capsule_gap(x, y, KARST_WATER)
    share = smooth(9, 22, wet) * smooth(220, 150, wet) * smooth(-0.26, -0.1, fbm(x, y, 190, 2, 1208))
    share = share * smooth(7, 13, karst_road_gap(x, y))
    for _, (px, py, radius), (hx, hy) in KARST_PADS:
        share = share * smooth(radius + 6, radius + 20, np.hypot(x - px, y - py)) * smooth(10, 20, np.hypot(x - hx, y - hy))
    u, v = x * 0.94 + y * 0.34, y * 0.94 - x * 0.34
    edge = np.minimum(np.abs((u / 27) % 1.0 - 0.5) * 27, np.abs((v / 39) % 1.0 - 0.5) * 39)
    # `edge` é zero a meio do campo; o murete fica onde se aproxima de metade da largura.
    dike = np.maximum(smooth(12.0, 13.2, np.abs((u / 27) % 1.0 - 0.5) * 27), smooth(18.0, 19.2, np.abs((v / 39) % 1.0 - 0.5) * 39))
    return share, dike


def karst(x, y, step):
    reach = np.hypot(x, y)
    floor = 1.3 + 1.6 * np.clip(fbm(x, y, 96, 3, 1210) + 0.18, 0, None) + 0.14 * fbm(x, y, 13, 2, 1211)
    share, dike = karst_fields(x, y)
    floor = floor + share * (0.8 + 0.3 * dike - floor)
    road = karst_road_gap(x, y)
    floor = floor - 0.1 * smooth(4.0, 2.0, road)
    towers, cover = karst_towers(x, y)
    crags = 7.0 * (ridged(x, y, 46, 3, 1212) - 0.35) * smooth(3, 25, towers) + 2.2 * fbm(x, y, 17, 2, 1213) * smooth(2, 12, towers)
    z = floor + towers + crags
    wet = capsule_gap(x, y, KARST_WATER)
    z = z * np.where(wet > 0, 0.06 * smooth(0.0, 1.5, wet) + 0.94 * smooth(0.5, 12, wet), 0.0)
    z = z + mountains(x, y, reach, 1100, 2900, 320, 1220, 1100)
    bank = smooth(7, 0.8, wet) * (wet > 0)
    scree = smooth(1, 7, towers) * smooth(30, 9, towers)
    sand = np.clip(np.maximum(bank, 0.7 * scree) + 0.3 * fbm(x, y, 30, 3, 1214) * (1 - share), 0, 1)
    return z, sand


def karst_wood(x, y):
    """Arvoredo no sopé e no topo das torres e bambu junto à água."""
    towers, cover = karst_towers(x, y)
    wet = capsule_gap(x, y, KARST_WATER)
    patches = smooth(-0.12, 0.12, fbm(x, y, 44, 3, 1215))
    groves = smooth(0.08, 0.24, fbm(x, y, 29, 3, 1216)) * smooth(24, 8, wet)
    share, _ = karst_fields(x, y)
    return np.clip(np.maximum(cover * (0.45 + 0.55 * patches), groves), 0, 1) * smooth(3, 7, wet) * (1 - share) * smooth(5, 9, karst_road_gap(x, y))


# Arquipélago da Bruma: mundo de mar, fictício. A cota zero é a superfície do mar. O relevo sai de uma
# única distância à costa (positiva em terra), por isso o sinal da altura é sempre o dessa distância e
# a praia cruza o zero sem poças nem grãos soltos. Ilhas: nome, cápsulas, falésia e morro (x, y, raio, altura).
ILHAS = (
    ("Bruma", ((-150, 40, 60, 90, 200), (-80, 170, -10, 190, 150), (-170, -90, -60, -100, 110),
               (170, 20, 215, -185, 75), (20, -150, -5, -195, 80), (60, -250, 45, -258, 30)), 9.0, None),
    ("Farol", ((452, -272, 470, -290, 32),), 8.0, (462, -282, 30, 6)),
    ("Pomba", ((425, 165, 470, 255, 82),), 11.0, (452, 228, 75, 30)),
    ("Comprida", ((-506, -26, -522, 66, 54), (-526, 96, -508, 190, 70), (-478, 150, -468, 172, 26)), 14.0, (-520, 150, 62, 24)),
    ("Norte", ((-96, 522, -20, 544, 72), (-4, 512, 18, 498, 46), (-120, 560, -110, 572, 38)), 13.0, (-30, 545, 72, 46)),
    ("Verde", ((238, 462, 252, 478, 38),), 6.0, (245, 470, 34, 12)),
    ("Cabras", ((-445, -338, -402, -358, 58),), 10.0, (-428, -345, 52, 18)),
)
# Ilhas só do horizonte, para lá da área de jogo.
ILHAS_FAR = (
    ("", ((2050, 1350, 2500, 1650, 330),), 22.0, (2250, 1500, 420, 210)),
    ("", ((-2500, -500, -2300, -950, 260),), 18.0, (-2420, -700, 330, 120)),
    ("", ((350, 2900, 1050, 3150, 380),), 30.0, (700, 3020, 560, 300)),
    ("", ((-1900, 2150, -1600, 2400, 170),), 16.0, (-1760, 2270, 220, 80)),
    ("", ((1750, -1900, 2150, -1750, 210),), 14.0, (1950, -1830, 280, 90)),
    ("", ((-900, -2900, -500, -3000, 250),), 18.0, (-700, -2950, 330, 140)),
)
# Enseada abrigada a sul da aldeia e a boca que a liga ao mar.
ILHAS_BAY = ((112, -135, 112, -156, 82), (118, -190, 150, -345, 36))
# Escolhos e rochedos: (x, y, raio na linha de água, altura).
ILHAS_SKERRIES = ((332, -28, 10, 2.6), (348, -8, 7, 1.6), (322, -52, 6, 1.2), (-302, -272, 9, 2.8),
                  (-320, -256, 6, 1.4), (568, -84, 11, 3.4), (-566, 384, 10, 2.2), (150, 372, 8, 1.8))
ILHAS_STACKS = ((-316, 408, 9, 27.0), (-388, 410, 6, 15.0), (-414, 322, 7.5, 21.0))
# Arco de mar: os dois pilares são relevo; o vão é só imagem.
ILHAS_ARCH = ((-378, 352), (-352, 376))
ILHAS_PILLAR = (8.0, 19.0)
# Cone vulcânico: centro, raio da base, raio da cratera, altura do bordo, expoente e fundura da cratera.
ILHAS_PEAK = (-90.0, 150.0)
ILHAS_CONE = (272.0, 40.0, 200.0, 1.45, 24.0)
ILHAS_FIELD = (-165.0, -86.0, 6.5)
ILHAS_START, ILHAS_GOAL, ILHAS_SLOPE = (-214.0, -112.0), (-112.0, -66.0), (8.0, -108.0)
ILHAS_PADS = (("Bruma", -216.0, -44.0, 15.0), ("Pomba", 404.0, 152.0, 15.0),
              ("Comprida", -508.0, 34.0, 15.0), ("Norte", -86.0, 522.0, 15.0))
# Aldeia na margem norte da enseada: (x, y, rumo em graus, modelo).
ILHAS_HOUSES = ((92, -36, 8, 0), (122, -38, -4, 1), (142, -30, 2, 2), (162, -24, -6, 0), (178, -44, 10, 1),
                (194, -22, 24, 2), (146, -4, -12, 2), (172, -6, 0, 0), (190, -58, 36, 1), (212, -38, -20, 0))
ILHAS_CHAPEL = (122.0, -12.0, 0.0)
ILHAS_PIER = ((104.0, -43.0), (104.0, -93.0))
ILHAS_LIGHTHOUSE = (463.0, -283.0)
# Cenário sem colisor: balizas (x, y, cor) fora das portas e botes varados (x, y, rumo em graus).
ILHAS_BUOYS = ((112.0, -300.0, 0), (214.0, -300.0, 1), (-278.0, -240.0, 2), (356.0, -60.0, 2),
               (528.0, -306.0, 2), (-262.0, 388.0, 2))
ILHAS_DINGHIES = ((90.0, -47.0, 165), (95.5, -47.5, 185), (119.0, -47.0, 150))
ILHAS_PATHS = (((-214, -112), (-165, -100), (-112, -66), (-66, -66), (-24, -72), (24, -68)),
               ((24, -68), (52, -50), (78, -42), (106, -42), (136, -42), (160, -40), (186, -36), (208, -62), (222, -130)),
               ((104, -43), (105, -42), (106, -42)))


def ilhas_road_line():
    """Todos os caminhos, para o chão pintar a gravilha e as pedras e árvores ficarem de fora."""
    climb = [(x, y) for x, y, _ in ILHAS_SPIRAL[:-1:2]] + [ILHAS_SPIRAL[-1][:2]]
    return [rounded(line) for line in ILHAS_PATHS] + [tuple(climb)]


def ilhas_road_gap(x, y):
    gap = np.full(x.shape, 1e9)
    for line in ILHAS_ROADS:
        for a, b in zip(line, line[1:]):
            box = near_box(x, y, a, b, 40.0)
            if box is not None:
                gap[box] = np.minimum(gap[box], segment_gap(x[box], y[box], a, b))
    return gap


def near_box(x, y, a, b, reach):
    """Janela da grelha a menos de `reach` do troço, para não percorrer a grelha toda por cada troço."""
    cols = np.flatnonzero((x[0] >= min(a[0], b[0]) - reach) & (x[0] <= max(a[0], b[0]) + reach))
    rows = np.flatnonzero((y[:, 0] >= min(a[1], b[1]) - reach) & (y[:, 0] <= max(a[1], b[1]) + reach))
    return np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1] if cols.size and rows.size else None


def ilhas_coast(x, y):
    """Distância à costa (positiva em terra) e, por ilha, a sua própria distância."""
    wx = x + 17 * fbm(x, y, 96, 3, 1301) + 4 * fbm(x, y, 23, 2, 1302)
    wy = y + 17 * fbm(x, y, 96, 3, 1303) + 4 * fbm(x, y, 23, 2, 1304)
    parts = []
    for name, capsules, cliff, hill in ILHAS + ILHAS_FAR:
        # Cada ilha só se calcula à sua volta: a mais de 300 m o fundo já não muda com a distância.
        low = [min(min(c[k], c[k + 2]) - c[4] for c in capsules) for k in (0, 1)]
        high = [max(max(c[k], c[k + 2]) + c[4] for c in capsules) for k in (0, 1)]
        box = near_box(x, y, low, high, 300.0)
        d = np.full(x.shape, -1e9)
        if box is not None:
            d[box] = -capsule_gap(wx[box], wy[box], capsules)
            if name == "Bruma":
                bx, by = x[box], y[box]
                d[box] = np.minimum(d[box], capsule_gap(bx + 17 * fbm(bx, by, 58, 3, 1306), by + 17 * fbm(bx, by, 58, 3, 1307), ILHAS_BAY))
        parts.append((name, d, cliff, hill))
    coast = parts[0][1]
    for _, d, _, _ in parts[1:]:
        coast = np.maximum(coast, d)
    for sx, sy, radius, _ in ILHAS_SKERRIES + ILHAS_STACKS + tuple((*p, *ILHAS_PILLAR) for p in ILHAS_ARCH):
        coast = np.maximum(coast, radius - np.hypot(x - sx, y - sy) * (1 + 0.22 * fbm(x, y, 7, 2, 1308)))
    return coast, parts


def ilhas_cliffs(x, y):
    """0 nas praias e 1 nas costas expostas, que caem a pique. Noroeste exposto, enseada abrigada."""
    lean = np.clip((y - 0.6 * x - 90) / 420, -0.22, 0.34)
    c = smooth(-0.10, 0.14, fbm(x, y, 150, 3, 1305) + lean)
    for cx, cy, inner, outer in ((95, -130, 140, 205), (-165, -175, 70, 150), (404, 130, 28, 60), (222, -130, 20, 50)):
        c = c * smooth(inner, outer, np.hypot(x - cx, y - cy))
    return c


def ilhas_base(x, y):
    """Relevo sem estradas nem terraplenagens. Devolve altura, distância à costa e falésia."""
    coast, parts = ilhas_coast(x, y)
    cliffs = ilhas_cliffs(x, y)
    broad = np.clip(fbm(x, y, 120, 3, 1320) + 0.22, 0, None)
    crags = ridged(x, y, 64, 3, 1321)
    s = np.clip(-coast, 0, None)
    bed = -(0.125 * np.minimum(s, 46) + 17 * smooth(46, 230, s) + 3.0 * cliffs * smooth(0, 9, s))
    bed = bed + 0.85 * fbm(x, y, 34, 3, 1322) * smooth(9, 32, s)
    z = np.where(coast < 0, bed, 0.0)
    land = np.zeros(x.shape)
    for name, whole, cliff, hill in parts:
        rows, cols = (np.flatnonzero((whole > 0).any(axis=k)) for k in (1, 0))
        if not rows.size:
            continue
        box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        d = np.clip(whole[box], 0, None)
        gx, gy, shore, cut, rough = x[box], y[box], cliffs[box], crags[box], broad[box]
        h = 0.075 * d + 0.055 * np.minimum(d, 30) * (1 - shore)
        h = h + shore * cliff * smooth(0, 10, d) * (0.8 + 0.55 * cut)
        h = h + smooth(8, 45, d) * (2.6 * rough + 1.4 * cut * shore)
        if name == "Bruma":
            h = h * (1 - 0.55 * smooth(20, 80, d) * smooth(260, 170, np.hypot(gx - 50, gy + 90)))
            r = np.hypot(gx - ILHAS_PEAK[0], gy - ILHAS_PEAK[1])
            outer, rim, top, power, deep = ILHAS_CONE
            cone = top * np.clip((outer - r) / (outer - rim), 0, 1) ** power
            gully = 1 + 0.17 * (ridged(gx, gy, 105, 4, 1325) - 0.45) * smooth(rim, rim + 45, r)
            crown = top - deep * np.clip(1 - (r / rim) ** 2, 0, 1) + 7.0 * fbm(gx, gy, 46, 3, 1326) * smooth(rim * 0.45, rim, r)
            h = h + np.where(r < rim, crown, cone * gully) * smooth(0, 42, d)
        elif hill is not None:
            hx, hy, radius, tall = hill
            q = np.hypot(gx - hx, gy - hy) / radius * (1 + 0.3 * fbm(gx, gy, radius * 0.8, 3, 1327))
            h = h + tall * np.clip(1 - q**2, 0, 1) ** 1.4 * smooth(2, 26, d)
        land[box] = np.where(d > 0, np.maximum(land[box], h), land[box])
    # Escolhos, rochedos e pilares: paredes quase a pique e topo irregular.
    for sx, sy, radius, tall in ILHAS_SKERRIES + ILHAS_STACKS + tuple((*p, *ILHAS_PILLAR) for p in ILHAS_ARCH):
        r = np.hypot(x - sx, y - sy) * (1 + 0.22 * fbm(x, y, 7, 2, 1308))
        cut = np.clip((radius - r) / radius, 0, 1)
        land = np.maximum(land, tall * smooth(0.0, 0.42, cut) * (0.86 + 0.35 * cut + 0.3 * fbm(x, y, 5, 2, 1328)))
    # O termo com a distância garante declive não nulo na linha de água.
    z = np.where(coast >= 0, land + 0.03 * np.clip(coast, 0, 4), z)
    return z, coast, cliffs


def ilhas_level(x, y):
    """Cota natural num ponto, arredondada, para assentar plataformas e casas."""
    return float(ilhas_base(np.array([[float(x)]]), np.array([[float(y)]]))[0].item())


def ilhas_spiral(grade=0.215):
    """Estrada ao cume: subida de declive constante à volta do cone, pela cota natural. Devolve pontos (x, y, z)."""
    outer, rim, top, power, _ = ILHAS_CONE
    angles = np.radians(np.arange(0.0, 360.0, 0.5))
    radii = np.arange(rim - 30.0, outer + 30.0)
    ground = ilhas_base(ILHAS_PEAK[0] + radii[None, :] * np.cos(angles[:, None]), ILHAS_PEAK[1] + radii[None, :] * np.sin(angles[:, None]))[0]
    z, angle, out, level = 5.0, np.radians(-62.0), [], 8
    r = outer - (outer - rim) * (z / top) ** (1 / power)
    while True:
        out.append((float(ILHAS_PEAK[0] + r * np.cos(angle)), float(ILHAS_PEAK[1] + r * np.sin(angle)), float(z)))
        # Os últimos vinte e quatro metros são planos: é o miradouro do cume.
        if z >= top - 4.0:
            level -= 1
            if not level:
                return out
        z = min(z + grade * 3.0, top - 4.0)
        angle += 3.0 / r
        ray = ground[int(round(np.degrees(angle) * 2)) % 720]
        # O raio segue a curva de nível mais próxima, sem guinadas: menos de um metro por cada três de estrada.
        crossing = radii[np.flatnonzero((ray[:-1] >= z) & (ray[1:] < z))]
        if crossing.size:
            r += float(np.clip(crossing[np.argmin(np.abs(crossing - r))] - r, -1.0, 1.0))


ILHAS_SPIRAL = ilhas_spiral()


def ilhas_flats():
    """Terraplenagens: (x, y, raio plano, raio exterior, cota)."""
    flats = [(ILHAS_FIELD[0], ILHAS_FIELD[1], 72.0, 112.0, ILHAS_FIELD[2])]
    flats += [(x, y, radius + 4, radius + 22, max(ilhas_level(x, y), 3.0) if name != "Bruma" else ILHAS_FIELD[2])
              for name, x, y, radius in ILHAS_PADS]
    flats += [(x, y, 8.0, 20.0, float(np.clip(ilhas_level(x, y), 2.2, 6.0))) for x, y, _, _ in ILHAS_HOUSES]
    flats.append((ILHAS_CHAPEL[0], ILHAS_CHAPEL[1], 10.0, 24.0, float(np.clip(ilhas_level(*ILHAS_CHAPEL[:2]), 2.6, 6.0))))
    flats.append((*ILHAS_LIGHTHOUSE, 9.0, 22.0, float(np.clip(ilhas_level(*ILHAS_LIGHTHOUSE), 6.0, 14.0))))
    return flats


def ilhas(x, y, step):
    z, coast, cliffs = ilhas_base(x, y)
    # Estrada em espiral: banqueta à cota do traçado, com taludes de oito metros.
    if np.abs(x[0]).min() < 400:
        near, height = np.full(x.shape, 1e9), np.zeros(x.shape)
        for (ax, ay, az), (bx, by, bz) in zip(ILHAS_SPIRAL, ILHAS_SPIRAL[1:]):
            box = near_box(x, y, (ax, ay), (bx, by), 16.0)
            if box is None:
                continue
            dx, dy = bx - ax, by - ay
            t = np.clip(((x[box] - ax) * dx + (y[box] - ay) * dy) / (dx * dx + dy * dy), 0, 1)
            gap = np.hypot(x[box] - ax - t * dx, y[box] - ay - t * dy)
            closer = gap < near[box]
            height[box] = np.where(closer, az + t * (bz - az), height[box])
            near[box] = np.where(closer, gap, near[box])
        z = z + smooth(13.0, 5.0, near) * (height - z) * (coast > 0) * smooth(0, 12, coast)
    for fx, fy, inner, outer, level in ILHAS_FLATS:
        t = smooth(outer, inner, np.hypot(x - fx, y - fy)) * smooth(1.0, 13.0, coast)
        z = z + t * (level - z)
    road = ilhas_road_gap(x, y)
    z = z - 0.1 * smooth(3.6, 2.0, road) * smooth(6, 14, coast)
    # Areia: praias, leito em manchas e cinza solta no cume.
    sea_bed = np.clip(0.55 + 1.5 * fbm(x, y, 44, 3, 1330) - 0.35 * cliffs * smooth(20, 4, -coast), 0, 1)
    beach = smooth(2.6, 1.0, z) * (1 - cliffs)
    cinder = smooth(125, 185, z) * np.clip(0.55 + 1.2 * fbm(x, y, 30, 3, 1331), 0, 1)
    sand = np.clip(np.where(coast < 0, sea_bed, np.maximum(beach, cinder) + 0.18 * fbm(x, y, 26, 3, 1332)), 0, 1)
    sand = np.where(road < 3.0, 0.3, sand)
    return z, sand


def ilhas_wood(x, y, z, coast, road):
    """Manchas de louro e pinheiro: fora do campo, da aldeia, das plataformas, das estradas e da praia."""
    patches = smooth(-0.04, 0.16, fbm(x, y, 78, 3, 1340) + 0.10 * smooth(10, 45, z))
    wood = patches * smooth(9, 24, coast) * smooth(6, 11, road) * smooth(150, 105, z) * smooth(2.4, 4.0, z)
    for fx, fy, inner, _, _ in ILHAS_FLATS:
        wood = wood * smooth(inner + 6, inner + 22, np.hypot(x - fx, y - fy))
    wood = wood * smooth(75, 115, np.hypot(x - 108, y + 20))
    return wood * smooth(20, 34, np.hypot(x - ILHAS_SLOPE[0], y - ILHAS_SLOPE[1]))


def ilhas_solid():
    """Colisores das estruturas (x, y, raio, altura, rumo, tipo): casas, capela, farol e cais."""
    mm = lambda v: round(float(v) * 1000)
    rows = [(mm(x), mm(y), 4600, 6000, a % 360, 106) for x, y, a, _ in ILHAS_HOUSES]
    rows.append((mm(ILHAS_CHAPEL[0]), mm(ILHAS_CHAPEL[1]), 6000, 13000, 0, 106))
    rows.append((mm(ILHAS_LIGHTHOUSE[0]), mm(ILHAS_LIGHTHOUSE[1]), 3400, 20000, 0, 106))
    (ax, ay), (bx, by) = ILHAS_PIER
    rows += [(mm(ax + (bx - ax) * t), mm(ay + (by - ay) * t), 1900, 1400, 0, 107) for t in np.linspace(0.1, 1.0, 16)]
    return rows


ILHAS_ROADS = ilhas_road_line()
ILHAS_FLATS = ilhas_flats()


def large_layout(name, axis, height):
    """Partida, locais, pedras e campos próprios do cabeçalho dos mundos grandes."""
    mm = lambda values: [round(float(v) * 1000) for v in values]
    water, extra, solid = (), {}, []
    if name == "ilhas":
        start, goal = ILHAS_START, ILHAS_GOAL
        lean = slope_site(axis, height, ILHAS_SLOPE, 9, 22)
        solid = ilhas_solid()
        keep = [(x, y, r + 12) for _, x, y, r in ILHAS_PADS] + [(x, y, 11) for x, y, _, _ in ILHAS_HOUSES]
        keep += [(*ILHAS_CHAPEL[:2], 14), (*ILHAS_LIGHTHOUSE, 14), (108.0, -46.0, 34), (ILHAS_FIELD[0], ILHAS_FIELD[1], 92)]
        keep += [(*np.add(a, np.subtract(b, a) * t), 6) for line in ILHAS_ROADS for a, b in zip(line, line[1:])
                 for t in np.linspace(0, 1, int(np.hypot(*np.subtract(b, a)) / 4) + 2)]
        extra = dict(sea=True, pads=[mm((x, y, r)) for _, x, y, r in ILHAS_PADS],
                     road=[[mm(p) for p in line] for line in ILHAS_ROADS],
                     houses=[[*mm((x, y)), a, kind] for x, y, a, kind in ILHAS_HOUSES],
                     chapel=[*mm(ILHAS_CHAPEL[:2]), int(ILHAS_CHAPEL[2])], lighthouse=mm(ILHAS_LIGHTHOUSE),
                     pier=[mm(p) for p in ILHAS_PIER], arch=[mm(p) for p in ILHAS_ARCH],
                     stacks=[[*mm((x, y, r)), round(h * 1000)] for x, y, r, h in ILHAS_STACKS],
                     buoys=[[*mm((x, y)), kind] for x, y, kind in ILHAS_BUOYS],
                     dinghies=[[*mm((x, y)), a] for x, y, a in ILHAS_DINGHIES])
        # Pedras só em terra: no leito seriam colisores invisíveis no caminho dos barcos.
        dry = lambda r: height[np.searchsorted(axis, r[1] / 1000), np.searchsorted(axis, r[0] / 1000)] > r[2] / 1000 + 0.8
        rocks_of = (420, 0.25, 1.0, 330), (1500, 0.4, 2.3, 700)
    elif name == "serra":
        start, goal, water = SERRA_START, SERRA_SITE, SERRA_WATER
        lean = slope_site(axis, height, SERRA_SLOPE, 9, 12, water)
        pads = [pad for _, pad, _ in SERRA_HUTS]
        solid = [(*mm((hx, hy)), 6500, 7000, 0, 106) for _, _, (hx, hy) in SERRA_HUTS]
        keep = [(px, py, r + 12) for px, py, r in pads] + [(hx, hy, 12) for _, _, (hx, hy) in SERRA_HUTS]
        keep += [(*np.add(a, np.subtract(b, a) * t), 6) for line in SERRA_ROAD for a, b in zip(line, line[1:])
                 for t in np.linspace(0, 1, int(np.hypot(*np.subtract(b, a)) / 4) + 2)]
        rocks_of = (240, 0.25, 1.1, 240), (620, 0.4, 2.6, 720)
        extra = dict(water=[mm(c) for c in water], forest=[mm(c) for c in SERRA_FOREST],
                     pads=[mm(p) for p in pads], road=[[mm(p) for p in line] for line in SERRA_ROAD],
                     huts=[dict(name=n, x=mm((hx,))[0], y=mm((hy,))[0]) for n, _, (hx, hy) in SERRA_HUTS])
    elif name == "karst":
        start, goal, water = KARST_START, KARST_SITE, KARST_WATER
        lean = slope_site(axis, height, KARST_SLOPE, 9, 12, water)
        pads = [pad for _, pad, _ in KARST_PADS]
        solid = [(*mm((hx, hy)), 6500, 7000, 0, 106) for _, _, (hx, hy) in KARST_PADS]
        keep = [(px, py, r + 10) for px, py, r in pads] + [(hx, hy, 12) for _, _, (hx, hy) in KARST_PADS]
        keep += [(*np.add(a, np.subtract(b, a) * t), 6) for line in KARST_ROAD for a, b in zip(line, line[1:])
                 for t in np.linspace(0, 1, int(np.hypot(*np.subtract(b, a)) / 4) + 2)]
        rocks_of = (200, 0.25, 1.0, 250), (420, 0.4, 2.2, 720)
        extra = dict(water=[mm(c) for c in water], pads=[mm(p) for p in pads],
                     road=[[mm(p) for p in line] for line in KARST_ROAD],
                     huts=[dict(name=n, x=mm((hx,))[0], y=mm((hy,))[0]) for n, _, (hx, hy) in KARST_PADS])
    else:
        start, goal = NOCTIS_START, NOCTIS_SITE
        lean = slope_site(axis, height, (20.0, 20.0), 8, 110)
        keep = []
        rocks_of = (260, 0.3, 1.2, 250), (640, 0.4, 2.8, 720)
    keep += [(*start, 14), (*goal, 20), (*lean, 14)]
    rocks = []
    for k, (count, small, large, spread) in enumerate(rocks_of):
        rocks += scattered(count, small, large, spread, keep, axis, height, 0.7 + 1.9 * k, water)
    if name == "ilhas":
        rocks = [r for r in rocks if dry(r)]
    sites = [("Clareira", *goal), ("Encosta", *lean)]
    start = (*start, float(np.degrees(np.arctan2(goal[0] - start[0], goal[1] - start[1]))))
    return start, goal, sites, rocks + solid, extra


SAL_START, SAL_GOAL = (-62, -58), (56, 52)
# sites: locais de pouso (nome, x, y). O primeiro é o destino da descida e o segundo a encosta.
WORLDS = {
    "sal": dict(make=sal, title="Travessia do Sal", place="Marte, ilustrativo", n=769, step=250, unit=1000, limit=88,
                gravity=3.71, air=0.020, wind=(9, 4), start=(*SAL_START, 45), goal=SAL_GOAL,
                grip=(780, 520), rolling=(35, 95), sites=[("Clareira", 56, 52), ("Encosta da duna", 14, -36)]),
    "colinas": dict(make=colinas, title="Colinas de Ferro", place="Marte, fictício", gravity=3.71, air=0.020, wind=(10, -5),
                    grip=(780, 540), rolling=(35, 90), start=(-128, -120), goal=(118, 126), slope=16, clear=17,
                    stones=(520, 0.5, 2.4)),
    "desfiladeiro": dict(make=desfiladeiro, title="Desfiladeiro das Lajes", place="Marte, fictício", gravity=3.71, air=0.020,
                         wind=(2, 12), grip=(800, 540), rolling=(35, 90), start=(-54, -150), goal=(10, 140), slope=15,
                         clear=15, stones=(700, 0.5, 2.8)),
    "lua": dict(make=lua, title="Mar da Serenidade", place="Lua, ilustrativo", gravity=1.62, air=0.0, wind=(0, 0),
                grip=(740, 560), rolling=(50, 90), start=(-20, -40), goal=(120, 130), slope=17, clear=18,
                stones=(420, 0.4, 2.0)),
    "tita": dict(make=tita, title="Dunas de Xangri-Lá", place="Titã, ilustrativo", gravity=1.352, air=5.4, wind=(1.2, 0.4),
                 grip=(700, 500), rolling=(40, 95), start=(-120, -96), goal=(112, 104), slope=15, clear=16,
                 stones=(460, 0.3, 1.1)),
    "vulcao": dict(make=vulcao, title="Encosta de Basalto", place="Terra, fictício", gravity=9.81, air=1.2, wind=(8, 5),
                   grip=(820, 560), rolling=(30, 85), start=(-70, -132), goal=(6, 118), slope=17, clear=17,
                   stones=(520, 0.4, 2.1)),
    "gelo": dict(make=gelo, title="Gelo de Conamara", place="Europa, ilustrativo", gravity=1.314, air=0.0, wind=(0, 0),
                 grip=(420, 520), rolling=(25, 60), start=(-116, -112), goal=(108, 112), slope=15.5, clear=16,
                 stones=(560, 0.4, 2.4)),
    "costa": dict(make=costa, title="Porto Espacial da Marisma", place="Terra, fictício", gravity=9.81, air=1.2, wind=(7, 3),
                  grip=(820, 560), rolling=(30, 90), start=(-126, 94), goal=(56, 40), lean=(-115, 16), stones=(300, 0.25, 0.9),
                  fixed=True),
    "serra": dict(make=serra, title="Alta Serra", place="Terra, fictício", gravity=9.81, air=1.05, wind=(4, 2), large=True,
                  step=1500, unit=20000, limit=740, rings=[(257, 6000), (257, 48000)], grip=(780, 560), rolling=(40, 95)),
    "noctis": dict(make=noctis, title="Noctis Mesas", place="Marte, fictício", gravity=3.71, air=0.020, wind=(8, 3), large=True,
                   step=1500, unit=8000, limit=740, rings=[(257, 6000), (257, 48000)], grip=(790, 540), rolling=(35, 90)),
    "karst": dict(make=karst, title="Rio das Torres", place="Terra, fictício", gravity=9.81, air=1.18, wind=(2, -3), large=True,
                  step=1500, unit=12000, limit=740, rings=[(257, 6000), (257, 48000)], grip=(770, 540), rolling=(45, 100)),
    "ilhas": dict(make=ilhas, title="Arquipélago da Bruma", place="Terra, fictício", gravity=9.81, air=1.225, wind=(5.2, 3.0),
                  large=True, step=1500, unit=10000, limit=740, rings=[(257, 6000), (257, 48000)], grip=(780, 540),
                  rolling=(40, 95)),
}


def slope_map(height, step):
    gy, gx = np.gradient(height, step)
    return np.hypot(gx, gy)


def site(axis, height, near, degrees, span):
    """Ponto perto de `near` cujo declive médio num raio `span` fica mais próximo do pedido."""
    gap = axis[1] - axis[0]
    k, stride = int(span / gap), 4
    grid = np.arange(k, len(axis) - k, stride)
    j, i = np.meshgrid(grid, grid, indexing="ij")
    here = height[j, i]
    east, west, north, south = height[j, i + k], height[j, i - k], height[j + k, i], height[j - k, i]
    angle = np.degrees(np.arctan(np.hypot(east - west, north - south) / (2 * k * gap)))
    bend = np.abs(east + west - 2 * here) + np.abs(north + south - 2 * here)
    far = np.hypot(axis[i] - near[0], axis[j] - near[1])
    cost = np.abs(angle - degrees) * 6 + far * 0.25 + bend * 12
    cost = np.where((far > 90) | (np.maximum(np.abs(axis[i]), np.abs(axis[j])) > 165), np.inf, cost)
    best = np.unravel_index(np.argmin(cost), cost.shape)
    return float(axis[i[best]]), float(axis[j[best]])


def stones(item, axis, height, keep):
    count, small, large = item["stones"]
    steep = slope_map(height, axis[1] - axis[0])
    rows = []
    for i, x, y in spiral(count, 250, 0.7):
        if max(abs(x), abs(y)) > 182:
            continue
        radius = small + (large - small) * (((i * 61) % 103) / 102) ** 2.6
        if any(np.hypot(x - a, y - b) < c + radius for a, b, c in keep):
            continue
        at = np.searchsorted(axis, [y, x])
        if steep[at[0], at[1]] > 0.55:
            continue
        rows.append((round(x * 1000), round(y * 1000), round(radius * 1000), round(radius * 1150),
                     int(np.degrees(i * GOLDEN)) % 360, i % 5))
    return rows


BANDS = 4


def relief(name, n, step, band):
    """Uma faixa de linhas do relevo. As faixas são independentes e correm em processos separados."""
    axis = (np.arange(n) - n // 2) * step
    rows = np.array_split(axis, BANDS)[band]
    return WORLDS[name]["make"](*np.meshgrid(axis, rows), step)


def surface(pool, name, n, step):
    parts = list(pool.map(relief, *zip(*[(name, n, step, b) for b in range(BANDS)])))
    return tuple(np.vstack([part[k] for part in parts]) for k in (0, 1))


def build(name, pool):
    item = WORLDS[name]
    n, step, unit = item.get("n", 1025), item.get("step", 375), item.get("unit", 2000)
    axis = (np.arange(n) - n // 2) * step / 1000
    x, y = np.meshgrid(axis, axis)
    height, sand = surface(pool, name, n, step / 1000)
    half = (n - 1) / 2 * step / 1000
    if name == "sal":
        saved = m25.OUTPUT.read_bytes()
        height = np.frombuffer(saved, "<i2", n * n, 14).reshape(n, n) / 1000
        sand = np.frombuffer(saved, "u1", n * n, 14 + 2 * n * n).reshape(n, n) / 255
        first = len(saved) - 16 * struct.unpack_from("<H", saved, 12)[0]
        rocks = [struct.unpack_from("<2i4H", saved, at) for at in range(first, len(saved), 16)]
        sites, start, goal = item["sites"], item["start"], item["goal"]
    elif item.get("large"):
        start, goal, sites, rocks, extra = large_layout(name, axis, height)
    elif item.get("fixed"):
        # Posições exatas da base: o betão já vem plano da função de relevo.
        goal, lean = item["goal"], item["lean"]
        ahead = LAUNCH["roads"][0][1]
        start = (*item["start"], float(np.degrees(np.arctan2(ahead[0] - item["start"][0], ahead[1] - item["start"][1]))))
        sites = [("Clareira", *goal), ("Encosta", *lean)]
        solid = launch_site()
        keep = [(cx, cy, half + 6) for cx, cy, half in LAUNCH["pads"]]
        for road in LAUNCH["roads"]:
            for a, b in zip(road, road[1:]):
                keep += [(*(np.add(a, np.subtract(b, a) * t)), 5.5) for t in np.linspace(0, 1, int(np.hypot(*np.subtract(b, a)) / 3) + 2)]
        keep += [(x / 1000, y / 1000, r / 1000 + 4) for x, y, r, *_ in solid]
        keep += [(*start[:2], 12), (*goal, 30), (*lean, 14)]
        keep += [(x, shoreline(x) + 12, 16) for x in range(-180, 181, 20)]
        keep += [(x, y, 6) for x in range(-128, -102, 6) for y in range(-8, 42, 6)]
        rocks = [r for r in stones(item, axis, height, keep) if r[1] / 1000 > shoreline(r[0] / 1000) + 8] + solid
    else:
        start, goal = item["start"], item["goal"]
        clear = item["clear"]
        # A partida, o destino e o pouso passam para o terreno quase plano mais próximo.
        start, goal = (site(axis, height, p, 0, 7) for p in (start, goal))
        height = flatten(x, y, height, [(*start, 6, 14), (*goal, clear * 0.55, clear)])
        middle = ((start[0] + goal[0]) / 2, (start[1] + goal[1]) / 2)
        lean = site(axis, height, middle, item["slope"], 9)
        sites = [("Clareira", *goal), ("Encosta", *lean)]
        start = (*start, float(np.degrees(np.arctan2(goal[0] - start[0], goal[1] - start[1]))))
        slabs(x, y, height, [s for s in spiral(260, 190, 2.0)
                             if min(np.hypot(s[1] - a[0], s[2] - a[1]) for a in (start, goal)) > clear])
        rocks = stones(item, axis, height, [(*start[:2], 12), (*goal, clear + 2), (*lean, 14)])
    rings, blocks = item.get("rings", [(257, 3000), (257, 24000)]), []
    for size, gap in rings:
        z, _ = surface(pool, name, size, gap / 1000)
        blocks.append(np.rint(z * 10).clip(-32768, 32767).astype("<i2"))
    levels = np.rint(height * 1e6 / unit)
    if np.abs(levels).max() > 32767:
        raise ValueError(f"{name}: relevo fora da gama")
    levels = levels.astype("<i2")
    tiles = [[int(b.min()) * unit // 1000, int(b.max()) * unit // 1000]
             for j in range(0, n - 1, TILE) for i in range(0, n - 1, TILE)
             for b in (levels[j:j + TILE + 1, i:i + TILE + 1],)]
    meta = dict(name=name, title=item["title"], place=item["place"], size=n, step_mm=step, unit_um=unit,
                rings=[list(r) for r in rings], stones=len(rocks), limit_mm=item.get("limit", 184) * 1000,
                gravity_mm_s2=round(item["gravity"] * 1000), air_g_m3=round(item["air"] * 1000),
                wind_mm_s=[round(w * 1000) for w in item["wind"]], grip=item["grip"], rolling=item["rolling"],
                start=[round(start[0] * 1000), round(start[1] * 1000), round(start[2] * 1000) % 360000],
                goal=[round(v * 1000) for v in goal],
                sites=[dict(name=s, x=round(a * 1000), y=round(b * 1000)) for s, a, b in sites], tiles=tiles)
    if item.get("fixed"):
        meta["launch"] = LAUNCH
    if item.get("large"):
        meta.update(extra)
    text = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode()
    data = b"VVT2" + struct.pack("<I", len(text)) + text + levels.tobytes() + np.rint(sand * 255).astype("u1").tobytes()
    data += b"".join(b.tobytes() for b in blocks) + b"".join(struct.pack("<2i4H", *r) for r in rocks)
    return data, height, sand, blocks, meta, rocks


def shade(height, step, size=512):
    k = max(1, height.shape[0] // size)
    h = height[::k, ::k]
    gy, gx = np.gradient(h, step * k)
    n = np.sqrt(gx**2 + gy**2 + 1)
    return np.clip((0.55 * gx + 0.45 * gy + 0.9) / n / 1.25, 0, 1)[::-1]


def one(name, preview, pool):
    data, height, sand, blocks, meta, rocks = build(name, pool)
    step = meta["step_mm"] / 1000
    angle = np.degrees(np.arctan(slope_map(height, step)))
    lines = [f"{name}: {hashlib.sha256(data).hexdigest()[:16]} {len(data)} bytes, {len(rocks)} pedras, "
             f"altura {height.min():.1f}..{height.max():.1f}, declive p50/p95/p99 {np.percentile(angle, [50, 95, 99]).round(1)}, "
             f"partida {meta['start']}, destino {meta['goal']}, locais {[(s['x'], s['y']) for s in meta['sites']]}"]
    if preview:
        from PIL import Image
        panels = [shade(height, step)] + [shade(b / 10, r[1] / 1000) for b, r in zip(blocks, meta["rings"])]
        panels = [np.asarray(Image.fromarray((p * 255).astype("u1")).resize((512, 512))) for p in panels]
        Image.fromarray(np.hstack(panels)).save(preview / f"mundo-{name}.png")
    return name, data, lines[0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="compara com os ficheiros registados")
    parser.add_argument("--preview", type=Path)
    parser.add_argument("names", nargs="*", default=list(WORLDS))
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    code = 0
    with ThreadPoolExecutor(10) as pool, ThreadPoolExecutor(6) as threads:
        for name, data, line in threads.map(lambda n: one(n, args.preview, pool), args.names):
            path = OUTPUT / f"{name}.bin"
            if args.check:
                same = path.read_bytes() == data
                code |= not same
                print(name, "coincide" if same else "difere")
            else:
                path.write_bytes(data)
                print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
