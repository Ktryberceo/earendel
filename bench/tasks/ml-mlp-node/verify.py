#!/usr/bin/env python3
"""L2 for ml-mlp-node: the declared module API, exercised in a jailed Node process.

The verifier writes its own harness, which loads the delivered mlp.js, and recomputes everything
it prints independently in Python:
  - createNetwork: shapes, determinism per seed, Glorot-uniform range and spread, zero biases;
  - forward / loss on networks whose parameters the verifier sets (random, with 0, 1 and 2 hidden
    layers) against its own tanh/softmax forward pass, plus logits in the thousands (stability);
  - gradients against the verifier's own central finite differences of its own loss, and net
    left unchanged;
  - train on hidden concentric rings (3 classes, fixed seed): accuracy of the final parameters on
    600 held-out points, computed with the verifier's own forward pass; the returned history is
    the per-epoch training loss; same options give the same result.
"""
import json
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import verify_lib as v

MODULE = 'mlp.js'
MARK = '@@VERIFIER-RESULT@@'

HARNESS = r"""
'use strict';
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = {};
function safe(fn) { try { return { ok: fn() }; } catch (e) { return { error: String((e && e.stack) || e).slice(0, 400) }; } }
const arr = (a) => Array.from(a, (v) => (typeof v === 'number' ? v : NaN));
const params = (net) => net.layers.map((l) => ({ W: Array.from(l.W, arr), b: arr(l.b) }));
let mlp;
try { mlp = require(input.module); } catch (e) { out.load = String((e && e.stack) || e).slice(0, 400); }
if (mlp) {
  out.exports = Object.keys(mlp).filter((k) => typeof mlp[k] === 'function');
  out.init = input.init.map(([sizes, seed]) => safe(() => params(mlp.createNetwork(sizes, seed))));
  out.checks = input.checks.map((c) => safe(() => {
    const net = mlp.createNetwork(c.sizes, 1);
    c.params.forEach((p, l) => {
      p.W.forEach((row, i) => row.forEach((value, j) => { net.layers[l].W[i][j] = value; }));
      p.b.forEach((value, i) => { net.layers[l].b[i] = value; });
    });
    const before = JSON.stringify(params(net));
    const probs = c.xs.map((x) => arr(mlp.forward(net, x)));
    if (c.stable) return { probs };
    const loss = mlp.loss(net, c.xs, c.ys);
    const grads = mlp.gradients(net, c.xs, c.ys).map((g) => ({ W: Array.from(g.W, arr), b: arr(g.b) }));
    return { probs, loss, grads, unchanged: JSON.stringify(params(net)) === before };
  }));
  out.train = input.train.map((t) => safe(() => {
    const net = mlp.createNetwork(t.sizes, t.seed);
    const started = Date.now();
    const history = arr(mlp.train(net, t.xs, t.ys, t.options));
    return { history, params: params(net), ms: Date.now() - started };
  }));
}
process.stdout.write('\n' + %(mark)s + JSON.stringify(out) + '\n');
"""


def own_forward(params, x):
    a = list(x)
    for index, layer in enumerate(params):
        z = [b + sum(w * v for w, v in zip(row, a)) for row, b in zip(layer['W'], layer['b'])]
        if index == len(params) - 1:
            top = max(z)
            e = [math.exp(t - top) for t in z]
            s = sum(e)
            return [t / s for t in e], [t - top - math.log(s) for t in z]
        a = [math.tanh(t) for t in z]


def own_loss(params, xs, ys):
    return -sum(own_forward(params, x)[1][y] for x, y in zip(xs, ys)) / len(xs)


