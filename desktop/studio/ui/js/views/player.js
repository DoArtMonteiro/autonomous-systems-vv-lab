// The mission player: one curated experience from the library, run by its domain host and replayed
// from the run records. The scene, the readouts, the phase band, the events and the result are all
// read from the records; phases and the divergence instant are derived from recorded channels and
// labelled as derived. Playback moves a display cursor over stored samples; it never runs or changes
// a simulation. Analysis, comparison and the claim behind the mission are one click away.
//
// M16: the same replay has three views that share the runs and the cursor. Engineering (the
// lightweight Three.js scene of M15, no geographic data), Geospatial (the same scene placed on a
// validated environment pack) and Flight console (an operations layout over either renderer).
// Switching view remounts only the presentation; the records, the cursor time and the results stay.

import { h, clear, icon, num, prose, lowerIndex, timeText } from '../dom.js';
import { loadRecord, emit, pref, setPref, domainById } from '../store.js';
import { modelOf } from '../model.js';
import { TimeCursor } from '../cursor.js';
import { SERIES } from '../charts.js';
import { api, logUiError } from '../api.js';
import { errorText } from '../ui.js';
import { experienceById, resolve, GRADES, DOMAIN_NAMES } from '../experiences.js';
import { claimStatus, forgetClaims } from '../claims.js';
import { mountCinema } from '../scenes/rocket-cinema.js';
import { ground2d } from '../scenes/ground.js';
import { sceneFor } from '../scenes/registry.js';
import { phasesOf, divergence, readouts, hudNum, ROCKET_METRICS, KIND_WORD, metricValue } from '../session.js';
import { mountGeo } from '../scenes/geo.js';
import { listEnvironments, loadPack, trackOf, mb } from '../environments.js';
import { buildControl } from './control.js';
import { sourcesInfo } from '../sources-info.js';
import { openCatalogue } from '../env-catalogue.js';
import { cinematicButton } from '../cinematic.js';
import { reqView, safetyWording, SAFETY_NOTE, failureSentence, indexNumbers, statusLine, requirementWording, endChip, noFailureSentence, completionFacts, missionTone, SAFETY_SCOPE } from '../requirements.js';
import { conditionsName, conditionsBrief } from '../model.js';
import { kindChip } from '../kinds.js';
import { obtainRuns, showTogether, suspended, writtenForOneVersion, INCLUDED, dayText } from '../runs.js';

let root;
let navigate = () => {};
let pl = null; // {exp, demo, domain, runs:[{runId, record, model, label, colour}], cursor, active, scene, revealed}
let loading = null; // {id} of the load in progress; a newer load replaces it
let visible = false;

const SPEEDS = [0.5, 1, 2, 4];
const VIEWS = [['engineering', 'Engineering'], ['geospatial', 'Geospatial'], ['control', 'Flight console']];

export function initPlayer(el, nav) {
  root = el;
  navigate = nav;
}

/** Read-only facts for tests. */
export function playerState() {
  if (!pl) return null;
  return { experience: pl.exp.id, runs: pl.runs.map((r) => r.runId), active: pl.active, t: pl.cursor.t, t1: pl.cursor.t1, revealed: pl.revealed, analysis: !!pl.analysis, playing: pl.cursor.playing, scene: pl.scene ? (pl.scene.ok === false ? 'fallback' : pl.kind) : null,
    view: pl.view, plumeM: pl.scene && typeof pl.scene.plume === 'function' ? pl.scene.plume() : null, environment: pl.envId, renderer: pl.renderer || null, geoError: pl.geoError || null, geoStats: pl.scene && pl.scene.stats ? pl.scene.stats() : null, mounts: pl.mounts || 0,
    findings: pl.gated ? pl.gated.length : 0, findingsDrawn: pl.gated ? pl.gated.filter((m) => m.el).length : 0 };
}

export async function showPlayer(opts) {
  visible = true;
  // M18: a set of stored runs (from the Experiment Lab or the vehicle hangar) plays as a mission of
  // its own. It is registered as an experience for this session and plays the records it was given:
  // the player never computes a flight for them.
  if (opts && opts.runs && opts.runs.length) opts = { experienceId: registerRuns(opts) };
  if (opts && opts.included) opts = { experienceId: await registerIncluded(opts.included) };
  const id = opts && opts.experienceId;
  if (id && loading && loading.id === id) return; // the same mission is already loading
  if (id && (!pl || pl.exp.id !== id)) {
    await load(id);
  } else if (!pl && !loading) {
    renderEmpty();
  } else if (pl) {
    // The environment and the view are preferences other pages write ("Land a rocket here" in
    // Environments chooses a landscape and the geospatial view, then opens this same mission):
    // when they differ from what is on screen, the screen follows them.
    if (syncWithPrefs()) return;
    // A challenge run elsewhere may have changed what the claim card should say.
    forgetClaims();
    if (!pl.control) renderSide();
    if (pl.suspended) { pl.suspended = false; mountScene(); }
    if (pl.scene && pl.scene.redraw) requestAnimationFrame(() => { if (pl && pl.scene && pl.scene.redraw) pl.scene.redraw(); });
  }
}

/**
 * Makes the held mission show the environment and view the preferences name. Returns true when it
 * rebuilt the page (time and play state are kept, as in a view change), false when nothing differed.
 */
function syncWithPrefs() {
  const savedEnv = pref('missionEnvironment');
  const envId = pl.envs.some((x) => x.id === savedEnv) ? savedEnv : pl.envId;
  const want = pref('missionView');
  let view = pl.view;
  if (want === 'engineering' || want === 'control' || (want === 'geospatial' && geoPossible())) view = want;
  let env = envId;
  if (view === 'geospatial' && !env && pl.envs.length) env = defaultEnv(pl.envs);
  if (env === pl.envId && view === pl.view) return false;
  if (view !== pl.view && pl.view !== 'control') pl.lastView = pl.view;
  pl.envId = env;
  pl.view = view;
  const t = pl.cursor.t;
  const playing = pl.cursor.playing;
  pl.suspended = false;
  build();
  pl.cursor.set(t);
  if (playing) pl.cursor.play();
  return true;
}

/** Called when another view is shown: playback stops, nothing renders off screen. */
export function leavePlayer() {
  visible = false;
  if (!pl) return;
  pl.cursor.pause();
  // The geospatial scene holds the terrain mesh, the image and a shadow map on the GPU: release
  // them while another view is shown (the decoded pack stays cached, so returning is quick).
  if (pl.renderer === 'geospatial' || pl.renderer === 'loading') {
    pl.mountToken = null;
    if (pl.scene) pl.scene.dispose();
    pl.scene = null;
    pl.renderer = 'suspended';
    pl.suspended = true;
  }
}

function renderEmpty() {
  clear(root).append(h('div', { class: 'pl-empty' },
    h('h1', null, 'No mission is playing'),
    h('p', { class: 'dim' }, 'Choose a mission. It plays back here from its run record.'),
    h('button', { type: 'button', class: 'btn btn-primary', onclick: () => navigate('missions') }, 'Open the missions')));
}

function dispose() {
  if (!pl) return;
  if (pl.unsub) pl.unsub();
  if (pl.unplay) pl.unplay();
  if (pl.control) pl.control.dispose();
  pl.cursor.dispose();
  if (pl.scene) pl.scene.dispose();
  pl = null;
  showTogether('mission');
}

// ----------------------------------------------------------------------------- loading

// The flagship pack is the default landscape when none is chosen (the list is alphabetical).
function defaultEnv(envs) {
  return (envs.find((e) => e.id === 'cape-canaveral') || envs[0]).id;
}

