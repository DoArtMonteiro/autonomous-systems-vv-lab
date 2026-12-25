// Recordings: everything that can be played back or opened again. Play sessions of the simulator,
// stored simulated runs (searchable and filterable, with editable label, notes and tags), the
// recordings shipped with the Studio, saved scenarios and saved comparisons. Up to eight runs can be
// selected and compared.

import { h, clear, icon, words, nextId } from '../dom.js';
import { api } from '../api.js';
import { state, domainById, on, emit, loadRecord } from '../store.js';
import { verdictOfOutcome, verdictOfSafety } from '../model.js';
import { SAFETY_NOTE } from '../requirements.js';
import { displayRunLabel, conditionsName } from '../model.js';
import { verdictGlyph } from '../verification.js';
import { toast, errorText } from '../ui.js';
import { openSaved, openRequest } from './prepare.js';
import { mountSessions } from './play.js';
import { INCLUDED, suspended } from '../runs.js';
import { kindChip } from '../kinds.js';
import { DOMAIN_NAMES } from '../experiences.js';

let root;
let navigate = () => {};
let runs = [];
let scenarios = [];
let comparisons = [];
let tab = 'sessions';
let filter = { q: '', domain: '', outcome: '', safety: '' };
let selected = null;
const picked = new Set();

export function initLibrary(el, nav) {
  root = el;
  navigate = nav;
  on('runs-changed', () => { if (!root.hidden) refresh(); });
}

export async function showLibrary(opts) {
  if (opts && opts.select) { selected = opts.select; tab = 'runs'; }
  if (opts && opts.tab) tab = opts.tab;
  await refresh();
}

async function refresh() {
  try {
    [runs, scenarios, comparisons] = await Promise.all([api.listRuns(), api.listScenarios(), api.listComparisons()]);
  } catch (e) {
    toast(errorText(e), 'error');
  }
  render();
}

function render() {
  clear(root);
  const tabs = [['sessions', 'Play sessions'], ['runs', 'Simulated runs', runs.length + INCLUDED.length], ['scenarios', 'Saved scenarios', scenarios.length], ['comparisons', 'Saved comparisons', comparisons.length]];
  const tabBar = h('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Kinds of recording' },
    tabs.map(([id, text, n]) => h('button', { type: 'button', role: 'tab', class: 'tab', dataset: { tab: id }, 'aria-selected': String(tab === id), onclick: () => { tab = id; render(); } }, text, n === undefined ? null : h('span', { class: 'count' }, String(n)))));
  const head = h('div', { class: 'lib-head' },
    h('div', { class: 'lib-title' }, h('h1', null, 'Recordings'), h('p', null, WHAT[tab])),
    tab === 'sessions' ? null : h('button', { type: 'button', class: 'btn', title: state.info ? state.info.library : '', onclick: () => api.reveal(null).catch((e) => toast(errorText(e), 'error')) }, icon('folder'), 'Open library folder'));
  const page = h('div', { class: ['lib', `lib-${tab}`] }, head, tabBar);
  root.append(page);
  if (tab === 'sessions') {
    const host = h('div', { class: 'lib-play' });
    page.append(host);
    mountSessions(host);
  } else if (tab === 'runs') page.append(includedList(), filters(), runTable());
  else page.append(savedList(tab === 'scenarios' ? scenarios : comparisons, tab === 'scenarios' ? 'scenario' : 'comparison'));
}

const WHAT = {
  sessions: 'What you drove and flew in Play. Replaying one opens the simulator window and changes nothing.',
  runs: 'Simulated runs of the declared models, each with its request, its record and the verifier’s conclusions.',
  scenarios: 'Conditions saved from Configure, ready to open again.',
  comparisons: 'Sets of runs saved from Compare.',
};

