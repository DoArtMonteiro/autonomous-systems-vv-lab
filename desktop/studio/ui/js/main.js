// Entry point: startup state while the platform starts in the shell, theme, routing between the five
// sections and their pages, global keyboard shortcuts and the command palette.

import { api, logUiError } from './api.js';
import { h, clear, prose } from './dom.js';
import { state, loadPrefs, pref, on, emit, visibleDomains } from './store.js';
import { showHelp, palette, toast, errorText } from './ui.js';
import { initPrepare, showPrepare, runMission, startDemo, openSaved } from './views/prepare.js';
import { initRun, showRun, runKey, rethemeRun, runWorkspace } from './views/run.js';
import { initCompare, showCompare, compareKey, rethemeCompare } from './views/compare.js';
import { initLibrary, showLibrary } from './views/library.js';
import { initSettings, showSettings } from './views/settings.js';
import { initDiscover, showDiscover, rethemeDiscover } from './views/discover.js';
import { refOfHash } from './investigation-status.js';
import { initHome, showHome } from './views/home.js';
import { initMissions, showMissions } from './views/missions.js';
import { initPlayer, showPlayer, leavePlayer, playerKey, rethemePlayer, playerState } from './views/player.js';
import { initLab, showLab, labState } from './views/lab.js';
import { initVehicles, showVehicles } from './views/vehicles.js';
import { initAtlas, showAtlas } from './views/atlas.js';
import { initPlay, showPlay, playPrimary } from './views/play.js';
import { cautionFor, suspended, SUSPENDED_TITLE } from './runs.js';
import { EXPERIENCES } from './experiences.js';
import { summarySafetyText } from './requirements.js';

const VIEWS = ['home', 'play', 'explore', 'missions', 'mission', 'vehicles', 'environments', 'library', 'discover', 'run', 'compare', 'lab', 'prepare', 'settings'];
/** Every page belongs to one section of the top bar; keyboard digits 1 to 6 open the sections. */
const SECTION = { home: 'home', play: 'play', explore: 'play', missions: 'missions', mission: 'missions', vehicles: 'missions', environments: 'missions', library: 'recordings', discover: 'lab', run: 'lab', compare: 'lab', lab: 'lab', prepare: 'lab', settings: 'settings' };
const DIGITS = ['home', 'play', 'missions', 'library', 'discover', 'settings'];
/** Pages that work while the simulation platform is starting or failed to start. */
const STANDALONE = new Set(['home', 'play', 'explore']);
let currentView = null;

// ----------------------------------------------------------------------------- theme

const dark = matchMedia('(prefers-color-scheme: dark)');
function applyTheme() {
  const t = pref('theme');
  const resolved = t === 'light' || t === 'dark' ? t : dark.matches ? 'dark' : 'light';
  if (document.documentElement.dataset.theme !== resolved) {
    document.documentElement.dataset.theme = resolved;
    emit('theme', resolved);
  }
}
dark.addEventListener('change', applyTheme);
on('prefs', ({ key }) => { if (key === 'theme') applyTheme(); });
on('theme', () => { rethemeRun(); rethemeCompare(); rethemeDiscover(); rethemePlayer(); });

// ----------------------------------------------------------------------------- routing

window.addEventListener('message', async event => {
  const frame = document.querySelector('#view-explore iframe');
  if (!frame || event.source !== frame.contentWindow || event.data?.kind !== 'explore-recorded') return;
  const { samples, revision } = event.data;
  if (!Array.isArray(samples) || !samples.length || samples.length > 12000 || !Number.isSafeInteger(revision)) return;
  try {
    const checked = await window.__TAURI__.core.invoke('read_explore_positions', { samples });
    frame.contentWindow.postMessage({ revision, checked }, '*');
  } catch {
    frame.contentWindow.postMessage({ revision, checked: false }, '*');
  }
});

