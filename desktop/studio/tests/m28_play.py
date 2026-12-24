r"""The Play page (M28): the playable simulation inside the development Studio.

`browser` drives the interface in headless Chromium against a mocked shell at three window sizes and
both themes, and takes screenshots. `native` starts the development Studio through `studio_launch`
with a stub launcher in a scratch folder and proves the real bridge: the token and the redirected
folders, the state, an image, the exact argument list and environment of the child, one session at a
time, that without the launcher variables nothing of Play appears, and that an installed module (with
the official embeddable Python and the stub as its launcher) is verified, run and removed. Neither
starts the simulator, and neither reads or writes an authorisation.

    python -B desktop/studio/tests/m28_play.py browser
    python -B desktop/studio/tests/m28_play.py native --exe PATH\vv-studio.exe
"""
import argparse
import json
import mimetypes
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
import urllib.request
import zipfile

from playwright.sync_api import expect, sync_playwright

import studio_launch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts/cinematic"))
import package_horizon
UI = HERE.parent / "ui"
CINEMATIC = HERE.parents[1] / "cinematic"
CACHE = Path("D:/Dev/BuildCache/vv-play/m29")
# The verified download that scripts/cinematic/package_horizon.py packages.
EMBED = CACHE / "dl-python/python-3.14.11-embeddable-amd64.zip"
OUT = CACHE / "studio"
EXE = OUT.parent / "studio-target/debug/vv-studio.exe"
ORIGIN = "https://studio-fixture.test"
CATALOGUE = json.loads((CINEMATIC / "catalogue28.json").read_text("utf-8"))
APPROVE = "desktop\\AprovarHorizonte28.cmd"

# A stand-in for desktop/horizonte28.py that follows its contract and records how it was called.
STUB = r'''
import json, os, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
# Inside a module nothing may be written beside the launcher: the Studio would then refuse the module.
if (here.parent / "vv-horizon-module.json").is_file():
    here = here.parents[3] / "horizon"
argv = sys.argv[1:]
seen = {k.upper(): v for k, v in os.environ.items()
        if k.upper() in ("APPDATA", "LOCALAPPDATA") or k.upper().startswith(("VVLAB_", "VV28_", "WEBVIEW2_", "PYTHON"))}
with (here / "calls.jsonl").open("a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": argv, "env": seen, "bytecode": not sys.flags.dont_write_bytecode, "program": sys.executable,
                        "isolated": bool(sys.flags.isolated), "utf8": bool(sys.flags.utf8_mode)}) + "\n")
store = here / "state.json"
if argv[0] == "state":
    print(store.read_text("utf-8"))
elif argv[0] == "graphics":
    data = json.loads(store.read_text("utf-8"))
    data["graphics"] = {"preset": argv[2]}
    store.write_text(json.dumps(data), "utf-8")
else:
    started = time.time()
    while not (here / "release").exists():
        if time.time() - started > 60:
            sys.exit("the test did not release the session")
        time.sleep(0.05)
    (here / "release").unlink()
    if (here / "fail").exists():
        (here / "fail").unlink()
        print("trace line\nPerfil sem aprovação", file=sys.stderr)
        sys.exit(2)
    if argv[0] != "replay":
        data = json.loads(store.read_text("utf-8"))
        data["recordings"].insert(0, {"id": "2026-12-23T18-00-00-lua-lm-0000000%d.jsonl" % len(data["recordings"]),
            "started": "2026-12-23T18:00:00", "vehicle": "lm", "world": "lua", "scenario": "descent", "seconds": 95.0, "complete": True, "outcome": "landed"})
        store.write_text(json.dumps(data), "utf-8")
'''

RECORDINGS = [
    {"id": "2026-12-23T16-42-44-sal-rover-1a2b3c4d.jsonl", "started": "2026-12-23T16-42-44", "vehicle": "rover", "world": "sal",
     "scenario": "traverse", "seconds": 312.0, "complete": True, "outcome": "Arrived"},
    {"id": "2026-12-22T21-05-10-lua-lm-5e6f7a8b.jsonl", "started": "2026-12-22T21:05:10", "vehicle": "lm", "world": "lua",
     "scenario": "slope", "seconds": 71.4, "complete": True, "outcome": "tipped"},
    {"id": "m26/2026-12-18T10-00-00.jsonl", "started": "2026-12-18T10:00:00", "vehicle": "saltador", "world": "vulcao",
     "scenario": "salto", "seconds": 44.0, "complete": False, "outcome": "lost"},
    {"id": "m25/2026-12-01T09-00-00.jsonl", "started": "", "vehicle": None, "world": "sal", "scenario": None, "seconds": None,
     "complete": False, "outcome": None},
]


def byname(vehicle):
    return next(v for v in CATALOGUE["vehicles"] if v["id"] == vehicle)


def state(**over):
    base = {"schema": "vv-horizon-state.v1", "catalogue": CATALOGUE, "authorised": True, "authorisation": "Approved until 20 January 2027.",
            "approve_command": APPROVE, "last": {"vehicle": "lrv", "world": "colinas", "scenario": "summit", "mode": "assist"},
            "graphics": {"preset": "equilibrado"}, "recordings": RECORDINGS}
    return json.loads(json.dumps(base | over))


# ----------------------------------------------------------------------------- placeholder previews

