"""Respostas fixas para o ensaio do Horizonte M28. Sem motor, física ou gerador.

Sem mais argumentos, responde com valores fixos para o ensaio de transporte. Com `missao`, segue os
destinos pedidos como o motor os avalia, por regras fixas: a leste de 40 m o destino é recusado
(nas rodas fica inalcançável) e a oeste de -70 m o local de pouso é deslocado. Com `lento`, no ar a
decisão chega alguns passos depois, como quando o motor planeia aos bocados.
"""
import json
import math
from pathlib import Path
import sys
import time

ROVER = {"mode", "steer", "throttle", "goal", "traction_loss"}
WHEELS = ROVER | {"right"}
FLIGHT = {"mode", "lean", "lift", "turn", "legs", "goal", "exact", "failure", "wind", "stop"}

# Barcos e andarilho do M31: altura do centro sobre a superfície.
M31 = {"roaz": 0.45, "garajau": 0.10, "caranguejo": 1.75}
setup = json.loads(sys.stdin.readline())
flying = "craft" in setup or "plane" in setup
rolling = "buggy" in setup
craft = setup.get("craft", setup.get("plane"))
assert set(setup) == {"world"} | ({"plane" if "plane" in setup else "craft", "scenario"} if flying else {"buggy"} if rolling else set())
print(json.dumps({"terrain": sys.argv[1]}), flush=True)
milli = lambda v: [round(x * 1000) for x in v]


def receive():
    line = sys.stdin.readline()
    if not line:
        sys.exit(0)
    command = json.loads(line)
    assert set(command) == (FLIGHT if flying else WHEELS if rolling else ROVER)
    time.sleep(0 if "missao" in sys.argv[2:] else 0.02)
    return command


def send(frame):
    print(json.dumps(frame, separators=(",", ":")), flush=True)


def extras(at, yaw, height):
    """Os campos que só a cena dos barcos ou a do andarilho lê."""
    if setup.get("buggy") == "caranguejo":
        s, c = math.sin(yaw), math.cos(yaw)
        rest = ((-2.15, 2.15), (2.15, 2.15), (-2.6, 0), (2.6, 0), (-2.15, -2.15), (2.15, -2.15))
        spots = [(at[0] + r * c + f * s, at[1] - r * s + f * c) for r, f in rest]
        return dict(feet=[milli((x, y, height(x, y))) for x, y in spots], ground=63)
    return dict(wind=[5000, 3000], trim=500) if setup.get("buggy") in M31 else {}


def fixed():
    y, travel, goal_before, verdict = -30000, 0, None, "none"
    for tick in range(200):
        command = receive() if tick else None
        mode = command["mode"] if command else "manual"
        goal = command["goal"] if command else [20000, 20000]
        if flying:
            if goal_before is not None and goal != goal_before:
                verdict = "accepted"
            goal_before = goal
            y += 50
            frame = dict(tick=tick, place=[0, y, 45000 - tick * 100], attitude=[1000000, 0, 0, 0], velocity=[0, 1000, -2000], spin=[0, 0, 0],
                         throttle=max(0, command["lift"]) if command else 0, gimbal=[0, 0], fuel=900, legs=1000 if command and command["legs"] else 0,
                         stroke=[0] * 4, feet=["air" if command and command["legs"] else "stowed"] * 4, height=60000, mode=mode, phase="pilot",
                         cause="none", goal=goal, site=goal, slope=0, margin=-1, touch=[0, 0], failure=bool(command and command["failure"]),
                         wind=[3000, 0] if command and command["wind"] else [0, 0], verdict=verdict, pending=verdict == "accepted", need=200, tilt=0)
        else:
            moving = bool(command) and (command["throttle"] > 0 or mode == "auto") and not command["traction_loss"]
            y += 100 * moving
            travel += 100 * moving
            lost = bool(command) and command["traction_loss"]
            frame = dict(tick=tick, x_mm=0, y_mm=y, yaw_mdeg=0, speed_mm_s=1000 * moving, drift_mm_s=0, wheel_mm_s=1000 * moving,
                         turn_mdeg_s=0, curve=command["steer"] * 357 // 1000 if command else 0, pivot=0, sway=[0, 0, 0], travel_mm=[travel] * 6,
                         slip=1000 * lost, grip=0, grade=0, cross=0, sand=0, mode=mode, phase="cruise" if mode == "auto" else "driver",
                         cause="failure" if lost else "none", attempts=0, goal=goal, traction_loss=lost)
            if rolling:
                frame = dict(tick=tick, place=[0, y, 1000], attitude=[1000000, 0, 0, 0], velocity=[0, 2000 * moving, 0], spin=[0, 0, 0],
                             speed=2000 * moving, curve=0, wheel=[2000 * moving] * 4, travel=[travel] * 4, stroke=[100] * 4, ground=15,
                             slip=1000 * lost, grip=0, grade=0, cross=0, sand=0, mode=mode,
                             phase="tipped" if command and command["right"] else frame["phase"], cause=frame["cause"], attempts=0,
                             goal=goal, traction_loss=lost) | extras((0, y / 1000), 0.0, lambda *_: 0.0)
            if tick % 40 == 0:
                # Uma rota longa, para confirmar respostas maiores do que uma leitura do canal.
                frame["route"] = [[i * 40, i * 40] for i in range(1200)]
        send(frame)