const custom = new Map(); // experience id -> {exp, r} for runs played from the Lab or the hangar

/** Registers stored runs as a session experience; returns its id. runs: [{runId, record, label}]. */
function registerRuns({ runs, title, summary }) {
  const first = runs[0].record;
  const id = `runs:${runs.map((x) => x.runId).join("+")}`;
  const domain = domainById(first.request.domain);
  const exp = {
    id, domain: first.request.domain, kicker: 'Your experiment', title: title || 'Your runs', summary: summary || 'Runs you made in this Studio, replayed from their records.',
    objective: 'Watch the runs you made play back from their records. The verdicts are those the platform computed for each run.',
    watch: ['Where the runs part: the timeline marks the first divergence.', 'Which requirement each run passes or fails, shown at the end.'],
    runs: runs.map((x) => x.label), grade: 'experiment', next: null, claim: null,
  };
  const demo = { id, requests: runs.map((x) => x.record.request), narrative: 'These are runs you made. Each was simulated by the platform and judged against its requirements on the true state; the player plays the stored records and computes nothing.' };
  custom.set(id, { exp, stored: runs, r: { demo, domain, reason: domain && domain.catalog ? null : 'The domain of these runs is not installed.' } });
  return id;
}

/** One of the complete records shipped with the Studio, as a mission of its own. */
async function registerIncluded(runId) {
  const x = INCLUDED.find((y) => y.id === runId);
  const record = await loadRecord(runId);
  const id = registerRuns({ runs: [{ runId, record, label: x.label }], title: x.title, summary: x.summary });
  Object.assign(custom.get(id).exp, {
    kicker: 'Included with Studio', grade: 'demonstration',
    objective: `${x.summary} The run was recorded by an earlier build and is played back here unchanged.`,
    watch: ['The phases and events on the timeline.', 'Which requirement each part of the mission passes or fails, shown at the end.'],
  });
  custom.get(id).r.demo.narrative = 'A run recorded by an earlier build of the platform and shipped with the Studio. It was judged against its requirements on the true state when it was made; the player computes nothing.';
  return id;
}

async function load(id) {
  const c = custom.get(id);
  const exp = c ? c.exp : experienceById(id);
  const r = c ? c.r : exp ? resolve(exp) : null;
  if (!exp || !r.demo) {
    loading = null;
    dispose();
    if (!exp) { renderEmpty(); return; }
    clear(root).append(h('div', { class: 'pl-empty' }, h('h1', null, exp.title), h('p', { class: 'error-text' }, r.reason),
      h('button', { type: 'button', class: 'btn', onclick: () => navigate('missions') }, 'Back to the library')));
    return;
  }
  const token = { id };
  loading = token;
  dispose();
  const status = h('p', { class: 'pl-loading-text', role: 'status', 'aria-live': 'polite' }, suspended() || (c && c.stored) ? 'Opening the recording…' : 'Starting the simulation…');
  clear(root).append(h('div', { class: 'pl-loading' },
    h('h1', null, exp.title),
    h('p', { class: 'pl-loading-lead' }, exp.summary),
    h('div', { class: 'pl-loading-bar', 'aria-hidden': 'true' }, h('span')),
    status));
  const runs = [];
  try {
    // Recorded runs are chosen as one set, so that they come from one simulator version where possible.
    const recorded = suspended() && !(c && c.stored) ? await obtainRuns(r.demo.requests) : null;
    for (let i = 0; i < r.demo.requests.length; i++) {
      if (c && c.stored) {
        const x = c.stored[i];
        runs.push({ runId: x.runId, record: x.record, model: modelOf(x.record), label: exp.runs[i], colour: SERIES[i % SERIES.length], recorded: true });
        continue;
      }
      if (!suspended()) status.textContent = r.demo.requests.length > 1 ? `Simulating run ${i + 1} of ${r.demo.requests.length}: ${exp.runs[i]}…` : 'Simulating the mission on this machine…';
      if (recorded && recorded[i].status === 'error') throw recorded[i].error;
      const out = recorded ? recorded[i].outcome : await api.run(r.demo.requests[i]);
      if (loading !== token) return;
      const record = await loadRecord(out.run_id);
      if (loading !== token) return;
      runs.push({ runId: out.run_id, record, model: modelOf(record), label: exp.runs[i], colour: SERIES[i % SERIES.length], recorded: !!out.recorded || !!out.reused, day: out.meta ? dayText(out.meta.created_utc) : '' });
    }
  } catch (e) {
    logUiError(`player ${id}: ${e && e.message ? e.message : e}`);
    if (loading !== token) return;
    loading = null;
    clear(root).append(h('div', { class: 'pl-empty' }, h('h1', null, suspended() ? 'This mission is not recorded here' : 'The mission could not run'), h('p', { class: suspended() ? 'dim' : 'error-text' }, errorText(e)),
      h('div', { class: 'row' }, h('button', { type: 'button', class: 'btn btn-primary', onclick: () => load(id) }, 'Try again'), h('button', { type: 'button', class: 'btn', onclick: () => navigate('missions') }, 'Back to the missions'))));
    return;
  }
  if (loading !== token) return;
  loading = null;
  emit('runs-changed');
  forgetClaims();
  const t0 = Math.min(...runs.map((x) => x.model.t0));
  const t1 = Math.max(...runs.map((x) => x.model.t1));
  const longest = runs.reduce((a, b) => (b.model.t1 > a.model.t1 ? b : a));
  const unit = r.domain.catalog.time.unit;
  const cursor = new TimeCursor({ t0, t1, unit, samples: longest.model.primary ? longest.model.timebases[longest.model.primary] : [], events: runs.flatMap((x) => x.model.events) });
  const saved = Number(pref('missionSpeed'));
  cursor.speed = SPEEDS.includes(saved) ? saved : unit === 'tick' ? 0.5 : 1;
  let envs = [];
  try { envs = (await listEnvironments()).environments; } catch (e) { logUiError(`environments: ${errorText(e)}`); }
  if (loading !== null && loading !== token) return;
  const kind = runs[0].record.scene && runs[0].record.scene.kind;
  const savedEnv = pref('missionEnvironment');
  const envId = envs.some((x) => x.id === savedEnv) ? savedEnv : null;
  pl = { exp, demo: r.demo, domain: r.domain, runs, cursor, active: 0, scene: null, revealed: false, unit, kind, envs, envId, view: 'engineering', lastView: 'engineering', mounts: 0 };
  const want = pref('missionView');
  if (want === 'control' || (want === 'geospatial' && geoPossible())) pl.view = want;
  if (pl.view === 'geospatial' && !pl.envId) pl.envId = defaultEnv(envs);
  build();
  cursor.set(t0);
  if (visible && !matchMedia('(prefers-reduced-motion: reduce)').matches) cursor.play();
}

// ----------------------------------------------------------------------------- layout

/** A landscape can only carry a run recorded in a local east-north-up frame in metres. */
function geoPossible() {
  if (!pl || pl.kind !== 'rocket-3d') return false;
  const sc = pl.runs[0].record.scene || {};
  const f = sc.frame;
  return !!(f && f.axes && f.axes.x === 'east' && f.axes.y === 'north' && sc.units === 'm') && pl.envs.length > 0;
}

function geoReason() {
  if (pl.kind !== 'rocket-3d') return 'This mission is a millimetre-scale run in a local grid; placing it on a landscape would add nothing true.';
  if (!pl.envs.length) return 'No validated geographic environment is installed. See Settings, Environments.';
  return '';
}

/** Whether the scene of the current view is the geospatial renderer. */
function wantGeo() {
  return geoPossible() && !!pl.envId && (pl.view === 'geospatial' || pl.view === 'control');
}

