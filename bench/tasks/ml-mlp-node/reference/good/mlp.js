// Reference solution for ml-mlp-node (proves verify.py passes correct code).
'use strict';

/** mulberry32: small deterministic PRNG returning floats in [0, 1). */
function rng(seed) {
  let a = seed >>> 0;
  return function next() {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function createNetwork(layerSizes, seed) {
  if (!Array.isArray(layerSizes) || layerSizes.length < 2) throw new Error('layerSizes needs at least 2 entries');
  const random = rng(seed);
  const layers = [];
  for (let l = 1; l < layerSizes.length; l++) {
    const inputs = layerSizes[l - 1];
    const outputs = layerSizes[l];
    const a = Math.sqrt(6 / (inputs + outputs));
    const W = [];
    for (let i = 0; i < outputs; i++) {
      const row = [];
      for (let j = 0; j < inputs; j++) row.push((random() * 2 - 1) * a);
      W.push(row);
    }
    layers.push({ W, b: new Array(outputs).fill(0) });
  }
  return { layers };
}

function softmax(z) {
  let max = -Infinity;
  for (const v of z) if (v > max) max = v;
  const e = z.map((v) => Math.exp(v - max));
  const sum = e.reduce((s, v) => s + v, 0);
  return e.map((v) => v / sum);
}

/** Activations of every layer: acts[0] = x, acts[L] = probabilities. */
function activations(net, x) {
  const acts = [x];
  const last = net.layers.length - 1;
  net.layers.forEach((layer, l) => {
    const input = acts[l];
    const z = layer.W.map((row, i) => {
      let s = layer.b[i];
      for (let j = 0; j < row.length; j++) s += row[j] * input[j];
      return s;
    });
    acts.push(l === last ? softmax(z) : z.map(Math.tanh));
  });
  return acts;
}

function forward(net, x) {
  const acts = activations(net, x);
  return acts[acts.length - 1];
}

function loss(net, xs, ys) {
  let total = 0;
  for (let n = 0; n < xs.length; n++) {
    const p = forward(net, xs[n])[ys[n]];
    total -= Math.log(Math.max(p, 1e-300));
  }
  return total / xs.length;
}

function zeros(net) {
  return net.layers.map((layer) => ({
    W: layer.W.map((row) => new Array(row.length).fill(0)),
    b: new Array(layer.b.length).fill(0),
  }));
}

function gradients(net, xs, ys) {
  const grads = zeros(net);
  const L = net.layers.length;
  for (let n = 0; n < xs.length; n++) {
    const acts = activations(net, xs[n]);
    // dLoss/dz for softmax + cross-entropy: p - onehot(y).
    let delta = acts[L].slice();
    delta[ys[n]] -= 1;
    for (let l = L - 1; l >= 0; l--) {
      const layer = net.layers[l];
      const input = acts[l];
      for (let i = 0; i < delta.length; i++) {
        grads[l].b[i] += delta[i];
        for (let j = 0; j < input.length; j++) grads[l].W[i][j] += delta[i] * input[j];
      }
      if (l > 0) {
        const previous = new Array(input.length).fill(0);
        for (let j = 0; j < input.length; j++) {
          let s = 0;
          for (let i = 0; i < delta.length; i++) s += layer.W[i][j] * delta[i];
          previous[j] = s * (1 - input[j] * input[j]);
        }
        delta = previous;
      }
    }
  }
  for (const g of grads) {
    g.b = g.b.map((v) => v / xs.length);
    g.W = g.W.map((row) => row.map((v) => v / xs.length));
  }
  return grads;
}

function train(net, xs, ys, options = {}) {
  const { epochs = 100, learningRate = 0.1, batchSize = 16, seed = 0 } = options;
  const random = rng(seed);
  const order = xs.map((_, i) => i);
  const history = [];
  for (let epoch = 0; epoch < epochs; epoch++) {
    for (let i = order.length - 1; i > 0; i--) {
      const j = Math.floor(random() * (i + 1));
      [order[i], order[j]] = [order[j], order[i]];
    }
    for (let start = 0; start < order.length; start += batchSize) {
      const batch = order.slice(start, start + batchSize);
      const grads = gradients(net, batch.map((k) => xs[k]), batch.map((k) => ys[k]));
      net.layers.forEach((layer, l) => {
        for (let i = 0; i < layer.W.length; i++) {
          layer.b[i] -= learningRate * grads[l].b[i];
          for (let j = 0; j < layer.W[i].length; j++) layer.W[i][j] -= learningRate * grads[l].W[i][j];
        }
      });
    }
    history.push(loss(net, xs, ys));
  }
  return history;
}

module.exports = { createNetwork, forward, loss, gradients, train };
