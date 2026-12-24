// The missions: every curated experience of the simulation domains, plus the complete recordings that
// ship with the Studio. What can be watched now comes first. A mission says what it is, what to look
// for, how it is graded and whether it is on file; one that cannot be opened says why.

import { h, clear } from '../dom.js';
import { pref, setPref } from '../store.js';
import { available, CATEGORIES, DOMAIN_NAMES, GRADES } from '../experiences.js';
import { recordedMissions, INCLUDED, suspended, suspendedNote } from '../runs.js';
import { kindChip } from '../kinds.js';

let root;
let navigate = () => {};
let filter = { category: 'all', domain: 'all' };
let stored = new Map(); // experience id -> its stored runs

export function initMissions(el, nav) {
  root = el;
  navigate = nav;
}

export async function showMissions(opts) {
  const saved = pref('missionFilter');
  if (saved && typeof saved === 'object' && !filter.loaded) filter = { category: saved.category || 'all', domain: saved.domain || 'all', loaded: true };
  if (opts && opts.category) filter.category = opts.category;
  render();
  try { stored = await recordedMissions(available()); } catch { stored = new Map(); }
  render();
}

function setFilter(k, v) {
  filter = { ...filter, [k]: v };
  setPref('missionFilter', { category: filter.category, domain: filter.domain });
  render();
}

function chips(label, key, options) {
  return h('div', { class: 'ml-chips', role: 'radiogroup', 'aria-label': label },
    options.map(([v, text, count]) => h('button', { type: 'button', role: 'radio', class: 'ml-chip', 'aria-checked': String(filter[key] === v), dataset: { [key]: v }, onclick: () => setFilter(key, v) },
      text, count !== undefined ? h('span', { class: 'ml-count' }, String(count)) : null)));
}

function render() {
  const all = available();
  const inDomain = all.filter((x) => filter.domain === 'all' || x.exp.domain === filter.domain);
  const shown = inDomain.filter((x) => filter.category === 'all' || x.exp.categories.includes(filter.category));
  const domains = [...new Set(all.map((x) => x.exp.domain))];
  const included = filter.category === 'all' ? INCLUDED.filter((x) => filter.domain === 'all' || x.domain === filter.domain) : [];
  const off = suspended();
  const ready = shown.filter((x) => x.demo && (!off || stored.has(x.exp.id)));
  const rest = shown.filter((x) => !ready.includes(x));
  clear(root).append(h('div', { class: 'ml' },
    h('header', { class: 'ml-head' },
      h('h1', null, 'Missions'),
      h('p', { class: 'ml-lead' }, off
        ? 'Simulated flights and drives, played back from their run records. Watch what happened, then see what the verifier concluded and why.'
        : 'Each mission runs the simulator on this machine, or reopens the same run if it is already stored, and plays back what happened.')),
    h('div', { class: 'ml-filters' },
      chips('Category', 'category', [['all', 'All', inDomain.length], ...CATEGORIES.map((c) => [c.id, c.label, inDomain.filter((x) => x.exp.categories.includes(c.id)).length])]),
      chips('Domain', 'domain', [['all', 'All models'], ...domains.map((d) => [d, DOMAIN_NAMES[d] || d])])),
    ready.length || included.length ? h('section', { class: 'ml-sec', 'aria-labelledby': 'ml-ready' },
      h('h2', { id: 'ml-ready' }, off ? 'Ready to watch' : 'Missions'),
      h('ul', { class: 'ml-grid' }, ready.map((x) => card(x, true)), included.map((x) => includedCard(x)))) : null,
    rest.length ? h('section', { class: 'ml-sec', 'aria-labelledby': 'ml-rest' },
      h('h2', { id: 'ml-rest' }, off ? 'Not recorded on this computer' : 'Unavailable'),
      off ? suspendedNote('A mission below opens as soon as its runs are in the library.') : null,
      h('ul', { class: 'ml-rows' }, rest.map((x) => restRow(x)))) : null,
    !shown.length && !included.length ? h('p', { class: 'empty' }, 'No mission matches these filters.') : null));
}

function card({ exp }) {
  const g = GRADES[exp.grade];
  const runs = stored.get(exp.id);
  return h('li', { class: 'ml-card', dataset: { experience: exp.id } },
    h('div', { class: 'ml-top' }, h('span', null, DOMAIN_NAMES[exp.domain] || exp.domain), runs ? kindChip('recorded', runs) : kindChip('science')),
    h('h3', { class: 'ml-title' }, exp.title),
    h('p', { class: 'ml-summary' }, exp.summary),
    h('ul', { class: 'ml-learn' }, exp.learn.map((l) => h('li', null, l))),
    h('p', { class: 'ml-meta' }, `${exp.runs.length === 1 ? 'One run' : `${exp.runs.length} runs side by side`}, about ${exp.minutes} min.`),
    h('div', { class: 'ml-foot' },
      h('button', { type: 'button', class: 'btn btn-primary ml-go', dataset: { action: 'launch' }, onclick: () => navigate('mission', { experienceId: exp.id }) }, runs ? 'Watch' : 'Run mission'),
      h('span', { class: `grade grade-${g.tone}`, title: g.text }, g.label),
      exp.claim ? h('button', { type: 'button', class: 'link', onclick: () => navigate('discover', { claimId: exp.claim }) }, 'The claim behind it') : null));
}

function includedCard(x) {
  return h('li', { class: 'ml-card', dataset: { included: x.id } },
    h('div', { class: 'ml-top' }, h('span', null, DOMAIN_NAMES[x.domain]), kindChip('recorded', 'Included')),
    h('h3', { class: 'ml-title' }, x.title),
    h('p', { class: 'ml-summary' }, x.summary),
    h('p', { class: 'ml-meta' }, 'One run, recorded by an earlier build and shipped with the Studio.'),
    h('div', { class: 'ml-foot' },
      h('button', { type: 'button', class: 'btn btn-primary ml-go', dataset: { action: 'launch' }, onclick: () => navigate('mission', { included: x.id }) }, 'Watch'),
      h('span', { class: 'grade grade-neutral', title: GRADES.demonstration.text }, GRADES.demonstration.label)));
}

function restRow({ exp, reason }) {
  return h('li', { class: 'ml-rest', dataset: { experience: exp.id } },
    h('b', null, exp.title), h('span', null, exp.summary),
    h('span', { class: 'ml-rest-why' }, reason || `Needs ${exp.runs.length === 1 ? 'one run' : `${exp.runs.length} runs`} of ${DOMAIN_NAMES[exp.domain] || exp.domain}`));
}