function viewSwitch() {
  return h('div', { class: 'seg pl-views', role: 'radiogroup', 'aria-label': 'View' },
    VIEWS.map(([v, text]) => {
      const off = v === 'geospatial' && !geoPossible();
      return h('button', { type: 'button', role: 'radio', class: 'seg-btn', 'aria-checked': String(pl.view === v), 'aria-disabled': off ? 'true' : null, 'aria-describedby': off ? 'pl-geo-reason' : null, title: off ? geoReason() : null, dataset: { view: v },
        onclick: () => { if (!off) setView(v); } }, text);
    }), geoPossible() ? null : h('span', { class: 'sr-only', id: 'pl-geo-reason' }, geoReason()));
}

function envSelect() {
  if (!geoPossible()) return h('span', { class: 'pl-env-none small dim', title: geoReason() }, pl.kind === 'rocket-3d' ? 'No environment installed' : 'Local grid, no landscape');
  const sel = h('select', { class: 'select select-sm pl-env', 'aria-label': 'Geographic environment', onchange: (e) => setEnv(e.target.value || null) },
    pl.view === 'control' ? h('option', { value: '', selected: !pl.envId }, 'No landscape (engineering scene)') : null,
    pl.envs.map((x) => h('option', { value: x.id, selected: x.id === pl.envId }, x.name)));
  const more = h('button', { type: 'button', class: 'btn btn-quiet btn-sm pl-env-cat', dataset: { action: 'environments' }, 'aria-haspopup': 'dialog', title: 'Browse the environments: resolution, relief, sources and size',
    onclick: () => openCatalogue(pl.envs, pl.envId, (id) => { if (pl.view === 'engineering') setView('geospatial'); setEnv(id); }) }, 'Environments');
  return h('span', { class: 'pl-env-tools' }, sel, more);
}

function setView(v) {
  if (!pl || v === pl.view) return;
  if (v === 'geospatial' && !geoPossible()) return;
  if (pl.view !== 'control') pl.lastView = pl.view;
  pl.view = v;
  setPref('missionView', v);
  if (v === 'geospatial' && !pl.envId && pl.envs.length) pl.envId = defaultEnv(pl.envs);
  const t = pl.cursor.t;
  const playing = pl.cursor.playing;
  build();
  pl.cursor.set(t);
  if (playing) pl.cursor.play();
}

function setEnv(id) {
  if (!pl) return;
  pl.envId = id;
  setPref('missionEnvironment', id);
  const t = pl.cursor.t;
  build();
  pl.cursor.set(t);
}

function phaseAt(t) {
  const run = pl.runs[pl.active];
  const phases = pl.phases[pl.active];
  const ph = phases.find((p) => t >= p.t0 && t < p.t1) || phases[phases.length - 1];
  const end = t >= run.model.t1 - 1e-9;
  const td = run.record.scene && run.record.scene.touchdown;
  if (end) return endChip(run.record, !!td);
  return { text: ph ? ph.label : '', kind: ph ? ph.kind : '', end: false };
}

/** The run's non-default parameters and faults, in the Studio's words (the one naming function). */
function runConditions(run) {
  const rec = run.record;
  const d = domainById(rec.request.domain);
  return conditionsName(rec.request, d && d.catalog);
}

/** The curated mission label with the conditions after it ("Threshold 3 m (default threshold) · GNSS bias 9.72 m"); not repeated when the label already says them. */
function runFullName(run) {
  const c = runConditions(run);
  return run.label.toLowerCase().includes(c.toLowerCase()) ? run.label : `${run.label} · ${c}`;
}

const shortId = (run) => String(run.runId).slice(0, 8);

/** Whether what plays was already on file or was computed for this visit. */
function runKind() {
  const run = pl.runs[pl.active];
  return run.recorded ? kindChip('recorded', run.day ? `Recorded ${run.day}` : 'Recorded') : kindChip('science', 'Computed just now');
}

/** An entry of the Run list: the label, the short id, then the conditions, so a narrow list cuts the conditions and never the id. */
function runListName(run) {
  return `${run.label} · ${shortId(run)}${runFullName(run) !== run.label ? ` · ${runConditions(run)}` : ''}`;
}

/**
 * What the Cinematic View shows about the run it opens: the player's label for the run, the vehicle
 * (named in the domain's catalog, marked exploratory unless the catalog calls it a reference case or
 * the record says the case was changed) and the seed. All of it comes from the record and the catalog.
 */
function cinematicInfo(run) {
  const rec = run.record;
  const d = domainById(rec.request.domain);
  const sc = d && d.catalog ? d.catalog.scenarios.find((s) => s.id === rec.request.scenario) : null;
  const v = sc && d.catalog.vehicles ? d.catalog.vehicles.find((x) => x.id === sc.vehicle) : null;
  const exploratory = (v ? v.evidence !== 'reference' : true) || (rec.notes || []).some((n) => n.startsWith('Exploratory case'));
  return { runLabel: run.label, vehicle: v ? v.label.replace(/\s*\(exploratory\)/i, '') : null, exploratory, seed: rec.request.seed, conditions: runConditions(run) };
}

/** Reference case or exploratory, from the catalog and the record, for each distinct level among the held runs. */
function caseChips() {
  const levels = new Map();
  for (const r of pl.runs) {
    const info = cinematicInfo(r);
    if (!info.vehicle) continue;
    const key = info.exploratory ? 'explore' : 'ref';
    levels.set(key, [...(levels.get(key) || []), r.label]);
  }
  if (!levels.size) return null;
  const several = levels.size > 1;
  return h('span', { class: 'pl-cases' }, [...levels].map(([key, who]) => h('span', {
    class: ['hg-ev', key === 'ref' ? 'hg-ev-ref' : 'hg-ev-explore', 'pl-case'], dataset: { case: key },
    title: key === 'ref' ? 'The frozen, pre-registered case the platform’s verification results rest on. Recomputed model behaviour, not validated against flight data.' : 'Illustrative values of the right order of magnitude, or a case you changed. Not evidence for any pre-registered claim.',
  }, key === 'ref' ? 'Reference case' : 'Exploratory', several ? `: ${who.join(', ')}` : '')));
}

/** The line above a curated mission's text when its runs are not of one version; the text of runs played from the Lab or the library is not about their difference. */
function writtenBefore() {
  return custom.has(pl.exp.id) ? null : writtenForOneVersion(pl.runs.map((r) => r.record));
}

function sceneNote() {
  const rocket = pl.kind === 'rocket-3d';
  const note = h('div', { class: ['pl-scene-note', pl.kind === 'ascent' ? 'is-entity' : ''], id: 'pl-scene-note' });
  if (wantGeo()) {
    const env = pl.envs.find((x) => x.id === pl.envId);
    note.classList.add('is-geo');
    if (env) note.append(sourcesInfo(env, { warn: pl.geoWarn, onSettings: openEnvSettings }));
  } else {
    note.append(h('p', null, rocket
      ? (pl.runs.length > 1 ? 'Shown run: true trajectory (solid), the controller’s estimated position (dashed yellow) and the stage. Other runs: their true trajectories as coloured lines. ' : 'True trajectory (solid), the controller’s estimated position (dashed yellow) and the stage. ') + 'Sampled every 0.1 s and interpolated for display; the stage body is drawn for orientation, the model has no length.'
      : pl.kind === 'ascent'
        ? 'True trajectories of each simulated entity, from the run record: the stack until separation, then the booster and the upper stage. Point masses in a plane; the lines are samples joined for display.'
        : 'True paths and GPS samples, one sample per tick. Top view, x east, y north.'));
    if (pl.geoError) note.append(h('p', { class: 'pl-geo-warn' }, `Geospatial view unavailable: ${pl.geoError} The engineering scene is shown instead.`));
  }
  note.title = note.textContent; // the whole text, when a short window shows one line of it
  return note;
}