SHAPES = {
    "hovercraft": '<path d="M340 470 L900 470 L960 540 L300 540 Z"/><rect x="300" y="540" width="660" height="60" rx="30"/>',
    "rovers": '<rect x="420" y="430" width="440" height="110" rx="12"/><rect x="600" y="300" width="26" height="140"/><rect x="560" y="260" width="110" height="60"/>'
              '<circle cx="440" cy="590" r="62"/><circle cx="640" cy="590" r="62"/><circle cx="840" cy="590" r="62"/>',
    "buggies": '<path d="M360 520 L520 380 L760 380 L900 500 L900 545 L360 560 Z"/><circle cx="430" cy="585" r="80"/><circle cx="850" cy="585" r="80"/>',
    "landers": '<rect x="520" y="260" width="240" height="200" rx="18"/><rect x="480" y="440" width="320" height="90"/>'
               '<path d="M500 520 L390 660 M780 520 L890 660 M590 530 L560 660 M690 530 L720 660" stroke-width="20" fill="none"/>',
    "rockets": '<rect x="590" y="110" width="100" height="470" rx="40"/><path d="M595 520 L500 660 M685 520 L780 660" stroke-width="20" fill="none"/>',
    "rotorcraft": '<rect x="560" y="400" width="160" height="110" rx="20"/><rect x="350" y="300" width="580" height="16"/><rect x="380" y="350" width="520" height="16"/>'
                  '<path d="M640 300 V400 M580 500 L520 640 M700 500 L760 640" stroke-width="16" fill="none"/>',
    "winged": '<path d="M300 420 L620 380 L980 420 L980 440 L300 440 Z"/><rect x="560" y="360" width="140" height="150" rx="60"/><rect x="290" y="330" width="30" height="110"/><rect x="960" y="330" width="30" height="110"/>',
    "airships": '<ellipse cx="640" cy="340" rx="330" ry="110"/><rect x="560" y="450" width="160" height="60" rx="16"/>',
}


def placeholders(browser, folder):
    """Stand-ins for the previews the lead renders later: vehicle silhouettes, and the M28 menu
    pictures for the worlds that have one. `octo` and two worlds stay without, on purpose."""
    folder.mkdir(parents=True, exist_ok=True)
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    for n, v in enumerate(CATALOGUE["vehicles"]):
        target = folder / f"vehicle-{v['id']}.jpg"
        if v["id"] == "octo":
            target.unlink(missing_ok=True)
            continue
        hue = (18, 28, 210, 250, 200, 32, 14, 24, 40)[n % 9]
        page.set_content(f'<body style="margin:0"><svg width="1280" height="800" viewBox="0 0 1280 800">'
                         f'<rect width="1280" height="800" fill="hsl({hue},30%,28%)"/><rect y="600" width="1280" height="200" fill="hsl({hue},28%,44%)"/>'
                         f'<path d="M0 600 L260 500 L520 600 L900 470 L1280 600 Z" fill="hsl({hue},26%,36%)"/>'
                         f'<g fill="#e7e2d8" stroke="#e7e2d8">{SHAPES[v["category"]]}</g>'
                         f'<text x="40" y="70" font="28px sans-serif" fill="#ffffff80">placeholder: {v["id"]}</text></svg></body>')
        page.screenshot(path=str(target), type="jpeg", quality=80)
    page.close()
    for w in CATALOGUE["worlds"]:
        source = CINEMATIC / f"assets/m28/menu-{w['id']}.jpg"
        if source.is_file():
            shutil.copyfile(source, folder / f"world-{w['id']}.jpg")


# ----------------------------------------------------------------------------- browser

BRIDGE = """
(() => {
  const opt = __OPTIONS__;
  const fail = (message, kind = 'io') => Promise.reject({ kind, message });
  window.__calls = [];
  window.__opt = opt;
  // The real hosts refuse to validate a request while execution is suspended.
  const refused = () => fail('O pedido sobrepõe-se a posições protegidas ou já expostas.', 'protected');
  let session = null;
  window.__running = () => !!session;
  window.__end = (message) => {
    const s = session; session = null;
    if (message) { s.reject({ kind: 'host', message }); return; }
    if (s.action !== 'replay') opt.state.recordings.unshift({ id: 'new-' + window.__calls.length + '.jsonl', started: '2026-12-23T18:00:00', vehicle: s.choice.vehicle, world: s.choice.world, scenario: s.choice.scenario, seconds: 95, complete: true, outcome: 'landed' });
    s.resolve(null);
  };
  const hold = (action, choice) => session ? fail('a session is already running', 'invalid') : new Promise((resolve, reject) => { session = { action, choice, resolve, reject }; });
  const commands = {
    get_prefs: () => ({}), set_prefs: () => null, log_ui_error: (a) => { window.__calls.push(['ui-error', a.message]); },
    app_info: () => ({ version: '0.0.0', contract: 'vv-domain 1.0', library: 'x', ready: opt.domains, start: null, start_error: opt.domains ? null : 'no domain host', execution: opt.execution || { allowed: false, reason: 'execution suspended' } }),
    list_domains: () => opt.catalogs || ({ domains: [{ manifest: { id: 'fixture', name: 'Fixture', version: '0', contract: { major: 1, minor: 0 } }, catalog: { vehicles: [], demos: [], scenarios: [], controllers: [] }, error: null }], rejected: [] }),
    list_environments: () => ({ environments: [], rejected: [] }),
    cinematic_status: () => ({ installed: false }),
    horizon_module_status: () => ({ installed: false, verified: false, version: null, reason: null, disk_bytes: 0 }),
    validate: ({ request }) => (opt.execution && opt.execution.allowed ? request : refused()), save_scenario: refused,
    record: ({ runId }) => (opt.records && opt.records[runId]) || fail('run ' + runId + ' is not in the library', 'not_found'),
    list_runs: () => opt.runs || [], list_scenarios: () => [], list_comparisons: () => [], list_claims: () => [], list_investigations: () => [], list_evidence: () => [],
    horizon_running: () => { if (opt.available === null) return fail('unknown command'); return { available: opt.available, running: !!session, action: session && session.action }; },
    horizon_state: async () => {
      window.__reads = (window.__reads || 0) + 1;
      if (window.__slow) await new Promise((r) => setTimeout(r, window.__slow));
      return opt.available ? (opt.stateError ? fail(opt.stateError, 'host') : structuredClone(opt.state)) : fail('unavailable', 'not_found');
    },
    horizon_image: async ({ kind, id }) => { const r = await fetch(`/__preview/${kind}-${id}`); if (!r.ok) throw { kind: 'not_found', message: 'no preview' }; return r.arrayBuffer(); },
    horizon_start: ({ action, choice }) => { window.__calls.push(['start', action, choice]); return hold(action, choice); },
    horizon_replay: ({ id }) => { window.__calls.push(['replay', id]); return hold('replay', {}); },
    horizon_graphics: ({ preset }) => { window.__calls.push(['graphics', preset]); return null; },
  };
  window.__TAURI__ = { core: { invoke: async (name, args) => { if (!commands[name]) return fail('unknown command ' + name); return commands[name](args || {}); } } };
})();
"""


