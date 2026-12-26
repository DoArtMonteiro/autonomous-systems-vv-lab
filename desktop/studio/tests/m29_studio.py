r"""Provas do Studio inteiro no M29: navegação, missões gravadas, laboratório e estado suspenso.

Corre a interface num Chromium com um substituto do processo nativo. Os catálogos dos modelos são
os verdadeiros, guardados antes com `vv-domain-<nome>.exe describe > <nome>.json`, que só imprime o
catálogo e não calcula nenhuma execução. Qualquer chamada que calculasse uma execução fica registada e faz falhar
a prova.

    python desktop/studio/tests/m29_studio.py --catalogs <pasta com rocket.json, ascent.json e ground.json> --out <pasta>
"""

import argparse
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import m28_play as play

DESKTOP = Path(__file__).resolve().parents[2]
UI = play.UI
DOMAINS = {"rocket": "domain-rocket", "ascent": "domain-ascent", "ground": "domain-ground"}
FIXTURES = {
    "medium-leo-5005": DESKTOP / "domain-ascent/tests/fixtures/stored-by-0.15.0-medium-leo-5005/record.json",
    "small-leo-5035": DESKTOP / "domain-ascent/tests/fixtures/stored-by-0.15.0-small-leo-5035/record.json",
    "guarded-gnss-5002": DESKTOP / "domain-rocket/tests/fixtures/stored-by-0.15.0/record.json",
}
# Páginas, a secção que fica marcada na barra e o título que cada uma mostra.
PAGES = {
    "home": ("home", "Point at a place. Go there."), "missions": ("missions", "Missions"),
    "vehicles": ("missions", None), "environments": ("missions", None), "library": ("recordings", "Recordings"),
    "discover": ("lab", None), "run": ("lab", "Analyse a run"), "compare": ("lab", "Compare runs"),
    "lab": ("lab", "Experiment with one change"), "prepare": ("lab", None), "settings": ("settings", None),
}
SIZES = ((1024, 640), (1440, 900), (1920, 1080))
COMPUTE = {"run", "compare", "replay", "cinematic_launch", "horizon_start", "horizon_replay"}
SPY = """
(() => {
  const core = window.__TAURI__.core, before = core.invoke;
  window.__invoked = [];
  core.invoke = (name, args) => { window.__invoked.push(name); return before(name, args); };
})();
"""


def catalogues(saved):
    found = []
    for name, folder in DOMAINS.items():
        source = saved / f"{name}.json"
        if not source.is_file():
            raise SystemExit(f"{source} is missing: save it with vv-domain-{name}.exe describe")
        manifest = json.loads((DESKTOP / folder / "domain.json").read_text("utf-8"))
        found.append(dict(manifest=manifest, catalog=json.loads(source.read_text("utf-8")), error=None))
    return dict(domains=found, rejected=[])


def files_agree():
    for name, source in FIXTURES.items():
        assert (UI / "recordings" / f"{name}.json").read_bytes() == source.read_bytes(), f"{name} differs from {source}"
    home = (UI / "js/views/home.js").read_text("utf-8")
    listed = [line.split("'")[1] for line in home.split("export const SESSIONS")[1].split("];")[0].splitlines() if "{ id:" in line]
    assert listed == [f["id"] for f in play.CATALOGUE["featured"]], listed
    missing = [i for i in listed if not (UI / f"img/session-{i}.jpg").is_file()]
    assert not missing, missing


def opened(browser, size, data, scheme="dark", **options):
    options = {"domains": True, "catalogs": data} | options
    context, page, errors = play.open_page(browser, play.CINEMATIC / "assets/m28/previews", size, scheme, view=None, **options)
    page.evaluate(SPY)
    expect(page.locator("#startup")).to_be_hidden()
    return context, page, errors


def go(page, view):
    page.evaluate(f"document.querySelector('.nav-btn[data-view={view}]').click()")
    expect(page.locator(f"#view-{view}")).to_be_visible()


def clean(page, errors):
    stray = page.evaluate(STRAY)
    assert not stray, f"empty values written as text in {stray}"
    said = [c for c in page.evaluate("window.__calls") if c[0] == "ui-error"]
    assert not errors and not said, (errors, said)
    computed = COMPUTE & set(page.evaluate("window.__invoked"))
    assert not computed, f"something was started or computed: {computed}"


# O DOM escreve um filho nulo como a palavra «null».
STRAY = """() => { const out = []; const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) if (/^(null|undefined|NaN|\\[object Object\\])$/.test(walk.currentNode.data.trim())) out.push(walk.currentNode.parentElement.className);
  return out; }"""


CONTRAST = """() => {
  const seen = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgba = (c) => { seen.clearRect(0, 0, 1, 1); seen.fillStyle = c; seen.fillRect(0, 0, 1, 1); return [...seen.getImageData(0, 0, 1, 1).data]; };
  const lum = (c) => { const f = c.slice(0, 3).map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]; };
  const bad = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) || el.closest(':disabled, [aria-disabled=true], svg, canvas')) continue;
    if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
    let back = null, onPicture = false;
    for (let p = el; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.backgroundImage !== 'none' || p.matches('.home-hero, .play-hero, .world-shot, .play-absent')) { onPicture = true; break; }
      const c = rgba(s.backgroundColor);
      if (c[3] === 255) { back = c; break; }
      if (c[3] > 0) { onPicture = true; break; }
    }
    if (onPicture || !back) continue;
    const a = lum(rgba(getComputedStyle(el).color)), b = lum(back);
    const ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
    if (ratio < 4.5) bad.push([ratio.toFixed(2), el.className, el.textContent.trim().slice(0, 40)]);
  }
  return bad;
}"""


