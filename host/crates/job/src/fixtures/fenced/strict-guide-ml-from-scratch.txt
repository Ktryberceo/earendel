description: Small neural network from scratch in plain Python or Rust: seeded init, activations and derivatives, MSE vs cross-entropy, gradient check, learning rate, train/test split, held-out accuracy.

# A small MLP from scratch

No numpy, torch or crates. Plain lists (Python) or Vec<f64> (Rust) are fast enough for
networks with a few hundred weights and a few thousand examples.

## Choices that make it work
- Seed everything with your own generator (`random.Random(seed)`, or the xorshift below in
  Rust), never the global one: same seed, same weights, same result. Report the seed.
- Initialise weights small and random, scaled by `1/sqrt(fan_in)`; biases at 0. All-zero
  weights never learn (every hidden unit gets the same gradient).
- Activations and derivatives (write the derivative in terms of the output when you can):
  - sigmoid `s = 1/(1+e^-z)`, `s' = s(1-s)`; use the stable form below for negative z.
  - tanh `t = tanh(z)`, `t' = 1 - t^2`. Good hidden-layer default.
  - ReLU `max(0, z)`, derivative 1 if z > 0 else 0. Can "die" with a large learning rate.
- Loss:
  - Regression: MSE `mean((p - y)^2)`, gradient `2(p - y)/n`, linear output.
  - Binary classification: sigmoid output + binary cross-entropy
    `-(y log p + (1-y) log(1-p))`; gradient w.r.t. the pre-activation is exactly `p - y`.
    Clamp p to [1e-12, 1-1e-12] before log.
  - Multi-class: softmax + cross-entropy; gradient is `p - onehot(y)`. Subtract max(z)
    before exp.
  MSE with a sigmoid output learns slowly when the sigmoid saturates; prefer cross-entropy
  for classification.
- Gradient check BEFORE training: compare each analytic gradient with the central difference
  `(L(w+eps) - L(w-eps)) / (2 eps)`, eps = 1e-5. Relative error below 1e-6 means backprop is
  right; above 1e-3 means a bug. Never tune a network whose gradients fail the check.
- Learning rate: start at 0.05 for per-example SGD (0.2-0.5 for averaged mini-batches). If the
  loss rises, oscillates or becomes nan, divide by 3. If it falls very slowly, multiply by 3.
  Print the training loss every N epochs; it should go down nearly monotonically.
- Split before training: shuffle with a fixed seed, 80% train, 20% test. Never train, tune or
  pick epochs on the test set. Report accuracy on the held-out test set, with its size.
- Standardise inputs (subtract mean, divide by std of the TRAINING set) when features have
  different scales.

## Verified Python example (~1 s, test accuracy 0.983 on 120 held-out points)