def flight(world, preview):
    if "plane" in setup:
        # O hidroavião parte do ancoradouro, pousa na superfície e aceita água como destino.
        preview.CRAFTS[craft] = (3.9, 2.6, 0.0, 1.9, 2.0, 0.32)
        world.meta["start"] = preview.points(world)["moor"]
        bottom = world.height
        world.height = lambda x, y: max(0.0, bottom(x, y))
        world.wet = lambda *_: False
    g = world.meta["gravity_mm_s2"] / 1000
    reach = preview.CRAFTS[craft][3] + preview.CRAFTS[craft][2]
    at = [v / 1000 for v in world.meta["start"][:2]]
    yaw, stand = 0.0, preview.Stand(world, craft, at)
    z = stand.pose(99, g)[0][2]
    state, site, goal = "landed", list(at), milli(at)
    if setup["scenario"] != "livre":
        goal = milli([world.meta["sites"][0]["x"] / 1000, world.meta["sites"][0]["y"] / 1000])
    verdict, pending, cruise, touch, exact, before, halted = "none", False, 0.0, [0, 0], None, None, False
    asked, late = None, 0
    for tick in range(900):
        command = receive() if tick else dict(mode="auto", goal=goal, exact=None)
        if tick and (command["goal"] != goal or command["exact"] != exact) and not (exact is None and command["goal"] == goal):
            goal = command["goal"]
            # Até decidir, o pedido vem pendente e sem veredicto.
            asked, late, verdict = goal, 3 if "lento" in sys.argv[2:] else 0, "none"
        if asked and not late:
            x, y = asked[0] / 1000, asked[1] / 1000
            asked = None
            if world.wet(x, y):
                verdict = "water"
            elif x > 40:
                verdict = "steep"
            else:
                verdict = "moved" if x < -70 else "accepted"
                target = [x + 2.5, y] if verdict == "moved" else [x, y]
                if state == "landed" and math.dist(at, target) <= 6:
                    site, pending = list(at), False
                else:
                    site, pending, halted = target, True, False
                    if state != "landed":
                        state = "ascent"
                        cruise = max(cruise, z)
        exact, late = command["exact"], max(0, late - 1)
        if tick and command["stop"]:
            halted, verdict, site, pending, asked = True, "none", list(at), state != "landed", None
        away = math.dist(at, site)
        speed = 0.0
        if pending and command["mode"] == "auto":
            if state == "landed":
                state, stand = "ascent", preview.Stand(world, craft, at, yaw)
                cruise = max(world.height(at[0] + (site[0] - at[0]) * i / 16, at[1] + (site[1] - at[1]) * i / 16) for i in range(17)) + 11 + reach
            if craft in preview.TURNS and away > 2:
                yaw = math.atan2(site[0] - at[0], site[1] - at[1])
            if state == "ascent":
                z = min(cruise, z + 1.1)
                state = "transit" if z >= cruise - 0.01 else state
            elif state == "transit":
                speed = min(1.5, away)
                if away > 0:
                    at = [a + (s - a) * speed / away for a, s in zip(at, site)]
                z = max(cruise, world.height(*at) + 9 + reach)
                if away <= 0.05:
                    state = "final"
            elif state == "final":
                floor = preview.Stand(world, craft, at, yaw).pose(99, g)[0][2]
                z = max(floor, z - max(0.25, min(1.2, (z - floor) * 0.18)))
                if z <= floor + 0.01:
                    state, pending, touch, cruise = "landed", False, [700, 100], 0.0
                    stand = preview.Stand(world, craft, at, yaw)
        down = state == "landed"
        if down:
            place, lean, strokes = preview.Stand(world, craft, at, yaw).pose(99, g)
            z = place[2]
        else:
            lean = (0.0, 0.0, 1.0)
            if state == "transit":
                lean = (math.sin(yaw) * 0.12, math.cos(yaw) * 0.12, 1.0)
            place, strokes = (at[0], at[1], z), [0.0] * 4
        pace = [(a - b) / 0.05 for a, b in zip(place, before)] if before else [0.0] * 3
        before = place
        frame = dict(tick=tick, place=milli(place), attitude=[round(v * 1e6) for v in preview.upright(yaw, lean)], velocity=milli(pace),
                  spin=[0, 0, 0], throttle=0 if down else 600, gimbal=[0, 0], fuel=900 if down else 700, legs=1000, stroke=milli(strokes),
                  feet=["ground" if down else "air"] * 4, height=0 if down else max(0, round((z - reach - world.height(*at)) * 1000)),
                  mode=command["mode"], phase="landed" if down else state, cause="none", goal=goal, site=milli(site),
                  slope=round(stand.slope * 1000), margin=round(stand.margin * 1000) if down else -1, touch=touch, failure=False,
                  wind=[0, 0], verdict=verdict, pending=pending or bool(asked), need=round(min(900, 2.0 * away * 1.0)) if pending else 0, halted=halted,
                  tilt=700 if craft == "garca" and state == "transit" else 0)
        # Como no motor, o campo só existe enquanto há um pedido por decidir.
        send(frame | ({"planning": True} if asked else {}))