def tour(browser, shots, data, size, scheme):
    """Todas as páginas, num tamanho e num tema: abrem, cabem e lêem-se. Devolve o que falha."""
    context, page, errors = opened(browser, size, data, scheme)
    faults = []
    for view, (section, title) in PAGES.items():
        go(page, view)
        page.wait_for_timeout(350)
        expect(page.locator(f".nav-top[data-section={section}]")).to_have_attribute("aria-current", re.compile("page|true"))
        if title:
            expect(page.locator(f"#view-{view} h1").first).to_have_text(title)
        page.screenshot(path=str(shots / f"{view}-{size[0]}-{scheme}.png"))
        wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        cut = page.evaluate("[...document.querySelectorAll('.appbar button, .subnav button')].filter((b) => b.offsetParent && b.getBoundingClientRect().right > innerWidth + 1).map((b) => b.textContent)")
        poor = page.evaluate(CONTRAST)
        if wide > 0 or cut or poor:
            faults.append((view, size, scheme, dict(sideways=wide, cut=cut, contrast=poor[:6])))
    clean(page, errors)
    context.close()
    return faults


def stored(run_id, request, source=None):
    """Uma execução guardada, feita a partir de um registo incluído, com outras condições e outra versão do simulador."""
    record = json.loads(FIXTURES["guarded-gnss-5002"].read_text("utf-8"))
    record["request"] = request
    if source:
        record["provenance"]["source_sha256"] = source
    meta = dict(schema="vv-run-meta.v1", run_id=run_id, created_utc="2026-11-04T10:00:00Z", host_sha256="0" * 64, label="", notes="", tags=[],
                summary=dict(domain=request["domain"], scenario=request["scenario"], controller=request["controller"], seed=request["seed"],
                             faults=[f["kind"] for f in request["faults"]], outcome_code=record["outcome"]["code"], outcome_label=record["outcome"]["label"],
                             outcome_status=record["outcome"]["status"], safety_status=record["safety"]["status"], safety_class=None, failed=[]))
    return meta, record


def library(page, *runs):
    page.evaluate("([runs, records]) => { window.__opt.runs = runs; window.__opt.records = records; }",
                  [[meta for meta, _ in runs], {meta["run_id"]: record for meta, record in runs}])


# O aviso sobre versões do simulador. O que se espera calcula-se aqui, a partir dos registos que a página tem, e nunca a
# partir do que a interface decidiu. Conta como visto só o que se vê sem deslocar nada: dentro da janela, sem nada por
# cima e com opacidade. Também se procuram textos que afirmem que só as condições mudam sem dizer para que execuções
# foram escritos.
CAUTION = r"""async () => {
  const { state } = await import('/js/store.js');
  const view = window.__studio.view(), root = document.getElementById('view-' + view);
  const player = window.__studio.player(), lab = window.__studio.lab();
  const held = new Set(view === 'mission' && player ? player.runs : view === 'compare' && state.comparison ? state.comparison.runIds : view === 'lab' && lab ? [lab.base, lab.exp].filter(Boolean) : []);
  // Uma página que nomeie duas execuções também conta, mesmo que esta prova não a conheça. As listas não comparam.
  if (!['home', 'missions', 'library'].includes(view)) for (const id of state.records.keys()) if (root.outerHTML.includes(id.startsWith('included-') ? id : id.slice(0, 8))) held.add(id);
  // O que a aplicação guarda só conta se a página o mostrar: a carregar ou vazia, não tem execuções a comparar.
  if (![...held].some((id) => root.outerHTML.includes(id.slice(0, 8)))) held.clear();
  const models = {};
  for (const id of held) { const r = state.records.get(id); if (r) (models[r.domain.id] ||= []).push(r.provenance.source_sha256); }
  const expected = Object.values(models).some((s) => s.length > 1 && (new Set(s).size > 1 || s.some((x) => !x)));
  let seen = 0;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const claims = [];
  while (walk.nextNode()) {
    const node = walk.currentNode, el = node.parentElement, text = node.data;
    if (text.includes('may come from the simulator and not from the conditions')) {
      const range = document.createRange(); range.selectNodeContents(node);
      const boxes = [...range.getClientRects()];
      const whole = boxes.length > 0 && boxes.every((b) => b.width > 0 && [.02, .25, .5, .75, .98].every((k) => [.15, .5, .85].every((j) => {
        const x = b.left + b.width * k, y = b.top + b.height * j;
        return x >= 0 && x <= innerWidth && y >= 0 && y <= innerHeight && el.contains(document.elementFromPoint(x, y)); })));
      if (whole && el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) seen += 1;
    }
    if (expected && root.contains(el) && /\b(identical|same simulator|they differ only|only the\b.*\bdiffers)\b/i.test(text)) {
      // A linha «Written for…» só vale para o bloco em que está, e não para a página toda.
      let block = el;
      while (block !== root && !block.querySelector(':scope > .one-version')) block = block.parentElement;
      if (block === root) claims.push(text.slice(0, 90));
    }
  }
  return { view, expected, seen, claims, held: [...held] };
}"""


