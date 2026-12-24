"""Gera o terreno comum ao motor e à cena do M25.

O relevo é uma função fechada das coordenadas, com ruído de rede por hash inteiro.
Não usa um gerador pseudoaleatório. O ficheiro produzido é a fonte única: o Rust
incorpora-o e o Godot lê-o. Formato (little-endian):

  "VVT1" | u16 n | u16 passo_mm | u16 n_ext | u16 passo_ext_mm | u16 pedras
  n*n i16 alturas_mm, linha a linha com y crescente e x crescente
  n*n u8 fração de areia
  n_ext*n_ext i16 alturas do exterior em cm
  pedras x (i32 x_mm, i32 y_mm, u16 raio_mm, u16 altura_mm, u16 rumo_graus, u16 tipo)
"""
import argparse
import hashlib
from pathlib import Path
import struct

import numpy as np

N, STEP = 769, 250
OUTER_N, OUTER_STEP = 257, 3000
OUTPUT = Path(__file__).resolve().parents[3] / "desktop/cinematic/terrain/travessia25.bin"
START, GOAL = (-62.0, -58.0), (56.0, 52.0)
CRATER = (-14.0, -20.0, 10.5)
DUNE = (30.0, -34.0)


def smooth(a, b, v):
    t = np.clip((v - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def lattice(ix, iy, salt):
    h = (ix.astype(np.int64) * 374761393 + iy.astype(np.int64) * 668265263 + salt * 1442695041) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFF) / 65535.0


def noise(x, y, size, salt):
    u, v = x / size, y / size
    i, j = np.floor(u), np.floor(v)
    f, g = u - i, v - j
    f, g = f**3 * (f * (f * 6 - 15) + 10), g**3 * (g * (g * 6 - 15) + 10)
    a, b = lattice(i, j, salt), lattice(i + 1, j, salt)
    c, d = lattice(i, j + 1, salt), lattice(i + 1, j + 1, salt)
    return (a + (b - a) * f) * (1 - g) + (c + (d - c) * f) * g - 0.5


def fbm(x, y, size, octaves, salt):
    return sum(noise(x, y, size / 2**k, salt + k) / 2**k for k in range(octaves))


def dune(x, y, centre, height, windward, lee, half):
    """Dunas transversais: encosta suave a oeste e face de deslizamento a leste."""
    px = x - centre[0] + 0.011 * (y - centre[1]) ** 2
    crest = height * np.exp(-(((y - centre[1]) / half) ** 2))
    up = smooth(-windward, 0, px) * (px <= 0)
    down = np.clip(1 - px / lee, 0, 1) * (px > 0)
    return crest * (up + down)


def mesa(x, y, centre, radius, height, salt):
    d = np.hypot((x - centre[0]) / radius[0], (y - centre[1]) / radius[1])
    d = d + 0.55 * fbm(x, y, max(radius) * 0.75, 4, salt)
    profile = 0.30 * smooth(1.55, 0.98, d) + 0.34 * smooth(0.98, 0.90, d) + 0.10 * smooth(0.88, 0.74, d)
    return height * (profile + 0.26 * smooth(0.72, 0.66, d))


def landscape(x, y):
    reach = np.maximum(np.abs(x), np.abs(y))
    z = 1.5 * fbm(x, y, 52, 2, 11) + 0.42 * fbm(x, y, 15, 2, 31)
    # Crista suave que atravessa o percurso, com uma passagem mais baixa.
    along = (x + y) / np.sqrt(2)
    across = (y - x) / np.sqrt(2)
    line = along - 19 - 5 * np.sin(across * 0.07)
    crest = 1.0 + 1.5 * smooth(4, 22, np.abs(across + 4))
    z = z + crest * np.exp(-((line / np.where(line < 0, 9.5, 5.5)) ** 2)) * smooth(74, 52, np.abs(across))
    # Cratera degradada com rebordo.
    r = np.hypot(x - CRATER[0], y - CRATER[1]) / CRATER[2] * (1 + 0.10 * fbm(x, y, 9, 2, 51))
    z = z - 2.0 * np.clip(1 - r**2, 0, 1) ** 0.9 + 0.62 * np.exp(-(((r - 1.08) / 0.22) ** 2))
    z = z + dune(x, y, DUNE, 5.4, 26, 9.2, 19) + dune(x, y, (61, -58), 7.0, 26, 11.5, 22)
    z = z + dune(x, y, (-24, 58), 3.6, 20, 6.6, 17)
    sand = np.clip(0.18 + 1.1 * fbm(x, y, 34, 3, 71)
                   + smooth(0.25, 1.4, dune(x, y, DUNE, 5.4, 34, 13, 23))
                   + smooth(0.25, 1.4, dune(x, y, (61, -58), 7.0, 34, 15, 26))
                   + smooth(0.25, 1.2, dune(x, y, (-24, 58), 3.6, 28, 9, 21))
                   + 0.8 * np.clip(1 - r, 0, 1), 0, 1)
    pan = smooth(17, 8, np.hypot(x - START[0], y - START[1]))
    pan = np.maximum(pan, 0.8 * smooth(11, 5, np.hypot(x - GOAL[0], y - GOAL[1])))
    fine = smooth(92, 84, reach) * (1 - pan)
    ripple = np.sin(2 * np.pi * (x * 0.93 + y * 0.36 + 1.1 * fbm(x, y, 9, 2, 91)) / 2.1)
    z = z + fine * sand * 0.045 * ripple
    z = z + fine * (1 - sand) * 0.13 * fbm(x, y, 3.4, 3, 101)
    # Lajes meio enterradas: relevo que obriga a suspensão a articular.
    for i in range(150):
        a, q = i * 2.39996323, np.sqrt((i + 0.5) / 150)
        cx, cy = 24 + 40 * q * np.cos(a), 26 + 34 * q * np.sin(a)
        if i % 3 == 0:
            cx, cy = -40 + 24 * q * np.cos(a), -32 + 22 * q * np.sin(a)
        size = 0.55 + 0.75 * ((i * 37) % 101) / 100
        reach_i = size * 1.25
        cols = np.flatnonzero(np.abs(x[0] - cx) <= reach_i)
        rows = np.flatnonzero(np.abs(y[:, 0] - cy) <= reach_i)
        if not cols.size or not rows.size:
            continue
        box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
        px, py = x[box] - cx, y[box] - cy
        d = np.hypot(px * np.cos(a) + py * np.sin(a), 1.5 * (py * np.cos(a) - px * np.sin(a)))
        z[box] += (1 - pan[box]) * (0.07 + 0.13 * ((i * 53) % 97) / 96) * smooth(reach_i, size * 0.45, d)
    z = z * (1 - 0.75 * pan)
    # Exterior: dunas extensas e mesas estratificadas.
    away = smooth(88, 150, reach)
    z = z + away * (7 * fbm(x, y, 85, 4, 121) + 4)
    for k, (cx, cy, h, w) in enumerate([(150, 40, 17, 60), (185, -95, 24, 74), (-150, -120, 15, 66),
                                        (40, -190, 20, 80), (-60, 235, 18, 90)]):
        z = z + smooth(92, 135, reach) * dune(x, y, (cx, cy), h, w, w * 0.42, w * 1.1)
    for k, item in enumerate([((-205, 96), (62, 44), 58), ((-250, -10), (50, 60), 44), ((-96, 262), (70, 40), 52),
                              ((60, 292), (52, 36), 70), ((172, 236), (74, 46), 48), ((292, 120), (46, 70), 60),
                              ((262, -210), (70, 52), 46), ((-190, -250), (80, 52), 50), ((6, -300), (90, 40), 42),
                              ((-160, 170), (20, 16), 38), ((116, 168), (17, 14), 30)]):
        z = z + smooth(94, 130, reach) * mesa(x, y, *item, 200 + 10 * k)
    return z, sand


def stones(height):
    rows = []
    for i in range(400):
        a, q = i * 2.39996323 + 0.7, np.sqrt((i + 0.5) / 400)
        x, y = 90 * q * np.cos(a) * 1.2, 90 * q * np.sin(a) * 1.2
        if max(abs(x), abs(y)) > 86 or (i * 29) % 7 > 1:
            continue
        clear = min(np.hypot(x - START[0], y - START[1]), np.hypot(x - GOAL[0], y - GOAL[1]))
        radius = 0.55 + 1.55 * (((i * 61) % 103) / 102) ** 2.2
        if clear < 15 or np.hypot(x - CRATER[0], y - CRATER[1]) < 15 or np.hypot(x - DUNE[0], y - DUNE[1]) < 22:
            continue
        # Mantém livre um corredor largo entre a partida e o destino.
        t = np.clip(((x - START[0]) * 118 + (y - START[1]) * 110) / (118**2 + 110**2), 0, 1)
        if np.hypot(x - START[0] - 118 * t, y - START[1] - 110 * t) < 5 and radius > 1:
            continue
        rows.append((round(x * 1000), round(y * 1000), round(radius * 1000), round(radius * 1150),
                     int(np.degrees(a)) % 360, i % 5))
    return rows


def build():
    axis = (np.arange(N) - N // 2) * STEP / 1000
    height, sand = landscape(*np.meshgrid(axis, axis))
    outer = (np.arange(OUTER_N) - OUTER_N // 2) * OUTER_STEP / 1000
    far, _ = landscape(*np.meshgrid(outer, outer))
    rocks = stones(height)
    data = b"VVT1" + struct.pack("<5H", N, STEP, OUTER_N, OUTER_STEP, len(rocks))
    data += np.rint(height * 1000).astype("<i2").tobytes()
    data += np.rint(sand * 255).astype("u1").tobytes()
    data += np.rint(far * 100).astype("<i2").tobytes()
    data += b"".join(struct.pack("<2i4H", *r) for r in rocks)
    return data, height, sand, far, rocks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="compara com o ficheiro registado")
    parser.add_argument("--preview", type=Path)
    args = parser.parse_args()
    data, height, sand, far, rocks = build()
    if args.check:
        # Os senos dependem da plataforma: tolera uma unidade por amostra.
        saved = OUTPUT.read_bytes()
        same = len(saved) == len(data)
        if same:
            a, b = (np.frombuffer(d, "<i2", N * N, 14).astype(int) for d in (saved, data))
            same = np.abs(a - b).max() <= 1
        print("Terreno", "coincide" if same else "difere")
        return 0 if same else 1
    OUTPUT.write_bytes(data)
    gy, gx = np.gradient(height, STEP / 1000)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    print(hashlib.sha256(data).hexdigest(), len(data), "bytes", len(rocks), "pedras")
    print("altura", height.min().round(2), height.max().round(2), "exterior", far.min().round(1), far.max().round(1))
    print("declive p50/p95/p99/máx", np.percentile(slope, [50, 95, 99, 100]).round(1))
    if args.preview:
        from PIL import Image
        light = np.clip(0.5 + (gx * -0.7 + gy * 0.7) * 0.9, 0, 1)
        rgb = np.dstack([light * 255, light * (255 - sand * 90), light * (255 - sand * 170)]).astype("u1")
        for x, y, r, *_ in rocks:
            i, j, k = int((x / 1000 + 96) * 4), int((y / 1000 + 96) * 4), max(1, r // 250)
            rgb[j - k:j + k, i - k:i + k] = (40, 40, 200)
        Image.fromarray(rgb[::-1]).save(args.preview)
        Image.fromarray(np.clip((far[::-1] - far.min()) / (np.ptp(far)) * 255, 0, 255).astype("u1")).resize((768, 768)).save(
            args.preview.with_name("outer.png"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
