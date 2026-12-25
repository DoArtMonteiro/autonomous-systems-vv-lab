"""Respostas fixas para testar o transporte, sem motor nem gerador."""
import json
import sys
import time

for tick in range(90):
    if tick:
        line = sys.stdin.readline()
        if not line:
            break
        command = json.loads(line)
        assert set(command) == {"dx", "dy", "mode", "goal_x", "goal_y", "traction_loss"}
        assert all(type(command[k]) is int for k in ("dx", "dy", "goal_x", "goal_y"))
        time.sleep(0.1)
    print(json.dumps(dict(tick=tick, x=1000, y=1000, goal_x=8000, goal_y=8000,
                          mode="manual", distance_mm=0, requested_heading=None,
                          traction_loss=False)), flush=True)
