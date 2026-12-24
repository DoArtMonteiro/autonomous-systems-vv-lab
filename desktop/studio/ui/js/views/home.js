// Home: what you can do here and how to begin. One picture of the simulator with four ready-made
// sessions, the four kinds of thing the Studio shows and what each establishes, the latest
// recordings, and the way into the Lab. It works before the simulation platform has started, and it
// states no result: results belong to a recording or to a run record.

import { h, clear } from '../dom.js';
import { state } from '../store.js';
import { available, GRADES } from '../experiences.js';
import { KINDS, kindChip } from '../kinds.js';
import { recordedMissions, INCLUDED, suspendedNote } from '../runs.js';

let root;
let navigate = () => {};
let shown = 0; // the session in the picture
let drawing = 0; // the newest render; an older one finishing late is dropped

/** The ready-made sessions of the simulator's catalogue (a test keeps the two lists equal). */
export const SESSIONS = [
  { id: 'tour', title: 'Fly anywhere', where: 'Hopper on the Sea of Serenity', summary: 'Click a crater rim. The hopper takes off, flies there and lands. Then pick the next one.' },
  { id: 'cross', title: 'Cross on wings', where: 'Tiltrotor over Alta Serra', summary: 'Lift off beside the lake, tilt into cruise and land wherever you point.' },
  { id: 'drive', title: 'Point and drive', where: 'Rover in the Iron Hills', summary: 'Pick a ridge. The rover plans a way around the rocks and drives there.' },
  { id: 'booster', title: 'Land a booster', where: 'First stage at Marisma Spaceport', summary: 'Bring a 42 m first stage down on the coastal pad.' },
];

const KIND_PLACES = [
  ['live', 'Play', 'play'],
  ['demo', 'Play, “Watch demo”', 'play'],
  ['recorded', 'Recordings and Missions', 'library'],
  ['science', 'Lab', 'discover'],
];

export function initHome(el, nav) {
  root = el;
  navigate = nav;
}

function hero() {
  const pictures = SESSIONS.map((s, i) => h('img', { class: 'home-shot', src: `img/session-${s.id}.jpg`, alt: '', dataset: { on: String(i === shown) }, draggable: 'false' }));
  const where = h('p', { class: 'home-where' });
  const show = (i) => {
    shown = i;
    pictures.forEach((p, k) => { p.dataset.on = String(k === i); });
    [...list.children].forEach((li, k) => li.classList.toggle('is-shown', k === i));
    where.textContent = SESSIONS[i].where;
  };
  const list = h('ul', { class: 'home-sessions', 'aria-label': 'Ready-made sessions' }, SESSIONS.map((s, i) => h('li', null,
    h('button', { type: 'button', class: 'home-session', dataset: { session: s.id }, onclick: () => navigate('play', { pick: s.id }), onfocus: () => show(i), onpointerenter: () => show(i) },
      h('b', null, s.title), h('span', null, s.summary)))));
  show(shown);
  return h('header', { class: 'home-hero' },
    h('div', { class: 'home-shots', 'aria-hidden': 'true' }, pictures),
    h('div', { class: 'home-say' },
      h('h1', null, 'Point at a place. Go there.'),
      h('p', { class: 'home-lead' }, 'Choose a vehicle and a world, click the ground, and it travels and lands where you pointed. Then point somewhere else.'),
      h('div', { class: 'home-start' },
        h('button', { type: 'button', class: 'btn btn-primary btn-lg', dataset: { action: 'play' }, onclick: () => navigate('play') }, 'Start playing'),
        h('button', { type: 'button', class: 'btn btn-lg btn-onpic', dataset: { action: 'missions' }, onclick: () => navigate('missions') }, 'Watch a recorded mission')),
      where),
    list);
}