function includedList() {
  return h('section', { class: 'lib-included', 'aria-label': 'Included with Studio' },
    h('h2', null, 'Included with Studio'),
    h('ul', null, INCLUDED.map((x) => h('li', { dataset: { included: x.id } },
      h('div', null, h('b', null, x.title), h('span', { class: 'dim' }, ` ${DOMAIN_NAMES[x.domain]}. ${x.label}.`)),
      kindChip('recorded', 'Included'),
      h('button', { type: 'button', class: 'btn btn-sm', 'aria-label': `Watch ${x.title}`, onclick: () => navigate('mission', { included: x.id }) }, 'Watch'),
      h('button', { type: 'button', class: 'btn btn-sm btn-quiet', 'aria-label': `Analyse ${x.title}`, onclick: () => navigate('run', { runId: x.id }) }, 'Analyse')))));
}

function domainName(id) {
  const d = domainById(id);
  return d ? d.manifest.name : id;
}

function scenarioLabel(m) {
  const d = domainById(m.summary.domain);
  const s = d && d.catalog && d.catalog.scenarios.find((x) => x.id === m.summary.scenario);
  return s ? s.label : m.summary.scenario;
}

function controllerLabel(m) {
  const d = domainById(m.summary.domain);
  const c = d && d.catalog && d.catalog.controllers.find((x) => x.id === m.summary.controller);
  return c ? c.label : m.summary.controller;
}

function matches(m) {
  const s = m.summary;
  if (filter.domain && s.domain !== filter.domain) return false;
  if (filter.outcome && s.outcome_status !== filter.outcome) return false;
  if (filter.safety && s.safety_status !== filter.safety) return false;
  if (filter.q) {
    const hay = [m.run_id, m.label, m.notes, m.tags.join(' '), s.domain, s.scenario, scenarioLabel(m), s.controller, controllerLabel(m), String(s.seed), s.faults.join(' '), s.outcome_label, s.outcome_code, s.safety_status, s.safety_class || '', s.failed.join(' ')].join(' ').toLowerCase();
    return filter.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
  }
  return true;
}

function filters() {
  const q = h('input', { type: 'search', class: 'input', id: 'lib-search', placeholder: 'Search label, notes, scenario, controller, seed, fault, failed id…', value: filter.q, 'aria-label': 'Search runs' });
  q.addEventListener('input', () => { filter.q = q.value; drawRows(); });
  const domains = [...new Set(runs.map((r) => r.summary.domain))];
  const sel = (key, label, opts) => {
    const s = h('select', { class: 'select', 'aria-label': label, onchange: (e) => { filter[key] = e.target.value; drawRows(); } },
      h('option', { value: '' }, `${label}: all`), opts.map(([v, t]) => h('option', { value: v, selected: filter[key] === v }, t)));
    return s;
  };
  const cmpBtn = h('button', { type: 'button', class: 'btn btn-primary', id: 'lib-compare', disabled: picked.size < 2, onclick: () => navigate('compare', { runIds: [...picked] }) }, `Compare selected (${picked.size})`);
  filtersEl = h('div', { class: 'lib-filters' }, q,
    sel('domain', 'Domain', domains.map((d) => [d, domainName(d)])),
    sel('outcome', 'Outcome', [['success', 'success'], ['partial', 'partial'], ['failure', 'failure']]),
    sel('safety', 'Safety rules', [['safe', 'none broken'], ['unsafe', 'a rule broken']]),
    h('div', { class: 'spacer' }),
    h('span', { class: 'dim small', id: 'lib-count' }),
    cmpBtn);
  return filtersEl;
}

let filtersEl;
let tbody;
let detailHost;
let mainEl;

function runTable() {
  tbody = h('tbody');
  const table = h('table', { class: 'lib-table' },
    h('thead', null, h('tr', null,
      h('th', { scope: 'col' }, h('span', { class: 'sr-only' }, 'Select for comparison')),
      ['Run', 'Domain', 'Scenario', 'Controller', 'Seed', 'Faults', 'Outcome', 'Safety rules', 'Failed', 'Created (UTC)'].map((t) => h('th', { scope: 'col' }, t)))),
    tbody);
  detailHost = h('aside', { class: 'lib-detail', 'aria-label': 'Selected run' });
  mainEl = h('div', { class: ['lib-main', selected ? '' : 'no-detail'] }, h('div', { class: 'lib-table-wrap' }, table), detailHost);
  drawRows();
  drawDetail();
  return mainEl;
}

