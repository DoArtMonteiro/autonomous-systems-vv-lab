// Provenance of a stored run: identity, request, domain build, source hash, artifacts, reproduce
// commands; replay by recomputation with each check; evidence export; the raw record on demand.

import { h, clear, icon, shortHash, num, prose } from './dom.js';
import { api } from './api.js';
import { toast, errorText } from './ui.js';
import { offWhenSuspended, suspended, suspendedNote } from './runs.js';

/** Puts the current verdicts next to the stored outcome on the run page (null removes the note). */
function markStoredVerdicts(detail) {
  for (const old of document.querySelectorAll('.verdict-reeval')) old.remove();
  if (!detail) return;
  const x = document.querySelector('.verdict[aria-label="Mission outcome"] .verdict-x');
  if (x) x.append(h('span', { class: 'verdict-reeval', role: 'note' }, h('b', null, ' Under the current rules: '), detail));
}

export function provenancePanel(runId, record, meta) {
  const p = record.provenance || {};
  const replayOut = h('div', { class: 'replay-out', 'aria-live': 'polite' });
  const exportOut = h('div', { class: 'export-out', 'aria-live': 'polite' });
  const replayBtn = h('button', { type: 'button', class: 'btn', 'data-action': 'replay', onclick: () => doReplay() }, icon('replay'), 'Recompute and verify');
  offWhenSuspended(replayBtn);
  // A build that may not run still packages a stored run, without recomputing it, and says so. A recording
  // included with the Studio has no library entry to package.
  const unchecked = suspended();
  const exportBtn = h('button', { type: 'button', class: 'btn', 'data-action': 'export', onclick: () => doExport() }, icon('export'), unchecked ? 'Export without recomputing…' : 'Export evidence…');
  if (unchecked) {
    exportBtn.disabled = runId.startsWith('included-');
    exportBtn.title = exportBtn.disabled
      ? 'This recording is included with the Studio and is not in the library, so there is nothing to package'
      : 'Packages the stored files after a partial consistency check. The results are not recomputed, and the package is not verified evidence';
  }

  async function doReplay() {
    replayBtn.disabled = true;
    clear(replayOut).append(h('p', { class: 'dim' }, 'Recomputing the run from its stored request in the domain host…'));
    try {
      const rep = await api.replay(runId);
      // An earlier build's run is checked against its own record, not byte for byte: say so, and never call it rejected.
      const earlier = rep.status === 'verified_earlier_build';
      const ok = rep.status === 'verified' || earlier;
      // Verdicts the current rules judge differently from the stored record: said first, never behind a green check.
      const reeval = earlier ? rep.checks.find((c) => c.name === 'verdicts re-evaluated under current rules') : null;
      markStoredVerdicts(reeval ? reeval.detail : null);
      clear(replayOut).append(
        // What was recomputed is the evidence, not the run's result: a pass is drawn neutral, not in the green of a met requirement.
        h('div', { class: ['replay-verdict', reeval ? 'v-partial' : ok ? 'v-held' : 'v-unsafe'] },
          h('span', { class: 'glyph' }, icon(ok && !reeval ? 'shield' : 'warn')),
          h('strong', null, reeval ? 'Evidence integrity: verified, but the stored verdicts are not the current ones' : earlier ? 'Evidence integrity: verified against its own record' : ok ? 'Evidence integrity: verified' : 'Evidence integrity: rejected'),
          h('span', { class: 'dim' }, reeval
            ? 'Recorded by an earlier build. The timebases, channels, other metrics and events agree with the recomputation, but the verdicts listed below differ from the ones the current rules give; the outcome, requirements and metrics shown for this run are the stored ones.'
            : earlier
            ? 'Recorded by an earlier build. It was recomputed with the current defaults and agrees with the stored record on the outcome, the safety status, each requirement, the timebases, channels, events and metrics. Texts, the scene and the native files are not compared.'
            : ok ? 'The run was recomputed from its inputs and every check passed.' : 'At least one check failed; the stored run does not reproduce.')),
        reeval ? h('p', { class: 'replay-reeval', role: 'status' }, h('b', null, 'Stored verdicts differ from current ones: '), reeval.detail) : null,
        h('ol', { class: 'checks' }, rep.checks.map((c) => h('li', { class: c.pass ? 'v-pass' : 'v-fail' },
          h('span', { class: 'glyph' }, icon(c.pass ? 'check' : 'cross')),
          h('span', null, c.name),
          c.detail ? h('span', { class: 'mono dim small' }, c.detail) : null))));
    } catch (e) {
      clear(replayOut).append(h('p', { class: 'error-text', role: 'alert' }, `Recomputing failed: ${errorText(e)}`));
    } finally {
      replayBtn.disabled = false;
    }
  }

  async function doExport() {
    exportBtn.disabled = true;
    try {
      const path = await api.exportEvidence(runId, true);
      clear(exportOut);
      if (path) {
        exportOut.append(h('p', null, unchecked ? 'Package written, not recomputed and not a verification: ' : 'Evidence package written to ', h('span', { class: 'mono' }, path), ' ',
          h('button', { type: 'button', class: 'link', onclick: () => api.reveal(path).catch((e) => toast(errorText(e), 'error')) }, 'Show in Explorer')));
      } else {
        exportOut.append(h('p', { class: 'dim' }, 'Export cancelled.'));
      }
    } catch (e) {
      clear(exportOut).append(h('p', { class: 'error-text', role: 'alert' }, `Export failed: ${errorText(e)}`));
    } finally {
      exportBtn.disabled = false;
    }
  }

  const raw = h('details', { class: 'raw' },
    h('summary', null, 'Advanced: raw record JSON'),
    h('p', { class: 'dim small' }, 'The record as it is stored now. Large; rendered on demand.'));
  raw.addEventListener('toggle', () => {
    if (raw.open && !raw.querySelector('pre')) {
      raw.append(h('pre', { class: 'mono raw-pre', tabindex: '0' }, JSON.stringify(record, null, 2)));
    }
  });

  const req = record.request;
  return h('div', { class: 'prov' },
    h('div', { class: 'prov-actions' }, replayBtn, exportBtn),
    replayOut,
    exportOut,
    suspendedNote(),
    h('table', { class: 'kv' }, h('tbody', null,
      row('Run id', runId),
      row('Created (UTC, library metadata)', meta ? meta.created_utc : 'n/a'),
      row('Domain', `${record.domain.id} ${record.domain.version}`),
      row('Contract', record.domain.contract),
      row('Simulator', p.simulator || 'n/a'),
      row('Source sha256', p.source_sha256 || 'n/a', true),
      meta ? row('Host executable sha256', meta.host_sha256, true) : null,
      row('Seed', String(req.seed)))),
    h('h3', null, 'Request'),
    h('pre', { class: 'mono code' }, JSON.stringify(req, null, 2)),
    h('h3', null, `Artifacts (${(p.artifacts || []).length})`),
    h('table', { class: 'grid-table' },
      h('thead', null, h('tr', null, h('th', null, 'path'), h('th', null, 'sha256'), h('th', { class: 'num' }, 'bytes'))),
      h('tbody', null, (p.artifacts || []).map((a) => h('tr', null,
        h('td', { class: 'mono' }, a.path),
        h('td', { class: 'mono', title: a.sha256 }, shortHash(a.sha256, 16), '…'),
        h('td', { class: 'mono num' }, num(a.bytes, 12)))))),
    h('h3', null, 'Reproduce from a repository checkout'),
    h('ul', { class: 'cmds' }, (p.reproduce || []).map((c) => h('li', null, h('code', { class: 'mono' }, prose(c))))),
    raw);
}

function row(k, v, hash) {
  return h('tr', null, h('th', { scope: 'row' }, k), h('td', { class: ['mono', hash ? 'hash' : ''], title: v }, v));
}