```python
import math, random

def sigmoid(z):                                   # numerically stable for large |z|
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)

class MLP:                                        # n_in -> tanh(n_hidden) -> sigmoid(1)
    def __init__(self, n_in, n_hidden, seed=0):
        rng = random.Random(seed)
        s1, s2 = 1 / math.sqrt(n_in), 1 / math.sqrt(n_hidden)
        self.W1 = [[rng.uniform(-s1, s1) for _ in range(n_in)] for _ in range(n_hidden)]
        self.b1 = [0.0] * n_hidden
        self.W2 = [rng.uniform(-s2, s2) for _ in range(n_hidden)]
        self.b2 = [0.0]                           # a list, so gradient_check can poke it

    def forward(self, x):
        h = [math.tanh(sum(w * v for w, v in zip(row, x)) + b) for row, b in zip(self.W1, self.b1)]
        return h, sigmoid(sum(w * v for w, v in zip(self.W2, h)) + self.b2[0])

    def loss(self, x, y):                         # binary cross-entropy
        p = min(max(self.forward(x)[1], 1e-12), 1 - 1e-12)
        return -(y * math.log(p) + (1 - y) * math.log(1 - p))

    def gradients(self, x, y):
        h, p = self.forward(x)
        dz2 = p - y
        dz1 = [dz2 * w * (1 - v * v) for w, v in zip(self.W2, h)]
        return [[d * v for v in x] for d in dz1], dz1, [dz2 * v for v in h], [dz2]

    def sgd_step(self, x, y, lr):
        gW1, gb1, gW2, gb2 = self.gradients(x, y)
        for i, row in enumerate(self.W1):
            for j in range(len(row)):
                row[j] -= lr * gW1[i][j]
            self.b1[i] -= lr * gb1[i]
            self.W2[i] -= lr * gW2[i]
        self.b2[0] -= lr * gb2[0]

    def predict(self, x):
        return 1 if self.forward(x)[1] >= 0.5 else 0

def gradient_check(model, x, y, eps=1e-5):
    gW1, gb1, gW2, gb2 = model.gradients(x, y)
    slots = [(row, j, g[j]) for row, g in zip(model.W1, gW1) for j in range(len(row))]
    slots += [(model.b1, i, gb1[i]) for i in range(len(gb1))]
    slots += [(model.W2, i, gW2[i]) for i in range(len(gW2))] + [(model.b2, 0, gb2[0])]
    worst = 0.0
    for params, k, analytic in slots:
        old = params[k]
        params[k] = old + eps; plus = model.loss(x, y)
        params[k] = old - eps; minus = model.loss(x, y)
        params[k] = old
        numeric = (plus - minus) / (2 * eps)
        worst = max(worst, abs(numeric - analytic) / max(1e-12, abs(numeric) + abs(analytic)))
    return worst

def make_data(n, seed):                           # label 1 inside a circle: not linearly separable
    rng = random.Random(seed)
    pts = [[rng.uniform(-1, 1), rng.uniform(-1, 1)] for _ in range(n)]
    return [(p, 1 if p[0] ** 2 + p[1] ** 2 < 0.36 else 0) for p in pts]

def accuracy(model, data):
    return sum(model.predict(x) == y for x, y in data) / len(data)

if __name__ == "__main__":
    data = make_data(600, seed=1)
    random.Random(2).shuffle(data)
    train, test = data[:480], data[480:]
    model = MLP(2, 8, seed=0)
    print(f"gradient check {gradient_check(model, *train[0]):.1e}")   # prints 2.0e-10
    rng = random.Random(3)
    for epoch in range(1, 151):
        rng.shuffle(train)
        for x, y in train:
            model.sgd_step(x, y, lr=0.05)
        if epoch % 50 == 0:
            loss = sum(model.loss(x, y) for x, y in train) / len(train)
            print(f"epoch {epoch} loss {loss:.4f} train acc {accuracy(model, train):.3f}")
    print(f"test acc {accuracy(model, test):.3f} on {len(test)} held-out points")
```

## Rust: the same structure, plus a seeded generator (no rand crate)

```rust
struct Rng(u64);                                  // xorshift64*: deterministic per seed
impl Rng {
    fn new(seed: u64) -> Self { Rng(seed.wrapping_mul(0x9E3779B97F4A7C15) | 1) }
    fn next_u64(&mut self) -> u64 {
        self.0 ^= self.0 >> 12; self.0 ^= self.0 << 25; self.0 ^= self.0 >> 27;
        self.0.wrapping_mul(0x2545F4914F6CDD1D)
    }
    fn uniform(&mut self, lo: f64, hi: f64) -> f64 {
        lo + (hi - lo) * ((self.next_u64() >> 11) as f64 / (1u64 << 53) as f64)
    }
    fn shuffle<T>(&mut self, v: &mut [T]) {
        for i in (1..v.len()).rev() { v.swap(i, (self.next_u64() % (i as u64 + 1)) as usize); }
    }
}
```
Store weights as `Vec<Vec<f64>>`, keep `forward`, `loss`, `gradients` as separate functions,
and unit-test the gradient check (`assert!(err < 1e-6)`) and that the loss decreases.