/** The vocabulary of the whole application, as a table: it is compared across, so it is one. */
function kindsTable() {
  return h('section', { class: 'home-kinds', 'aria-labelledby': 'home-kinds-h' },
    h('div', { class: 'home-kinds-say' },
      h('h2', { id: 'home-kinds-h' }, 'What am I looking at?'),
      h('p', null, 'Every page marks what it shows with one of four labels. Only an interactive session answers to you, and only a scientific run is judged against requirements.')),
    h('table', null,
      h('thead', null, h('tr', null, ['Label', 'What it is', 'Does it respond to you?', 'What it establishes', 'Where'].map((t) => h('th', { scope: 'col' }, t)))),
      h('tbody', null, KIND_PLACES.map(([kind, text, view]) => h('tr', null,
        h('th', { scope: 'row' }, kindChip(kind)),
        h('td', { dataset: { th: 'What it is' } }, KINDS[kind].is),
        h('td', { dataset: { th: 'Does it respond to you?' } }, KINDS[kind].responds),
        h('td', { dataset: { th: 'What it establishes' } }, KINDS[kind].establishes),
        h('td', null, h('button', { type: 'button', class: 'link', onclick: () => navigate(view) }, text)))))));
}

function row(title, detail, chip, run, attrs) {
  return h('li', null, h('button', { type: 'button', class: 'home-row', onclick: run, ...attrs },
    h('span', { class: 'home-row-t' }, title), h('span', { class: 'home-row-d' }, detail), chip));
}

function includedRow(x) {
  return row(x.title, x.summary, kindChip('recorded'), () => navigate('mission', { included: x.id }), { dataset: { included: x.id } });
}

export async function showHome() {
  const mine = ++drawing;
  const watch = h('ul', { class: 'home-list' }, INCLUDED.map(includedRow));
  const watchNote = h('p', { class: 'home-note' });
  const version = state.info && state.info.version;
  clear(root).append(h('div', { class: 'home' },
    hero(),
    h('div', { class: 'home-body' },
      kindsTable(),
      h('div', { class: 'home-two' },
        h('section', { class: 'home-watch', 'aria-labelledby': 'home-watch-h' },
          h('h2', { id: 'home-watch-h' }, 'Watch a simulated mission'),
          h('p', null, 'Rockets, launchers and a ground robot, played back from complete run records. Each ends with what the verifier concluded.'),
          watch, watchNote,
          h('button', { type: 'button', class: 'btn', onclick: () => navigate('missions') }, 'All missions')),
        h('section', { class: 'home-lab', 'aria-labelledby': 'home-lab-h' },
          h('h2', { id: 'home-lab-h' }, 'Ask a harder question'),
          h('p', null, 'An engineering claim is only as good as the conditions it was tested in. The Lab holds the claims, the searches for conditions that break them, and every stored run.'),
          h('ul', { class: 'home-links' },
            link('Read an investigation', 'What was claimed, what was tried, what broke it', 'discover'),
            link('Analyse a run', 'Every recorded channel on one timeline', 'run'),
            link('Compare runs', 'Where two runs part, and what it changed', 'compare'),
            link('See the simulated vehicles', 'The parameters each model flies with', 'vehicles')),
          suspendedNote())),
      h('footer', { class: 'home-foot' },
        h('p', null, h('b', null, 'Exploratory models, not real vehicles; nothing is validated against flight data.'), ' Vehicles that look like real ones share their appearance, not their engineering.'),
        h('p', null, `${version ? `Studio ${version}. ` : ''}Runs on this computer and never uses the network.`)))));

  // Missions the person already has stored come first; they need the platform, so they arrive later.
  if (!state.domains.length) {
    if (state.info && state.info.start_error) watchNote.textContent = 'The simulator did not start, so stored missions are not listed. The recordings above still play.';
    return;
  }
  try {
    const items = available();
    const stored = await recordedMissions(items);
    if (mine !== drawing) return;
    const own = items.filter((x) => stored.has(x.exp.id)).slice(0, 4);
    if (own.length) {
      clear(watch).append(...own.map((x) => row(x.exp.title, x.exp.summary, kindChip('recorded', stored.get(x.exp.id)), () => navigate('mission', { experienceId: x.exp.id }), { dataset: { experience: x.exp.id }, title: GRADES[x.exp.grade].text })),
        ...INCLUDED.slice(0, Math.max(0, 5 - own.length)).map(includedRow));
    }
  } catch { /* the included recordings are already listed */ }
}

function link(title, detail, view) {
  return h('li', null, h('button', { type: 'button', class: 'home-link', onclick: () => navigate(view) }, h('b', null, title), h('span', null, detail)));
}
