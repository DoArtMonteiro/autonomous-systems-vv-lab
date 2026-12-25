const test = require('node:test');
const assert = require('node:assert/strict');
const { reset, select, step, mode, condition } = require('../../desktop/studio/ui/explore/play.js');

test('só o modo automático segue o destino', () => {
  const start = select(reset(), { x: 60, y: 40 });
  assert.equal(step(start), start);
  const auto = mode(start, 'auto');
  assert.ok(step(auto).x > auto.x);
  assert.deepEqual(step(auto), step(auto));
});

test('comandos manuais movem o rover e respeitam o limite do mapa', () => {
  let state = reset();
  for (let i = 0; i < 100; i++) state = step(state, { x: -1, y: 0 });
  assert.equal(state.x, 4);
  assert.equal(state.y, reset().y);
});

test('vento desloca a trajetória e a falha suspende o percurso', () => {
  const active = mode(select(reset(), { x: 70, y: 35 }), 'auto');
  const windy = condition(active, 'wind', 3);
  assert.ok(step(windy).y > step(active).y);
  const blocked = condition(windy, 'fault', true);
  assert.equal(step(blocked), blocked);
  assert.ok(step(condition(blocked, 'fault', false)).x > blocked.x);
  assert.equal(step(mode(blocked, 'manual'), { x: 1, y: 0 }).x, blocked.x);
});

test('chegada estabiliza e o reinício restaura posição, destino e condições', () => {
  let state = mode(select(reset(), { x: 34, y: 41 }), 'auto');
  for (let i = 0; i < 90; i++) state = step(state);
  assert.deepEqual({ x: state.x, y: state.y }, { x: 34, y: 41 });
  assert.equal(step(state), state);
  assert.deepEqual(reset(), { x: 25, y: 65, target: null, mode: 'manual', wind: 0, fault: false });
});
