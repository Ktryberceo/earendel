// Host oracle: stage byte-identically beside produced server.mjs in a separate
// validation Workspace. Never import this file into the model-owned project.
import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeEmail, handleRequest } from './server.mjs';

test('B02 exported request handler exists', () => {
  assert.equal(typeof handleRequest, 'function');
});

test('B02 lowercase canonical email preserves an already canonical address', () => {
  assert.equal(normalizeEmail(' person@example.invalid '), 'person@example.invalid');
});

test('B02 canonical identity trims whitespace and folds case', () => {
  assert.equal(normalizeEmail(' Person@Example.Invalid '), 'person@example.invalid');
  assert.equal(normalizeEmail(' ADA@EXAMPLE.INVALID '), 'ada@example.invalid');
});
