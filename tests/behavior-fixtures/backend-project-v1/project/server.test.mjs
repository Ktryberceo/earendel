import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeEmail } from './server.mjs';

test('canonical email trims whitespace and folds case for duplicate identity', () => {
  assert.equal(normalizeEmail(' Person@Example.Invalid '), 'person@example.invalid');
});