function openEnvSettings() {
  navigate('settings');
  requestAnimationFrame(() => { const el = document.getElementById('env-settings'); if (el) el.scrollIntoView({ block: 'start' }); });
}

function cameraButtons() {
  if (pl.kind !== 'rocket-3d') return null;
  const modes = [...(wantGeo() ? [['director', 'Auto']] : []), ['follow', 'Follow'], ['pad', 'From the ground'], ...(wantGeo() ? [['closeup', 'At the pad']] : []), ['wide', 'Whole descent'], ...(wantGeo() ? [['overhead', 'Overhead']] : [])];
  return h('div', { class: 'seg pl-cams', role: 'radiogroup', 'aria-label': 'Camera' },
    modes.map(([m, text]) => h('button', { type: 'button', role: 'radio', class: 'seg-btn', 'aria-checked': String(m === 'follow'), dataset: { cam: m },
      onclick: (e) => { for (const b of e.currentTarget.parentElement.children) b.setAttribute('aria-checked', String(b === e.currentTarget)); if (pl.scene && pl.scene.preset) pl.scene.preset(m); } }, text)));
}

function build() {
  const { exp, runs, cursor } = pl;
  showTogether('mission', runs.map((r) => r.record));
  const rocket = pl.kind === 'rocket-3d';
  const grade = GRADES[exp.grade] || GRADES.demonstration;
  if (pl.unsub) { pl.unsub(); pl.unsub = null; }
  if (pl.unplay) { pl.unplay(); pl.unplay = null; }
  if (pl.control) { pl.control.dispose(); pl.control = null; }
  if (pl.scene) { pl.scene.dispose(); pl.scene = null; }
  clear(root);
  pl.phases = runs.map((r) => phasesOf(r));
  pl.div = runs.map((r, i) => (i === 0 ? null : divergence(runs[0], r, rocket)));
  pl.geoWarn = null;
  pl.track = null;

  if (pl.view === 'control') {
    const ctx = {
      domainName: DOMAIN_NAMES[exp.domain] || exp.domain,
      setView, setActive, navigate, viewSwitch, envSelect, sceneNote, phaseAt, analysisToggle, evidenceOpen,
      runName: (r) => `${runFullName(r)} · ${shortId(r)}`, runId: shortId,
      badges: () => h('div', { class: 'pl-badges mc-badges' }, runKind(), h('span', { class: `grade grade-${grade.tone}`, title: grade.text }, grade.label), caseChips()),
      geoActive: () => wantGeo(),
      geo: () => (wantGeo() && pl.track ? { track: pl.track } : null),
    };
    pl.control = buildControl(pl, ctx);
    root.append(h('div', { class: 'pl pl-control' }, pl.control.el));
    pl.dom = { viewport: pl.control.viewport, note: pl.control.el.querySelector('#pl-scene-note') };
    const cams = cameraButtons();
    if (cams) { cams.classList.add('mc-cams'); pl.control.el.append(cams); }
    mountScene();
    pl.unsub = cursor.subscribe((t) => onTime(t));
    onTime(cursor.t);
    return;
  }

  const stage = h('div', { class: 'pl-stage', id: 'pl-stage' });
  const viewport = h('div', { class: ['pl-viewport', rocket ? 'is-3d' : 'is-2d'], id: 'pl-viewport' });
  const hud = h('div', { class: ['pl-hud', rocket ? 'is-rocket' : 'is-ground'], role: 'group', 'aria-label': 'Readouts at the playback time' });
  const phaseTag = h('div', { class: ['pl-phase', rocket ? '' : 'is-2d'], 'aria-hidden': 'true' });
  const runBar = runs.length > 1 ? h('div', { class: 'pl-runs', role: 'radiogroup', 'aria-label': 'Run shown in the scene' },
    runs.map((r, i) => h('button', { type: 'button', role: 'radio', class: 'pl-run', 'aria-checked': String(i === pl.active), dataset: { run: String(i) }, title: `${runFullName(r)} · ${shortId(r)}`, onclick: () => setActive(i) },
      h('span', { class: 'pl-swatch', style: { background: r.colour } }),
      h('span', { class: 'pl-run-t' },
        h('span', { class: 'pl-run-l' }, r.label),
        runFullName(r) !== r.label ? h('span', { class: 'pl-run-c small' }, ` · ${runConditions(r)}`) : null,
        // On a short, narrow window the conditions are kept for assistive technology and for the tooltip, and the pill shows their exact count, never a cut list.
        runFullName(r) !== r.label ? h('span', { class: 'pl-run-n small', 'aria-hidden': 'true' }, ` · ${conditionsBrief(r.record.request, (domainById(r.record.request.domain) || {}).catalog)}`) : null,
        h('span', { class: 'pl-run-id mono small', title: `Run ${r.runId}` }, ` · ${shortId(r)}`),
        h('span', { class: 'pl-run-v small', dataset: { v: String(i) } }))))) : null;
  const note = sceneNote();
  stage.append(...[viewport, phaseTag, hud, runBar, cameraButtons(), note].filter(Boolean));
  // A flat (2D) scene stops above the run pills, whatever number of lines they take, and below the clock and the end chip
  // (which can take two lines), so neither covers its axis labels or its path; both grow when their text changes, so the
  // gaps follow their size.
  if (!rocket) {
    const fit2d = () => {
      if (runBar) viewport.style.bottom = `${Math.ceil(parseFloat(getComputedStyle(runBar).bottom) + runBar.offsetHeight + 8)}px`;
      viewport.style.top = `${Math.max(48, Math.ceil(phaseTag.offsetTop + phaseTag.offsetHeight + 6))}px`;
    };
    fit2d();
    if (typeof ResizeObserver === 'function') { const ro = new ResizeObserver(fit2d); if (runBar) ro.observe(runBar); ro.observe(phaseTag); }
  }

  // With two runs held, the person chooses which one the Cinematic View opens; it starts on the shown run.
  const cinRunSel = runs.length > 1 ? h('select', { class: 'select select-sm pl-cin-run', id: 'pl-cin-run', 'aria-label': 'Run to open in the Cinematic View', title: 'Which of the held runs the Cinematic View opens', dataset: { action: 'cinematic-run' } },
    runs.map((r, i) => h('option', { value: String(i), selected: i === pl.active }, runListName(r)))) : null;
  const cinRun = cinRunSel;
  const cinRunBox = cinRunSel ? h('label', { class: 'pl-cin-run-box', for: 'pl-cin-run' }, h('span', { class: 'dim small' }, 'Run:'), cinRunSel) : null;
  const cinIndex = () => (cinRun ? Number(cinRun.value) : pl.active);
  const head = h('header', { class: 'pl-head' },
    h('button', { type: 'button', class: 'pl-back', onclick: () => navigate('missions') }, h('span', { 'aria-hidden': 'true' }, '←'), ' Missions'),
    h('div', { class: 'pl-title' },
      h('h1', null, exp.title),
      h('p', { class: 'pl-by' }, `${DOMAIN_NAMES[exp.domain] || exp.domain}. ${exp.kicker}.`)),
    h('div', { class: 'pl-badges' }, runKind(), h('span', { class: `grade grade-${grade.tone}`, title: grade.text }, grade.label), caseChips()),
    // Second row: what the player shows on the left, what to do with the run on the right. Each
    // group wraps inside its own row, so no control can sit on top of another at any width.
    h('div', { class: 'pl-toolbar' },
    h('div', { class: 'pl-viewtools' }, viewSwitch(), pl.view === 'geospatial' ? envSelect() : null),
    h('div', { class: 'pl-head-actions', role: 'group', 'aria-label': 'Actions for the shown run' },
      h('button', { type: 'button', class: 'btn btn-quiet', dataset: { action: 'analyse' }, title: 'Open the shown run with every channel, requirement and its provenance', onclick: () => navigate('run', { runId: pl.runs[pl.active].runId, t: pl.cursor.t }) }, 'Analyse'),
      runs.length > 1 ? h('button', { type: 'button', class: 'btn btn-quiet', dataset: { action: 'compare' }, onclick: () => navigate('compare', { runIds: runs.map((r) => r.runId), demo: pl.demo, labels: runs.map((r) => r.label) }) }, 'Compare in detail') : null,
      cinRunBox,
      cinematicButton(() => pl.runs[cinIndex()].runId, () => pl.envId || (pl.envs.length ? defaultEnv(pl.envs) : null), pl.kind === 'rocket-3d' || pl.kind === 'ascent', () => cinematicInfo(pl.runs[cinIndex()])),
      h('button', { type: 'button', class: 'btn btn-quiet', dataset: { action: 'configure' }, title: 'Open the shown run in the Experiment Lab: change its conditions, run a new simulation and compare', onclick: () => navigate('lab', { runId: pl.runs[pl.active].runId }) }, 'Open in Experiment Lab'))));

  const side = h('aside', { class: 'pl-side', 'aria-label': 'Mission briefing and result' });
  const transport = buildTransport();
  root.append(h('div', { class: ['pl', pl.view === 'geospatial' ? 'pl-geo' : ''] }, head, h('div', { class: 'pl-body' }, stage, side), transport));
  pl.dom = { viewport, hud, phaseTag, side, runBar, note, cinRun };
  fillRunPills();
  mountScene();
  renderSide();
  drawBand();
  pl.unsub = cursor.subscribe((t) => onTime(t));
  onTime(cursor.t);
}

