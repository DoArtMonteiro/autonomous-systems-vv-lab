// The four kinds of thing the Studio can show, in one vocabulary used on every page. A kind answers
// two questions before anything is opened: will it respond to me, and what does it establish?

import { h } from './dom.js';

export const KINDS = {
  live: {
    label: 'Interactive',
    is: 'You drive or fly it, now.',
    responds: 'Yes. Click a destination and the vehicle goes there.',
    establishes: 'Nothing about real vehicles. It is an approximation made to be played.',
  },
  demo: {
    label: 'Scripted demo',
    is: 'A prepared sequence that shows a vehicle and a world.',
    responds: 'No. It follows its script and ignores new destinations.',
    establishes: 'Nothing. No simulation runs behind it.',
  },
  recorded: {
    label: 'Recorded',
    is: 'Something that already happened, played back from its file.',
    responds: 'No. You can pause, step and change the view.',
    establishes: 'What happened in that session or run, and only that.',
  },
  science: {
    label: 'Scientific run',
    is: 'One simulation of a declared model, judged against its requirements.',
    responds: 'No. You set the conditions first, then it is computed.',
    establishes: 'How that model behaved under those conditions. Not validated against flight data.',
  },
};

/** A shape and a word, never colour alone. */
export function kindChip(kind, text) {
  const k = KINDS[kind];
  return h('span', { class: ['ktag', `ktag-${kind}`], title: `${k.is} Responds to you? ${k.responds}` }, h('span', { class: 'ktag-mark', 'aria-hidden': 'true' }), text || k.label);
}