def caution(page, where, expected=None):
    """Confirma o aviso no estado em que a página está. Devolve as execuções que ela mostra."""
    got = page.evaluate(CAUTION)
    assert got["seen"] == int(got["expected"]) and not got["claims"], (where, got)
    assert expected is None or got["expected"] == bool(expected), (where, got)
    return got["held"]


# Os comandos que a vista tem à vista, sem os conhecer: cada um com uma chave que não depende do instante nem da execução.
CONTROLS = r"""() => {
  const root = document.getElementById('view-' + window.__studio.view());
  const out = new Map();
  for (const el of root.querySelectorAll('button, summary, select, input[type=checkbox], input[type=range], [role=radio]')) {
    if (el.disabled || el.getAttribute('aria-disabled') === 'true' || !el.checkVisibility({ visibilityProperty: true })) continue;
    const group = el.closest('[role=radiogroup]'), text = el.textContent.trim();
    // Um botão com números ou um símbolo é um de muitos (acontecimentos, requisitos): conta a classe, não o texto.
    const name = el.dataset.action || (group ? text.slice(0, 20) : el.getAttribute('aria-label') && el.tagName !== 'BUTTON' ? el.getAttribute('aria-label') : /^[\p{L}←][^\d]{2,}$/u.test(text) && el.tagName !== 'SELECT' ? text.slice(0, 40) : el.className.split(' ')[0]);
    const key = [el.tagName, group ? group.getAttribute('aria-label') : '', name, el.matches('summary, select, input, [aria-pressed], [aria-expanded]') ? 'undo' : ''].join('/');
    if (!out.has(key)) out.set(key, el);
  }
  window.__controls = out;
  return [...out.keys()].sort();
}"""
USE = """async ([key, back]) => {
  const el = window.__controls.get(key);
  if (el.tagName === 'SELECT') { el.selectedIndex = back ? 0 : el.options.length - 1; el.dispatchEvent(new Event('change', { bubbles: true })); }
  else if (el.type === 'range') { el.value = back ? el.min : el.max; el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); }
  else el.click();
  await new Promise((r) => setTimeout(r, 90)); await new Promise(requestAnimationFrame);
}"""
SCROLL = "(end) => { for (const el of document.querySelectorAll('main, main *')) if (el.scrollHeight > el.clientHeight + 1) el.scrollTop = end ? el.scrollHeight : 0; }"
GO = "(v) => import('/js/main.js').then((m) => m.navigate(v))"


def crawl(page, reopen, where, shot):
    """Percorre os estados de uma vista usando todos os comandos que ela tiver e confirma o aviso depois de cada um.

    Um estado é o conjunto de comandos à vista, por isso uma densidade, uma vista ou um painel novos entram sozinhos.
    Em cada estado confirma-se também com tudo deslocado até ao fim e depois de sair e voltar."""
    reopen()
    held, view = caution(page, where), page.evaluate("window.__studio.view()")
    used, leads, exits, steps = {}, {}, set(), 0

    def mode():
        return tuple(page.evaluate(CONTROLS))

    def use(key, back=False):
        page.evaluate(USE, [key, back])
        # Um diálogo tapa a página inteira, execuções incluídas: confirma-se o aviso quando fecha.
        if not page.locator("#modal-root").is_hidden():
            exits.add(key)
            page.keyboard.press("Escape")
            expect(page.locator("#modal-root")).to_be_hidden()

    def recover(key):
        if page.evaluate("window.__studio.view()") != view:
            exits.add(key)
            page.evaluate(GO, view)
        # Um comando que troca o conjunto (outra missão, outra base) não acaba com o percurso.
        if caution(page, f"{where}, back from {key}") != held:
            exits.add(key)
            reopen()

    def onward(here):
        """Os comandos que levam ao estado mais próximo que ainda tem algum por usar, pelas passagens já vistas."""
        queue, known = [(here, [])], {here}
        while queue:
            at, way = queue.pop(0)
            for key, to in leads.get(at, {}).items():
                if to not in known:
                    known.add(to)
                    queue.append((to, way + [key]))
                    if set(to) - used.get(to, set()) - exits:
                        return way + [key]
        return []

    while steps < 600:
        here = mode()
        if here not in used:
            used[here] = set()
            page.screenshot(path=f"{shot}-{len(used)}.png")
            page.evaluate(SCROLL, True)
            caution(page, f"{where}, scrolled to the end, {here}")
            page.evaluate(SCROLL, False)
            for away in ("home", view):
                page.evaluate(GO, away)
                caution(page, f"{where}, left and opened again, {here}")
            here = mode()
            used.setdefault(here, set())
        # Um comando que sai da vista leva ao mesmo sítio em todos os estados: basta usá-lo uma vez.
        path = [k for k in here if k not in used[here] | exits][:1] or onward(here)
        if not path:
            break
        for key in path:
            at = mode()
            if key not in at:
                break
            used.setdefault(at, set()).add(key)
            use(key)
            caution(page, f"{where}, after {key} in {at}")
            if key.endswith("/undo") and key in mode():
                use(key, True)
                caution(page, f"{where}, after {key} again")
            steps += 1
            recover(key)
            leads.setdefault(at, {})[key] = mode()
    assert steps < 600, f"{where}: the walk did not end"
    assert view != "mission" or {"Clean", "Technical", "Geospatial"} <= {k.split("/")[2] for s in used for k in s}, f"{where}: the walk missed a known state"
    return steps, len(used)