function refreshNote() {
  if (!pl || !pl.dom || !pl.dom.note) return;
  const fresh = sceneNote();
  pl.dom.note.replaceWith(fresh);
  pl.dom.note = fresh;
}

function mountEngineering(viewport, models, colours) {
  if (pl.kind === 'rocket-3d') {
    pl.scene = mountCinema(viewport, models, pl.active, pl.cursor, colours);
    pl.renderer = 'engineering';
    if (pl.scene.ok === false) viewport.classList.add('no-webgl');
  } else if (pl.kind === 'ground-2d') {
    pl.scene = models.length > 1 ? ground2d.compare(viewport, models, colours, pl.runs.map((r) => r.label), pl.cursor) : ground2d.mount(viewport, models[0], pl.cursor, { unit: pl.unit });
    pl.renderer = 'ground-2d';
  } else if (sceneFor(pl.runs[pl.active].record)) {
    // Any other registered scene (M17: the multi-entity ascent) is drawn from the shown run.
    viewport.classList.add('is-2d');
    pl.scene = sceneFor(pl.runs[pl.active].record).mount(viewport, models[pl.active], pl.cursor, { unit: pl.unit });
    pl.renderer = pl.kind;
  } else {
    viewport.append(h('p', { class: 'pl-scene-note' }, 'This domain declares no scene; the result and the analysis are complete without one.'));
    pl.renderer = null;
  }
}

async function mountScene() {
  const { viewport } = pl.dom;
  if (pl.scene) { pl.scene.dispose(); pl.scene = null; }
  clear(viewport);
  viewport.classList.remove('no-webgl');
  const models = pl.runs.map((r) => r.model);
  const colours = pl.runs.map((r) => r.colour);
  const token = {};
  pl.mountToken = token;
  pl.mounts = (pl.mounts || 0) + 1;
  pl.track = null;
  // A new scene starts on the follow camera: say so on the camera buttons.
  for (const b of document.querySelectorAll('#view-mission .pl-cams [data-cam]')) b.setAttribute('aria-checked', String(b.dataset.cam === 'follow'));
  const geo = wantGeo();
  try {
    if (geo) {
      const env = pl.envs.find((x) => x.id === pl.envId);
      const wait = h('div', { class: 'pl-geo-loading', role: 'status' }, h('p', { class: 'eyebrow' }, 'Geospatial view'), h('p', null, `Loading ${env ? env.name : 'the environment'}: a validated local pack of ${env ? mb(env.bytes) : 'a few MB'}. No network is used.`));
      viewport.append(wait);
      pl.renderer = 'loading';
      const run = pl.runs[pl.active];
      const [pack, track] = await Promise.all([loadPack(pl.envId), trackOf(pl.envId, run.runId)]);
      if (!pl || pl.mountToken !== token) return;
      wait.remove();
      pl.track = track;
      pl.geoError = null;
      pl.geoWarn = Number.isFinite(track.first_below_terrain_t) ? `On this landscape the drawn nozzle path passes below the terrain from ${timeText(track.first_below_terrain_t, pl.unit)}: the flat ground of the model does not match the relief here. The simulated landing is unchanged.` : null;
      pl.scene = mountGeo(viewport, models, pl.active, pl.cursor, colours, pack);
      pl.renderer = pl.scene.ok ? 'geospatial' : 'fallback';
      if (!pl.scene.ok) viewport.classList.add('no-webgl');
      refreshNote();
      if (pl.control) pl.control.refresh();
      await pl.scene.ready;
      return;
    }
    pl.track = null;
    mountEngineering(viewport, models, colours);
  } catch (e) {
    logUiError(`player scene: ${e && e.stack ? e.stack : errorText(e)}`);
    if (!pl || pl.mountToken !== token) return;
    if (geo) {
      // A failing environment never breaks the mission: fall back to the engineering scene.
      pl.geoError = errorText(e);
      if (pl.scene) { pl.scene.dispose(); pl.scene = null; }
      pl.envId = null;
      if (pl.view === 'geospatial') { pl.view = 'engineering'; build(); return; }
      clear(viewport);
      mountEngineering(viewport, models, colours);
      refreshNote();
      return;
    }
    clear(viewport).append(h('p', { class: 'error-text' }, `The scene could not be drawn: ${errorText(e)}`));
    pl.scene = null;
  }
}

function setActive(i) {
  if (!pl || i === pl.active) return;
  pl.active = i;
  if (pl.dom.runBar) for (const b of pl.dom.runBar.children) b.setAttribute('aria-checked', String(Number(b.dataset.run) === i));
  if (pl.dom.cinRun) pl.dom.cinRun.value = String(i);
  if (pl.kind === 'rocket-3d') mountScene();
  if (pl.control) pl.control.refresh();
  else drawBand();
  onTime(pl.cursor.t);
}

