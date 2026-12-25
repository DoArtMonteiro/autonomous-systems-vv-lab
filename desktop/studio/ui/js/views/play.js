// Play: the playable simulation as a page of the Studio. Choose a vehicle, a world, a
// scenario and a control mode, then start it (or watch a demonstration), and replay recordings. The
// catalogue, the authorisation status and the recordings come from the launcher through the shell;
// the simulator runs in its own window. Nothing here can approve a live session: the page shows the
// status and the command the owner runs.

import { api } from '../api.js';
import { h, replace, icon, prose } from '../dom.js';
import { modal, toast, errorText } from '../ui.js';
import { state } from '../store.js';
import { kindChip } from '../kinds.js';
import { byId, durationText, grouped, kindOf, outcomeText, resolve, scenariosOf, whenText, worldReason } from '../horizon-select.js';

const PRESETS = [['fluido', 'Smooth'], ['equilibrado', 'Balanced'], ['qualidade', 'Quality']];
const ORIGIN_SHORT = { real: 'Real', inspired: 'Inspired', original: 'Fictional' };
const POLL_MS = 1500;

let root;
let navigate = () => {};
let onSessions = null; // redraws the Recordings page, while it is open
let data = null; // the launcher's state
let choice = null;
let wanted = null; // what the person last asked for, kept while another vehicle forces a fallback
let els = null; // the built page
let reading = null; // the state read in progress, if any
let loadError = '';
let running = null; // { action, text }
let notice = '';
let failure = '';
/** The last read of the state failed. A later good read clears it, but not a session failure. */
let readFailure = '';
let fresh = new Set(); // recordings made since the page was opened or the last session
let readAt = 0;
let presetChanges = 0; // a state read begun before a change must not put the old preset back

export function initPlay(el, nav) {
  root = el;
  navigate = nav;
  window.addEventListener('focus', () => {
    // The owner approves in another window: read the status again when this one is back.
    if (!root.hidden && data && !running && Date.now() - readAt > 5000) refresh();
  });
}

/** opts.pick: the id of a ready-made session to set up. It chooses; it starts nothing. */
export async function showPlay(opts) {
  if (state.horizon === undefined) { drawLoading(); await state.horizonChecked; }
  if (!state.horizon) { await drawAbsent(); return; }
  if (!els) {
    if (reading) return;
    drawLoading();
    await refresh();
  }
  const wish = opts && opts.pick && data && byId(data.catalogue.featured, opts.pick);
  if (wish && !running) pick(wish);
  followSession();
}

// ----------------------------------------------------------------------------- not installed

/** The page while the simulator module is absent or damaged: what it is, and how to add it. */
async function drawAbsent() {
  els = null; // The page is rebuilt when the module comes back.
  const why = h('p', { class: 'dim', role: 'status' }, 'Checking the module…');
  const act = h('button', { type: 'button', class: 'btn btn-primary btn-lg', dataset: { act: 'install' }, disabled: true, onclick: async () => {
    act.disabled = true;
    act.classList.add('is-busy');
    try {
      // The shell asks for the file and shows its SHA-256 for confirmation; null means cancelled.
      if (await api.horizonModuleInstall()) {
        const now = await api.horizonRunning();
        state.horizon = !!now.available;
        if (state.horizon) { toast('Horizonte is installed. Every file matches its manifest.', 'ok'); showPlay(); return; }
      }
    } catch (e) { toast(errorText(e), 'error', 9000); }
    act.classList.remove('is-busy');
    act.disabled = false;
  } }, 'Install from a file…');
  replace(root, h('div', { class: 'play-absent' },
    h('img', { src: 'img/session-drive.jpg', alt: '', draggable: 'false' }),
    h('div', { class: 'play-absent-say' },
      h('h1', null, 'Play needs the Horizonte module'),
      h('p', null, 'Horizonte is the simulator you drive and fly in. It is a separate download because of its size, and it is installed from a file: the Studio checks every part of it and never uses the network.'),
      why,
      h('div', { class: 'row' }, act, h('button', { type: 'button', class: 'btn btn-lg', onclick: () => navigate('explore') }, 'Try Salt Crossing instead')),
      h('p', { class: 'dim small' }, 'Salt Crossing is a small drive built into the Studio. It needs nothing else.'))));
  try {
    const s = await api.horizonModuleStatus();
    why.textContent = s.installed && !s.verified ? `The installed module was refused: ${s.reason || 'a file does not match its manifest.'}` : 'Choose the module file (vv-horizon-….zip) that comes with the release. Keep its .sha256 file in the same folder.';
    act.disabled = false;
  } catch (e) { why.textContent = `The module cannot be installed here. ${errorText(e)}`; }
}

