"""Deliberately broken u05 solution (proves verify_real.py fails it): wrong gradient sign. Stdlib only."""
import math
import random

H = 8


def make_data(n, rng):
    points = [(rng.uniform(-1, 1), rng.uniform(-1, 1)) for _ in range(n)]
    return [(p, 1.0 if p[0] ** 2 + p[1] ** 2 < 0.36 else 0.0) for p in points]


class MLP:
    def __init__(self, seed=1):
        rng = random.Random(seed)
        self.w1 = [[rng.gauss(0, 1) for _ in range(2)] for _ in range(H)]
        self.b1 = [0.0] * H
        self.w2 = [rng.gauss(0, 0.5) for _ in range(H)]
        self.b2 = 0.0

    def forward(self, p):
        h = [math.tanh(w[0] * p[0] + w[1] * p[1] + b) for w, b in zip(self.w1, self.b1)]
        z = sum(w * x for w, x in zip(self.w2, h)) + self.b2
        return h, 1 / (1 + math.exp(-z))

    def predict(self, p):
        return self.forward(p)[1]

    def loss(self, data):
        eps = 1e-12
        return -sum(y * math.log(self.predict(p) + eps) + (1 - y) * math.log(1 - self.predict(p) + eps)
                    for p, y in data) / len(data)

    def gradients(self, data):
        g1 = [[0.0, 0.0] for _ in range(H)]
        gb1, g2, gb2 = [0.0] * H, [0.0] * H, 0.0
        for p, y in data:
            h, out = self.forward(p)
            d = (y - out) / len(data)  # BROKEN: wrong sign
            gb2 += d
            for j in range(H):
                g2[j] += d * h[j]
                dh = d * self.w2[j] * (1 - h[j] ** 2)
                gb1[j] += dh
                g1[j][0] += dh * p[0]
                g1[j][1] += dh * p[1]
        return g1, gb1, g2, gb2

    def step(self, data, lr):
        g1, gb1, g2, gb2 = self.gradients(data)
        for j in range(H):
            self.w1[j][0] -= lr * g1[j][0]
            self.w1[j][1] -= lr * g1[j][1]
            self.b1[j] -= lr * gb1[j]
            self.w2[j] -= lr * g2[j]
        self.b2 -= lr * gb2

    def train(self, data, epochs, lr):
        losses = []
        for epoch in range(1, epochs + 1):
            self.step(data, lr)
            losses.append(self.loss(data))
            if epoch % 100 == 0:
                print(f'epoch {epoch} loss {losses[-1]:.4f}')
        return losses


def accuracy(net, data):
    return sum((net.predict(p) >= 0.5) == (y == 1.0) for p, y in data) / len(data)


def main(epochs=1500, lr=1.0):
    rng = random.Random(7)
    train, valid = make_data(400, rng), make_data(200, rng)
    net = MLP()
    net.train(train, epochs, lr)
    print(f'validation accuracy {accuracy(net, valid):.1%}')


if __name__ == '__main__':
    main()