def open_page(browser, previews, size, scheme="dark", view="play", **options):
    """The Studio opens on Home; `view` is the page a test starts on, reached through the navigation."""
    opts = {"available": True, "domains": False, "state": state(), "stateError": None} | options
    context = browser.new_context(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme, service_workers="block")

    def serve(route):
        path = urlsplit(route.request.url).path.lstrip("/") or "index.html"
        if path.startswith("__preview/"):
            file = previews / (path.split("/")[-1] + ".jpg")
        else:
            file = (UI / path).resolve()
            if not file.is_relative_to(UI.resolve()):
                return route.fulfill(status=404)
        if not file.is_file():
            return route.fulfill(status=404)
        kind = "text/javascript" if file.suffix == ".js" else mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        route.fulfill(status=200, body=file.read_bytes(), content_type=kind)

    context.route(ORIGIN + "/**", serve)
    context.add_init_script(BRIDGE.replace("__OPTIONS__", json.dumps(opts)))
    page = context.new_page()
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(ORIGIN + "/index.html", timeout=30000)
    if view:
        page.locator(f".nav-btn[data-view={view}]").click()
    return context, page, errors


def radio(page, group, value):
    return page.locator(f'#view-play [role="radiogroup"][aria-label="{group}"] [data-value="{value}"]')


def settle(page):
    page.wait_for_function("!document.querySelector('#view-play .pic[data-state=loading]')", polling=100)
    page.wait_for_timeout(450)


LAYOUT = """() => {
  const q = (s) => document.querySelector(s);
  const box = (s) => q(s) && q(s).getBoundingClientRect();
  const shown = (s) => { const r = box(s); return !!r && r.width > 0 && r.bottom <= innerHeight + 1 && r.right <= innerWidth + 1 && r.top >= 0; };
  const navEnd = Math.max(...[...document.querySelectorAll('.appbar button')].filter((b) => b.offsetParent).map((b) => b.getBoundingClientRect().right));
  const nav = q('.nav');
  return {
    page: document.documentElement.scrollWidth - innerWidth,
    bar: navEnd - innerWidth,
    navClipped: nav.scrollWidth - nav.clientWidth,
    primary: shown('.play-btn-main'), launch: shown('.play-launch'),
    scenario: box('[aria-label="Scenario"]').bottom, control: box('[aria-label="Control"]').bottom, launchTop: box('.play-launch').top,
    main: q('.play-main').scrollWidth - q('.play-main').clientWidth,
  };
}"""


def fits(page, label, all_choices=True):
    got = page.evaluate(LAYOUT)
    assert got["page"] <= 0 and got["bar"] <= 1 and got["navClipped"] <= 0 and got["main"] <= 0, (label, got)
    assert got["primary"] and got["launch"], (label, got)
    if all_choices:
        assert got["scenario"] <= got["launchTop"] and got["control"] <= got["launchTop"], (label, "choices below the fold", got)