function onTime(t) {
  if (!pl) return;
  if (pl.control) { pl.control.update(t); return; }
  const run = pl.runs[pl.active];
  const rocket = pl.kind === 'rocket-3d';
  const ph = phaseAt(t);
  const td = run.record.scene && run.record.scene.touchdown;
  const clock = pl.unit === 'tick' ? `tick ${Math.floor(t)}` : `T+${t.toFixed(1)} s`;
  const ended = ph.end && t > run.model.t1 + 1e-9 ? (pl.unit === 'tick' ? `run ended at tick ${run.model.t1}` : `${td ? (run.record.outcome.status === 'success' ? 'touched down' : 'reached the ground') : 'ended'} at ${run.model.t1.toFixed(1)} s`) : null;
  pl.dom.phaseTag.replaceChildren(...[
    h('span', { class: 'pl-clock mono' }, clock),
    ph.text ? h('span', { class: ['pl-phase-name', `ph-${ph.kind}`] }, ph.text) : null,
    ended ? h('span', { class: 'pl-ended small' }, `${run.label} ${ended}`) : null].filter(Boolean));
  pl.tr.range.setAttribute('aria-valuetext', `${timeText(t, pl.unit)}, ${ph.text || 'no phase'}`);
  // Scenes other than the rocket and the ground vehicle carry their own telemetry (the ascent scene
  // shows each entity's state), so the generic card stays hidden instead of showing wrong channels.
  pl.dom.hud.hidden = !rocket && pl.kind !== 'ground-2d';
  if (pl.dom.hud.hidden) { updateTransport(t); return; }
  pl.dom.hud.replaceChildren(
    h('p', { class: 'pl-hud-h' }, h('span', { class: 'pl-swatch', style: { background: run.colour } }), runFullName(run), ph.end && td ? h('span', { class: 'pl-hud-at' }, 'at contact') : null),
    h('dl', null, readouts(run, t, rocket).map(([k, v, u, kind, title], i) => h('div', { class: ['pl-hud-row', rocket && (i === 3 || i === 4) ? 'is-minor' : ''], title },
      h('dt', null, h('abbr', { class: `kind kind-${kind}`, title: KIND_WORD[kind] }, kind), k),
      h('dd', { class: 'mono' }, v === null ? '—' : typeof v === 'string' ? v : `${hudNum(v)}${u ? ` ${u}` : ''}`)))),
    h('p', { class: 'pl-hud-key' }, 'T true state · E controller estimate · O sensor · D derived'));
  updateTransport(t);
  if (!pl.revealed && t >= pl.cursor.t1 - 1e-9) reveal();
}

// ----------------------------------------------------------------------------- transport

function buildTransport() {
  const c = pl.cursor;
  const play = h('button', { type: 'button', class: 'pl-play', 'aria-label': 'Play', title: 'Play or pause (Space)', onclick: () => { if (c.t >= c.t1) c.set(c.t0); c.toggle(); } }, icon('play'));
  const restart = h('button', { type: 'button', class: 'pl-tbtn', 'aria-label': 'Restart', title: 'Restart (Home)', onclick: () => { c.set(c.t0); c.play(); } }, icon('replay'));
  const range = h('input', { type: 'range', class: 'pl-range', min: String(c.t0), max: String(c.t1), step: 'any', value: String(c.t0), 'aria-label': 'Mission time', oninput: (e) => { c.pause(); c.set(Number(e.target.value)); } });
  const band = h('div', { class: 'pl-band', 'aria-hidden': 'true' });
  const marks = h('div', { class: 'pl-marks' });
  const time = h('span', { class: 'pl-time mono' });
  const speed = h('select', { class: 'select select-sm', 'aria-label': 'Playback speed', onchange: (e) => { c.speed = Number(e.target.value); setPref('missionSpeed', c.speed); } },
    SPEEDS.map((x) => h('option', { value: String(x), selected: x === c.speed }, `${x}×`)));
  const skip = h('button', { type: 'button', class: 'btn btn-quiet pl-reveal', onclick: () => revealNow() }, 'Skip to the result');
  pl.tr = { play, range, band, marks, time };
  const onPlay = (p) => { play.replaceChildren(icon(p ? 'pause' : 'play')); play.setAttribute('aria-label', p ? 'Pause' : 'Play'); };
  pl.unplay = c.onPlayState(onPlay);
  onPlay(c.playing);
  return h('section', { class: 'pl-transport', 'aria-label': 'Playback' },
    h('div', { class: 'pl-tcontrols' }, play, restart, time),
    h('div', { class: 'pl-track' }, band, marks, range),
    h('div', { class: 'pl-tend' }, h('label', { class: 'small dim' }, 'Speed ', speed), analysisToggle(), skip),
    h('p', { class: 'pl-legend' },
      pl.kind === 'rocket-3d' ? h('span', null, h('i', { class: 'lg-powered' }), 'engine on') : null,
      h('span', null, h('i', { class: 'lg-onset' }), 'injected fault starts'),
      h('span', null, h('i', { class: 'lg-detect' }), 'controller detection'),
      h('span', null, h('i', { class: 'lg-violation' }), 'safety rule broken (square)'),
      h('span', null, h('i', { class: 'lg-violation lg-req' }), 'requirement failed (circle); colour = run'),
      pl.runs.length > 1 ? h('span', null, h('i', { class: 'lg-diverge' }), 'runs part') : null));
}

function drawBand() {
  const { band, marks } = pl.tr;
  const c = pl.cursor;
  const span = c.t1 - c.t0 || 1;
  const pos = (t) => `${(100 * (t - c.t0)) / span}%`;
  clear(band);
  for (const p of pl.phases[pl.active]) band.append(h('span', { class: `pl-seg ${p.kind}`, style: { left: pos(p.t0), width: `${(100 * Math.max(p.t1 - p.t0, span / 400)) / span}%` }, title: `${p.label} (derived from the recorded engine or mode channel)` }));
  clear(marks);
  const run = pl.runs[pl.active];
  // Injected fault onsets are part of the configured scenario and are always drawn. Findings and
  // outcomes (detections, violations, warnings, where the runs part) are not drawn at all until the
  // playback reaches them, or analysis mode is on, or the result is shown: they are kept here as
  // data and created by gateMarks when allowed, so neither the page nor assistive technology holds
  // an outcome the viewer has not reached.
  const button = (m) => h('button', { type: 'button', class: `pl-mark ${m.cls}`, style: { left: pos(m.t), ...(m.colour ? { background: m.colour } : {}) }, 'aria-label': m.label, title: m.label, dataset: m.gated ? { t: String(m.t), gated: '1' } : {}, onclick: () => { c.pause(); c.set(m.t); } });
  pl.gated = [];
  // A violation marker takes the colour of its run; its shape says what broke: a square for a safety
  // rule (invariant), a circle for a requirement.
  const violationClass = (e, base) => (e.severity !== 'violation' ? base : `${base} ${e.kind === 'invariant_violation' ? 'is-rule' : 'is-req'}`);
  const mark = (cls, t, label, gated, colour) => {
    const m = { cls, t, label, gated: !!gated, el: null, button, colour: colour || null };
    if (gated) pl.gated.push(m);
    else marks.append(button(m));
  };
  const seen = new Set();
  for (const e of run.model.events || []) {
    if (!['fault', 'detection', 'violation', 'warning'].includes(e.severity) || !Number.isFinite(e.t)) continue;
    const key = `${e.severity}@${e.t}`;
    if (seen.has(key)) continue;
    seen.add(key);
    mark(violationClass(e, `sev-${e.severity}`), e.t, `${timeText(e.t, pl.unit)}: ${prose(e.label)}`, true, e.severity === 'violation' ? run.colour : null);
  }
  // A broken safety rule is drawn for every run, not only the shown one, so a run that is not on screen
  // still shows where its rule broke; its marker names the run.
  pl.runs.forEach((other, i) => {
    if (i === pl.active) return;
    for (const e of other.model.events || []) {
      if (e.severity !== 'violation' || !Number.isFinite(e.t)) continue;
      const key = `${i}:violation@${e.t}`;
      if (seen.has(key)) continue;
      seen.add(key);
      mark(violationClass(e, 'sev-violation'), e.t, `${other.label}, ${timeText(e.t, pl.unit)}: ${prose(e.label)}`, true, other.colour);
    }
  });
  for (const f of run.record.request.faults || []) mark('sev-onset', f.start, `${timeText(f.start, pl.unit)}: injected fault ${f.kind} starts`);
  for (let i = 1; i < pl.div.length; i++) {
    const d = pl.div[i];
    if (d && d.t !== null) mark('sev-diverge', d.t, `${timeText(d.t, pl.unit)}: ${pl.runs[i].label} departs from ${pl.runs[0].label} by more than ${d.tol} ${d.unit} (derived)`, true);
  }
  gateMarks(c.t);
}

