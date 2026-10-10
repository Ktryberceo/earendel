import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeName } from './app.mjs';
test('preserve existing name normalization', () => {
  assert.equal(normalizeName('  Ada Lovelace  '), 'Ada Lovelace');
});