/** The plain name of a failed requirement for the Failed column: the catalog's label, else the id read as words. */
/** The catalog's category of a failed requirement id ('invariant' for a safety rule), or null when the catalog does not list it. */
function categoryOf(domainId, id) {
  const d = domainById(domainId);
  const q = d && d.catalog && (d.catalog.requirements || []).find((x) => x.id === id);
  return q ? q.category : null;
}

/** The category of a failed id: the catalog's, else the stored record's row, else null (never guessed). */
function kindOf(s, id, rec) {
  const c = categoryOf(s.domain, id);
  if (c) return c;
  const q = rec && (rec.requirements || []).find((x) => x.id === id);
  return q ? q.category : null;
}

/** "k safety rules broken": the summary has no evaluated count, so none is written. */
function safetyBrokenText(s, rec) {
  const broken = s.failed.filter((id) => kindOf(s, id, rec) === 'invariant');
  return broken.length ? `${broken.length} safety rule${broken.length === 1 ? '' : 's'} broken` : 'A rule broken';
}

/** The failed names by kind: safety rules, requirements, declarations, and (only if no catalog and no record says) a neutral line. */
function failedCell(s, m) {
  const box = h('div', null);
  const draw = (rec) => {
    const line = (head, ids) => (ids.length ? h('div', null, h('span', { class: 'dim' }, `${head}: `), ids.map((id) => failedName(s.domain, id)).join(', ')) : null);
    const kinds = new Map(s.failed.map((id) => [id, kindOf(s, id, rec)]));
    const of = (k) => s.failed.filter((id) => kinds.get(id) === k);
    clear(box).append(...[line('Safety rules', of('invariant')), line('Requirements', of('requirement')), line('Declarations', of('declaration')), line('Failed', s.failed.filter((id) => !kinds.get(id)))].filter(Boolean));
    return [...kinds.values()].some((k) => !k);
  };
  // A failed id the catalog does not list is classified by the stored record, read once.
  if (draw(null) && m) loadRecord(m.run_id).then((rec) => { draw(rec); const cell = box.closest('tr') && box.closest('tr').querySelector('[data-safety-cell]'); if (cell) cell.textContent = safetyBrokenText(s, rec); }).catch(() => {});
  return box;
}