def browser_tests(out):
    out.mkdir(parents=True, exist_ok=True)
    previews = out / "placeholders"
    passed = []

    def ok(name):
        passed.append(name)
        print("ok", len(passed), name)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        placeholders(browser, previews)

        context, page, errors = open_page(browser, previews, (1440, 900))
        expect(page.locator("#view-play .play")).to_be_visible()
        expect(page.locator("#startup")).to_be_hidden()
        expect(page.locator(".nav-btn[data-view=play]")).to_have_attribute("aria-current", "page")
        assert page.locator(".nav-btn:not([hidden])").nth(1).inner_text() == "Play"
        ok("Play opens with no domain host, second in the navigation")

        assert page.locator(".veh").count() == len(CATALOGUE["vehicles"]) == 15
        assert page.locator(".play-cat h3").all_inner_texts() == [c["name"] for c in CATALOGUE["categories"]]
        assert page.locator(".world").count() == len(CATALOGUE["worlds"]) == 11
        expect(radio(page, "Vehicle", "lrv")).to_have_attribute("aria-checked", "true")
        expect(radio(page, "World", "colinas")).to_have_attribute("aria-checked", "true")
        expect(radio(page, "Scenario", "summit")).to_have_attribute("aria-checked", "true")
        assert [radio(page, "Vehicle", v).locator(".origin").inner_text() for v in ("rover", "lrv", "dune")] == ["Real", "Inspired", "Fictional"]
        about = page.locator("#play-about")
        for text in ("Inspired by a real vehicle", "Each wheel has its own spring", "not scientific evidence", "Original model. Dimensions"):
            expect(about).to_contain_text(text)
        ok("catalogue grouped by category, last choice restored, origin, behaviour, notice and credit shown")

        settle(page)
        page.screenshot(path=str(out / "play-1440x900-dark.png"))
        fits(page, "1440x900")
        ok("1440x900: no overflow, choices and primary action visible")

        expect(radio(page, "Scenario", "descent")).to_have_count(0)
        expect(page.locator('#view-play [aria-label="Scenario"] [role=radio]')).to_have_count(5)
        expect(page.locator("#view-play .play-setup .play-sec").nth(2)).to_contain_text("You drive; it slows for slopes")
        page.evaluate("window.__live = document.querySelector('#view-play [role=status].play-live')")
        radio(page, "Vehicle", "lm").click()
        assert page.evaluate("window.__live.isConnected && window.__live === document.querySelector('#view-play .play-live') && window.__live.textContent.includes('Switched')")
        expect(page.locator('#view-play [aria-label="Scenario"] [role=radio]')).to_have_count(6)
        expect(radio(page, "Scenario", "free")).to_have_attribute("aria-checked", "true")
        expect(radio(page, "World", "colinas")).to_have_attribute("aria-checked", "true")
        expect(page.locator(".play-msg.is-notice")).to_contain_text("Switched to Fly anywhere")
        expect(page.locator("#view-play .play-setup .play-sec").nth(2)).to_contain_text("You command speed")
        radio(page, "Vehicle", "lrv").click()
        expect(radio(page, "Scenario", "summit")).to_have_attribute("aria-checked", "true")
        ok("scenarios and control text follow the vehicle; the world is kept, the fallback is announced and not remembered")

        radio(page, "World", "lua").click()
        radio(page, "Vehicle", "ingenuity").click()
        expect(radio(page, "World", "lua")).to_have_attribute("aria-disabled", "true")
        expect(radio(page, "World", "lua").locator(".world-why")).to_contain_text("There is no air here")
        expect(radio(page, "World", "sal")).to_have_attribute("aria-checked", "true")
        expect(page.locator(".play-msg.is-notice")).to_contain_text("Sea of Serenity is not available for Ingenuity")
        radio(page, "World", "lua").click(force=True)
        expect(radio(page, "World", "sal")).to_have_attribute("aria-checked", "true")
        radio(page, "Vehicle", "octo").click()
        assert page.locator(".world[aria-disabled=true]").count() == len(byname("octo")["unavailable"])
        expect(radio(page, "World", "tita")).to_have_attribute("aria-checked", "true")
        settle(page)
        expect(page.locator(".hero-pic")).to_have_attribute("data-state", "none")
        page.screenshot(path=str(out / "play-1440x900-unavailable-nopreview.png"))
        radio(page, "Vehicle", "rover").click()
        expect(radio(page, "World", "lua")).to_have_attribute("aria-checked", "true")
        ok("unavailable worlds stay, muted, with the reason; the wanted world returns when it is valid again")

        radio(page, "Vehicle", "rover").focus()
        page.keyboard.press("ArrowDown")
        expect(radio(page, "Vehicle", "lrv")).to_be_focused()
        expect(radio(page, "Vehicle", "lrv")).to_have_attribute("aria-checked", "true")
        page.keyboard.press("Tab")
        focused = page.evaluate("document.activeElement.closest('[role=radiogroup]')?.getAttribute('aria-label')")
        assert focused != "Vehicle", focused
        radio(page, "Vehicle", "ingenuity").click()
        radio(page, "World", "desfiladeiro").click()
        radio(page, "World", "desfiladeiro").focus()
        page.keyboard.press("ArrowRight")
        expect(radio(page, "World", "tita")).to_be_focused()  # the Moon is skipped: no air
        page.keyboard.press("ArrowRight")
        expect(radio(page, "World", "vulcao")).to_have_attribute("aria-checked", "true")
        radio(page, "Control", "assist").focus()
        page.keyboard.press("ArrowRight")
        expect(radio(page, "Control", "auto")).to_have_attribute("aria-checked", "true")
        assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"
        ok("keyboard: arrows choose, one tab stop per group, unavailable worlds skipped, focus visible")

        radio(page, "Vehicle", "lm").click()
        radio(page, "World", "lua").click()
        page.locator("[data-act=graphics]").select_option("qualidade")
        page.locator("[data-act=play]").click()
        expect(page.locator(".play-msg.is-running")).to_contain_text("Apollo Lunar Module on Sea of Serenity")
        for act in ("play", "demo", "graphics"):
            expect(page.locator(f"[data-act={act}]")).to_be_disabled()
        settle(page)
        page.screenshot(path=str(out / "play-1440x900-running.png"))
        page.evaluate("window.__end()")
        expect(page.locator(".play-msg.is-new")).to_contain_text("A new recording was saved")
        expect(page.locator("[data-act=play]")).to_be_enabled()
        calls = page.evaluate("window.__calls")
        assert calls == [["graphics", "qualidade"], ["start", "play", {"vehicle": "lm", "world": "lua", "scenario": "free", "mode": "auto"}]], calls
        ok("start passes the choice, shows a running state and reports the new recording on return")

        page.locator("[data-act=new]").click()
        dialog = page.get_by_role("dialog", name="Recordings")
        expect(dialog.locator(".rec")).to_have_count(5)
        expect(dialog.locator(".rec").first).to_contain_text("New")
        expect(dialog.locator(".rec").first).to_contain_text("1:35")
        expect(dialog.locator(".rec").nth(1)).to_contain_text("23 Dec, 16:42")  # the launcher writes the time with hyphens
        expect(dialog.locator(".rec").nth(3)).to_contain_text("M26 recording")
        expect(dialog.locator(".rec").nth(3)).to_contain_text("salto")
        expect(dialog.locator(".rec").nth(4)).to_contain_text("Unknown")
        settle(page)
        page.screenshot(path=str(out / "play-1440x900-recordings.png"))
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        page.locator("[data-act=recordings]").click()
        dialog.locator(".rec").nth(1).get_by_role("button", name="Replay").click()
        expect(dialog).to_have_count(0)
        expect(page.locator(".play-msg.is-running")).to_contain_text("Replaying")
        assert page.evaluate("window.__calls.at(-1)") == ["replay", RECORDINGS[0]["id"]]
        page.evaluate("window.__end('the simulator ended with code 3')")
        expect(page.locator(".play-msg.is-error")).to_contain_text("code 3")
        page.locator("[data-act=recordings]").click()
        dialog.locator(".rec").nth(2).get_by_role("button", name="Use the setup").click()
        expect(dialog).to_have_count(0)
        for group, value in (("Vehicle", "lm"), ("World", "lua"), ("Scenario", "slope")):
            expect(radio(page, group, value)).to_have_attribute("aria-checked", "true")
        assert page.evaluate("window.__calls.at(-1)[0]") == "replay", "a setup must not start anything"
        ok("recordings list, new one marked, older ones tolerated, replay by id, launcher error shown")

        for f in CATALOGUE["featured"]:
            page.locator(f'[data-pick="{f["id"]}"]').click()
            for group, field in (("Vehicle", "vehicle"), ("World", "world"), ("Scenario", "scenario"), ("Control", "mode")):
                expect(radio(page, group, f[field])).to_have_attribute("aria-checked", "true")
            expect(page.locator('.pick[aria-pressed="true"]')).to_have_count(1)
        assert page.evaluate("window.__calls.at(-1)[0]") == "replay"
        ok("ready-made sessions choose a whole valid setup and start nothing")

        page.keyboard.press("Control+Enter")
        expect(page.locator(".play-msg.is-running")).to_be_visible()
        assert page.evaluate("window.__calls.at(-1)[1]") == "play"
        page.evaluate("window.__end()")
        page.keyboard.press("3")
        expect(page.locator("#startup")).to_be_visible()
        expect(page.locator("#startup-text")).to_contain_text("could not start")
        page.locator(".nav-btn[data-view=play]").click()
        expect(page.locator("#startup")).to_be_hidden()
        expect(page.locator(".play")).to_be_visible()
        ok("Ctrl+Enter starts; the platform failure covers only the workspaces that need it")
        assert not errors and not [c for c in page.evaluate("window.__calls") if c[0] == "ui-error"], (errors, page.evaluate("window.__calls"))
        context.close()

        for size, scheme in (((1024, 640), "dark"), ((1024, 640), "light"), ((1920, 1080), "dark"), ((1920, 1080), "light"), ((1440, 900), "light")):
            context, page, errors = open_page(browser, previews, size, scheme)
            expect(page.locator("#view-play .play")).to_be_visible()
            settle(page)
            tag = f"{size[0]}x{size[1]}-{scheme}"
            page.screenshot(path=str(out / f"play-{tag}.png"))
            fits(page, tag)
            radio(page, "Vehicle", "octo").click()
            settle(page)
            fits(page, tag + " fallback")
            page.screenshot(path=str(out / f"play-{tag}-octo.png"))
            clipped = page.evaluate("[...document.querySelectorAll('.world.is-off .world-why')].filter((e) => { const caption = e.closest('.world').querySelector('.world-caption').getBoundingClientRect(); const range = document.createRange(); range.selectNodeContents(e); return e.scrollHeight > e.clientHeight + 1 || range.getBoundingClientRect().bottom > caption.top + 1; }).map((e) => e.textContent)")
            assert not clipped, (tag, clipped)
            assert not errors, errors
            context.close()
        ok("1024x640 and 1920x1080 in both themes, and 1440x900 light: nothing clipped, choices visible")

        for size in ((1024, 640), (1230, 700), (1231, 700), (1360, 768), (1480, 800)):
            context, page, _ = open_page(browser, previews, size)
            expect(page.locator("#view-play .play")).to_be_visible()
            fits(page, f"{size[0]}x{size[1]}")
            context.close()
        ok("navigation and launch bar fit at the breakpoints")

        locked = state(authorised=False, authorisation="No approved profile.", recordings=[], last=None)
        context, page, errors = open_page(browser, previews, (1024, 640), state=locked)
        expect(page.locator("[data-act=play]")).to_have_count(0)
        expect(page.locator("[data-act=demo]")).to_have_class("play-btn play-btn-main")
        expect(page.locator(".play-approval")).to_contain_text(APPROVE)
        expect(page.locator(".play-approval")).to_contain_text("The Studio cannot approve it")
        settle(page)
        page.screenshot(path=str(out / "play-1024x640-locked.png"))
        fits(page, "locked", all_choices=False)
        page.locator("[data-act=recordings]").click()
        expect(page.get_by_role("dialog")).to_contain_text("No recordings yet")
        page.keyboard.press("Escape")
        before = page.evaluate("window.__slow = 700, window.__reads")
        page.locator("[data-act=check]").click()
        expect(page.locator("[data-act=check]")).to_be_disabled()
        expect(page.locator("[data-act=check]")).to_have_text("Checking…")
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator("[data-act=check]")).to_be_enabled()
        assert page.evaluate("window.__reads") == before + 1, "overlapping reads were started"
        page.locator("[data-act=demo]").click()
        assert page.evaluate("window.__calls.at(-1).slice(0, 2)") == ["start", "demo"]
        assert not errors, errors
        context.close()
        ok("not authorised: demonstration is the primary action, the owner's command is shown, no live start")

        context, page, errors = open_page(browser, previews, (1440, 900), state=state(busy=True))
        expect(page.locator(".play-msg.is-notice")).to_contain_text("still open")
        context.close()
        ok("a simulator window left open by an earlier Studio is announced")

        context, page, errors = open_page(browser, previews, (1440, 900), stateError="python was not found")
        expect(page.get_by_role("alert")).to_contain_text("python was not found")
        context.close()
        ok("a launcher that does not answer is reported with a retry")

        for available in (False, None):
            context, page, errors = open_page(browser, previews, (1440, 900), available=available)
            expect(page.locator(".play-absent h1")).to_be_visible()
            expect(page.locator("#startup")).to_be_hidden()
            expect(page.locator("#view-play [data-act=play], #view-play [data-act=demo]")).to_have_count(0)
            assert not errors, errors
            context.close()
        ok("without the playable simulation: Play says what is missing and offers nothing that would fail")
        browser.close()
    print(f"{len(passed)} browser checks passed; screenshots in {out}")