export async function navigate(view, opts) {
  if (!VIEWS.includes(view)) return;
  const frame = document.querySelector('#view-explore iframe');
  if (frame && view === 'explore' && !frame.src) frame.src = frame.dataset.src;
  if (frame && frame.src) frame.contentWindow.postMessage({ exploreActive: view === 'explore' }, '*');
  currentView = view;
  showCaution();
  gateStartup();
  if (view !== 'mission') leavePlayer();
  for (const v of VIEWS) document.getElementById(`view-${v}`).hidden = v !== view;
  markNavigation(view);
  try {
    if (view === 'home') showHome();
    else if (view === 'missions') showMissions(opts);
    else if (view === 'mission') await showPlayer(opts);
    else if (view === 'discover') await showDiscover(opts);
    else if (view === 'prepare') showPrepare();
    else if (view === 'run') await showRun(opts);
    else if (view === 'compare') await showCompare(opts);
    else if (view === 'library') await showLibrary(opts);
    else if (view === 'settings') showSettings();
    else if (view === 'lab') await showLab(opts);
    else if (view === 'vehicles') showVehicles();
    else if (view === 'environments') await showAtlas();
    else if (view === 'play') await showPlay(opts);
  } catch (e) {
    logUiError(`navigate ${view}: ${e && e.stack ? e.stack : JSON.stringify(e)}`);
    toast(errorText(e), 'error');
  }
}

/** The caution about the runs the current view shows together. It sits between the navigation and the views, so
 *  no density, fold, scroll or rebuild inside a view can take it off the screen. */
const caution = h('div', { class: 'caution', id: 'caution', role: 'note', hidden: true });
document.getElementById('view').before(caution);
function showCaution() {
  const said = cautionFor(currentView);
  caution.hidden = !said;
  clear(caution);
  if (said) caution.append(h('b', null, said[0]), ` ${said[1]}`);
}
on('together', showCaution);

// ----------------------------------------------------------------------------- startup

// The platform's startup and its failure cover only the pages that need a domain host.
let platformUp = false;
function gateStartup() {
  document.getElementById('startup').hidden = platformUp || STANDALONE.has(currentView);
}

