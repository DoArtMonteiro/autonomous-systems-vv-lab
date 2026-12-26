// Pure selection rules of the Play page: which worlds, scenarios and control modes go with a
// vehicle, and what to fall back to when a choice stops being valid. No imports and no DOM, so the
// UI tests can drive it directly.

export const byId = (list, id) => (list || []).find((x) => x.id === id) || null;

/** The catalogue's reason why this vehicle cannot use this world, or null. */
export function worldReason(vehicle, worldId) {
  return (vehicle && vehicle.unavailable && vehicle.unavailable[worldId]) || null;
}

export function scenariosOf(catalogue, vehicle) {
  return ((vehicle && vehicle.scenarios) || []).map((id) => byId(catalogue.scenarios, id)).filter(Boolean);
}

/** 'drive' or 'fly': the kind of the vehicle's scenarios. */
export function kindOf(catalogue, vehicle) {
  const first = scenariosOf(catalogue, vehicle)[0];
  return first ? first.kind : 'drive';
}

/** Which of a control mode's texts to show: boats and motorcycles have their own, the rest follow the scenarios. */
export function mannerOf(catalogue, vehicle) {
  return { boat: 'sail', bike: 'ride' }[vehicle && vehicle.body] || kindOf(catalogue, vehicle);
}

export function modeText(catalogue, vehicle, mode) {
  return mode ? mode[mannerOf(catalogue, vehicle)] || mode[kindOf(catalogue, vehicle)] || '' : '';
}

const YOU = { sail: 'You take the helm.', ride: 'You ride it.', fly: 'You fly it.', drive: 'You drive it.' };

export const youText = (catalogue, vehicle) => YOU[mannerOf(catalogue, vehicle)];

export function grouped(catalogue) {
  const known = new Set(catalogue.categories.map((c) => c.id));
  const groups = catalogue.categories.map((c) => ({ ...c, vehicles: catalogue.vehicles.filter((v) => v.category === c.id) }));
  const rest = catalogue.vehicles.filter((v) => !known.has(v.category));
  if (rest.length) groups.push({ id: 'other', name: 'Other', vehicles: rest });
  return groups.filter((g) => g.vehicles.length);
}

/**
 * Makes a wanted choice valid. Returns the choice and one sentence per thing that had to change.
 * A field that was never chosen (or names nothing in the catalogue) falls back without a notice.
 */
export function resolve(catalogue, wanted = {}) {
  const notices = [];
  const vehicle = byId(catalogue.vehicles, wanted.vehicle) || catalogue.vehicles[0];
  const open = catalogue.worlds.filter((w) => !worldReason(vehicle, w.id));

  let world = byId(catalogue.worlds, wanted.world);
  if (!world || worldReason(vehicle, world.id)) {
    const next = open[0] || catalogue.worlds[0];
    if (world) notices.push(`${world.name} is not available for ${vehicle.name}. ${worldReason(vehicle, world.id)} Switched to ${next.name}.`);
    world = next;
  }

  const scenarios = scenariosOf(catalogue, vehicle);
  let scenario = byId(scenarios, wanted.scenario);
  if (!scenario) {
    scenario = scenarios[0];
    const lost = byId(catalogue.scenarios, wanted.scenario);
    if (lost && scenario) notices.push(`${lost.name} is not a ${vehicle.name} scenario. Switched to ${scenario.name}.`);
  }

  const mode = byId(catalogue.modes, wanted.mode) || byId(catalogue.modes, 'auto') || catalogue.modes[0];
  return { choice: { vehicle: vehicle.id, world: world.id, scenario: scenario ? scenario.id : '', mode: mode.id }, notices };
}

export function durationText(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '';
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

const OUTCOMES = { landed: 'Landed', arrived: 'Arrived', lost: 'Lost', tipped: 'Tipped over', crashed: 'Crashed', stopped: 'Stopped' };

export function outcomeText(outcome) {
  if (!outcome) return '';
  const text = String(outcome).replace(/[_-]+/g, ' ');
  return OUTCOMES[outcome] || text.charAt(0).toUpperCase() + text.slice(1);
}

/** Recording start as local date and time; the raw text when it is not a date. The launcher takes
    it from the file name, where the time is written with hyphens. */
export function whenText(started) {
  const d = new Date(String(started || '').replace(/T(\d\d)-(\d\d)-(\d\d)$/, 'T$1:$2:$3'));
  if (!started || Number.isNaN(d.getTime())) return String(started || '');
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}
