#!/usr/bin/env python3
"""Train the digit classifier that the visualizer page runs in the browser.

Writes model.js next to this file. The page loads it with a plain <script>
tag, so the site also works from file:// without a server.

Data: the 8x8 handwritten digits that ship inside scikit-learn (no download).
Model: a 64-16-16-10 multilayer perceptron with ReLU hidden layers, a softmax
output and cross-entropy loss, trained with Adam in plain numpy.

    python3 train.py
"""

import json
import math
import pathlib

import numpy as np
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split

SEED = 7
LAYERS = [64, 16, 16, 10]
EPOCHS = 150
BATCH = 64
LR = 0.01
BETA1, BETA2, EPS = 0.9, 0.999, 1e-8
SNAPSHOT_EPOCHS = [1, 2, 3, 5, 8, 12, 20, 35, 60, 100, 150]
SAMPLES_PER_CLASS = 4
OUT = pathlib.Path(__file__).with_name("model.js")


def upsample(img8):
    """Blow the 8x8 digit up to 32x32, so it takes the same path as a drawing."""
    return np.kron(img8.reshape(8, 8), np.ones((4, 4)))


def normalize(img32):
    """Crop to the ink, make it square, box-average to 8x8, scale the peak to 1.

    The browser runs the same steps on a drawing (normalize32() in net.js).
    Keep the two in step: the accuracy shown on the page only holds if they match.
    """
    ink = img32 > 0.1
    rows = np.flatnonzero(ink.any(axis=1))
    cols = np.flatnonzero(ink.any(axis=0))
    if rows.size == 0:
        return np.zeros(64)
    r0, r1 = rows[0], rows[-1] + 1
    c0, c1 = cols[0], cols[-1] + 1
    h, w = r1 - r0, c1 - c0
    side = int(math.ceil(max(h, w) / 8) * 8)
    k = side // 8
    square = np.zeros((side, side))
    oy, ox = (side - h) // 2, (side - w) // 2
    square[oy:oy + h, ox:ox + w] = img32[r0:r1, c0:c1]
    cells = square.reshape(8, k, 8, k).mean(axis=(1, 3))
    return (cells / max(cells.max(), 1e-9)).reshape(64)


def prepare(X8):
    return np.stack([normalize(upsample(x)) for x in X8])


def init_params(rng):
    p = {}
    for i in range(len(LAYERS) - 1):
        fan_in, fan_out = LAYERS[i], LAYERS[i + 1]
        p[f"W{i + 1}"] = rng.normal(0.0, math.sqrt(2.0 / fan_in), size=(fan_out, fan_in))
        p[f"b{i + 1}"] = np.zeros(fan_out)
    return p


def forward(p, X):
    a1 = X @ p["W1"].T + p["b1"]
    h1 = np.maximum(a1, 0.0)
    a2 = h1 @ p["W2"].T + p["b2"]
    h2 = np.maximum(a2, 0.0)
    z = h2 @ p["W3"].T + p["b3"]
    return a1, h1, a2, h2, z


def softmax(z):
    e = np.exp(z - z.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


def mean_loss(p, X, y):
    P = softmax(forward(p, X)[4])
    return float(-np.log(P[np.arange(len(y)), y] + 1e-12).mean())


def accuracy(p, X, y):
    return float((forward(p, X)[4].argmax(axis=1) == y).mean())


def loss_and_grads(p, X, y):
    n = len(X)
    a1, h1, a2, h2, z = forward(p, X)
    P = softmax(z)
    rows = np.arange(n)
    loss = -np.log(P[rows, y] + 1e-12).mean()
    dz = P.copy()
    dz[rows, y] -= 1.0
    dz /= n
    g = {"W3": dz.T @ h2, "b3": dz.sum(axis=0)}
    da2 = (dz @ p["W3"]) * (a2 > 0)
    g["W2"] = da2.T @ h1
    g["b2"] = da2.sum(axis=0)
    da1 = (da2 @ p["W2"]) * (a1 > 0)
    g["W1"] = da1.T @ X
    g["b1"] = da1.sum(axis=0)
    return loss, g


def train(p, Xtr, ytr, Xte, yte, rng):
    m = {k: np.zeros_like(v) for k, v in p.items()}
    v = {k: np.zeros_like(x) for k, x in p.items()}
    step = 0
    curve = [{"loss": mean_loss(p, Xtr, ytr), "acc": accuracy(p, Xte, yte)}]
    snaps = {0: p["W1"].copy()}  # epoch 0 is the random start
    for epoch in range(1, EPOCHS + 1):
        order = rng.permutation(len(Xtr))
        for start in range(0, len(order), BATCH):
            idx = order[start:start + BATCH]
            _, g = loss_and_grads(p, Xtr[idx], ytr[idx])
            step += 1
            for k in p:
                m[k] = BETA1 * m[k] + (1 - BETA1) * g[k]
                v[k] = BETA2 * v[k] + (1 - BETA2) * g[k] ** 2
                m_hat = m[k] / (1 - BETA1 ** step)
                v_hat = v[k] / (1 - BETA2 ** step)
                p[k] -= LR * m_hat / (np.sqrt(v_hat) + EPS)
        curve.append({"loss": mean_loss(p, Xtr, ytr), "acc": accuracy(p, Xte, yte)})
        if epoch in SNAPSHOT_EPOCHS:
            snaps[epoch] = p["W1"].copy()
        if epoch % 25 == 0:
            print(f"epoch {epoch:3d}/{EPOCHS}  loss {curve[-1]['loss']:.4f}  "
                  f"test acc {curve[-1]['acc']:.4f}")
    return curve, snaps


def main():
    digits = load_digits()
    X = digits.data / 16.0
    y = digits.target
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=SEED)
    Xtr, Xte = prepare(X_tr), prepare(X_te)

    rng = np.random.default_rng(SEED)
    p = init_params(rng)
    curve, snaps = train(p, Xtr, y_tr, Xte, y_te, rng)

    test_acc = accuracy(p, Xte, y_te)
    print(f"final test accuracy {test_acc:.4f} on {len(y_te)} held-out digits")

    samples = []
    for label in range(10):
        for i in np.flatnonzero(y_te == label)[:SAMPLES_PER_CLASS]:
            samples.append({"label": int(label),
                            "pixels": np.round(X_te[i], 3).tolist()})

    epochs = sorted(snaps)
    payload = {
        "layers": LAYERS,
        "weights": {k: np.round(v, 4).tolist() for k, v in p.items()},
        "snapshots": {
            "epochs": epochs,
            "W1": [np.round(snaps[e], 3).tolist() for e in epochs],
        },
        "curve": {
            "loss": [round(c["loss"], 4) for c in curve],
            "accuracy": [round(c["acc"], 4) for c in curve],
        },
        "test": {"size": int(len(y_te)), "accuracy": round(test_acc, 4)},
        "samples": samples,
    }
    OUT.write_text(
        "// Generated by train.py. Edit train.py and rerun it instead of editing this file.\n"
        "window.NN_MODEL = " + json.dumps(payload, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    print(f"wrote {OUT.name}, {OUT.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