/** Ctrl+Enter: the page's primary action. */
export function playPrimary() {
  if (data && !running) start(data.authorised ? 'play' : 'demo');
}

// ----------------------------------------------------------------------------- previews

const urls = new Map();

/** A blob URL of a preview, or a rejection when there is none yet. */
export function previewUrl(kind, id) {
  const key = `${kind}-${id}`;
  if (!urls.has(key)) {
    const p = api.horizonImage(kind, id).then((bytes) => URL.createObjectURL(new Blob([bytes], { type: 'image/jpeg' })));
    p.catch(() => urls.delete(key));
    urls.set(key, p);
  }
  return urls.get(key);
}

/** An image frame that stays a deliberate, labelled tile while there is no preview. */
function picture(kind, id, name, cls) {
  const initials = String(name || id).split(/[\s-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join('').toUpperCase();
  const frame = h('span', { class: ['pic', cls], dataset: { state: 'loading', preview: `${kind}-${id}` }, 'aria-hidden': 'true' },
    h('span', { class: 'pic-none' }, h('b', null, initials), h('i', null, 'No preview yet')));
  previewUrl(kind, id).then((src) => {
    const img = h('img', { alt: '', src, draggable: 'false' });
    img.addEventListener('load', () => { frame.dataset.state = 'ok'; });
    img.addEventListener('error', () => { frame.dataset.state = 'none'; img.remove(); });
    frame.append(img);
  }, () => { frame.dataset.state = 'none'; });
  return frame;
}

// ----------------------------------------------------------------------------- data

/** Reads the launcher's state. Calls made while a read is running share it: each one is a new
    process, and with an approved profile it hashes the renderer and every asset. */
function refresh() {
  if (!reading) {
    reading = read().finally(() => { reading = null; drawBar(); });
    drawBar();
  }
  return reading;
}

async function read() {
  try {
    const changes = presetChanges;
    const next = await api.horizonState();
    if (changes !== presetChanges) next.graphics = data.graphics;
    readAt = Date.now();
    const rebuilt = !data || JSON.stringify(data.catalogue) !== JSON.stringify(next.catalogue);
    data = next;
    loadError = readFailure = '';
    if (rebuilt || !els) {
      const first = resolve(data.catalogue, choice || data.last || {});
      choice = first.choice;
      wanted = { ...choice };
      build();
    } else update();
  } catch (e) {
    if (!els) { loadError = e.message; drawError(); }
    else { readFailure = `The status could not be read again. ${e.message}`; drawBar(); }
  }
}

function drawLoading() {
  replace(root, h('div', { class: 'play-wait', role: 'status' }, h('p', null, 'Reading the catalogue and the recordings…'), h('div', { class: 'startup-bar', 'aria-hidden': 'true' }, h('span'))));
}

function drawError() {
  replace(root, h('div', { class: 'play-wait', role: 'alert' },
    h('h1', null, 'The playable simulation did not answer'),
    h('p', { class: 'error-text mono' }, loadError),
    h('button', { type: 'button', class: 'btn btn-primary', onclick: () => { drawLoading(); refresh(); } }, 'Try again')));
}

// ----------------------------------------------------------------------------- choosing

function choose(field, value) {
  const vehicleChange = field === 'vehicle';
  if (!vehicleChange) wanted[field] = value;
  else wanted.vehicle = value;
  // A new vehicle starts from what the person asked for, so a forced fallback is not remembered.
  const next = resolve(data.catalogue, vehicleChange ? wanted : { ...choice, [field]: value });
  choice = next.choice;
  notice = next.notices.join(' ');
  failure = '';
  update();
}

const same = (setup) => ['vehicle', 'world', 'scenario', 'mode'].every((k) => setup[k] === choice[k]);

/** Takes a whole setup, from a ready-made session or a recording. */
function pick(setup) {
  const next = resolve(data.catalogue, { ...setup, mode: setup.mode || choice.mode });
  choice = next.choice;
  wanted = { ...choice };
  notice = next.notices.join(' ');
  failure = '';
  update();
}

function radio(group, value, attrs, ...children) {
  return h('button', {
    type: 'button', role: 'radio', 'aria-checked': 'false', tabindex: '-1', dataset: { value },
    onclick: (e) => { if (e.currentTarget.getAttribute('aria-disabled') !== 'true') choose(group, value); },
    ...attrs,
  }, ...children);
}

/** Marks the checked option and keeps exactly it in the tab order. */
function check(group, value) {
  for (const b of group.querySelectorAll('[role="radio"]')) {
    const on = b.dataset.value === value;
    b.setAttribute('aria-checked', String(on));
    b.tabIndex = on ? 0 : -1;
  }
}

function originBadge(origin, full) {
  return h('span', { class: ['origin', `origin-${origin}`] }, h('span', { class: 'origin-mark', 'aria-hidden': 'true' }), full ? data.catalogue.origins[origin] || origin : ORIGIN_SHORT[origin] || origin);
}

// ----------------------------------------------------------------------------- page

function build() {
  const cat = data.catalogue;
  const vehicles = h('div', { class: 'play-roster', role: 'radiogroup', 'aria-label': 'Vehicle' },
    grouped(cat).map((g) => h('div', { class: 'play-cat', role: 'group', 'aria-labelledby': `cat-${g.id}` },
      h('h3', { id: `cat-${g.id}` }, g.name),
      g.vehicles.map((v) => radio('vehicle', v.id, { class: 'veh', title: v.summary },
        picture('vehicle', v.id, v.name, 'veh-pic'),
        h('span', { class: 'veh-text' },
          h('span', { class: 'veh-name' }, v.name),
          originBadge(v.origin),
          h('span', { class: 'veh-sum' }, v.summary)))))));

  const worlds = h('div', { class: 'play-worlds', role: 'radiogroup', 'aria-label': 'World' },
    cat.worlds.map((w) => radio('world', w.id, { class: 'world' },
      h('span', { class: 'world-shot' }, picture('world', w.id, w.name, 'world-pic'),
        h('span', { class: 'world-check', 'aria-hidden': 'true' }, icon('check')),
        h('span', { class: 'world-why' }),
        h('span', { class: 'world-caption' }, h('span', { class: 'world-name' }, w.name), h('span', { class: 'world-place' }, w.place))))));

  // Ready-made sessions: one press sets vehicle, world, scenario and control. Nothing starts yet.
  const picks = h('div', { class: 'play-picks', role: 'group', 'aria-label': 'Ready-made sessions' },
    (cat.featured || []).map((f) => h('button', { type: 'button', class: 'pick', dataset: { pick: f.id }, 'aria-pressed': 'false', onclick: () => pick(f) },
      picture('vehicle', f.vehicle, f.title, 'pick-pic'),
      h('span', { class: 'pick-text' }, h('b', null, f.title), h('span', null, f.summary)))));

  const hero = h('header', { class: 'play-hero' });
  const worldLine = h('p', { class: 'play-line', id: 'world-line' });
  const scenarios = h('div', { class: 'play-chips', role: 'radiogroup', 'aria-label': 'Scenario' });
  const scenarioLine = h('p', { class: 'play-line' });
  const modes = h('div', { class: 'play-chips', role: 'radiogroup', 'aria-label': 'Control' },
    cat.modes.map((m) => radio('mode', m.id, { class: 'chip-opt' }, m.name)));
  const modeLine = h('p', { class: 'play-line' });
  const about = h('aside', { class: 'play-about', id: 'play-about', 'aria-label': 'About the chosen vehicle', tabindex: '-1' });
  const bar = h('footer', { class: 'play-launch', 'aria-label': 'Start' });

  // The live region and what follows it: the region stays in the page, so its changes are announced.
  const live = h('div', { class: 'play-live', role: 'status', 'aria-live': 'polite' });
  const controls = h('div', { class: 'play-controls' });
  bar.append(live, controls);

  els = { picks, vehicles, worlds, hero, worldLine, scenarios, scenarioLine, modes, modeLine, about, bar, live, controls, shown: null };

  replace(root, h('div', { class: 'play' },
    h('aside', { class: 'play-rail', 'aria-label': 'Vehicles' }, h('h2', { class: 'pane-title' }, 'Choose a vehicle'), vehicles),
    h('div', { class: 'play-col' },
      h('div', { class: 'play-scroll' },
        h('section', { class: 'play-main', 'aria-label': 'Your session' },
          hero,
          (cat.featured || []).length ? h('section', { class: 'play-sec play-sec-picks' }, h('h2', { class: 'pane-title' }, 'Start here'), picks) : null,
          h('div', { class: 'play-setup' },
            h('section', { class: 'play-sec play-sec-world' }, h('h2', { class: 'pane-title' }, 'World'), worlds, worldLine),
            h('section', { class: 'play-sec' }, h('h2', { class: 'pane-title' }, 'Scenario'), scenarios, scenarioLine),
            h('section', { class: 'play-sec' }, h('h2', { class: 'pane-title' }, 'Control'), modes, modeLine))),
        about),
      bar)));
  update();
}

function update() {
  const cat = data.catalogue;
  const vehicle = byId(cat.vehicles, choice.vehicle);
  const world = byId(cat.worlds, choice.world);
  const kind = kindOf(cat, vehicle);

  check(els.vehicles, choice.vehicle);
  for (const b of els.worlds.querySelectorAll('[role="radio"]')) {
    const why = worldReason(vehicle, b.dataset.value);
    b.classList.toggle('is-off', !!why);
    if (why) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled');
    const world = byId(cat.worlds, b.dataset.value);
    replace(b.querySelector('.world-why'), why || null);
    replace(b.querySelector('.world-place'), why ? 'Unavailable' : world.place);
  }
  check(els.worlds, choice.world);

  const list = scenariosOf(cat, vehicle);
  if (els.shown !== vehicle.id) {
    replace(els.scenarios, list.map((s) => radio('scenario', s.id, { class: 'chip-opt' }, s.name)));
    heroFor(vehicle, kind);
    aboutFor(vehicle);
    els.shown = vehicle.id;
    els.vehicles.querySelector(`[data-value="${vehicle.id}"]`).scrollIntoView({ block: 'nearest' });
  }
  check(els.scenarios, choice.scenario);
  check(els.modes, choice.mode);
  for (const b of els.picks.children) b.setAttribute('aria-pressed', String(same(byId(cat.featured, b.dataset.pick))));

  const scenario = byId(list, choice.scenario);
  const mode = byId(cat.modes, choice.mode);
  replace(els.worldLine, h('b', null, `${world.name}, ${world.place}.`), ` ${world.summary} `, h('span', { class: 'dim' }, world.kind === 'fictional' ? 'Fictional terrain.' : 'Illustrative terrain, not survey data.'));
  replace(els.scenarioLine, scenario ? scenario.summary : '');
  replace(els.modeLine, mode ? mode[kind] : '', data.authorised ? null : h('span', { class: 'dim' }, ' Applies to live sessions.'));
  drawBar();
}

function heroFor(vehicle, kind) {
  const category = byId(data.catalogue.categories, vehicle.category);
  replace(els.hero,
    picture('vehicle', vehicle.id, vehicle.name, 'hero-pic'),
    h('div', { class: 'hero-text' },
      h('h1', null, vehicle.name),
      h('p', { class: 'hero-kind' }, `${category ? category.name : vehicle.category}. ${kind === 'fly' ? 'You fly it.' : 'You drive it.'}`),
      h('p', { class: 'hero-origin' }, originBadge(vehicle.origin, true), h('span', null, vehicle.origin_note)),
      h('button', { type: 'button', class: 'hero-more', onclick: () => {
        const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
        els.about.focus({ preventScroll: true });
        els.about.scrollIntoView({ block: 'start', behavior: calm ? 'auto' : 'smooth' });
      } }, 'Facts and limits ', h('span', { 'aria-hidden': 'true' }, '↓'))));
}

function aboutFor(vehicle) {
  const cat = data.catalogue;
  const names = scenariosOf(cat, vehicle).map((s) => s.name);
  const open = cat.worlds.filter((w) => !worldReason(vehicle, w.id)).length;
  replace(els.about,
    h('p', { class: 'about-lead' }, vehicle.summary),
    h('dl', { class: 'about-facts' }, (vehicle.facts || []).map(([k, v]) => h('div', null, h('dt', null, k), h('dd', null, v)))),
    h('h3', null, 'Appearance'),
    h('p', null, originBadge(vehicle.origin, true)),
    h('p', null, vehicle.origin_note),
    h('h3', null, 'How it behaves'),
    h('p', null, vehicle.behaviour),
    h('h3', null, 'Supports'),
    h('p', null, `${names.join(', ')}.`),
    h('p', null, `Control: ${cat.modes.map((m) => m.name).join(', ')}.`),
    h('p', null, open === cat.worlds.length ? `All ${open} worlds.` : `${open} of ${cat.worlds.length} worlds.`),
    h('p', { class: 'about-notice', role: 'note' }, prose(cat.notice)),
    h('p', { class: 'about-credit' }, vehicle.credit));
}

// ----------------------------------------------------------------------------- launch bar

function drawBar() {
  if (onSessions) onSessions();
  if (!els || !els.bar) return;
  const cat = data.catalogue;
  const had = els.bar.contains(document.activeElement) ? document.activeElement.dataset.act : null;
  const vehicle = byId(cat.vehicles, choice.vehicle);
  const world = byId(cat.worlds, choice.world);
  const scenario = byId(cat.scenarios, choice.scenario);
  const mode = byId(cat.modes, choice.mode);
  const busy = !!running;
  const preset = (data.graphics && data.graphics.preset) || 'equilibrado';
  const recordings = data.recordings || [];

  const select = h('select', { class: 'select', dataset: { act: 'graphics' }, disabled: busy, onchange: (e) => setGraphics(e.target.value) },
    PRESETS.map(([id, name]) => h('option', { value: id, selected: id === preset }, name)));

  const demo = h('button', { type: 'button', class: ['play-btn', data.authorised ? '' : 'play-btn-main'], dataset: { act: 'demo' }, disabled: busy, onclick: () => start('demo') }, data.authorised ? 'Watch demo' : [icon('play'), 'Watch demo']);
  const go = data.authorised ? h('button', { type: 'button', class: 'play-btn play-btn-main', dataset: { act: 'play' }, disabled: busy, onclick: () => start('play'), 'aria-keyshortcuts': 'Control+Enter' }, icon('play'), 'Start') : null;

  let message = null;
  if (running) {
    message = h('p', { class: 'play-msg is-running' }, h('span', { class: 'pulse', 'aria-hidden': 'true' }), h('span', null, h('b', null, running.text), ' Running in the simulator window. Close that window to come back.'));
  } else if (data.busy) {
    message = h('p', { class: 'play-msg is-notice' }, icon('info'), h('span', null, 'A simulator window from an earlier session is still open. Close it to start another.'));
  } else if (failure || readFailure) {
    message = h('p', { class: 'play-msg is-error', role: 'alert' }, icon('warn'), h('span', null, discreet(failure || readFailure)));
  } else if (notice) {
    message = h('p', { class: 'play-msg is-notice' }, icon('info'), h('span', null, notice));
  } else if (fresh.size) {
    message = h('p', { class: 'play-msg is-new' }, icon('check'), h('span', null, fresh.size === 1 ? 'A new recording was saved. ' : `${fresh.size} new recordings were saved. `,
      h('button', { type: 'button', class: 'link', dataset: { act: 'new' }, onclick: openRecordings }, 'Show it')));
  }

  const approval = data.authorised ? null : h('div', { class: 'play-approval' },
    h('p', null, h('b', null, 'Live control is not authorised.'), ` ${discreet(data.authorisation)}`),
    h('p', null, 'To drive or fly yourself, run ', h('code', null, discreet(data.approve_command)), ' in your own terminal. The Studio cannot approve it.'),
    h('span', { class: 'play-approval-act' },
      h('button', { type: 'button', class: 'link', dataset: { act: 'copy' }, onclick: (e) => copy(e.currentTarget) }, 'Copy command'),
      h('button', { type: 'button', class: 'link', dataset: { act: 'check' }, disabled: !!reading, onclick: () => refresh() }, reading ? 'Checking…' : 'Check again')));

  // Only a changed message touches the live region, so a redraw does not announce it again.
  if (els.live.textContent !== (message ? message.textContent : '')) replace(els.live, message);
  replace(els.controls,
    approval,
    h('div', { class: 'play-bar-row' },
      h('div', { class: 'play-recap' },
        h('b', null, `${vehicle.name} · ${world.name}`),
        h('span', null, `${scenario ? scenario.name : ''} · ${mode ? mode.name : ''}`),
        h('span', { class: 'play-honest' }, kindChip(data.authorised ? 'live' : 'demo'), data.authorised ? ' Approximate physics, no validated model' : ' Follows a script; it ignores new destinations')),
      h('div', { class: 'play-actions' },
        h('label', { class: 'play-gfx' }, h('span', null, 'Graphics'), select),
        h('button', { type: 'button', class: 'play-btn play-btn-quiet', dataset: { act: 'recordings' }, 'aria-haspopup': 'dialog', onclick: openRecordings },
          icon('replay'), 'Recordings ', h('span', { class: 'count' }, String(recordings.length))),
        demo, go)));
  if (had) {
    const back = els.bar.querySelector(`[data-act="${had}"]:not(:disabled)`);
    if (back) back.focus();
  }
}

/** Text for the screen without the account name in it; the copied command keeps the real path. */
const discreet = (text) => String(text || '').replace(/[A-Za-z]:[\\/]Users[\\/][^\\/]+/g, '%USERPROFILE%');

async function copy(button) {
  try {
    await navigator.clipboard.writeText(data.approve_command);
    button.textContent = 'Copied';
  } catch {
    button.textContent = 'Select the command to copy it';
  }
}

async function setGraphics(preset) {
  const before = data.graphics;
  data.graphics = { preset };
  presetChanges += 1;
  failure = '';
  try {
    await api.horizonGraphics(preset);
  } catch (e) {
    data.graphics = before;
    failure = `Graphics preset not saved. ${e.message}`;
  }
  drawBar();
}

// ----------------------------------------------------------------------------- sessions

function sessionText(action) {
  const cat = data.catalogue;
  if (action === 'replay') return 'Replaying a recording. It shows what happened and takes no commands.';
  const what = `${byId(cat.vehicles, choice.vehicle).name} on ${byId(cat.worlds, choice.world).name}.`;
  return action === 'demo' ? `Scripted demo: ${what} It cannot respond to a new destination.` : what;
}

/** Runs one session: the call returns when its window closes, then the recordings are read again. */
async function session(action, call) {
  if (running) return;
  const before = new Set((data.recordings || []).map((r) => r.id));
  running = { action, text: sessionText(action) };
  failure = '';
  notice = '';
  fresh = new Set();
  drawBar();
  try {
    await call();
  } catch (e) {
    failure = e.message;
  }
  await finished(before);
}

async function finished(before) {
  running = null;
  // A read begun before the session ended would miss its recording: wait it out and read again.
  if (reading) await reading;
  await refresh();
  fresh = new Set((data.recordings || []).map((r) => r.id).filter((id) => !before.has(id)));
  drawBar();
}

const start = (action) => session(action, () => api.horizonStart(action, { ...choice }));

/** A session that outlived the page (a reload) is shown as running until it ends. */
async function followSession() {
  if (!data || running) return;
  let status;
  try { status = await api.horizonRunning(); } catch { return; }
  if (!status.running || running) return;
  const before = new Set((data.recordings || []).map((r) => r.id));
  running = { action: status.action, text: 'A session is open.' };
  drawBar();
  while (status.running) {
    await new Promise((r) => setTimeout(r, POLL_MS));
    try { status = await api.horizonRunning(); } catch { break; }
  }
  await finished(before);
}

// ----------------------------------------------------------------------------- recordings

function recordingRow(r, close, away) {
  const cat = data.catalogue;
  const name = (list, id) => (byId(list, id) || {}).name || id || 'Unknown';
  const title = `${name(cat.vehicles, r.vehicle)} · ${name(cat.worlds, r.world)}`;
  const earlier = /^m2[567]\//.exec(r.id);
  const facts = [r.scenario && name(cat.scenarios, r.scenario), whenText(r.started), durationText(r.seconds), outcomeText(r.outcome)].filter(Boolean);
  return h('li', { class: ['rec', fresh.has(r.id) ? 'is-new' : ''], dataset: { recording: r.id } },
    picture('vehicle', r.vehicle || 'unknown', name(cat.vehicles, r.vehicle), 'rec-pic'),
    h('span', { class: 'rec-text' },
      h('span', { class: 'rec-title' }, title,
        fresh.has(r.id) ? h('span', { class: 'rec-tag rec-tag-new' }, 'New') : null,
        r.complete === false ? h('span', { class: 'rec-tag' }, 'Incomplete') : null,
        earlier ? h('span', { class: 'rec-tag' }, `${earlier[0].slice(0, -1).toUpperCase()} recording`) : null),
      h('span', { class: 'rec-facts' }, facts.join(' · '))),
    h('button', { type: 'button', class: 'btn btn-quiet', disabled: !!running, 'aria-label': `Use the setup of ${title}, ${whenText(r.started)}`, title: 'Choose the same vehicle, world and scenario', onclick: () => { close(); pick(r); if (away) navigate('play'); } }, 'Use setup'),
    h('button', { type: 'button', class: 'btn', disabled: !!running, 'aria-label': `Replay ${title}, ${whenText(r.started)}`, onclick: () => { close(); session('replay', () => api.horizonReplay(r.id)); } }, icon('replay'), 'Replay'));
}

function openRecordings() {
  const list = data.recordings || [];
  let dialog = null;
  const body = list.length
    ? h('ul', { class: 'recs' }, list.map((r) => recordingRow(r, () => dialog.close())))
    : h('p', { class: 'empty' }, data.authorised ? 'No recordings yet. Start a session and it is recorded.' : 'No recordings yet. Live sessions are recorded once they are authorised.');
  dialog = modal({ title: 'Recordings', body, wide: true });
  dialog.box.classList.add('play-recordings');
  if (list.length) {
    const first = dialog.box.querySelector('.rec.is-new .btn') || dialog.box.querySelector('.rec .btn:not(:disabled)');
    if (first) setTimeout(() => first.focus(), 10);
  }
}

/** The Play sessions as a panel of the Recordings page. It lists and replays; it cannot start one. */
export async function mountSessions(host) {
  const draw = () => {
    if (!host.isConnected) { onSessions = null; return; }
    if (state.horizon === undefined) { replace(host, h('p', { class: 'empty', role: 'status' }, 'Checking the simulator…')); return; }
    if (!state.horizon) {
      replace(host, h('p', { class: 'empty' }, 'Play sessions are recorded by the Horizonte module, which is not installed.'), h('button', { type: 'button', class: 'btn', onclick: () => navigate('play') }, 'About the module'));
      return;
    }
    if (!data) { replace(host, h('p', { class: loadError ? 'error-text' : 'empty', role: 'status' }, loadError || 'Reading the recordings…')); return; }
    const list = data.recordings || [];
    const message = running ? running.text : discreet(failure || readFailure);
    replace(host,
      message ? h('p', { class: ['play-msg', running ? 'is-running' : 'is-error'], role: running ? 'status' : 'alert' }, running ? h('span', { class: 'pulse', 'aria-hidden': 'true' }) : icon('warn'), h('span', null, message)) : null,
      list.length ? h('ul', { class: 'recs' }, list.map((r) => recordingRow(r, () => {}, true)))
        : h('p', { class: 'empty' }, 'No Play session is recorded yet. Every session you drive or fly yourself is kept here. Scripted demos are not.'),
      list.length ? null : h('button', { type: 'button', class: 'btn btn-primary', onclick: () => navigate('play') }, 'Go to Play'));
  };
  onSessions = draw;
  draw();
  if (state.horizon === undefined) { await state.horizonChecked; draw(); }
  if (state.horizon && !data) { await refresh(); draw(); }
  followSession();
}