function failedName(domainId, id) {
  const d = domainById(domainId);
  const q = d && d.catalog && (d.catalog.requirements || []).find((x) => x.id === id);
  if (q && q.label) return q.label;
  const words = String(id).replace(/^[a-z_]+\./, '').replace(/^[A-Za-z]\d+_/, '').replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** The stored label, or for an "Experiment from ..." run the label the player gives a new run (computed, never stored). */
function runLabelNode(m) {
  const node = h('div', { class: 'run-label', title: m.label }, m.label);
  node.dataset.stored = '1';
  if (/^Experiment from /.test(m.label)) {
    loadRecord(m.run_id).then((rec) => {
      const d = domainById(m.summary.domain);
      const text = displayRunLabel(rec, d && d.catalog, m.label, m.tags || []);
      if (text && text !== m.label) { node.textContent = text; node.title = `${text}
Stored label: ${m.label}`; }
    }).catch(() => {});
  }
  return node;
}

/** The conditions of the run, from the one shared naming function, for every row (the record is read once and kept). */
function conditionsNode(m) {
  const node = h('div', { class: 'run-cond small dim', dataset: { run: m.run_id } }, 'Conditions: …');
  loadRecord(m.run_id).then((rec) => {
    const d = domainById(m.summary.domain);
    node.textContent = `Conditions: ${conditionsName(rec.request, d && d.catalog)}`;
    node.dataset.conditions = conditionsName(rec.request, d && d.catalog);
  }).catch(() => { node.textContent = ''; });
  return node;
}

function drawRows() {
  if (!tbody) return;
  clear(tbody);
  const list = runs.filter(matches);
  const count = root.querySelector('#lib-count');
  if (count) count.textContent = `${list.length} of ${runs.length} runs`;
  if (!list.length) {
    tbody.append(h('tr', null, h('td', { colspan: '11', class: 'empty' }, runs.length ? 'No run matches the search and filters.' : suspended() ? 'No run is stored on this computer. The included recordings above can be watched and analysed.' : 'No run is stored yet. Run a mission, or configure one in the Lab.')));
    return;
  }
  for (const m of list) {
    const s = m.summary;
    const ov = verdictOfOutcome(s.outcome_status);
    // Invariants never judged (the vehicle never flew): neutral, not a pass.
    const unjudged = s.safety_status === 'safe' && s.safety_class === 'not_evaluated';
    const sv = unjudged ? 'neutral' : verdictOfSafety(s.safety_status);
    const cbId = nextId('pick');
    const cb = h('input', { type: 'checkbox', id: cbId, 'aria-label': `Select run ${m.run_id} for comparison`, checked: picked.has(m.run_id), onclick: (e) => e.stopPropagation(), onchange: (e) => {
      if (e.target.checked) {
        if (picked.size >= 8) { e.target.checked = false; toast('A comparison holds at most 8 runs.', 'info'); return; }
        picked.add(m.run_id);
      } else picked.delete(m.run_id);
      const b = root.querySelector('#lib-compare');
      if (b) { b.disabled = picked.size < 2; b.textContent = `Compare selected (${picked.size})`; }
    } });
    const tr = h('tr', { class: selected === m.run_id ? 'is-selected' : '', tabindex: '0', dataset: { run: m.run_id }, 'aria-selected': String(selected === m.run_id),
      onclick: () => select(m.run_id), ondblclick: () => navigate('run', { runId: m.run_id, meta: m }),
      onkeydown: (e) => { if (e.key === 'Enter') navigate('run', { runId: m.run_id, meta: m }); else if (e.key === ' ') { e.preventDefault(); select(m.run_id); } } },
    h('td', null, cb),
    h('td', null, m.label ? runLabelNode(m) : null, conditionsNode(m), h('div', { class: 'mono dim small' }, m.run_id), m.tags.length ? h('div', { class: 'small' }, m.tags.map((t) => h('span', { class: 'tag' }, t))) : null),
    h('td', null, domainName(s.domain)),
    h('td', null, scenarioLabel(m)),
    h('td', null, controllerLabel(m)),
    h('td', { class: 'mono' }, String(s.seed)),
    h('td', { class: 'small' }, s.faults.length ? s.faults.map(words).join(', ') : h('span', { class: 'dim' }, 'none')),
    h('td', null, h('span', { class: ['cell', `v-${ov}`] }, verdictGlyph(ov), s.outcome_label)),
    h('td', null, h('span', { class: ['cell', `v-${sv}`], title: SAFETY_NOTE }, verdictGlyph(sv), unjudged ? 'Not evaluated' : s.safety_status === 'safe' ? 'None broken' : h('b', { dataset: { safetyCell: '1' } }, safetyBrokenText(s)), s.safety_class && !unjudged ? h('span', { class: ['class-badge', `class-${s.safety_class}`] }, s.safety_class) : null)),
    h('td', { class: 'failed', title: s.failed.join(' ') }, failedCell(s, m)),
    h('td', { class: 'mono dim small' }, m.created_utc.replace('T', ' ').replace('Z', '')));
    tbody.append(tr);
  }
}

function select(id) {
  selected = id;
  for (const tr of tbody.querySelectorAll('tr[data-run]')) {
    const on = tr.dataset.run === id;
    tr.classList.toggle('is-selected', on);
    tr.setAttribute('aria-selected', String(on));
  }
  mainEl.classList.remove('no-detail');
  drawDetail();
}

/** Plays one stored run in the mission player, from its record. */
async function watch(m) {
  try {
    navigate('mission', { runs: [{ runId: m.run_id, record: await loadRecord(m.run_id), label: m.label || controllerLabel(m) }], title: m.label || scenarioLabel(m), summary: `${scenarioLabel(m)}, ${controllerLabel(m)}, seed ${m.summary.seed}. A stored run, played back from its record.` });
  } catch (e) { toast(errorText(e), 'error'); }
}

function drawDetail() {
  if (!detailHost) return;
  clear(detailHost);
  const m = runs.find((r) => r.run_id === selected);
  if (!m) return;
  const label = h('input', { class: 'input', value: m.label, maxlength: '200', id: 'lib-label' });
  const notes = h('textarea', { class: 'input', rows: '5', maxlength: '4000', id: 'lib-notes' }, m.notes);
  const tags = h('input', { class: 'input', value: m.tags.join(', '), id: 'lib-tags', placeholder: 'comma separated' });
  const status = h('span', { class: 'small dim', 'aria-live': 'polite' });
  const save = h('button', { type: 'button', class: 'btn', onclick: async () => {
    save.disabled = true;
    try {
      const t = tags.value.split(',').map((x) => x.trim()).filter(Boolean);
      const updated = await api.updateNotes(m.run_id, label.value, notes.value, t);
      Object.assign(m, updated);
      status.textContent = 'Saved.';
      drawRows();
      emit('runs-changed-meta', updated);
    } catch (e) {
      status.textContent = errorText(e);
    } finally {
      save.disabled = false;
    }
  } }, 'Save label and notes');
  detailHost.append(
    h('div', { class: 'row', style: { justifyContent: 'space-between' } }, h('h2', null, m.label || scenarioLabel(m)), h('button', { type: 'button', class: 'icon-btn', 'aria-label': 'Close details', onclick: () => { select(null); mainEl.classList.add('no-detail'); } }, icon('close'))),
    h('p', { class: 'mono dim small' }, `${m.run_id} · host ${m.host_sha256.slice(0, 12)}…`),
    h('div', { class: 'row' },
      h('button', { type: 'button', class: 'btn btn-primary', dataset: { action: 'watch-run' }, onclick: () => watch(m) }, 'Watch'),
      h('button', { type: 'button', class: 'btn', onclick: () => navigate('run', { runId: m.run_id, meta: m }) }, 'Analyse'),
      h('button', { type: 'button', class: 'btn btn-quiet', onclick: async () => {
        try { const rec = await api.record(m.run_id); openRequest(rec.request); } catch (e) { toast(errorText(e), 'error'); }
      } }, 'Configure a variant')),
    h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Label'), label),
    h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Notes'), notes),
    h('label', { class: 'field' }, h('span', { class: 'field-label' }, 'Tags'), tags),
    h('div', { class: 'row' }, save, status),
    h('p', { class: 'dim small' }, 'Labels, notes and tags are library metadata. They never enter a simulation, a run identity or an evidence hash.'));
}

function savedList(items, kind) {
  const host = h('div', { class: 'lib-list' });
  if (!items.length) {
    host.append(h('p', { class: 'empty' }, kind === 'scenario' ? 'No saved scenario. Save one from Configure.' : 'No saved comparison. Save one from a comparison.'));
    return host;
  }
  for (const it of items) {
    const sub = kind === 'scenario'
      ? `${it.requests.length} request${it.requests.length > 1 ? 's' : ''} · ${it.requests[0] ? domainName(it.requests[0].domain) : ''} · ${[...new Set(it.requests.map((r) => r.controller))].join(', ')} · seed ${[...new Set(it.requests.map((r) => r.seed))].join(', ')}`
      : `${it.run_ids.length} runs · ${it.run_ids.join(' ')}`;
    host.append(h('div', { class: 'lib-row' },
      h('div', { class: 'grow' }, h('div', { class: 'run-label' }, it.name), h('div', { class: 'dim small mono' }, sub), it.notes ? h('div', { class: 'small' }, it.notes) : null, h('div', { class: 'dim small mono' }, it.created_utc)),
      kind === 'scenario'
        ? h('button', { type: 'button', class: 'btn', onclick: () => openSaved(it) }, 'Open in Configure')
        : h('button', { type: 'button', class: 'btn', onclick: () => navigate('compare', { runIds: it.run_ids, name: it.name }) }, 'Open comparison'),
      h('button', { type: 'button', class: 'btn btn-quiet btn-danger', onclick: async () => {
        try {
          if (kind === 'scenario') await api.deleteScenario(it.id); else await api.deleteComparison(it.id);
          toast(`Deleted “${it.name}”.`, 'ok');
          if (kind === 'scenario') emit('scenarios-changed');
          refresh();
        } catch (e) { toast(errorText(e), 'error'); }
      } }, 'Delete')));
  }
  return host;
}