/** Whether everything recorded may be shown regardless of the playback time. */
export function evidenceOpen() {
  return !!(pl && (pl.analysis || pl.revealed));
}

function gateMarks(t) {
  if (!pl || !pl.tr || !pl.gated) return;
  const open = evidenceOpen();
  for (const m of pl.gated) {
    const allowed = open || m.t <= t + 1e-9;
    if (allowed && !m.el) { m.el = m.button(m); pl.tr.marks.append(m.el); }
    else if (!allowed && m.el) {
      // A marker the viewer scrubbed back past leaves the page; focus must not fall to the body.
      if (document.activeElement === m.el) pl.tr.range.focus();
      m.el.remove();
      m.el = null;
    }
  }
}

function setAnalysis(on) {
  if (!pl) return;
  pl.analysis = on;
  for (const b of document.querySelectorAll('#view-mission [data-action="analysis"]')) b.setAttribute('aria-pressed', String(on));
  if (on) reveal();
  if (pl.control) pl.control.refresh();
  else gateMarks(pl.cursor.t);
}

/** The analysis-mode switch, shared by the player and the Flight console. */
export function analysisToggle() {
  return h('button', { type: 'button', class: 'btn btn-quiet btn-sm pl-analysis', dataset: { action: 'analysis' }, 'aria-pressed': String(!!(pl && pl.analysis)),
    title: 'Show every finding and the result now, including those later in the run. Ordinary playback shows them only when it reaches them.',
    onclick: () => setAnalysis(!(pl && pl.analysis)) }, 'Show all findings now');
}

function updateTransport(t) {
  const { range, time } = pl.tr;
  gateMarks(t);
  if (Number(range.value) !== t) range.value = String(t);
  time.textContent = pl.unit === 'tick' ? `tick ${Math.floor(t)} / ${pl.cursor.t1}` : `${t.toFixed(1)} / ${pl.cursor.t1.toFixed(1)} s`;
}

export function playerKey(e) {
  if (!pl) return false;
  const c = pl.cursor;
  const step = pl.unit === 'tick' ? 1 : 0.1;
  if (e.key === ' ' || e.code === 'Space') { if (c.t >= c.t1) c.set(c.t0); c.toggle(); return true; }
  if (e.key === 'ArrowRight') { c.pause(); c.set(c.t + step * (e.shiftKey ? 10 : 1)); return true; }
  if (e.key === 'ArrowLeft') { c.pause(); c.set(c.t - step * (e.shiftKey ? 10 : 1)); return true; }
  if (e.key === 'Home') { c.pause(); c.set(c.t0); return true; }
  if (e.key === 'End') { c.pause(); c.set(c.t1); return true; }
  return false;
}

export function rethemePlayer() {
  if (pl && pl.scene && pl.scene.redraw) pl.scene.redraw();
}

// ----------------------------------------------------------------------------- briefing and result

function revealNow() {
  if (!pl) return;
  pl.cursor.pause();
  pl.cursor.set(pl.cursor.t1);
  reveal();
}

/** After the result is shown, each run pill carries its mission and safety verdicts, so they are in view without scrolling. */
function fillRunPills() {
  if (!pl || !pl.dom || !pl.dom.runBar || !pl.revealed) return;
  for (const span of pl.dom.runBar.querySelectorAll('.pl-run-v')) {
    const rec = pl.runs[Number(span.dataset.v)].record;
    span.textContent = ` · ${statusLine(rec)}`;
    // A run with a broken safety rule is marked on its pill, with the warning icon and the failure colours.
    const pill = span.closest('.pl-run');
    const broken = safetyWording(rec).verdict === 'unsafe';
    if (pill) {
      pill.classList.toggle('is-unsafe', broken);
      const old = pill.querySelector('.pl-run-warn');
      if (old) old.remove();
      if (broken) pill.insertBefore(h('span', { class: 'pl-run-warn', title: 'A safety rule was broken in this run' }, icon('warn')), pill.firstChild);
    }
  }
}

function reveal() {
  if (!pl || pl.revealed) return;
  pl.revealed = true;
  fillRunPills();
  // The button that asks for the result is replaced by the result itself. Wherever the reveal
  // comes from (that button, the end of the playback, analysis mode), if focus was on it, focus
  // moves to the Result heading instead of falling to the page. The live region and the cards
  // below it are updated in place; the panel is not rebuilt.
  const hadFocus = !!(pl.dom && pl.dom.live && pl.dom.live.contains(document.activeElement));
  if (pl.dom && pl.dom.live) { fillResult(); fillAfter(); } else renderSide();
  if (hadFocus && pl.dom.resultHeading) pl.dom.resultHeading.focus();
  gateMarks(pl.cursor.t);
}

function tone(status) {
  if (status === 'held') return 'held';
  if (status === 'success' || status === 'pass') return 'ok';
  if (status === 'unsafe') return 'bad';
  if (status === 'partial' || status === 'failure' || status === 'fail') return 'warn';
  return 'neutral';
}

function verdictChip(text, status, sub, title) {
  return h('span', { class: `vchip v-${tone(status)}`, title: title || null }, h('span', { class: 'vchip-k' }, sub), text);
}

function runResult(run) {
  const rec = run.record;
  const reqs = rec.requirements || [];
  const failed = reqs.filter((q) => q.status === 'fail');
  const missionReqs = reqs.filter((q) => q.category === 'requirement');
  const metrics = pl.kind === 'rocket-3d' ? ROCKET_METRICS.map((id) => rec.metrics.find((m) => m.id === id)).filter(Boolean) : [];
  const missionText = requirementWording(rec) || 'no mission requirement listed';
  const sw = safetyWording(rec);
  const safetyText = sw.text;
  // The chip's colour comes from the same reading as its words: a broken rule is never drawn green, an unjudged run is never drawn as a pass.
  const safetyTone = sw.verdict;
  return h('div', { class: 'pl-run-result', dataset: { outcome: rec.outcome.code, safety: rec.safety.status } },
    h('p', { class: 'pl-run-name' }, h('span', { class: 'pl-swatch', style: { background: run.colour } }), run.label),
    h('p', { class: 'pl-run-cond small dim', dataset: { run: run.runId, conditions: conditionsName(rec.request, (domainById(rec.request.domain) || {}).catalog) } }, `Conditions: ${conditionsName(rec.request, (domainById(rec.request.domain) || {}).catalog)}`),
    h('p', { class: 'pl-run-head' }, rec.outcome.label),
    h('div', { class: 'pl-verdicts' },
      verdictChip(missionText, missionTone(rec), 'Mission'),
      verdictChip(safetyText, safetyTone, 'Safety rules', SAFETY_NOTE)),
    // The scope of the safety chip, next to it: a mission requirement failed while no safety rule was broken.
    sw.verdict === 'held' && missionTone(rec) === 'fail' ? h('p', { class: 'pl-fine pl-scope', dataset: { scope: '1' } }, SAFETY_SCOPE) : null,
    completionFacts(rec) ? h('p', { class: 'pl-run-clause small dim', dataset: { clause: '1' } }, completionFacts(rec).text) : null,
    metrics.length ? h('dl', { class: 'pl-metrics' }, metrics.map((m) => h('div', null, h('dt', null, m.label), h('dd', { class: 'mono' }, m.value === null ? '—' : `${hudNum(m.value)} ${m.unit}`)))) : null,
    failed.length ? h('ul', { class: 'pl-failed' }, failed.map((q) => h('li', null,
      h('button', { type: 'button', class: 'link', title: 'Move the playback to the decisive instant', onclick: () => { if (Number.isFinite(q.t)) { pl.cursor.pause(); pl.cursor.set(q.t); } } }, q.label),
      (() => { const rv = reqView(q); return h('span', { class: 'small dim', title: rv.full }, ` ${q.category === 'invariant' ? 'safety rule' : 'requirement'}: limit ${rv.limitText}, observed ${rv.obsText}`); })()))) : (() => { const nf = noFailureSentence(rec, ['requirement', 'invariant']); return h('p', { class: /^Every /.test(nf) ? 'small ok-text' : 'small dim' }, nf); })());
}

