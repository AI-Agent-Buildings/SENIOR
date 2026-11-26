"""Minimal LSTM (1 layer) + dense head in NumPy with full BPTT and Adam.
Same gate layout as the n8n JavaScript forward pass: z = xW + hU + b, gates [i, f, c~, o]."""
import numpy as np

def sig(x): return 1 / (1 + np.exp(-x))

class LSTM:
    def __init__(self, n_in, units, n_out, seed=0):
        r = np.random.default_rng(seed)
        lim = np.sqrt(6 / (n_in + 4 * units))
        self.W = r.uniform(-lim, lim, (n_in, 4 * units))
        q, _ = np.linalg.qr(r.normal(size=(4 * units, units)))           # orthogonal recurrent init (Keras default)
        self.U = q.T[:units, :4 * units] if q.shape[0] >= units else r.normal(0, 0.1, (units, 4 * units))
        self.U = np.linalg.qr(r.normal(size=(units, 4 * units)).T)[0].T  # (units, 4u)
        self.b = np.zeros(4 * units); self.b[units:2 * units] = 1.0      # forget-gate bias 1 (Keras unit_forget_bias)
        lim2 = np.sqrt(6 / (units + n_out))
        self.Wd = r.uniform(-lim2, lim2, (units, n_out)); self.bd = np.zeros(n_out)
        self.u = units
        self.params = ["W", "U", "b", "Wd", "bd"]
        self.m = {p: np.zeros_like(getattr(self, p)) for p in self.params}
        self.v = {p: np.zeros_like(getattr(self, p)) for p in self.params}
        self.t = 0

    def forward(self, X):                     # X: (B, T, n_in)
        B, T, _ = X.shape; u = self.u
        h = np.zeros((B, u)); c = np.zeros((B, u)); cache = []
        for t in range(T):
            z = X[:, t] @ self.W + h @ self.U + self.b
            i, f, g, o = sig(z[:, :u]), sig(z[:, u:2*u]), np.tanh(z[:, 2*u:3*u]), sig(z[:, 3*u:])
            c_new = f * c + i * g; h_new = o * np.tanh(c_new)
            cache.append((X[:, t], h, c, i, f, g, o, c_new))
            h, c = h_new, c_new
        y = h @ self.Wd + self.bd
        return y, (cache, h)

    def loss_grad(self, X, Y):
        y, (cache, hT) = self.forward(X)
        B = X.shape[0]; u = self.u
        d = (y - Y) * 2 / (B * Y.shape[1])
        loss = np.mean((y - Y) ** 2)
        g = {p: np.zeros_like(getattr(self, p)) for p in self.params}
        g["Wd"] = hT.T @ d; g["bd"] = d.sum(0)
        dh = d @ self.Wd.T; dc = np.zeros((B, u))
        for (x, h_prev, c_prev, i, f, gg, o, c_new) in reversed(cache):
            tc = np.tanh(c_new)
            do = dh * tc; dc = dc + dh * o * (1 - tc ** 2)
            di = dc * gg; dg = dc * i; df = dc * c_prev
            dz = np.concatenate([di * i * (1 - i), df * f * (1 - f), dg * (1 - gg ** 2), do * o * (1 - o)], 1)
            g["W"] += x.T @ dz; g["U"] += h_prev.T @ dz; g["b"] += dz.sum(0)
            dh = dz @ self.U.T; dc = dc * f
        return loss, g

    def step(self, g, lr=1e-3, b1=0.9, b2=0.999, eps=1e-7):
        self.t += 1
        for p in self.params:
            self.m[p] = b1 * self.m[p] + (1 - b1) * g[p]
            self.v[p] = b2 * self.v[p] + (1 - b2) * g[p] ** 2
            mh = self.m[p] / (1 - b1 ** self.t); vh = self.v[p] / (1 - b2 ** self.t)
            setattr(self, p, getattr(self, p) - lr * mh / (np.sqrt(vh) + eps))

    def predict(self, X): return self.forward(X)[0]

    def get(self): return {p: getattr(self, p).copy() for p in self.params}
    def set(self, w):
        for p, v in w.items(): setattr(self, p, v.copy())


def gradcheck():
    r = np.random.default_rng(1)
    net = LSTM(2, 5, 2, seed=3)
    X = r.normal(size=(4, 7, 2)); Y = r.normal(size=(4, 2))
    _, g = net.loss_grad(X, Y)
    worst = 0
    for p in net.params:
        A = getattr(net, p)
        for _ in range(6):
            idx = tuple(r.integers(0, s) for s in A.shape)
            old = A[idx]; A[idx] = old + 1e-5; lp, _ = net.loss_grad(X, Y)
            A[idx] = old - 1e-5; lm, _ = net.loss_grad(X, Y); A[idx] = old
            num = (lp - lm) / 2e-5
            worst = max(worst, abs(num - g[p][idx]) / max(1e-8, abs(num) + abs(g[p][idx])))
    return worst

if __name__ == "__main__":
    print("max relative gradient error:", gradcheck())
