// Where a run comes from. New simulations go through the shell, which refuses them while the build
// has no approved random-stream allocation; the interface reads that state (`execution` in app_info)
// and never tries to work around it. In that state a request is answered by the stored run that has
// the same conditions, if there is one, and otherwise by a plain statement that there is none.

import { api } from './api.js';
import { h } from './dom.js';
import { state, domainById, emit, loadRecord } from './store.js';

/** Complete records shipped with the Studio: public test records of an earlier build, unchanged. */
export const INCLUDED = [
  { id: 'included-medium-leo-5005', domain: 'launch-ascent', title: 'Medium launcher to a 400 km orbit', label: 'Medium launcher, seed 5005', summary: 'Two stages, 3 t of payload. After separation the booster and the upper stage fly on as two simulated vehicles.' },
  { id: 'included-small-leo-5035', domain: 'launch-ascent', title: 'Short of orbit', label: 'Small launcher, seed 5035', summary: 'The same kind of climb with a smaller launcher, on a seed where it does not reach orbit. The result says which requirements failed.' },
  { id: 'included-guarded-gnss-5002', domain: 'rocket-landing', title: 'Landing with a wrong position', label: 'Guarded controller, seed 5002', summary: 'Satellite positioning is 15 m out from 8 s into the fall. The stage touches down, but not every requirement is met.' },
];

/** True when this build refuses new simulations. */
export function suspended() {
  const e = state.info && state.info.execution;
  return !!(e && e.allowed === false);
}

export const SUSPENDED_TITLE = 'New simulations are off in this build';
export const SUSPENDED_TEXT = 'The random-number streams for new scientific runs have not been approved for this build, so it does not compute or recompute runs. Everything already recorded can still be opened, played, analysed and compared. A run in the library can be exported as a package marked not recomputed, and a scenario can be saved after a check against the catalogue.';

/** The note shown wherever a run could otherwise start; null when runs are allowed. A page that says what
 *  to do instead passes `extra`; the full reason stays on Home and in Settings. */
export function suspendedNote(extra) {
  if (!suspended()) return null;
  return h('div', { class: 'note-off', role: 'note' }, h('b', null, SUSPENDED_TITLE), h('p', null, extra || SUSPENDED_TEXT));
}

/** Disables a control that would start a run and says why; returns the control. */
export function offWhenSuspended(button) {
  if (suspended()) {
    button.disabled = true;
    button.title = SUSPENDED_TITLE;
  }
  return button;
}

// ----------------------------------------------------------------------------- matching

const sortedPairs = (o) => Object.keys(o).sort().map((k) => [k, o[k]]);

/** The conditions of a request as one string: parameters left out take the catalogue's defaults. */
export function conditionsKey(request, catalog) {
  const scenario = catalog && catalog.scenarios.find((s) => s.id === request.scenario);
  const params = {};
  for (const p of (catalog && catalog.parameters) || []) if (!scenario || scenario.parameters.includes(p.id)) params[p.id] = p.default;
  Object.assign(params, request.parameters || {});
  const faults = (request.faults || []).map((f) => JSON.stringify(sortedPairs(f))).sort();
  return JSON.stringify([request.domain, request.scenario, request.controller, request.seed, faults, sortedPairs(params)]);
}

/** The simulator sources a record was computed with. Two host builds of the same sources share it. */
const sourceOf = (record) => (record.provenance && record.provenance.source_sha256) || null;

/** True when two of these records are of the same model but not known to come from the same simulator version. */
export function sourcesDiffer(records) {
  const seen = new Map();
  for (const r of records) {
    const id = r.domain.id;
    if (!seen.has(id)) seen.set(id, sourceOf(r));
    else if (!sourceOf(r) || seen.get(id) !== sourceOf(r)) return true;
  }
  return false;
}

// The caution about simulator versions belongs to the set of runs on screen, not to a panel of a view: a
// panel can be folded, scrolled, hidden by a density or rebuilt. A view only declares the runs it shows
// together; the shell (main.js) draws the caution in a band of its own, outside every view.
const together = new Map(); // view -> the records it shows together