function changeSummary() {
  if (pl.runs.length < 2) return null;
  const rows = [];
  for (let i = 1; i < pl.runs.length; i++) {
    const d = pl.div[i];
    if (!d) continue;
    rows.push(h('li', null, d.t === null
      ? `${pl.runs[i].label} stays within ${d.tol} ${d.unit} of ${pl.runs[0].label} for the whole run.`
      : `${pl.runs[i].label} departs from ${pl.runs[0].label} by more than ${d.tol} ${d.unit} at ${timeText(d.t, pl.unit)}.`,
    d.t !== null ? ' ' : null,
    d.t !== null ? h('button', { type: 'button', class: 'link small', title: 'Move the playback to the instant where the runs part', onclick: () => { pl.cursor.pause(); pl.cursor.set(d.t); } }, `Go to ${timeText(d.t, pl.unit)}`) : null));
  }
  return rows.length ? h('section', { class: 'pl-card' }, h('h2', null, 'Where the runs part'), h('ul', { class: 'pl-list' }, rows),
    h('p', { class: 'pl-fine' }, 'Derived from the recorded true positions, sample by sample. It marks where the motion differs, not why.')) : null;
}

/** The Result card, or the card that promises it. It fills the live region, which exists from the start, so the result is announced when it arrives. */
function fillResult() {
  const live = pl.dom.live;
  if (!pl.revealed) {
    pl.dom.resultHeading = null;
    clear(live).append(h('section', { class: 'pl-card pl-pending' }, h('h2', null, 'Result'), h('p', { class: 'small dim' }, 'Shown when the playback reaches the end of the run.'),
      h('button', { type: 'button', class: 'btn', dataset: { action: 'reveal' }, onclick: () => revealNow() }, 'Show the result now')));
    return;
  }
  const heading = h('h2', { id: 'pl-result-h', tabindex: '-1' }, 'Result');
  pl.dom.resultHeading = heading;
  clear(live).append(h('section', { class: 'pl-card pl-result', 'aria-labelledby': 'pl-result-h' }, heading, pl.runs.map((r) => runResult(r))));
}

/** What follows the result: where the runs part and why it happened. Empty until the result is shown. */
function fillAfter() {
  const after = clear(pl.dom.after);
  if (!pl.revealed) return;
  const { demo } = pl;
  const parted = changeSummary();
  if (parted) after.append(parted);
  after.append(h('section', { class: 'pl-card pl-why' }, h('h2', null, 'Why it happened'), writtenBefore(), h('p', null, prose(demo.narrative)),
    h('details', { class: 'pl-more' }, h('summary', null, 'What the simulator reported'),
      pl.runs.map((r) => h('div', null, h('p', { class: 'small' }, h('b', null, `${r.label}. `), prose(r.record.outcome.explanation)), h('p', { class: 'small dim' }, prose(r.record.safety.explanation)))))));
}

function renderSide() {
  if (!pl.dom.side) return;
  const { exp } = pl;
  const side = clear(pl.dom.side);
  pl.dom.live = h('div', { class: 'pl-live', 'aria-live': 'polite' });
  pl.dom.after = h('div', { class: 'pl-after' });
  side.append(
    // On a short window the objective starts folded, so the result is not pushed below the scene.
    h('details', { class: 'pl-card pl-brief', open: window.innerHeight > 760 },
      h('summary', null, h('h2', null, 'Objective')), writtenBefore(), h('p', null, exp.objective),
      h('h3', null, 'Watch for'), h('ul', { class: 'pl-list' }, exp.watch.map((w) => h('li', null, w)))),
    pl.dom.live, pl.dom.after);
  fillResult();
  fillAfter();
  const claimHost = h('section', { class: 'pl-card pl-claim' });
  side.append(claimHost);
  renderClaim(claimHost);
  const grade = GRADES[exp.grade] || GRADES.demonstration;
  side.append(h('section', { class: 'pl-card pl-grade' }, h('h2', null, 'How far this goes'), h('p', { class: 'small' }, h('b', null, `${grade.label}. `), grade.text),
    h('p', { class: 'small dim' }, prose(pl.runs[0].record.model_validity))));
  if (exp.next) {
    const n = experienceById(exp.next);
    if (n) side.append(h('button', { type: 'button', class: 'pl-next', dataset: { next: n.id }, onclick: () => navigate('mission', { experienceId: n.id }) }, h('span', { class: 'eyebrow' }, 'Next mission'), h('span', { class: 'pl-next-t' }, n.title), h('span', { class: 'small dim' }, n.summary)));
  }
}

async function renderClaim(host) {
  const { exp } = pl;
  if (!exp.claim) {
    host.append(h('h2', null, 'Challenge a claim'), h('p', { class: 'small' }, 'This mission is an illustration with no formal claim attached. Missions marked “Challenge a claim” in the library carry a bounded safety claim that the platform can try to break.'),
      h('button', { type: 'button', class: 'link small', onclick: () => navigate('missions', { category: 'claims' }) }, 'Show those missions'));
    return;
  }
  host.append(h('p', { class: 'dim small' }, 'Checking the claim with the investigation engine…'));
  const st = await claimStatus(exp.claim);
  if (!pl || pl.exp !== exp || !host.isConnected) return;
  clear(host);
  host.append(h('h2', null, 'Challenge this claim'));
  if (!st.available) {
    host.append(h('p', { class: 'small' }, `This mission rests on the claim “${exp.claim}”, but it cannot be challenged here: `, h('span', { class: 'warn-text' }, st.reason)));
    return;
  }
  host.append(
    h('p', { class: 'pl-claim-s' }, `“${st.claim.statement}”`),
    h('p', { class: 'small' }, 'Challenging means letting the platform search the claim’s declared conditions for runs where it stops holding, reproduce them on fresh seeds, test what causes the failure and whether a fix works, then recompute every verdict from scratch.'),
    st.latest
      ? h('p', { class: 'small' }, 'Latest challenge in this library: ', h('span', { class: `dl-chip ${st.latest.recomputed || st.latest.failed ? st.latest.tone : 'neutral'}` }, st.latest.word), ' ',
        st.latest.failed ? h('span', { class: 'bad-text' }, 'its recomputation failed, so its verdicts are withdrawn') : st.latest.recomputed ? h('span', { class: 'ok-text' }, 'recomputed, every check passed') : st.latest.stale ? h('span', { class: 'warn-text' }, 'changed since it was recomputed') : h('span', { class: 'dim' }, 'not recomputed yet'))
      : h('p', { class: 'small dim' }, 'Not challenged on this machine yet.'),
    h('button', { type: 'button', class: 'btn btn-primary', dataset: { action: 'challenge' }, onclick: () => navigate('discover', { claimId: exp.claim }) }, 'Challenge this claim'));
}
