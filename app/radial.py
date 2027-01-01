"""Reference axisymmetric bar: constant properties, exact modal propagation (section 12.5)."""
from __future__ import annotations
import numpy as np

RHO, CP, K = 7850.0, 675.0, 33.0


class ModalBar:
    """Concentric control volumes per metre; symmetric eigendecomposition in time."""

    def __init__(self, radius_m: float, n: int = 36, rho=RHO, cp=CP, k=K):
        self.R, self.n, self.k = radius_m, n, k
        f = np.linspace(0.0, radius_m, n + 1)
        self.faces, self.dr = f, radius_m / n
        self.centres = 0.5 * (f[1:] + f[:-1])
        self.area = np.pi * (f[1:] ** 2 - f[:-1] ** 2)
        self.cap = rho * cp * self.area
        self.g = 2 * np.pi * f[1:-1] * k / self.dr

    def boundary(self, h: float) -> float:
        """Series conductance from last cell centre to the medium, W/(m K)."""
        per = 2 * np.pi * self.R
        return per / (1.0 / h + 0.5 * self.dr / self.k) if h > 0 else 0.0

    def modes(self, h: float):
        A = np.zeros((self.n, self.n))
        i = np.arange(self.n - 1)
        A[i, i] += self.g
        A[i + 1, i + 1] += self.g
        A[i, i + 1] -= self.g
        A[i + 1, i] -= self.g
        A[-1, -1] += self.boundary(h)
        s = np.sqrt(self.cap)
        lam, V = np.linalg.eigh(A / np.outer(s, s))
        return np.clip(lam, 0, None), V, s

    def propagate(self, T, medium_C: float, h: float, times):
        """Cell temperatures at each time; returns (times, cells)."""
        lam, V, s = self.modes(h)
        a = V.T @ (s * (np.asarray(T, float) - medium_C))
        t = np.atleast_1d(np.asarray(times, float))
        return medium_C + (np.exp(-np.outer(t, lam)) * a) @ V.T / s

    def skin(self, T, medium_C: float, h: float):
        """Physical surface temperature from flux continuity at the Robin face."""
        last = np.asarray(T, float)[..., -1]
        gi = self.k / (0.5 * self.dr)
        return (gi * last + h * medium_C) / (gi + h)

    def mean(self, T):
        return np.asarray(T, float) @ self.area / self.area.sum()

    def heat(self, T, ref=0.0):
        return (np.asarray(T, float) - ref) @ self.cap


def ms_temperature(C, Mn, Ni, Cr, Mo):
    """Andrews-form screening expression, wt %, deg C."""
    return 539 - 423 * C - 30.4 * Mn - 17.7 * Ni - 12.1 * Cr - 7.5 * Mo


def quench(diameter_mm, speed, inlet_C, water_m3h, water_C, box_m, bed_s, Ms,
           air_C=30.0, n=36, detail=True):
    bar = ModalBar(diameter_mm / 2000.0, n)
    h_w = 28500.0 * (water_m3h / 220.0) ** 0.68
    h_a = 58.0
    t_wet = box_m / speed
    T0 = np.full(n, float(inlet_C))
    wet = bar.propagate(T0, water_C, h_w, [t_wet])[0]
    skin_wet = float(bar.skin(wet, water_C, h_w))
    tr = np.geomspace(0.001, 45.0, 72)
    dry = bar.propagate(wet, air_C, h_a, tr)
    sk = bar.skin(dry, air_C, h_a)
    i = int(np.argmax(sk))
    edge = i in (0, len(tr) - 1)
    # Ms crossing, interpolated through [centre ... cells ... skin]
    r = np.concatenate(([0.0], bar.centres, [bar.R]))
    Tr = np.concatenate(([wet[0]], wet, [skin_wet]))
    if float(Tr[-1]) >= Ms:
        depth, state = 0.0, "no_surface_crossing"
    elif Tr[0] <= Ms:
        depth, state = bar.R, "core_below_ms"
    else:
        j = int(np.max(np.nonzero(Tr > Ms)[0]))
        rc = r[j] + (Tr[j] - Ms) / (Tr[j] - Tr[j + 1]) * (r[j + 1] - r[j])
        depth, state = float(bar.R - rc), "ok"
    frac = 1 - (1 - float(depth) / bar.R) ** 2
    X = 1 - np.exp(-0.011 * np.maximum(Ms - wet, 0))
    end = bar.propagate(wet, air_C, h_a, [bed_s])[0]
    out = {
        "wet_s": t_wet, "h_wet_W_m2K": h_w, "skin_exit_C": skin_wet,
        "core_exit_C": float(wet[0]), "mean_exit_C": float(bar.mean(wet)),
        "rebound_C": float(sk[i]), "rebound_s": float(tr[i]),
        "recovery_rise_C": float(sk[i] - skin_wet), "edge_peak": bool(edge),
        "ms_depth_mm": depth * 1000, "ms_area_pct": 100 * frac, "crossing": state,
        "martensite_index_pct": float(100 * (X @ bar.area) / bar.area.sum()),
        "bed_mean_C": float(bar.mean(end)),
    }
    if detail:
        tw = np.linspace(0, t_wet, 40)[1:]
        W = bar.propagate(T0, water_C, h_w, tw)
        ta = np.geomspace(0.001, bed_s, 90)
        D = bar.propagate(wet, air_C, h_a, ta)
        t = np.concatenate(([0.0], tw, t_wet + ta))
        cells = np.vstack((T0[None], W, D))
        skin = np.concatenate(([inlet_C], bar.skin(W, water_C, h_w), bar.skin(D, air_C, h_a)))
        mid = int(np.searchsorted(bar.centres, 0.5 * bar.R))
        sub = int(np.searchsorted(bar.centres, 0.85 * bar.R))
        out["curve"] = {"t_s": t.tolist(), "skin_C": skin.tolist(),
                        "subsurface_C": cells[:, sub].tolist(), "mid_C": cells[:, mid].tolist(),
                        "mean_C": bar.mean(cells).tolist(), "core_C": cells[:, 0].tolist(),
                        "cutoff_s": t_wet}
        out["profile"] = {"r_mm": (r * 1000).tolist(), "wet_exit_C": Tr.tolist(),
                          "martensite_index": np.concatenate((X[:1], X, X[-1:])).tolist()}
        q_out = bar.heat(T0) - bar.heat(wet)
        out["heat_to_water_kJ_m"] = float(q_out / 1000)
    return out
