import random
import unittest

import mlp


class MLPTest(unittest.TestCase):
    def test_gradient_matches_finite_differences(self):
        data = mlp.make_data(20, random.Random(3))
        net = mlp.MLP()
        g1, _, g2, _ = net.gradients(data)
        for row, col, analytic in ((0, 1, g1[0][1]), (5, 0, g1[5][0])):
            eps = 1e-6
            net.w1[row][col] += eps
            up = net.loss(data)
            net.w1[row][col] -= 2 * eps
            down = net.loss(data)
            net.w1[row][col] += eps
            self.assertAlmostEqual(analytic, (up - down) / (2 * eps), delta=1e-5)
        eps = 1e-6
        net.w2[2] += eps
        up = net.loss(data)
        net.w2[2] -= 2 * eps
        down = net.loss(data)
        net.w2[2] += eps
        self.assertAlmostEqual(g2[2], (up - down) / (2 * eps), delta=1e-5)

    def test_training_learns(self):
        rng = random.Random(7)
        train, valid = mlp.make_data(400, rng), mlp.make_data(200, rng)
        net = mlp.MLP()
        losses = net.train(train, 1500, 1.0)
        self.assertLess(losses[-1], losses[0])
        self.assertGreaterEqual(mlp.accuracy(net, valid), 0.90)


if __name__ == '__main__':
    unittest.main()