def lookups(browser, shots, data, ok):
    """Com a execução suspensa o anfitrião recusa validar; procurar uma execução guardada não depende disso."""
    base = json.loads(FIXTURES["guarded-gnss-5002"].read_text("utf-8"))["request"]
    changed = base | {"parameters": base["parameters"] | {"throttle_gain": 0.9}}
    same, other = stored("a" * 16, changed), stored("b" * 16, changed, "f" * 64)
    # A de outra versão é a mais recente nos dois casos: só aparece quando não há nenhuma da mesma versão.
    for name, runs, shown, warned in (("same", (other, same), "a" * 16, 0), ("other", (other,), "b" * 16, 1)):
        context, page, errors = opened(browser, (1440, 900), data)
        library(page, *runs)
        go(page, "lab")
        page.locator('#view-lab [data-included="included-guarded-gnss-5002"]').click()
        group = page.locator("#view-lab details.lab-group", has=page.locator("#lab-p-throttle_gain"))
        if group.get_attribute("open") is None:
            group.locator("summary").click()
        page.locator("#lab-p-throttle_gain").fill("0.9")
        page.locator("#lab-p-throttle_gain").press("Enter")
        expect(page.locator("#lab-run-why")).to_contain_text("1 change")
        expect(page.locator("#lab-run")).to_have_text("Find a stored run")
        page.locator("#lab-run").click()
        expect(page.locator("#view-lab .lab-cmp-head")).to_be_visible()
        expect(page.locator("#view-lab .lab-result")).to_contain_text("Nothing was computed")
        caution(page, f"Experiment, {name}", warned)
        used = page.evaluate("window.__invoked.filter((n) => n === 'validate').length")
        assert used == 0, "the lookup asked the host to validate"
        page.screenshot(path=str(shots / f"lab-found-{name}.png"))
        page.evaluate("(id) => import('/js/store.js').then((m) => { if (!m.state.records.has(id)) throw new Error('not the expected run'); })", shown)
        clean(page, errors)
        context.close()
    ok("Experiment finds the stored run with the change, prefers the baseline's simulator version and says when it differs")

    context, page, errors = opened(browser, (1440, 900), data)
    go(page, "prepare")
    button = page.locator("#run-mission")
    expect(button).to_have_text(re.compile("Find a stored run"))
    expect(button).to_be_enabled()
    page.wait_for_timeout(500) # Mais do que a espera da validação, que antes voltava a desligar o botão.
    expect(button).to_be_enabled()
    save = page.get_by_role("button", name="Save scenario…")
    expect(save).to_be_enabled()
    expect(page.locator("#save-unchecked")).to_contain_text("checked against the catalogue, not by the simulator")
    expect(page.locator("#save-unchecked")).to_contain_text("cannot be run in this version")
    save.click()
    page.locator("#modal-root").get_by_role("button", name="Save", exact=True).click()
    expect(page.locator(".toast").last).to_contain_text("not by the simulator, and it cannot be run in this version")
    assert [c for c in page.evaluate("window.__calls") if c[0] == "save"], "nothing was saved"
    button.click()
    expect(page.locator("#view-prepare")).to_be_visible()
    expect(page.locator(".toast").last).to_contain_text("No run with these conditions is stored")
    expect(button).to_be_enabled() # Não encontrar nada não é um erro do formulário.
    wanted = json.loads(page.locator("#view-prepare .req-preview").get_attribute("title"))
    library(page, stored("c" * 16, wanted))
    expect(button).to_be_enabled()
    button.click()
    expect(page.locator("#view-run")).to_be_visible()
    assert "validate" not in page.evaluate("window.__invoked")
    clean(page, errors)
    context.close()
    ok("Configure saves a scenario saying what was not checked, opens the stored run with the chosen conditions, and says so when there is none")

    context, page, errors = opened(browser, (1440, 900), data)
    library(page, stored("a" * 16, base))
    for run_id, packaged in (("a" * 16, True), ("included-guarded-gnss-5002", False)):
        page.evaluate("(id) => import('/js/main.js').then((m) => m.navigate('run', { runId: id }))", run_id)
        page.locator('#view-run [data-tab="prov"]').click()
        export = page.locator('#view-run [data-action="export"]')
        expect(export).to_have_text("Export without recomputing…")
        expect(page.locator('#view-run [data-action="replay"]')).to_be_disabled()
        if not packaged:
            expect(export).to_be_disabled()
            continue
        expect(export).to_be_enabled()
        export.click()
        expect(page.locator("#view-run .export-out")).to_contain_text("not recomputed and not a verification")
        page.screenshot(path=str(shots / "export-not-recomputed.png"))
    clean(page, errors)
    context.close()
    ok("A library run is exported without recomputing and said to be so; an included recording is not exported")

    context, page, errors = opened(browser, (1440, 900), data)
    library(page, stored("a" * 16, base), stored("b" * 16, changed, "f" * 64))
    page.evaluate("import('/js/main.js').then((m) => m.navigate('compare', { runIds: ['a'.repeat(16), 'b'.repeat(16)] }))")
    expect(page.locator("#view-compare .run-key")).to_have_count(2)
    caution(page, "Compare, two versions", True)
    page.screenshot(path=str(shots / "compare-versions.png"))
    page.evaluate("import('/js/main.js').then((m) => m.navigate('compare', { runIds: ['included-medium-leo-5005', 'included-guarded-gnss-5002'] }))")
    expect(page.locator("#view-compare .run-key")).to_have_count(2)
    caution(page, "Compare, two models", False)
    clean(page, errors)
    context.close()
    ok("Compare warns when runs of one model come from different simulator versions")