# ----------------------------------------------------------------------------- native

def stub_folder(out):
    folder = Path(tempfile.mkdtemp(dir=out, prefix="stub-"))
    (folder / "horizonte28.py").write_text(STUB, "utf-8")
    (folder / "state.json").write_text(json.dumps(state(authorised=False, authorisation="No approved profile.")), "utf-8")
    return folder


def fake_module(out, stub):
    """A module folder as the packager lays it out: the real embeddable Python, the stub as launcher."""
    package_horizon.upstream(EMBED, package_horizon.PYTHON_SHA256, "sha256", "the CPython embeddable package").close()
    folder = Path(tempfile.mkdtemp(dir=out, prefix="module-"))
    with zipfile.ZipFile(EMBED) as archive:
        package_horizon.extract_flat(archive, folder / "python")
    (folder / "desktop/cinematic").mkdir(parents=True)
    shutil.copyfile(stub / "horizonte28.py", folder / "desktop/horizonte28.py")
    (folder / "desktop/cinematic/project.godot").write_text("config_version=5\n", "utf-8")
    shutil.copytree(stub / "cinematic/assets", folder / "desktop/cinematic/assets")
    manifest = package_horizon.manifest(folder)
    (folder / package_horizon.MANIFEST).write_text(json.dumps(manifest), "utf-8")
    return folder