/** Declares the records a view shows together. Called wherever that set changes, before the view lays out its
 *  scene or charts, so that they measure the height that is left; with no records when the view lets go of them. */
export function showTogether(view, records = []) {
  together.set(view, records.filter(Boolean));
  emit('together');
}

/** What the band says for a view: [title, text], or null when its runs are of one simulator version. */
export function cautionFor(view) {
  const records = together.get(view) || [];
  if (!sourcesDiffer(records)) return null;
  return [records.every(sourceOf) ? 'Recorded by different simulator versions.' : 'Not known to come from one simulator version.',
    'A difference between these runs may come from the simulator and not from the conditions.'];
}

/** The line that goes with a text written in advance about a set of runs (an objective, a narrative, an expected
 *  result): it explains the difference by the conditions, which holds for one simulator version only. */
export function writtenForOneVersion(records) {
  if (!sourcesDiffer(records)) return null;
  return h('p', { class: 'small one-version' }, 'Written for runs of one simulator version. These runs are not known to be, so it may not explain their difference.');
}

/** The recordings on this computer for a set of requests that will be shown together: for each request
 *  {id, meta, record}, or null. One simulator version is chosen for the whole set, the one that answers
 *  most of it; a request it does not answer takes its newest recording, and the view says that the
 *  versions differ. `beside` is a record already chosen that joins the set. The library comes first,
 *  newest first, then the recordings shipped with the Studio, which have no library entry (`meta` null). */
export async function storedSet(requests, beside) {
  const metas = await api.listRuns();
  const answers = [];
  for (const q of requests) {
    const d = domainById(q.domain);
    const catalog = d && d.catalog;
    const wanted = conditionsKey(q, catalog);
    const listed = metas.filter(({ summary: s }) => s.domain === q.domain && s.scenario === q.scenario && s.controller === q.controller && s.seed === q.seed && s.faults.length === (q.faults || []).length);
    const found = [];
    for (const c of [...listed.map((meta) => ({ id: meta.run_id, meta })), ...INCLUDED.filter((x) => x.domain === q.domain).map((x) => ({ id: x.id, meta: null }))]) {
      try {
        const record = await loadRecord(c.id);
        if (conditionsKey(record.request, catalog) === wanted) found.push({ ...c, record });
      } catch { /* an unreadable run is not a match */ }
    }
    answers.push(found);
  }
  const set = beside ? [[{ record: beside }], ...answers] : answers;
  const covers = (source) => set.filter((found) => found.some((x) => sourceOf(x.record) === source)).length;
  let best = null;
  for (const source of new Set(set.flat().map((x) => sourceOf(x.record)).filter(Boolean))) if (!best || covers(source) > covers(best)) best = source;
  return answers.map((found) => found.find((x) => sourceOf(x.record) === best) || found[0] || null);
}

/** The runs of a set that is shown together: [{status, outcome}|{status, error}], computed when the build
 *  allows it, otherwise the recorded ones. */
export async function obtainRuns(requests, beside) {
  if (!suspended()) return api.compare(requests);
  return (await storedSet(requests, beside)).map((x) => (x
    ? { status: 'ok', outcome: { run_id: x.id, reused: true, recorded: true, meta: x.meta } }
    : { status: 'error', error: { kind: 'not_found', message: 'No run with these conditions is stored on this computer, and this build does not compute new ones.' } }));
}

/** One run for these conditions, to be shown alone or next to `beside`. */
export async function obtainRun(request, beside) {
  if (!suspended()) return api.run(request);
  const [x] = await obtainRuns([request], beside);
  if (x.status === 'error') throw x.error;
  return x.outcome;
}

/** Which missions can be played from recorded runs: experience id to when the first was recorded. */
export async function recordedMissions(items) {
  const out = new Map();
  for (const { exp, demo } of items) {
    if (!demo) continue;
    const hits = await storedSet(demo.requests);
    if (hits.every(Boolean)) out.set(exp.id, hits[0].meta ? `Recorded ${dayText(hits[0].meta.created_utc)}` : 'Included');
  }
  return out;
}

/** "4 Nov 2026" from the library's UTC time. */
export function dayText(utc) {
  const d = new Date(utc);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
