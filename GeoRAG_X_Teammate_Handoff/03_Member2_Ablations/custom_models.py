"""Two trainable architectures with explicit forward and backward passes."""
import numpy as np
from scipy.special import expit, softmax


class SpectralGatedClassifier:
    """Spectral indices gate a learned projection of all pixel features."""

    def __init__(self, width=48):
        self.width = width

    def forward(self, x, params):
        a, b, c, d, e, f = params
        projected = np.tanh(x @ a + b)
        gate = expit(x[:, :3] @ c + d)
        hidden = projected * gate
        return hidden @ e + f, (projected, gate, hidden)

    def backward(self, x, params, cache, grad):
        projected, gate, hidden = cache
        dh = grad @ params[4].T
        dp = dh * gate * (1 - projected ** 2)
        dg = dh * projected * gate * (1 - gate)
        return [x.T @ dp, dp.sum(0), x[:, :3].T @ dg, dg.sum(0),
                hidden.T @ grad, grad.sum(0)]

    def initialize(self, x, rng):
        w = self.width
        return [weights(rng, x.shape[1], w), np.zeros(w, np.float32),
                weights(rng, 3, w), np.zeros(w, np.float32),
                weights(rng, w, 4), np.zeros(4, np.float32)]


class ContextRoutedResidualClassifier:
    """Route corrections between pixel and spatial-contrast experts."""

    def __init__(self, width=48):
        self.width = width

    def forward(self, x, params):
        a, b, c, d, e, f, g, h, j, k = params
        pixel, contrast, routing = x[:, :-4], x[:, -4:-1], x[:, -4:]
        hp = np.tanh(pixel @ a + b)
        hc = np.tanh(np.column_stack((pixel, contrast)) @ c + d)
        route = expit(routing @ e + f)
        rp, rc = hp @ g + h, hc @ j + k
        return rp * (1 - route) + rc * route, (hp, hc, route, rp, rc)

    def backward(self, x, params, cache, grad):
        hp, hc, route, rp, rc = cache
        pixel, contrast, routing = x[:, :-4], x[:, -4:-1], x[:, -4:]
        gp, gc = grad * (1 - route), grad * route
        da = (gp @ params[6].T) * (1 - hp ** 2)
        dc = (gc @ params[8].T) * (1 - hc ** 2)
        dr = grad * (rc - rp) * route * (1 - route)
        return [pixel.T @ da, da.sum(0), np.column_stack((pixel, contrast)).T @ dc,
                dc.sum(0), routing.T @ dr, dr.sum(0), hp.T @ gp, gp.sum(0),
                hc.T @ gc, gc.sum(0)]

    def initialize(self, x, rng):
        w, p = self.width, x.shape[1] - 4
        return [weights(rng, p, w), np.zeros(w, np.float32),
                weights(rng, p + 3, w), np.zeros(w, np.float32),
                weights(rng, 4, 4), np.zeros(4, np.float32),
                weights(rng, w, 4) * .1, np.zeros(4, np.float32),
                weights(rng, w, 4) * .1, np.zeros(4, np.float32)]


def weights(rng, fan_in, fan_out):
    return (rng.standard_normal((fan_in, fan_out)) / np.sqrt(fan_in)).astype(np.float32)


def train(model, x, y, sample_weight, offset=None, epochs=28):
    rng = np.random.default_rng(42)
    x = np.asarray(x, dtype=np.float32, order="C")
    offset = np.zeros((len(x), 4), np.float32) if offset is None else offset.astype(np.float32)
    params = model.initialize(x, rng)
    first = [np.zeros_like(p) for p in params]
    second = [np.zeros_like(p) for p in params]
    targets = np.eye(4, dtype=np.float32)[y] * .98 + .005
    step = 0
    for epoch in range(epochs):
        order = rng.permutation(len(x))
        learning_rate = .003 * (.25 + .75 * (1 - epoch / epochs))
        for start in range(0, len(x), 1024):
            batch = order[start:start + 1024]
            data = x[batch]
            logits, cache = model.forward(data, params)
            importance = sample_weight[batch, None].astype(np.float32)
            grad = (softmax(logits + offset[batch], axis=1) - targets[batch]) * importance / importance.sum()
            gradients = model.backward(data, params, cache, grad)
            step += 1
            for p, m, v, g in zip(params, first, second, gradients):
                g = g + 1e-4 * p
                m *= .9
                m += .1 * g
                v *= .999
                v += .001 * g ** 2
                p -= learning_rate * (m / (1 - .9 ** step)) / (np.sqrt(v / (1 - .999 ** step)) + 1e-7)
    return params