def calls(folder):
    log = folder / "calls.jsonl"
    return [json.loads(line) for line in log.read_text("utf-8").splitlines()] if log.exists() else []


def wait_for(check, what, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def wait_page(page, expression, what, seconds=20):
    """Polls from here: under the Studio's content security policy `wait_for_function` can only look
    once, because every later look is an `eval` inside the page."""
    wait_for(lambda: page.evaluate(expression), what, seconds)


def app_target(port):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as answer:
        return any(t.get("url", "").startswith("http://tauri.localhost") for t in json.load(answer))


def native_session(exe, env, out, body):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = studio_launch.launch(str(exe), env, port, allow_release=False)
    try:
        plan = proc.launch_plan
        assert proc.poll() is None, proc.returncode
        assert Path(plan.env[studio_launch.ENV_LAUNCH] + ".used").is_file(), "the launch token was not consumed"
        assert all(Path(plan.env[k]).resolve().is_relative_to(Path(plan.token_dir).resolve())
                   for k in (*studio_launch.SCRATCH_VARIABLES, "APPDATA", "LOCALAPPDATA"))
        # Connect only once the window has left about:blank: attaching during that first navigation
        # can leave Playwright waiting on the blank page.
        wait_for(lambda: app_target(port), "the Studio page", 60)
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=15000)
            page = browser.contexts[0].pages[0]
            page.set_default_timeout(15000)
            wait_page(page, "!!window.__TAURI__", "the shell bridge")
            body(page, plan)
    finally:
        if proc.poll() is None:
            subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {proc.pid}).CloseMainWindow()"], timeout=30, check=True)
            try:
                proc.wait(timeout=15)
            finally:
                studio_launch.stop(proc)
        else:
            studio_launch.stop(proc)
        print("Studio exit", proc.returncode)


