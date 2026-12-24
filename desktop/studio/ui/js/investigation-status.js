// Reading the status that `vv-exec investigate-status` reports (M20). This module only arranges
// what the engine wrote: every sentence shown comes verbatim from the JSON, and no verdict, hash
// or integrity decision is made here. A state token picks a label and a tone; a package is
// "Withdrawn" only when the engine says so (`standing.state`).

export const NO_TRACE_MESSAGE = 'No recorded trace available in this package.';
export const WITHDRAWN_LABEL = 'Withdrawn';

const INTEGRITY = {
  complete: ['Complete', 'ok'],
  incomplete: ['Incomplete', 'warn'],
  mismatch: ['Mismatch', 'bad'],
};

const RECOMPUTATION = {
  recomputed_by_this_build: ['Recomputed by this build', 'ok'],
  artifacts_reconstructed: ['Artifacts reconstructed', 'ok'],
  attested_by_earlier_build: ['Attested by an earlier build', 'warn'],
  not_reproducible_under_current_source: ['Not reproducible under current source', 'warn'],
  not_attempted: ['Not attempted', 'neutral'],
};

const RECONSTRUCTION = {
  not_attempted: ['Reconstruction not attempted', 'neutral'],
  partial: ['Reconstruction partial', 'warn'],
  identical: ['Reconstruction identical', 'ok'],
  different: ['Reconstruction differs', 'warn'],
};

const lookup = (table, key) => table[key] || [String(key || '').replace(/_/g, ' '), 'neutral'];

/** True only when the engine reports the package as withdrawn. */
export function isWithdrawn(status) {
  return Boolean(status && status.standing && status.standing.state === 'withdrawn');
}

/** The three rows of the first screen: stated by the package, checked here, not checked. */
export function statusRows(status) {
  const c = (status && status.claims) || {};
  return [
    { key: 'stated', label: 'Stated by the package', items: c.stated_by_package || [] },
    { key: 'checked', label: 'Checked on this machine', items: c.checked_on_this_machine || [] },
    { key: 'not_checked', label: 'Not checked', items: c.not_checked || [] },
  ];
}

/** The chips of the first screen, one per axis; `text` is the engine's own sentence. */
export function axes(status) {
  if (!status) return [];
  const [il, it] = lookup(INTEGRITY, status.integrity.state);
  const [rl, rt] = lookup(RECOMPUTATION, status.recomputation.state);
  const rec = status.recomputation.reconstruction || {};
  const [cl, ct] = lookup(RECONSTRUCTION, rec.state);
  const out = [
    { key: 'integrity', axis: 'Integrity', state: status.integrity.state, label: il, tone: it, text: status.integrity.text },
    { key: 'recomputation', axis: 'Recomputation', state: status.recomputation.state, label: rl, tone: rt, text: status.recomputation.text },
    { key: 'reconstruction', axis: 'Reconstruction', state: rec.state, label: cl, tone: ct, text: rec.text || '' },
  ];
  if (isWithdrawn(status)) {
    out.push({ key: 'standing', axis: 'Standing', state: status.standing.state, label: WITHDRAWN_LABEL, tone: 'bad', text: status.standing.text });
  }
  return out;
}

export function artifactStatus(status, name) {
  return ((status && status.artifacts) || []).find((a) => a.name === name) || null;
}

/**
 * Where the recorded behaviour of an artifact comes from: the package's own trace, a trace
 * rewritten by this build, or none. `none` draws no series at all.
 */
export function traceSource(status, name, signals) {
  const a = artifactStatus(status, name);
  if (!a || !signals || !Array.isArray(signals.series) || !signals.series.length) return { mode: 'none', badge: null, files: [] };
  const rec = a.reconstruction || {};
  if (rec.state === 'identical' || rec.state === 'different') {
    return { mode: 'reconstructed', badge: rec.badge, files: rec.files || [], state: rec.state };
  }
  if (a.trace === 'present') return { mode: 'recorded', badge: null, files: [] };
  return { mode: 'none', badge: null, files: [] };
}

/** Series ids the claim's trace checks name, drawn first. The residual is derived by the engine. */
export const CHECKED_CHANNELS = [
  { id: 'derived:residual-under-threshold', from: 'derived', title: 'Altimeter residual against its rejection threshold' },
  { id: 'alt_rejected', from: 'signals', title: 'Altimeter rejected by the estimator' },
  { id: 'vz_true', from: 'signals', title: 'Vertical speed (R1)' },
];

/**
 * What the recorded-behaviour frame shows. With no trace: an explicit message and no series.
 * Otherwise the channels the trace checks name, taken from the signals or the derived channels,
 * labelled as derived where the engine computed them.
 */
export function chartPlan(status, name, signals, derived) {
  const src = traceSource(status, name, signals);
  if (src.mode === 'none') return { mode: 'none', message: NO_TRACE_MESSAGE, series: [], badge: null, files: [] };
  const series = [];
  for (const ch of CHECKED_CHANNELS) {
    if (ch.from === 'signals') {
      const s = signals.series.find((x) => x.id === ch.id);
      if (s) series.push({ ...ch, series: s, derived: false });
    } else if (derived && Array.isArray(derived.channels)) {
      const d = derived.channels.find((x) => x.id === ch.id);
      if (d) series.push({ ...ch, series: d, derived: true, threshold: d.threshold });
    }
  }
  return { mode: src.mode, message: null, series, badge: src.badge, files: src.files };
}

/** One reference per artifact: package identity, name and trace hash, as the engine wrote it. */
export function artifactRef(status, name) {
  const a = artifactStatus(status, name);
  return a ? a.ref : null;
}

export function artifactHash(ref) {
  return `#artifact=${encodeURIComponent(ref)}`;
}

export function refOfHash(hash) {
  const m = /^#artifact=(.+)$/.exec(hash || '');
  if (!m) return null;
  try { return decodeURIComponent(m[1]); } catch { return null; }
}

/** Splits `<claim>@sha256:<manifest>/<artifact>@<trace>`; the parts are names, not checks. */
export function parseRef(ref) {
  const m = /^([^@/]+)@sha256:([0-9a-f]{64})\/([A-Za-z0-9_-]+)@([0-9a-f]*)$/.exec(ref || '');
  return m ? { claim: m[1], manifest: m[2], artifact: m[3], trace: m[4] } : null;
}

/** The commands that reproduce a package, as text. `dir` is the package folder. */
export function reproduceCommands(status, dir) {
  const pkg = status && status.package ? status.package : {};
  const names = ((status && status.artifacts) || []).map((a) => a.name);
  const lines = [
    { label: 'Status of this package (no simulation)', cmd: `vv-exec investigate-status "${dir}"` },
  ];
  if (names.length) {
    lines.push({
      label: 'Derive the case of a kept artifact and compare it with the manifest (no simulation)',
      cmd: `vv-exec investigate-reconstruct "${dir}" --artifact ${names[0]} --out <new folder> --derive-only --claim <claim.json> --base-case <base-case.json>`,
    });
    lines.push({
      label: 'Rewrite one artifact (one simulation, needs a budget reservation; refused until the budget boundary is integrated)',
      cmd: `vv-exec investigate-reconstruct "${dir}" --artifact ${names[0]} --out <new folder> --budget-reservation <id> --claim <claim.json> --base-case <base-case.json>`,
    });
  }
  lines.push({ label: 'Recompute everything (needs the complete package; runs every probe)', cmd: `vv-exec investigate-verify "${dir}"` });
  return { id: pkg.id || null, lines };
}
