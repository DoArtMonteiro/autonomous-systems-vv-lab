"""Escreve uma demonstração sintética para o leitor do Horizonte M25.

Não usa o motor nem reproduz a sua dinâmica. Um ponto cinemático segue uma lista de
pontos sobre o terreno comum, com fases e falha fixadas neste guião. Serve para mostrar
a suspensão, a cena e a reprodução sem uma sessão autorizada.
"""
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

TERRAIN = Path(__file__).resolve().parents[3] / "desktop/cinematic/terrain/travessia25.bin"
OUTPUT = Path("D:/Dev/BuildCache/vv-play/m25/preview.jsonl")
WHEELS = [(-1.1, 1.0947), (1.1, 1.0947), (-1.1, -0.09), (1.1, -0.09), (-1.1, -1.1647), (1.1, -1.1647)]
ROUTE = [(-62, -58), (-52, -46), (-44, -36), (-35, -31), (-29, -22), (-22, -10), (-10, 2), (4, 10), (14, 19), (24, 27), (31, 34), (40, 42)]
DATA = TERRAIN.read_bytes()
SIZE, STEP = struct.unpack_from("<2H", DATA, 4)


def height(x, y):
    u, v = (x * 1000 + 96000) / STEP, (y * 1000 + 96000) / STEP
    i, j = int(u), int(v)
    f, g = u - i, v - j
    a, b = struct.unpack_from("<2h", DATA, 14 + 2 * (j * SIZE + i))
    c, d = struct.unpack_from("<2h", DATA, 14 + 2 * ((j + 1) * SIZE + i))
    return (a + (b - a) * f + (c - a) * g if f + g <= 1 else d + (c - d) * (1 - f) + (b - d) * (1 - g)) / 1000


def sand(x, y):
    i, j = round((x * 1000 + 96000) / STEP), round((y * 1000 + 96000) / STEP)
    return DATA[14 + SIZE * SIZE * 2 + j * SIZE + i] / 255


def build():
    head = dict(schema="vv-recreational.v2", profile="sem-perfil", session="preview",
                scenario="Travessia do Sal 1:1", engine="nenhum, guião cinemático", synthetic=True,
                terrain=hashlib.sha256(DATA).hexdigest(), scientific=False)
    lines = [json.dumps(head, ensure_ascii=False)]
    x, y = ROUTE[0]
    yaw, speed, wheel, curve, travel = math.radians(40), 0.0, 0.0, 0.0, [0.0] * 6
    index, tick = 1, 0
    while tick <= 900:
        # Guião: arranque manual, passagem a autónomo, falha entre os passos 330 e 400.
        failed = 330 <= tick < 400
        mode = "manual" if tick < 110 else "assist" if tick < 150 else "auto"
        phase = "driver" if tick < 130 else "cruise"
        if 345 <= tick < 372:
            phase = "hold"
        elif 372 <= tick < 402:
            phase = "back"
        elif 402 <= tick < 425:
            phase = "resume"
        goal = (40.0, 42.0) if tick >= 230 else (56.0, 52.0)
        arrived = index == len(ROUTE) - 1 and math.dist((x, y), ROUTE[-1]) < 1.0
        if arrived:
            phase = "arrived"
        s, c = math.sin(yaw), math.cos(yaw)
        spots = [(x + r * c + f * s, y - r * s + f * c) for r, f in WHEELS]
        levels = [height(*p) for p in spots]
        soil = sum(sand(*p) for p in spots) / 6
        grade = (levels[0] + levels[1] - levels[4] - levels[5]) / 2 / 2.2594
        cross = (levels[1] + levels[3] + levels[5] - levels[0] - levels[2] - levels[4]) / 3 / 2.2
        slip = min(1.0, max(0.0, abs(wheel - speed) / max(abs(wheel), 0.1))) if failed else 0.0
        turn = speed * curve
        frame = dict(tick=tick, x_mm=round(x * 1000), y_mm=round(y * 1000), yaw_mdeg=round(math.degrees(yaw) * 1000) % 360000,
                     speed_mm_s=round(speed * 1000), drift_mm_s=0, wheel_mm_s=round(wheel * 1000),
                     turn_mdeg_s=round(math.degrees(turn) * 1000), curve=round(curve * 1000), pivot=0,
                     sway=[0, round(-speed * turn * 900), 0], travel_mm=[round(t * 1000) for t in travel],
                     slip=round(slip * 1000), grip=1000 if failed else min(1000, round(1000 * abs(grade) / 0.6)),
                     grade=round(grade * 1000), cross=round(cross * 1000), sand=round(soil * 1000), mode=mode, phase=phase,
                     cause="failure" if failed else "none", attempts=1 if 372 <= tick < 425 else 0,
                     goal=[round(v * 1000) for v in goal], traction_loss=failed)
        lines.append(json.dumps(dict(frame=frame, command=None, ms=0.0, dusk=tick < 520), separators=(",", ":")))
        tick += 1
        target = ROUTE[index]
        if math.dist((x, y), target) < 4.5 and index < len(ROUTE) - 1:
            index += 1
            target = ROUTE[index]
        error = (math.atan2(target[0] - x, target[1] - y) - yaw + math.pi) % math.tau - math.pi
        curve += max(-0.03, min(0.03, max(-0.3, min(0.3, 0.55 * error)) - curve))
        wanted = 0.0 if arrived or phase == "hold" else -0.9 if phase == "back" else 2.1 / (1 + 3 * abs(grade) + abs(error))
        wheel += max(-0.12, min(0.1, wanted - wheel))
        speed = speed + max(-0.09, min(0.09, -speed)) if failed else speed + max(-0.18, min(0.11, wheel - speed))
        ahead = speed * 0.1 / math.sqrt(1 + grade**2 + cross**2)
        middle = yaw + ahead * curve / 2
        x, y, yaw = x + ahead * math.sin(middle), y + ahead * math.cos(middle), yaw + ahead * curve
        for i, (r, f) in enumerate(WHEELS):
            travel[i] += wheel * 0.1 * math.hypot(1 - curve * r, curve * (f + 0.09))
    body = "\n".join(lines) + "\n"
    footer = dict(end=tick - 1, sha256=hashlib.sha256(body.encode()).hexdigest())
    return body + json.dumps(footer) + "\n"


if __name__ == "__main__":
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT
    output.write_text(build(), encoding="utf8", newline="\n")
    print(output, output.stat().st_size, "bytes")