def altimeter(data):
    """Os dois pedidos de «A sensor that lies», que são as execuções mostradas juntas nestas provas."""
    rocket = next(d["catalog"] for d in data["domains"] if d["manifest"]["id"] == "rocket-landing")
    return rocket, next(x for x in rocket["demos"] if x["id"] == "altimeter-reads-high")


OLD, NEW = "e" * 64, "f" * 64


def fresh(browser, data, *runs, size=(1440, 900), scheme="dark"):
    """O Studio com estas execuções guardadas. A paisagem fica a carregar: o que se verifica é a página à volta dela."""
    pack = json.loads((DESKTOP / "environments/cape-canaveral/environment.json").read_text("utf-8"))
    context, page, errors = opened(browser, size, data, scheme)
    page.evaluate("(m) => { window.__opt.environment = m; const c = window.__TAURI__.core, b = c.invoke; c.invoke = (n, a) => n === 'list_environments' ? Promise.resolve({ environments: [m], rejected: [] }) : ['environment_file', 'geo_track'].includes(n) ? new Promise(() => {}) : b(n, a); return import('/js/environments.js').then((e) => e.listEnvironments(true)); }", pack)
    library(page, *runs)
    return context, page, errors


def versions(browser, shots, data, ok):
    """Cada caminho que mostra duas ou mais execuções juntas: avisa quando as versões do simulador diferem, e só então."""
    rocket, demo = altimeter(data)
    base = json.loads(FIXTURES["guarded-gnss-5002"].read_text("utf-8"))["request"]
    limit = next(p for p in rocket["parameters"] if p["group"] == "Requirements" and p["id"] in next(s for s in rocket["scenarios"] if s["id"] == base["scenario"])["parameters"])
    judged = base | {"parameters": base["parameters"] | {limit["id"]: round(limit["default"] * 0.9, 6)}}
    own = json.loads(FIXTURES["guarded-gnss-5002"].read_text("utf-8"))["provenance"]["source_sha256"]

    def player(page, expected, route):
        for view in ("engineering", "geospatial", "control"):
            button = page.locator(f"#view-mission .pl-views [data-view={view}]")
            expect(button).to_be_visible(timeout=20000)
            button.click()
            expect(page.locator(f"#view-mission .pl-views [data-view={view}]")).to_have_attribute("aria-checked", "true")
            caution(page, f"{route}, {view}", expected)
            page.screenshot(path=str(shots / f"versions-{route.replace(' ', '-')}-{view}-{expected}.png"))

    for expected, second in ((1, NEW), (0, OLD)):
        # Missão da biblioteca, com as três vistas do leitor, e a comparação que ela abre.
        pair = [stored(c * 16, q, s) for c, q, s in zip("ab", demo["requests"], (OLD, second))]
        context, page, errors = fresh(browser, data, *pair)
        go(page, "missions")
        card = page.locator("#view-missions .ml-card", has=page.get_by_text("A sensor that lies"))
        card.locator("[data-action=launch]").click()
        player(page, expected, "library mission")
        page.locator("#view-mission .pl-views [data-view=engineering]").click()
        page.locator("#view-mission [data-action=compare]").click()
        expect(page.locator("#view-compare .run-key")).to_have_count(2)
        caution(page, "Compare from the player", expected)
        # Execuções escolhidas nas gravações.
        go(page, "library")
        page.locator('#view-library [data-tab="runs"]').click()
        for box in page.locator("#view-library tbody input[type=checkbox]").all():
            box.check()
        page.locator("#lib-compare").click()
        expect(page.locator("#view-compare .run-key")).to_have_count(2)
        caution(page, "Compare from Recordings", expected)
        # Demonstração de Configurar.
        go(page, "prepare")
        show = page.locator(f'#view-prepare button[data-demo="{demo["id"]}"]')
        expect(show).to_be_enabled()
        show.click()
        expect(page.locator("#view-compare .demo-banner")).to_be_visible()
        caution(page, "a demonstration in Configure", expected)
        clean(page, errors)
        context.close()

        # Comparação de controladores em Configurar.
        context, page, errors = fresh(browser, data)
        go(page, "prepare")
        page.locator("#view-prepare input[type=checkbox]:not(:checked):not(:disabled)").first.wait_for()
        wanted = json.loads(page.locator("#view-prepare .req-preview").get_attribute("title"))
        others = [c for c in next(s for s in next(d["catalog"] for d in data["domains"] if d["manifest"]["id"] == wanted["domain"])["scenarios"] if s["id"] == wanted["scenario"])["controllers"] if c != wanted["controller"]]
        page.evaluate("""([id]) => { const m = import('/js/views/prepare.js'); return m.then((v) => v.openSaved({ name: 'pair', requests: id })); }""", [[wanted, wanted | {"controller": others[0]}]])
        button = page.locator("#compare-controllers")
        expect(button).to_have_text("Compare 2 controllers")
        button.click()
        expect(page.locator(".toast").last).to_contain_text("No run with these conditions is stored")
        expect(button).to_be_enabled()
        library(page, stored("a" * 16, wanted, OLD), stored("b" * 16, wanted | {"controller": others[0]}, second))
        button.click()
        expect(page.locator("#view-compare .run-key")).to_have_count(2)
        caution(page, "controllers in Configure", expected)
        clean(page, errors)
        context.close()

        # Experiência: só muda um limite, por isso o texto pode dizer que o voo é o mesmo, mas não entre versões.
        context, page, errors = fresh(browser, data, stored("a" * 16, judged, NEW if expected else own))

        def experiment():
            page.evaluate("() => { import('/js/main.js').then((m) => m.navigate('home').then(() => m.navigate('lab', { runId: 'included-guarded-gnss-5002' }))); }")
            field = page.locator(f"#lab-p-{limit['id']}")
            replace = page.locator("#modal-root").get_by_role("button", name="Replace it")
            expect(field.or_(replace)).to_have_count(1)
            if replace.count():
                replace.click()
            expect(page.locator("#view-lab .lab-base .lab-id")).to_have_text("included-guarded-gnss-5002")
            group = page.locator("#view-lab details.lab-group", has=field)
            if group.get_attribute("open") is None:
                group.locator("summary").click()
            field.fill(str(judged["parameters"][limit["id"]]))
            field.press("Enter")
            page.locator("#lab-run").click()
            expect(page.locator("#view-lab .lab-cmp-head")).to_be_visible()

        experiment()
        caution(page, "Experiment", expected)
        expect(page.get_by_text("the flight is identical")).to_have_count(1 - expected)
        if expected:
            page.set_viewport_size(dict(zip(("width", "height"), SIZES[0])))
            print("   Experiment: %d actions in %d states" % crawl(page, experiment, "Experiment", str(shots / "caution-two-1024-lab")), flush=True)
            page.set_viewport_size(dict(zip(("width", "height"), SIZES[1])))
            experiment()
        page.locator("#lab-watch").click()
        player(page, expected, "Watch both runs")
        for view in ("control", "engineering"):
            page.evaluate(GO, "mission")
            page.locator(f"#view-mission .pl-views [data-view={view}]").click()
            page.locator("#view-mission").get_by_role("button", name="Compare in detail").click()
            expect(page.locator("#view-compare .run-key")).to_have_count(2)
            expect(page.locator("#view-compare .matrix")).to_be_visible()
            caution(page, f"Compare in detail from {view}", expected)
        # Enquanto procura outra base, a página já não tem as execuções anteriores.
        page.evaluate("""([domain, scenario]) => { const c = window.__TAURI__.core, b = c.invoke;
          c.invoke = (n, a) => n === 'list_runs' ? new Promise((_, no) => { window.__give = () => { c.invoke = b; no({ kind: 'io', message: 'stopped' }); }; }) : b(n, a);
          import('/js/main.js').then((m) => m.navigate('lab', { domain, scenario })); }""", [base["domain"], base["scenario"]])
        page.locator("#modal-root").get_by_role("button", name="Replace it").click()
        expect(page.locator("#view-lab .lab-empty")).to_contain_text("Opening the baseline")
        caution(page, "Experiment while it looks for another baseline", 0)
        page.evaluate("window.__give()")
        expect(page.locator("#view-lab .lab-cmp-head")).to_be_visible()
        caution(page, "Experiment after the lookup failed", expected)
        clean(page, errors)
        context.close()
    ok("every route that shows runs together warns when their simulator versions differ, and only then")

    # A biblioteca tem as duas versões: a escolha é uma só para o conjunto, mesmo quando a mais recente está incompleta.
    a, b = demo["requests"]
    context, page, errors = fresh(browser, data, stored("1" * 16, a, NEW), stored("2" * 16, a, OLD), stored("3" * 16, b, OLD))
    go(page, "missions")
    page.locator("#view-missions .ml-card", has=page.get_by_text("A sensor that lies")).locator("[data-action=launch]").click()
    expect(page.locator("#view-mission .pl-stage")).to_be_visible(timeout=20000)
    caution(page, "one version for the set", 0)
    # Sem versão registada não se afirma que são iguais; uma gravação incluída também responde.
    said = page.evaluate("""([base, a]) => Promise.all([import('/js/runs.js'), import('/js/store.js')]).then(async ([r, s]) => {
      const x = await s.loadRecord('included-guarded-gnss-5002'), blank = structuredClone(x); delete blank.provenance.source_sha256;
      r.showTogether('lab', [blank, blank]); return { unknown: r.cautionFor('lab').join(' '), included: (await r.storedSet([base])).map((h) => h && h.id) }; })""", [base, a])
    assert "Not known" in said["unknown"] and said["included"] == ["included-guarded-gnss-5002"], said
    clean(page, errors)
    context.close()
    ok("a set comes from one simulator version when there is one; unknown versions are not called equal; included recordings are found")

    # Numa versão que calcula, uma comparação em que tudo falha mostra o erro de cada execução.
    context, page, errors = opened(browser, (1440, 900), data, execution={"allowed": True, "reason": None})
    page.evaluate("""(requests) => { const c = window.__TAURI__.core, b = c.invoke;
      c.invoke = (n, x) => n === 'compare' ? Promise.resolve(requests.map((_, i) => ({ status: 'error', error: { kind: 'host', message: 'failure ' + i } }))) : b(n, x);
      return import('/js/views/prepare.js').then((p) => p.runCompare(requests, null)); }""", demo["requests"])
    for i in range(2):
        expect(page.locator("#view-compare .cmp-errors li").nth(i)).to_contain_text(f"failure {i}")
    assert not errors, errors
    context.close()
    ok("a comparison whose runs all fail lists every error")