def drive(world, preview):
    step = 0.5 if rolling else 0.3
    vehicle = setup.get("buggy")
    centre = M31.get(vehicle) or (preview.BUGGIES[vehicle][2] if rolling else 0.0)
    height, start = world.height, world.meta["start"]
    if vehicle in ("roaz", "garajau"):
        start = preview.points(world)["moor"]
        if world.meta.get("sea"):
            height = lambda x, y: 0.0
    at = [v / 1000 for v in start[:2]]
    end, goal, yaw, phase, short, fresh, travel = list(at), world.meta["goal"][:2], 0.0, "driver", False, False, 0.0
    for tick in range(900):
        command = receive() if tick else dict(mode="manual", goal=goal)
        if command["goal"] != goal:
            goal = command["goal"]
            x, y = goal[0] / 1000, goal[1] / 1000
            short = x > 40
            end = [x, y]
            if short:
                gap = max(10.0, math.dist(at, end))
                end = [e - (e - a) * 10 / gap for a, e in zip(at, end)]
            phase, fresh = "cruise", True
        speed = 0.0
        away = math.dist(at, end)
        if command["mode"] != "auto":
            phase = "driver"
        elif away > 0.3:
            phase, speed = "cruise", min(step, away)
            yaw = math.atan2(end[0] - at[0], end[1] - at[1])
            at = [a + (e - a) * speed / away for a, e in zip(at, end)]
            travel += speed
        elif not fresh or phase == "driver":
            phase = "arrived"
        pace = speed / (0.05 if rolling else 0.1)
        if rolling:
            place = [at[0], at[1], height(*at) + centre]
            frame = dict(tick=tick, place=milli(place), attitude=[round(v * 1e6) for v in preview.upright(yaw, (0, 0, 1))],
                         velocity=milli([pace * math.sin(yaw), pace * math.cos(yaw), 0]), spin=[0, 0, 0], speed=round(pace * 1000), curve=0,
                         wheel=[round(pace * 1000)] * 4, travel=[round(travel * 1000)] * 4, stroke=[150] * 4, ground=15, slip=0, grip=0,
                         grade=0, cross=0, sand=0, mode=command["mode"], phase=phase, cause="none", attempts=0, goal=goal,
                         traction_loss=False) | extras(at, yaw, height)
        else:
            frame = dict(tick=tick, x_mm=round(at[0] * 1000), y_mm=round(at[1] * 1000), yaw_mdeg=round(math.degrees(yaw) * 1000) % 360000,
                         speed_mm_s=round(pace * 1000), drift_mm_s=0, wheel_mm_s=round(min(pace, 3.9) * 1000), turn_mdeg_s=0, curve=0,
                         pivot=0, sway=[0, 0, 0], travel_mm=[round(travel * 1000)] * 6, slip=0, grip=0, grade=0, cross=0, sand=0,
                         mode=command["mode"], phase=phase, cause="none", attempts=0, goal=goal, traction_loss=False)
        if fresh:
            frame["route"] = [milli(at), milli(end)]
            fresh = False
        if short:
            frame["unreachable"] = True
        send(frame)


if "missao" in sys.argv[2:]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import preview
    (flight if flying else drive)(preview.World(setup["world"]), preview)
else:
    fixed()