/** Lights the section and the page, and shows the pages of a section that has more than one. */
function markNavigation(view) {
  const section = SECTION[view];
  for (const b of document.querySelectorAll('.nav-top')) {
    if (b.dataset.section !== section) b.removeAttribute('aria-current');
    else b.setAttribute('aria-current', b.dataset.view === view ? 'page' : 'true');
  }
  for (const b of document.querySelectorAll('.sub-btn')) {
    if (b.dataset.view === view) b.setAttribute('aria-current', 'page');
    else b.removeAttribute('aria-current');
  }
  // The player has its own header and a way back, and needs the height.
  const sub = document.getElementById('subnav');
  let any = false;
  for (const set of sub.querySelectorAll('.subnav-set')) {
    set.hidden = set.dataset.for !== section || view === 'mission';
    any = any || !set.hidden;
  }
  sub.hidden = !any;
  const notes = { play: 'Made to be played. Approximate physics, not evidence.', missions: 'Simulated runs, played back from their records.', lab: suspended() ? `${SUSPENDED_TITLE}. Stored runs stay open.` : 'Declared models, recomputable records.' };
  document.getElementById('subnav-note').textContent = notes[section] || '';
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function setStatus(text, cls) {
  const el = document.getElementById('platform-status');
  el.textContent = text;
  el.className = `status-dot ${cls || ''}`;
}

async function loadDomains() {
  const list = await api.listDomains();
  state.domains = list.domains;
  state.rejected = list.rejected;
  emit('domains');
}

async function refreshInfo() {
  state.info = await api.appInfo();
}

function startupFailed(title, detail, rejected) {
  const box = document.getElementById('startup');
  box.classList.add('failed');
  platformUp = false;
  document.getElementById('startup-text').textContent = title;
  const det = clear(document.getElementById('startup-detail'));
  if (detail) det.append(h('p', { class: 'error-text mono' }, detail));
  if (rejected && rejected.length) {
    det.append(h('h3', null, 'Rejected domain directories'), h('ul', null, rejected.map((r) => h('li', { class: 'small' }, h('span', { class: 'mono' }, r.dir), `: ${r.reason}`))));
  }
  det.append(h('p', { class: 'dim' }, 'Play and Home work without it.'), h('div', { class: 'row', style: { marginTop: '10px' } }, h('button', { type: 'button', class: 'btn btn-primary', onclick: async () => {
    box.classList.remove('failed');
    document.getElementById('startup-text').textContent = 'Restarting the platform…';
    clear(det);
    try { await api.restartPlatform(); } catch (e) { logUiError(`restart: ${e.message}`); }
    boot();
  } }, 'Restart the platform'), h('button', { type: 'button', class: 'btn', onclick: () => navigate('play') }, 'Go to Play')));
  setStatus('Simulator not started', 'bad');
  gateStartup();
  if (currentView === 'home') showHome();
}

async function boot() {
  const text = document.getElementById('startup-text');
  const t0 = performance.now();
  let info = null;
  for (;;) {
    try {
      info = await api.appInfo();
    } catch (e) {
      startupFailed('The desktop shell did not answer.', errorText(e));
      return;
    }
    if (info.ready || info.start_error) break;
    const s = (performance.now() - t0) / 1000;
    if (s > 2) text.textContent = `Starting the platform: discovering domain hosts and reading their catalogs (${s.toFixed(0)} s).`;
    if (s > 90) { startupFailed('The platform did not finish starting within 90 s.', 'See the studio log for details.'); return; }
    await sleep(150);
  }
  state.info = info;
  if (info.start_error) {
    startupFailed('The platform could not start.', info.start_error, []);
    return;
  }
  try {
    await loadDomains();
  } catch (e) {
    startupFailed('The domain list could not be read.', errorText(e));
    return;
  }
  const usable = state.domains.filter((d) => d.catalog);
  if (!usable.length) {
    startupFailed('No usable domain host was found.', state.domains.map((d) => `${d.manifest.id}: ${d.error}`).join('\n') || 'No domain directory was discovered.', state.rejected);
    return;
  }
  platformUp = true;
  gateStartup();
  const broken = state.domains.filter((d) => !d.catalog);
  setStatus('Models ready', 'ok');
  if (state.rejected.length || broken.length) toast(`${state.rejected.length + broken.length} domain${state.rejected.length + broken.length > 1 ? 's' : ''} could not be loaded; see Settings for the reasons.`, 'error', 8000);
  const ref = refOfHash(location.hash);
  if (ref) navigate('discover', { artifactRef: ref });
  else navigate(currentView || 'home');
}

on('prefs', ({ key }) => {
  if (key === 'showDeveloperDomains' && state.info) setStatus('Models ready', 'ok');
});

// ----------------------------------------------------------------------------- keyboard

function typing(e) {
  const t = e.target;
  if (!t || !t.closest) return false;
  if (t.closest('input, textarea, select, [contenteditable="true"]')) {
    return !(t.type === 'checkbox' || t.type === 'radio' || t.type === 'range');
  }
  return false;
}

function paletteItems() {
  const items = [];
  for (const b of document.querySelectorAll('.nav-btn')) items.push({ group: 'go to', title: b.textContent.trim(), run: () => navigate(b.dataset.view) });
  for (const x of EXPERIENCES) items.push({ group: 'mission', title: x.title, hint: x.summary, run: () => navigate('mission', { experienceId: x.id }) });
  for (const d of visibleDomains()) {
    if (!d.catalog) continue;
    for (const demo of d.catalog.demos) items.push({ group: 'demo', title: demo.title, hint: `${d.manifest.id}, in the analysis workspace`, run: () => startDemo(d.manifest.id, demo.id) });
  }
  if (!suspended()) items.push({ group: 'action', title: 'Run the mission being prepared', hint: 'Ctrl+Enter', run: () => { navigate('prepare'); runMission(); } });
  items.push({ group: 'action', title: 'Keyboard shortcuts', hint: '?', run: () => showHelp() });
  items.push({ group: 'action', title: 'Open library folder', run: () => api.reveal(null).catch((e) => toast(errorText(e), 'error')) });
  return items;
}

async function openPalette() {
  const items = paletteItems();
  try {
    const runs = await api.listRuns();
    for (const m of runs.slice(0, 300)) {
      items.push({ group: 'run', title: m.label || `${m.summary.scenario} · ${m.summary.controller} · seed ${m.summary.seed}`, hint: `${m.run_id} · ${m.summary.faults.length ? `${m.summary.faults.join(' + ')} · ` : ''}${m.summary.outcome_label}, ${summarySafetyText(m.summary)}`, run: () => navigate('run', { runId: m.run_id, meta: m }) });
    }
    for (const s of await api.listScenarios()) items.push({ group: 'scenario', title: s.name, hint: `${s.requests.length} requests`, run: () => openSaved(s) });
  } catch (e) {
    logUiError(`palette: ${e.message}`);
  }
  palette(() => items);
}

/** Arrow keys move between the options of a radio group and choose the next one (WAI-ARIA radio group). */
function radioArrow(e) {
  if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return false;
  const r = e.target && e.target.closest && e.target.closest('[role="radio"]');
  const g = r && r.closest('[role="radiogroup"]');
  if (!g) return false;
  const opts = [...g.querySelectorAll('[role="radio"]')].filter((x) => x.closest('[role="radiogroup"]') === g && x.getAttribute('aria-disabled') !== 'true' && !x.disabled && !x.hidden);
  const i = opts.indexOf(r);
  if (i < 0 || opts.length < 2) return false;
  const step = e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 1;
  const next = opts[(i + step + opts.length) % opts.length];
  next.focus();
  next.click();
  // Choosing may rebuild the view (the view switch does): keep the focus on the chosen option.
  if (!next.isConnected) {
    const label = g.getAttribute('aria-label');
    const again = [...document.querySelectorAll('[role="radiogroup"]')].find((x) => x.getAttribute('aria-label') === label && x.isConnected);
    const chosen = again && again.querySelector('[role="radio"][aria-checked="true"]');
    if (chosen) chosen.focus();
  }
  return true;
}

document.addEventListener('keydown', (e) => {
  if (!document.getElementById('modal-root').hidden) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openPalette(); return; }
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); if (currentView === 'play') { playPrimary(); return; } if (currentView !== 'prepare') navigate('prepare'); runMission(); return; }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (typing(e)) return;
  if (e.key === '?') { e.preventDefault(); showHelp(); return; }
  if (radioArrow(e)) { e.preventDefault(); return; }
  if (/^[1-6]$/.test(e.key) && !(e.target && e.target.closest && e.target.closest('[role="slider"], input[type="range"]'))) { navigate(DIGITS[Number(e.key) - 1]); e.preventDefault(); return; }
  if (e.target && e.target.closest && (e.target.closest('button, a, [role="tab"], [role="radio"], summary') && (e.key === ' ' || e.key === 'Enter'))) return;
  if (e.target && e.target.closest && e.target.closest('.r3d canvas') && e.key.startsWith('Arrow')) return;
  let handled = false;
  if (currentView === 'run') handled = runKey(e);
  else if (currentView === 'mission') handled = playerKey(e);
  else if (currentView === 'compare') handled = compareKey(e);
  if (handled) e.preventDefault();
});

