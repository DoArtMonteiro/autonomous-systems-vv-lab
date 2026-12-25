"""Respostas fixas para o ensaio de transporte do Horizonte M25. Sem motor, física ou gerador."""
import json
import sys
import time

FIELDS = {"mode", "steer", "throttle", "goal", "traction_loss"}
PHASES = {"manual": "driver", "assist": "driver", "auto": "cruise"}

print(json.dumps({"terrain": sys.argv[1]}), flush=True)
y = -58000
travel = 0
for tick in range(120):
    command = dict(mode="manual", steer=0, throttle=0, goal=[56000, 52000], traction_loss=False)
    if tick:
        line = sys.stdin.readline()
        if not line:
            break
        command = json.loads(line)
        assert set(command) == FIELDS
        assert all(type(v) is int for v in (command["steer"], command["throttle"], *command["goal"]))
        time.sleep(0.05)
    moving = (command["throttle"] > 0 or command["mode"] == "auto") and not command["traction_loss"]
    y += 100 * moving
    travel += 100 * moving
    frame = dict(tick=tick, x_mm=-62000, y_mm=y, yaw_mdeg=0, speed_mm_s=1000 * moving, drift_mm_s=0,
                 wheel_mm_s=1000 * moving, turn_mdeg_s=0, curve=command["steer"] * 357 // 1000, pivot=0, sway=[0, 0, 0],
                 travel_mm=[travel] * 6, slip=1000 * command["traction_loss"], grip=0, grade=0, cross=0, sand=0,
                 mode=command["mode"], phase=PHASES[command["mode"]], cause="failure" if command["traction_loss"] else "none",
                 attempts=0, goal=command["goal"], traction_loss=command["traction_loss"])
    print(json.dumps(frame, separators=(",", ":")), flush=True)