def states(browser, shots, data, ok):
    """`versions` segue os caminhos conhecidos; aqui a prova encontra sozinha os estados de cada vista."""
    _, demo = altimeter(data)
    mission = """([id, prefs]) => Promise.all([import('/js/main.js'), import('/js/store.js')]).then(([m, s]) => { Object.assign(s.state.prefs, prefs); return m.navigate('home').then(() => m.navigate('mission', { experienceId: id })); })"""
    both = "() => import('/js/main.js').then((m) => m.navigate('compare', { runIds: ['a'.repeat(16), 'b'.repeat(16)] }))"
    ready = "#view-mission .pl-views"
    for size, scheme, second in ((SIZES[0], "dark", NEW), (SIZES[1], "light", NEW), (SIZES[2], "dark", NEW), (SIZES[1], "dark", OLD)):
        mixed = second == NEW
        label = f"{'two versions' if mixed else 'one version'}, {size[0]}x{size[1]}, {scheme}"
        context, page, errors = fresh(browser, data, *[stored(c * 16, q, s) for c, q, s in zip("ab", demo["requests"], (OLD, second))], size=size, scheme=scheme)
        page.emulate_media(reduced_motion="reduce") # A missão não começa sozinha, para o percurso não depender do relógio.

        def walk(view, script, argument, wait):
            def reopen():
                page.evaluate(script, argument)
                expect(page.locator(wait).first).to_be_visible(timeout=20000)
            return crawl(page, reopen, f"{view}, {label}", str(shots / f"caution-{'two' if mixed else 'one'}-{size[0]}-{view}"))

        walked = {"mission": walk("mission", mission, ["lying-altimeter", {}], ready), "compare": walk("compare", both, None, "#view-compare .run-key")}
        for look in ("engineering", "geospatial", "control"): # Preferências já guardadas quando a missão abre.
            for density in ("cinematic", "technical"):
                page.evaluate(mission, ["first-landing", {}]) # Larga a missão que o leitor tinha.
                page.evaluate(mission, ["lying-altimeter", {"missionView": look, "controlDensity": density}])
                expect(page.locator(f"{ready} [data-view={look}]")).to_have_attribute("aria-checked", "true", timeout=20000)
                caution(page, f"opened with {look} and {density} saved, {label}", mixed)
        said = page.evaluate("() => { const el = document.querySelector('#caution'); return el && !el.hidden; }")
        assert said == mixed and not [x for x in page.evaluate(CONTRAST) if "simulator" in x[2]], label
        # O percurso também abre a missão seguinte, que não está gravada, e a interface regista-o.
        page.evaluate("() => { window.__calls = window.__calls.filter((c) => !/No run with these conditions/.test(c[1])); }")
        clean(page, errors)
        context.close()
        print("  ", label, ", ".join(f"{k}: {n} actions in {m} states" for k, (n, m) in walked.items()), flush=True)
    ok("whatever is pressed, scrolled, saved or reopened in the player and in Compare, the caution stays in sight when versions differ, and never shows when they do not")

    # A própria prova tem de reprovar um aviso que existe e não se vê.
    context, page, errors = fresh(browser, data, *[stored(c * 16, q, s) for c, q, s in zip("ab", demo["requests"], (OLD, NEW))])
    page.evaluate(mission, ["lying-altimeter", {}])
    expect(page.locator(ready)).to_be_visible(timeout=20000)
    for hidden in ("#caution { display: none }", "#caution { opacity: 0 }", "#caution { height: 8px; padding: 0; overflow: hidden }", "#caution { transform: translateY(-300px) }",
                   "#view-mission::after { content: ''; position: fixed; inset: 0; z-index: 9 }"):
        page.evaluate("(css) => { const s = document.createElement('style'); s.id = 'mutant'; s.textContent = css; document.head.append(s); }", hidden)
        assert page.evaluate(CAUTION)["seen"] == 0, f"the check does not notice: {hidden}"
        page.evaluate("document.getElementById('mutant').remove()")
    caution(page, "after the mutants", True)
    context.close()
    ok("the check fails when the caution is hidden, transparent, cut, covered or out of the window")