for (const b of document.querySelectorAll('.nav-btn, .sub-btn')) b.addEventListener('click', () => navigate(b.dataset.view));
document.getElementById('brand').addEventListener('click', () => navigate('home'));
document.getElementById('open-help').addEventListener('click', () => showHelp());
document.getElementById('open-palette').addEventListener('click', () => openPalette());

initHome(document.getElementById('view-home'), navigate);
initMissions(document.getElementById('view-missions'), navigate);
initPlayer(document.getElementById('view-mission'), navigate);
initLab(document.getElementById('view-lab'), navigate);
initVehicles(document.getElementById('view-vehicles'), navigate);
initAtlas(document.getElementById('view-environments'), navigate);
initPlay(document.getElementById('view-play'), navigate);
initDiscover(document.getElementById('view-discover'));
// An artifact reference (`#artifact=<ref>`) opens the Investigation view on that artifact.
window.addEventListener('hashchange', () => {
  const ref = refOfHash(location.hash);
  if (ref) navigate('discover', { artifactRef: ref });
});
initPrepare(document.getElementById('view-prepare'), navigate);
initRun(document.getElementById('view-run'), navigate);
initCompare(document.getElementById('view-compare'), navigate);
initLibrary(document.getElementById('view-library'), navigate);
initSettings(document.getElementById('view-settings'), async () => { await refreshInfo(); await loadDomains(); });

// Test hook (M16 journeys): open a library mission by id, exactly as its card does.
document.addEventListener('vv-open-mission', (e) => navigate('mission', { experienceId: String(e.detail) }));

// Test and debugging hook: read-only facts about the visible state.
window.__studio = {
  view: () => currentView,
  player: () => playerState(),
  lab: () => labState(),
  run: () => { const w = runWorkspace(); return w ? { runId: w.runId, t: w.cursor.t, t0: w.model.t0, t1: w.model.t1, scene: w.record.scene.kind } : null; },
};

(async () => {
  await loadPrefs();
  applyTheme();
  // Home and Play do not need the platform, so the window is useful while it starts. Checking the
  // installed simulator reads all of its files, so Home does not wait for it either.
  state.horizonChecked = api.horizonRunning().catch(() => null).then((s) => { state.horizon = !!(s && s.available); });
  if (!refOfHash(location.hash)) navigate('home');
  await boot();
})().catch((e) => {
  logUiError(`boot: ${e && e.stack ? e.stack : JSON.stringify(e)}`);
  startupFailed('The interface could not start.', e && e.message ? e.message : String(e));
});

export { prose };