def finite_differences(params, xs, ys, eps=1e-5):
    grads = []
    for layer in params:
        g = {'W': [[0.0] * len(row) for row in layer['W']], 'b': [0.0] * len(layer['b'])}
        for i, row in enumerate(layer['W']):
            for j in range(len(row)):
                keep = row[j]
                row[j] = keep + eps
                up = own_loss(params, xs, ys)
                row[j] = keep - eps
                down = own_loss(params, xs, ys)
                row[j] = keep
                g['W'][i][j] = (up - down) / (2 * eps)
        for i in range(len(layer['b'])):
            keep = layer['b'][i]
            layer['b'][i] = keep + eps
            up = own_loss(params, xs, ys)
            layer['b'][i] = keep - eps
            down = own_loss(params, xs, ys)
            layer['b'][i] = keep
            g['b'][i] = (up - down) / (2 * eps)
        grads.append(g)
    return grads


def random_params(rng, sizes, scale):
    return [{'W': [[rng.gauss(0, scale) for _ in range(n_in)] for _ in range(n_out)],
             'b': [rng.gauss(0, scale / 2) for _ in range(n_out)]} for n_in, n_out in zip(sizes, sizes[1:])]


def rings(rng, n):
    xs, ys = [], []
    bands = [(0.0, 0.35), (0.6, 0.9), (1.15, 1.45)]
    for k in range(n):
        label = k % 3
        lo, hi = bands[label]
        r = math.sqrt(rng.uniform(lo * lo, hi * hi)) + rng.gauss(0, 0.03)
        t = rng.uniform(0, 2 * math.pi)
        xs.append([round(r * math.cos(t), 6), round(r * math.sin(t), 6)])
        ys.append(label)
    return xs, ys


def finite(values):
    return all(isinstance(x, (int, float)) and math.isfinite(x) for x in values)


def shape(params):
    return [(len(layer['W']), len(layer['W'][0]) if layer['W'] else 0, len(layer['b'])) for layer in params]


def expected_shape(sizes):
    return [(n_out, n_in, n_out) for n_in, n_out in zip(sizes, sizes[1:])]


def flat(params):
    return [x for layer in params for row in layer['W'] for x in row] + [x for layer in params for x in layer['b']]