def native_tests(exe, out):
    out.mkdir(parents=True, exist_ok=True)
    if studio_launch.embedded_identifiers(exe) != {studio_launch.DEV_IDENTIFIER}:
        raise studio_launch.IsolationError("expected the development Studio")
    previews_source = out / "placeholders"
    if not (previews_source / "vehicle-lrv.jpg").is_file():
        raise SystemExit("run the browser mode first: it makes the placeholder previews")
    stub = stub_folder(out)
    previews = stub / "cinematic/assets/m28/previews"
    shutil.copytree(previews_source, previews)
    empty = Path(tempfile.mkdtemp(dir=out, prefix="empty-"))
    base = {k: v for k, v in os.environ.items() if not k.upper().startswith(("VVLAB_", "VV28_", "WEBVIEW2_"))}
    base |= {f"VVLAB_{k}": str(empty) for k in ("CLAIMS", "EVIDENCE", "DOMAINS", "ENVIRONMENTS")}
    base["VVLAB_EXEC"] = str(empty / "disabled.exe")

    def open_play(page):
        """The Studio opens on Home, after it has asked whether the simulator is available."""
        wait_page(page, "!!window.__TAURI__ && window.__studio?.view() === 'home'", "the Home page")
        page.locator(".nav-btn[data-view=play]").click()

    def with_horizon(page, plan):
        invoke = "([name, args]) => window.__TAURI__.core.invoke(name, args)"
        refused = "([name, args]) => window.__TAURI__.core.invoke(name, args).then(() => null, (e) => e.message)"
        status = page.evaluate(invoke, ["horizon_running", {}])
        assert status == {"available": True, "running": False, "action": None, "module": None}, status
        open_play(page)
        expect(page.locator("#view-play .play")).to_be_visible()
        expect(page.locator("#startup")).to_be_hidden()
        got = page.evaluate(invoke, ["horizon_state", {}])
        assert got["schema"] == "vv-horizon-state.v1" and len(got["catalogue"]["vehicles"]) == len(CATALOGUE["vehicles"])
        wait_page(page, "document.querySelector('#view-play .hero-pic[data-state=ok] img')?.naturalWidth === 1280", "the preview")
        print("ok token consumed, folders redirected, Play open with no domain host, state read, image loaded")

        for name, args in (("horizon_image", {"kind": "vehicle", "id": "../lrv"}), ("horizon_image", {"kind": "menu", "id": "lrv"}),
                           ("horizon_replay", {"id": "../x.jsonl"}), ("horizon_graphics", {"preset": "ultra"}),
                           ("horizon_start", {"action": "approve", "choice": {"vehicle": "lrv", "world": "lua", "scenario": "night", "mode": "auto"}}),
                           ("horizon_start", {"action": "demo", "choice": {"vehicle": "--help", "world": "lua", "scenario": "night", "mode": "auto"}})):
            assert page.evaluate(refused, [name, args]), (name, args)
        assert all(c["argv"] == ["state"] for c in calls(stub)), calls(stub)
        print("ok invalid ids, kinds, actions and presets refused before any process")

        radio(page, "World", "lua").click()
        page.locator("[data-act=demo]").click()
        wait_for(lambda: any(c["argv"][0] == "demo" for c in calls(stub)), "the demonstration")
        demo = next(c for c in calls(stub) if c["argv"][0] == "demo")
        assert demo["argv"] == ["demo", "--vehicle", "lrv", "--world", "lua", "--scenario", "summit", "--mode", "assist"], demo
        real = {"APPDATA": os.environ["APPDATA"], "LOCALAPPDATA": os.environ["LOCALAPPDATA"]}
        assert set(demo["env"]) == {"APPDATA", "LOCALAPPDATA", "PYTHONIOENCODING"}, demo["env"]
        assert all(os.path.normcase(demo["env"][k]) == os.path.normcase(v) for k, v in real.items()), (demo["env"], real)
        assert demo["env"]["APPDATA"] != plan.env["APPDATA"] and demo["bytecode"] is False
        print("ok exact argument list; real APPDATA and LOCALAPPDATA; no VVLAB_, VV28_ or WEBVIEW2_ variable; -B")

        assert "already running" in page.evaluate(refused, ["horizon_replay", {"id": "a.jsonl"}])
        assert page.evaluate(invoke, ["horizon_running", {}])["running"]
        page.reload()
        open_play(page)
        # A first read starts a process, which can take seconds on a busy computer.
        expect(page.locator(".play-msg.is-running")).to_be_visible(timeout=30000)
        expect(page.locator("[data-act=demo]")).to_be_disabled()
        (stub / "release").write_text("", "utf-8")
        expect(page.locator(".play-msg.is-new")).to_contain_text("new recording", timeout=30000)
        expect(page.locator("[data-act=demo]")).to_be_enabled()
        print("ok one session at a time; still shown after a reload; the new recording is reported on return")

        page.locator("[data-act=graphics]").select_option("fluido")
        wait_for(lambda: any(c["argv"] == ["graphics", "--preset", "fluido"] for c in calls(stub)), "the preset")
        (stub / "fail").write_text("", "utf-8")
        page.locator("[data-act=recordings]").click()
        page.get_by_role("dialog").locator(".rec").nth(1).get_by_role("button", name="Replay").click()
        wait_for(lambda: calls(stub)[-1]["argv"][0] == "replay", "the replay")
        assert calls(stub)[-1]["argv"][:2] == ["replay", "--recording"]
        (stub / "release").write_text("", "utf-8")
        expect(page.locator(".play-msg.is-error")).to_contain_text("Perfil sem aprovação")
        page.screenshot(path=str(out / "native-play.png"))
        print("ok preset and replay by id; the launcher's last error line is shown with its accents")

    def without_horizon(page, plan):
        status = page.evaluate("window.__TAURI__.core.invoke('horizon_running')")
        assert (status["available"], status["running"], status["action"]) == (False, False, None), status
        assert status["module"]["installed"] is False and "not installed" in status["module"]["reason"], status
        message = page.evaluate("window.__TAURI__.core.invoke('horizon_state').then(() => null, (e) => e.message)")
        assert "unavailable" in message, message
        open_play(page)
        expect(page.locator(".play-absent h1")).to_be_visible()
        expect(page.locator("#view-play [data-act=install]")).to_be_enabled()
        expect(page.locator("#view-play [data-act=play], #view-play [data-act=demo]")).to_have_count(0)
        print("ok without the launcher variables and without a module: Play says so and offers the install")

    def with_module(page, plan):
        invoke = "([name, args]) => window.__TAURI__.core.invoke(name, args)"
        refused = "([name, args]) => window.__TAURI__.core.invoke(name, args).then(() => null, (e) => e.message)"
        modules = Path(plan.scratch["VVLAB_MODULES"])
        installed = modules / "horizon" / package_horizon.VERSION
        shutil.copytree(module, installed)
        data = modules.parent / "horizon"
        data.mkdir()
        shutil.copyfile(stub / "state.json", data / "state.json")
        status = page.evaluate(invoke, ["horizon_running", {}])
        assert status["available"] and status["module"]["verified"] and status["module"]["version"] == package_horizon.VERSION, status
        assert page.evaluate(invoke, ["horizon_module_status", {}]) == status["module"]
        assert page.evaluate(invoke, ["horizon_state", {}])["schema"] == "vv-horizon-state.v1"
        assert page.evaluate("window.__TAURI__.core.invoke('horizon_image', {kind: 'vehicle', id: 'lrv'}).then((b) => b.byteLength)") > 1000
        call = calls(data)[-1]
        assert Path(call["program"]).resolve() == (installed / "python/python.exe").resolve(), call
        assert call["argv"] == ["state"] and call["isolated"] and call["utf8"] and not call["bytecode"], call
        assert set(call["env"]) == {"APPDATA", "LOCALAPPDATA", "PYTHONIOENCODING"}, call["env"]
        print("ok the module's own Python runs isolated, verified first, with no path from the environment")

        (data / "release").write_text("", "utf-8")
        (data / "fail").write_text("", "utf-8")
        message = page.evaluate(refused, ["horizon_replay", {"id": "a.jsonl"}])
        assert message == "Perfil sem aprovação", message
        (data / "release").write_text("", "utf-8")
        choice = {"vehicle": "lrv", "world": "lua", "scenario": "night", "mode": "auto"}
        assert page.evaluate(invoke, ["horizon_start", {"action": "demo", "choice": choice}]) is None
        assert calls(data)[-1]["argv"][0] == "demo"
        print("ok a session through the module, and its accented error line")

        before = len(calls(data))
        extra = installed / "python/planted.py"
        extra.write_text("", "utf-8")
        assert "not part of the module" in page.evaluate(refused, ["horizon_state", {}])
        assert "not part of the module" in page.evaluate(refused, ["horizon_replay", {"id": "a.jsonl"}])
        extra.unlink()
        launcher = installed / "desktop/horizonte28.py"
        original = launcher.read_bytes()
        launcher.write_bytes(original + b"\n")
        assert "does not match" in page.evaluate(refused, ["horizon_state", {}])
        launcher.write_bytes(original)
        assert len(calls(data)) == before, "a refused module started something"
        print("ok a planted or changed file stops the module before anything in it runs")

        page.reload()
        open_play(page)
        wait_page(page, "document.querySelector('#view-play .hero-pic[data-state=ok] img')?.naturalWidth === 1280", "the preview")
        page.screenshot(path=str(out / "native-module.png"))
        print("ok Play opens from the installed module")

        removed = page.evaluate(invoke, ["horizon_module_uninstall", {}])
        assert removed["installed"] is False and not (modules / "horizon").exists(), removed
        assert (data / "calls.jsonl").is_file(), "the data folder must survive the module"
        assert page.evaluate(invoke, ["horizon_running", {}])["available"] is False
        page.reload()
        open_play(page)
        expect(page.locator(".play-absent h1")).to_be_visible()
        print("ok uninstall removes the module and keeps the data folder")

    module = fake_module(out, stub)
    native_session(exe, base | {"VVLAB_HORIZON": str(stub / "horizonte28.py"), "VVLAB_PYTHON": sys.executable, "VV28_TOKEN": "must-not-pass"}, out, with_horizon)
    native_session(exe, dict(base), out, without_horizon)
    native_session(exe, base | {"VV28_TOKEN": "must-not-pass"}, out, with_module)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["browser", "native"])
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--exe", type=Path, default=EXE)
    args = parser.parse_args()
    if not args.out.resolve().is_relative_to(CACHE.resolve()):
        parser.error(f"use a folder under {CACHE}")
    sys.stdout.reconfigure(encoding="utf-8")
    if args.mode == "browser":
        browser_tests(args.out.resolve())
    else:
        native_tests(args.exe.resolve(), args.out.resolve())
