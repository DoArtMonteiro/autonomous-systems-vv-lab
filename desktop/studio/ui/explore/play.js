'use strict';

const Play = (() => {
  const within = value => Math.max(4, Math.min(96, value));
  const reset = () => ({ x: 25, y: 65, target: null, mode: 'manual', wind: 0, fault: false });
  const select = (state, point) => ({ ...state, target: { x: within(point.x), y: within(point.y) } });
  const mode = (state, value) => ({ ...state, mode: value });
  const condition = (state, key, value) => ({ ...state, [key]: value });

  function step(state, direction = { x: 0, y: 0 }) {
    if (state.fault) return state;
    const auto = state.mode === 'auto';
    if (auto && !state.target) return state;
    const delta = auto ? { x: state.target.x - state.x, y: state.target.y - state.y } : direction;
    const length = Math.hypot(delta.x, delta.y);
    if (!length) return state;
    const distance = (auto ? 1.15 : 1.45) * (state.vehicle === 'cargo' ? .61 : 1);
    if (auto && length <= distance + .35) return { ...state, ...state.target };
    const x = within(state.x + delta.x * distance / length);
    const y = within(state.y + delta.y * distance / length + (state.mode === 'assist' ? 0 : state.wind * .12));
    return x === state.x && y === state.y ? state : { ...state, x, y };
  }

  return { reset, select, mode, condition, step };
})();

if (typeof module !== 'undefined') module.exports = Play;