def journeys(browser, shots, data, ok):
    context, page, errors = opened(browser, (1440, 900), data)
    page.locator('[data-session="seaplane"]').click()
    expect(play.radio(page, "Vehicle", "pelicano")).to_have_attribute("aria-checked", "true")
    expect(play.radio(page, "World", "ilhas")).to_have_attribute("aria-checked", "true")
    ok("a session on Home opens Play with its whole setup and starts nothing")

    go(page, "missions")
    expect(page.locator("#view-missions [data-included]")).to_have_count(len(FIXTURES))
    expect(page.locator("#view-missions .note-off")).to_be_visible()
    assert page.locator("#view-missions .ml-rest").count() > 5
    expect(page.locator("#view-missions .ml-rest button:not(:disabled)")).to_have_count(0)
    ok("Missions separates what can be watched from what this computer has no recording of")

    for x in ("included-medium-leo-5005", "included-guarded-gnss-5002"):
        go(page, "missions")
        page.locator(f'[data-included="{x}"] [data-action=launch]').click()
        expect(page.locator("#view-mission .pl-stage")).to_be_visible(timeout=20000)
        expect(page.locator("#view-mission .ktag-recorded").first).to_be_visible()
        clock = page.locator("#view-mission .pl-time")
        # A mission starts by itself once its scene is ready; pressing the button earlier would pause it.
        expect(page.locator("#view-mission .pl-play")).to_have_attribute("aria-label", "Pause", timeout=20000)
        before = clock.inner_text()
        page.wait_for_function("(t) => document.querySelector('#view-mission .pl-time').textContent !== t", arg=before)
        page.wait_for_timeout(500)
        page.screenshot(path=str(shots / f"player-{x}.png"))
        page.locator("#view-mission .pl-range").evaluate("(e) => { e.value = e.max; e.dispatchEvent(new Event('input')); }")
        page.wait_for_timeout(500)
        page.screenshot(path=str(shots / f"player-{x}-end.png"))
    ok("an included mission plays, scrubs to its end and is marked as recorded")

    page.locator("#view-mission [data-action=analyse]").first.click()
    expect(page.locator("#view-run .page-head, #view-run .busy-overlay")).to_have_count(0, timeout=20000)
    page.wait_for_timeout(700)
    page.screenshot(path=str(shots / "analyse-included.png"))
    go(page, "compare")
    page.locator("[data-action=compare-included]").click()
    expect(page.locator("#view-compare .page-head, #view-compare .busy-overlay")).to_have_count(0, timeout=20000)
    page.wait_for_timeout(900)
    page.screenshot(path=str(shots / "compare-included.png"))
    go(page, "lab")
    page.locator('#view-lab [data-included="included-guarded-gnss-5002"]').click()
    expect(page.locator("#view-lab .lab-head")).to_be_visible(timeout=20000)
    expect(page.locator("#view-lab .note-off").first).to_be_visible()
    page.screenshot(path=str(shots / "lab-included.png"))
    ok("an included run opens in Analyse, Compare and Experiment")

    go(page, "library")
    for tab in ("runs", "scenarios", "comparisons", "sessions"):
        page.locator(f'#view-library [data-tab="{tab}"]').click()
        expect(page.locator(f'#view-library [data-tab="{tab}"]')).to_have_attribute("aria-selected", "true")
        page.wait_for_timeout(200)
        page.screenshot(path=str(shots / f"recordings-{tab}.png"))
    expect(page.locator("#view-library .rec")).to_have_count(len(play.RECORDINGS))
    clean(page, errors)
    ok("Recordings holds sessions, runs, scenarios and comparisons; nothing was computed or started anywhere")
    context.close()

    context, page, errors = opened(browser, (1440, 900), data, execution={"allowed": True, "reason": None})
    go(page, "missions")
    expect(page.locator("#view-missions .ml-card").nth(len(FIXTURES))).to_be_visible()
    expect(page.locator("#view-missions .note-off")).to_have_count(0)
    clean(page, errors)
    context.close()
    ok("a build that may compute shows every mission and no suspension note")

    context, page, errors = opened(browser, (1440, 900), data, available=False)
    page.locator("#view-home [data-action=play]").click()
    expect(page.locator(".play-absent h1")).to_be_visible()
    page.screenshot(path=str(shots / "play-absent.png"))
    go(page, "library")
    expect(page.locator("#view-library .lib-play")).to_contain_text("not installed")
    clean(page, errors)
    context.close()
    ok("without the Horizonte module, Play and Recordings explain what is missing")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--catalogs", type=Path, required=True, help="folder with the saved describe output of each host")
    parser.add_argument("--out", type=Path, required=True, help="folder for the captures")
    parser.add_argument("--part", choices=["tour", "journeys", "lookups", "versions", "states", "all"], default="all")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    args.out.mkdir(parents=True, exist_ok=True)
    done, faults = [], []

    def ok(name):
        done.append(name)
        print("ok", len(done), name, flush=True)

    files_agree()
    ok("included recordings equal the repository's fixtures; Home lists the launcher's ready-made sessions")
    data = catalogues(args.catalogs)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        if args.part in ("tour", "all"):
            for size in SIZES:
                for scheme in ("dark", "light"):
                    faults += tour(browser, args.out, data, size, scheme)
            for fault in faults:
                print("FAULT", json.dumps(fault, ensure_ascii=False))
            assert not faults, f"{len(faults)} pages do not fit or cannot be read"
            ok(f"{len(PAGES)} pages open, fit and keep 4.5:1 text contrast at {len(SIZES)} sizes in both themes")
        if args.part in ("journeys", "all"):
            journeys(browser, args.out, data, ok)
        if args.part in ("lookups", "all"):
            lookups(browser, args.out, data, ok)
        if args.part in ("versions", "all"):
            versions(browser, args.out, data, ok)
        if args.part in ("states", "all"):
            states(browser, args.out, data, ok)
        browser.close()
    print(f"{len(done)} checks passed; captures in {args.out}")


if __name__ == "__main__":
    main()