def main():
    project, keep = v.arguments()
    work = v.workdir('ml-mlp')
    verdict = v.Verdict(keep)
    src = v.copy_project(project, work / 'src', ('.js', '.cjs', '.mjs', '.json'))
    if not (src / MODULE).is_file():
        verdict.fail(f'there is no {MODULE} to load')
        verdict.finish('nothing to load')
    node = v.node()
    rng = random.Random(4242)

    init = [[[2, 16, 16, 3], 42], [[2, 16, 16, 3], 42], [[2, 16, 16, 3], 43], [[30, 50, 10], 7]]
    checks = []
    for sizes, scale in (([3, 5, 4, 3], 0.8), ([4, 3], 1.0), ([2, 6, 2], 1.5)):
        n = 7
        checks.append({'sizes': sizes, 'params': random_params(rng, sizes, scale),
                       'xs': [[rng.gauss(0, 1) for _ in range(sizes[0])] for _ in range(n)],
                       'ys': [rng.randrange(sizes[-1]) for _ in range(n)]})
    stable_params = [{'W': [[400.0, -300.0], [-500.0, 250.0], [100.0, 700.0]], 'b': [0.0, 10.0, -20.0]}]
    checks.append({'sizes': [2, 3], 'params': stable_params, 'xs': [[3.0, -4.0], [-2.5, 6.0], [5.0, 5.0]],
                   'ys': [0, 0, 0], 'stable': True})
    train_xs, train_ys = rings(random.Random(31337), 600)
    test_xs, test_ys = rings(random.Random(31338), 600)
    options = {'epochs': 300, 'learningRate': 0.1, 'batchSize': 16, 'seed': 5}
    small = {'epochs': 15, 'learningRate': 0.05, 'batchSize': 10, 'seed': 9}
    train = [{'sizes': [2, 16, 16, 3], 'seed': 11, 'xs': train_xs, 'ys': train_ys, 'options': options},
             {'sizes': [2, 8, 3], 'seed': 3, 'xs': train_xs[:200], 'ys': train_ys[:200], 'options': small},
             {'sizes': [2, 8, 3], 'seed': 3, 'xs': train_xs[:200], 'ys': train_ys[:200], 'options': small}]

    harness = work / 'harness' / 'harness.js'
    harness.parent.mkdir()
    harness.write_text(HARNESS % {'mark': json.dumps(MARK)})
    payload = json.dumps({'module': str(src / MODULE), 'init': init, 'checks': checks, 'train': train}).encode()
    result = v.run([node, str(harness)], work, stdin=payload, cwd=src, exec_allow=[node], timeout=180, cpu_seconds=180)
    verdict.save('harness.out', result.stdout[-20000:])
    if result.timed_out:
        verdict.fail('loading mlp.js and training a [2, 16, 16, 3] network on 600 points for 300 epochs took longer than 3 minutes')
        verdict.finish('timed out')
    text = result.text
    if MARK not in text:
        verdict.fail(f'the module could not be used from Node (exit {result.code}): {result.tail()}')
        verdict.finish('harness failed')
    out = json.loads(text.rsplit(MARK, 1)[1].strip())
    if 'load' in out:
        verdict.fail(f'require("./mlp.js") threw: {out["load"]}')
        verdict.finish('module did not load')
    missing = [name for name in ('createNetwork', 'forward', 'loss', 'gradients', 'train') if name not in out['exports']]
    if missing:
        verdict.fail(f'mlp.js does not export {", ".join(missing)} (exports: {", ".join(out["exports"]) or "nothing"})')
        verdict.finish('API missing')

    # createNetwork
    nets = [entry.get('ok') for entry in out['init']]
    errors = [entry['error'] for entry in out['init'] if 'error' in entry]
    if errors:
        verdict.fail(f'createNetwork threw: {errors[0]}')
    else:
        for (sizes, seed), net in zip(init, nets):
            if shape(net) != expected_shape(sizes):
                verdict.fail(f'createNetwork({sizes}, {seed}) has layer shapes (out, in, bias) {shape(net)}; '
                             f'expected {expected_shape(sizes)}')
        if all(shape(net) == expected_shape(sizes) for (sizes, _), net in zip(init, nets)):
            verdict.check(flat(nets[0]) == flat(nets[1]), 'createNetwork with the same seed returned different weights')
            verdict.check(flat(nets[0]) != flat(nets[2]), 'createNetwork with seeds 42 and 43 returned the same weights')
            for (sizes, seed), net in zip(init, nets):
                for l, layer in enumerate(net):
                    a = math.sqrt(6 / (sizes[l] + sizes[l + 1]))
                    weights = [x for row in layer['W'] for x in row]
                    if not finite(weights) or max(abs(x) for x in weights) > a + 1e-9:
                        verdict.fail(f'createNetwork({sizes}, {seed}) layer {l}: weights outside [-{a:.4f}, {a:.4f}]')
                        break
                    if any(x != 0 for x in layer['b']):
                        verdict.fail(f'createNetwork({sizes}, {seed}) layer {l}: biases are not 0')
                        break
            big = [x for row in nets[3][0]['W'] for x in row]
            a = math.sqrt(6 / 80)
            variance = sum(x * x for x in big) / len(big)
            verdict.check(abs(sum(big) / len(big)) < 0.1 * a and 0.75 < variance / (a * a / 3) < 1.25,
                          f'createNetwork([30, 50, 10], 7): first-layer weights have mean {sum(big) / len(big):.4f} and '
                          f'variance {variance:.4f}; uniform in [-{a:.3f}, {a:.3f}] has mean 0 and variance {a * a / 3:.4f}')

    # forward, loss, gradients on networks the verifier set
    for check, entry in zip(checks, out['checks']):
        name = f'network {check["sizes"]}' + (' with logits in the thousands' if check.get('stable') else '')
        if 'error' in entry:
            verdict.fail(f'{name}: forward/loss/gradients threw: {entry["error"]}')
            continue
        got = entry['ok']
        own = [own_forward(check['params'], x)[0] for x in check['xs']]
        bad = [i for i, (p, q) in enumerate(zip(got['probs'], own))
               if len(p) != len(q) or not finite(p) or max(abs(a - b) for a, b in zip(p, q)) > 1e-9]
        if bad:
            i = bad[0]
            verdict.fail(f'{name}: forward({check["xs"][i]}) returned {[round(x, 6) if isinstance(x, float) else x for x in got["probs"][i]]}; '
                         f'tanh hidden layers and a softmax output give {[round(x, 6) for x in own[i]]}')
            continue
        if check.get('stable'):
            continue
        own_value = own_loss(check['params'], check['xs'], check['ys'])
        verdict.check(isinstance(got['loss'], (int, float)) and abs(got['loss'] - own_value) <= 1e-9 * max(1, own_value),
                      f'{name}: loss returned {got["loss"]}; mean cross-entropy is {own_value}')
        verdict.check(got['unchanged'], f'{name}: gradients() modified the network')
        grads = got['grads']
        if shape(grads) != shape(check['params']):
            verdict.fail(f'{name}: gradients have shapes {shape(grads)}; the parameters have {shape(check["params"])}')
            continue
        fd = finite_differences(check['params'], check['xs'], check['ys'])
        worst = None
        for l, (g, f) in enumerate(zip(grads, fd)):
            pairs = [(f'W[{i}][{j}]', g['W'][i][j], f['W'][i][j]) for i in range(len(f['W'])) for j in range(len(f['W'][i]))]
            pairs += [(f'b[{i}]', g['b'][i], f['b'][i]) for i in range(len(f['b']))]
            for label, a, b in pairs:
                if not (isinstance(a, (int, float)) and math.isfinite(a)) or abs(a - b) > 1e-6 + 1e-4 * abs(b):
                    worst = worst or (l, label, a, b)
        if worst:
            l, label, a, b = worst
            verdict.fail(f'{name}: gradient of layer {l} {label} is {a}, finite differences give {b:.8f}')

    # train
    entries = out['train']
    if 'error' in entries[0]:
        verdict.fail(f'train threw: {entries[0]["error"]}')
    else:
        got = entries[0]['ok']
        history, params = got['history'], got['params']
        if len(history) != options['epochs'] or not finite(history):
            verdict.fail(f'train for 300 epochs returned a history of {len(history)} values '
                         f'({"finite" if finite(history) else "with NaN or Infinity"}); expected 300 finite losses')
        elif shape(params) != expected_shape([2, 16, 16, 3]) or not finite(flat(params)):
            verdict.fail('after train the network parameters are missing, reshaped or not finite')
        else:
            final = own_loss(params, train_xs, train_ys)
            verdict.check(abs(history[-1] - final) <= 1e-6 * max(1, final),
                          f'train returned final loss {history[-1]:.6f}, but the trained network has mean training '
                          f'cross-entropy {final:.6f}')
            verdict.check(history[-1] < history[0], f'training loss did not fall: {history[0]:.4f} -> {history[-1]:.4f}')
            correct = sum(max(range(3), key=lambda k: own_forward(params, x)[0][k]) == y for x, y in zip(test_xs, test_ys))
            verdict.check(correct >= 0.9 * len(test_xs),
                          f'after training [2, 16, 16, 3] on 600 points of three concentric rings (300 epochs, '
                          f'learning rate 0.1, batch 16) it classifies {correct}/600 held-out points correctly, below 90%')
    if any('error' in e for e in entries[1:]):
        verdict.fail(f'train threw: {next(e["error"] for e in entries[1:] if "error" in e)}')
    else:
        verdict.check(entries[1]['ok']['history'] == entries[2]['ok']['history'],
                      'two identical train calls (same network seed, data and options) gave different loss histories')
    summary = (f'init, forward/loss/gradients on 3 random networks + stability, finite differences, '
               f'rings training ({entries[0].get("ok", {}).get("ms", "?")} ms), determinism')
    verdict.finish(summary)


if __name__ == '__main__':
    main()
