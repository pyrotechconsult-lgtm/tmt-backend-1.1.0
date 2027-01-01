"""Axisymmetric bar: conservative enthalpy, coupled phase change, tempering and properties."""
from __future__ import annotations
import math
from typing import Any
import numpy as np
from scipy.linalg import solve_banded
from . import steel as S

PH = ["ferrite", "pearlite", "bainite", "martensite"]
SX = None


def _shape(X):
    X = np.clip(X, 1e-4, 1 - 1e-4)
    return X ** (0.4 * (1 - X)) * (1 - X) ** (0.4 * X)


class Bar:
    """Mass coordinates: radius is cold-equivalent. H (J/kg) is the conserved state."""

    def __init__(self, area_m2: float, T: np.ndarray, chem: dict, grain_um=30.0):
        self.n = len(T)
        self.T = np.array(T, float)
        self.X = np.zeros((self.n, 4))
        self.H = S.enthalpy(self.T, 1.0)
        self.c, self.cr = chem, S.critical(chem)
        self.grain = grain_um
        self.tmin = self.T.copy()
        self.hjp = np.zeros(self.n)
        self.tpk = np.zeros(self.n)
        self.set_area(area_m2)
        c = chem
        self.fc = math.exp(1.00 + 6.31 * c["C"] + 1.78 * c["Mn"] + .31 * c["Si"] + 1.12 * c["Ni"] + 2.70 * c["Cr"] + 4.06 * c["Mo"])
        self.pc = math.exp(-4.25 + 4.12 * c["C"] + 4.36 * c["Mn"] + .44 * c["Si"] + 1.71 * c["Ni"] + 3.33 * c["Cr"] + 5.19 * math.sqrt(c["Mo"]))
        self.bc = math.exp(-10.23 + 10.18 * c["C"] + .85 * c["Mn"] + .55 * c["Ni"] + .90 * c["Cr"] + .36 * c["Mo"])
        self.fe = max(0.0, min(0.98, (0.77 - 0.06 * c["Mn"] - c["C"]) / (0.75 - 0.06 * c["Mn"])))

    def set_area(self, A):
        self.R = math.sqrt(A / math.pi)
        f = np.linspace(0, self.R, self.n + 1)
        self.dr = self.R / self.n
        self.rc = .5 * (f[1:] + f[:-1])
        self.A = math.pi * (f[1:] ** 2 - f[:-1] ** 2)
        self.m = S.RHO * self.A
        self.w = self.A / self.A.sum()
        self.pf = 2 * math.pi * f[1:-1] / self.dr

    @property
    def g(self):
        return np.clip(1 - self.X.sum(1), 0, 1)

    def add_heat(self, dH):
        self.H = self.H + dH
        self.T = S.temperature(self.H, self.g, self.T)

    def step(self, dt, h, Tm, per=None):
        """Implicit conduction with a Robin face, then a flux-consistent enthalpy update.
        Returns (heat out J/m, surface temperature)."""
        g, T = self.g, self.T
        k = S.conductivity(T, g)
        cp = (1 - g) * S.cp_a(T) + g * S.cp_g(T)
        G = self.pf * 2 * k[1:] * k[:-1] / (k[1:] + k[:-1])
        per = per or 2 * math.pi * self.R
        gi = k[-1] / (.5 * self.dr)
        Gs = per / (1 / h + 1 / gi) if h > 0 else 0.0
        C = self.m * cp / dt
        ab = np.zeros((3, self.n))
        ab[1] = C
        ab[1, :-1] += G
        ab[1, 1:] += G
        ab[1, -1] += Gs
        ab[0, 1:] = -G
        ab[2, :-1] = -G
        rhs = C * T
        rhs[-1] += Gs * Tm
        Tn = solve_banded((1, 1), ab, rhs, overwrite_ab=True, overwrite_b=True, check_finite=False)
        q = G * (Tn[1:] - Tn[:-1])
        net = np.zeros(self.n)
        net[:-1] += q
        net[1:] -= q
        out = Gs * (Tn[-1] - Tm)
        net[-1] -= out
        self.H = self.H + dt * net / self.m
        self.T = S.temperature(self.H, g, Tn, 2)
        Ts = (gi * self.T[-1] + h * Tm) / (gi + h) if h > 0 else float(self.T[-1])
        return out * dt, float(Ts)

    def transform(self, dt):
        """Li-type diffusional rates on remaining austenite, incremental Koistinen-Marburger, tempering."""
        T, X = self.T, self.X
        self.tmin = np.minimum(self.tmin, T)
        if T[-1] > self.cr["Ae3"] and T.min() > self.cr["Ae3"] and not X[:, 3].any():
            return
        g = self.g
        if g.max() > 1e-4 and T.min() < self.cr["Ae3"]:
            G = max(0.0, min(14.0, -3.2877 - 6.6439 * math.log10(max(self.grain, 2.0) / 1000)))
            Tk = T + 273.15
            dX = np.zeros_like(X)
            uf = np.maximum(self.cr["Ae3"] - T, 0)
            a = (T > self.cr["Bs"] - 60) & (uf > 0)
            if a.any() and self.fe > 0.01:
                fx = X[a, 0] / self.fe
                dX[a, 0] = self.fe * 2 ** (.41 * G) * uf[a] ** 3 * np.exp(-23500 / (1.987 * Tk[a])) * _shape(fx) / self.fc * (fx < .9999)
            up = np.maximum(self.cr["Ae1"] - T, 0)
            a = (T > self.cr["Bs"] - 80) & (up > 0)
            if a.any():
                pe = max(1 - self.fe, .05)
                fx = X[a, 1] / pe
                dX[a, 1] = pe * 2 ** (.32 * G) * up[a] ** 3 * np.exp(-23500 / (1.987 * Tk[a])) * _shape(fx) / self.pc * (fx < .9999)
            Ms = self.ms_local()
            ub = np.maximum(self.cr["Bs"] - T, 0)
            a = (T > Ms) & (ub > 0)
            if a.any():
                dX[a, 2] = 2 ** (.29 * G) * ub[a] ** 2 * np.exp(-27500 / (1.987 * Tk[a])) * _shape(X[a, 2]) / self.bc
            dX *= dt
            tot = dX.sum(1)
            lim = np.where(tot > g, g / np.maximum(tot, 1e-12), 1.0)
            X = X + dX * lim[:, None]
            # martensite: new fraction only when the cell reaches a new minimum below Ms
            g2 = np.clip(1 - X.sum(1), 0, 1)
            pool = g2 + X[:, 3]
            want = pool * (1 - np.exp(-.011 * np.maximum(Ms - self.tmin, 0)))
            X[:, 3] = np.maximum(X[:, 3], want)
            if not np.array_equal(X, self.X):
                self.X = X
                self.T = S.temperature(self.H, self.g, self.T, 2)
        mm = X[:, 3] > .02
        if mm.any():
            Tk = self.T + 273.15
            hot = mm & (self.T > 150)
            # non-isothermal Hollomon-Jaffe: carry equivalent time at the current temperature
            te = np.where(self.hjp > 0, 10.0 ** np.clip(self.hjp / Tk - 20, -30, 30), 0.0)
            self.hjp = np.where(hot, np.maximum(self.hjp, Tk * (20 + np.log10(np.maximum(te + dt / 3600, 1e-30)))), self.hjp)
            self.tpk = np.where(mm, np.maximum(self.tpk, self.T), 0)

    def ms_local(self):
        g = np.clip(1 - self.X[:, :3].sum(1), .02, 1)
        cg = np.clip((self.c["C"] - .02 * self.X[:, 0] - .02 * self.X[:, 2] - .70 * self.X[:, 1]) / g, self.c["C"] * .5, 1.0)
        return self.cr["Ms"] - 423 * (np.minimum(cg, .9) - self.c["C"])

    def mean_T(self):
        return float(self.w @ self.T)

    def heat(self):
        return float(self.m @ self.H)


def hardness(bar: Bar, rate_Cs: np.ndarray, rim: float = 1.0) -> dict[str, np.ndarray]:
    """Maynier-type screening hardness by constituent, HV."""
    c = bar.c
    lv = np.log10(np.clip(rate_Cs, 1e-2, 5e3) * 3600)
    hm = 127 + 949 * c["C"] + 27 * c["Si"] + 11 * c["Mn"] + 8 * c["Ni"] + 16 * c["Cr"] + 21 * lv
    hb = (-323 + 185 * c["C"] + 330 * c["Si"] + 153 * c["Mn"] + 65 * c["Ni"] + 144 * c["Cr"] + 191 * c["Mo"]
          + (89 + 53 * c["C"] - 55 * c["Si"] - 22 * c["Mn"] - 10 * c["Ni"] - 20 * c["Cr"] - 33 * c["Mo"]) * lv)
    hf = 42 + 223 * c["C"] + 53 * c["Si"] + 30 * c["Mn"] + 12.6 * c["Ni"] + 7 * c["Cr"] + 19 * c["Mo"] + (10 - 19 * c["Si"] + 4 * c["Ni"] + 8 * c["Cr"] + 130 * c["V"]) * lv
    P = np.maximum(bar.hjp, 1.0)
    ht = -74 - 434 * c["C"] - 368 * c["Si"] - 25 * c["Mn"] + 37 * c["Ni"] - 335 * c["Cr"] + (1e3 / np.maximum(P / 20.0, 300)) * (
        260 + 617 * c["C"] + 321 * c["Si"] + 21 * c["Mn"] - 35 * c["Ni"] + 352 * c["Cr"])
    ht = np.where(bar.hjp > 0, np.clip(ht, 160, hm), hm) * rim
    hb = np.clip(hb, 150, 420)
    X, g = bar.X, bar.g
    hv = (X[:, 0] + X[:, 1]) * hf + X[:, 2] * hb + X[:, 3] * ht + g * hm
    return {"HV": hv, "HV_martensite_tempered": ht, "HV_core_ferrite_pearlite": hf * np.ones(bar.n)}


def properties(bar: Bar, rate_Cs: np.ndarray, d_ferrite_um: float, rim: float = 1.0, uts: float = 1.0) -> dict[str, Any]:
    """Uncalibrated iso-strain screening of strength. Never an acceptance value."""
    c, X = bar.c, bar.X
    hv = hardness(bar, rate_Cs, rim)
    fn = min(.99, max(0, bar.fe))
    d = (d_ferrite_um / 1000) ** -.5                       # Gladman form, 0.25 um pearlite spacing assumed
    pr = np.clip(X[:, 1] / np.maximum(X[:, 0] + X[:, 1], 1e-6), 0, 1)
    ys_fp = 15.4 * ((1 - pr) ** (1 / 3) * (2.3 + 3.8 * c["Mn"] + 1.13 * d) + (1 - (1 - pr) ** (1 / 3)) * 27.4 + 4.1 * c["Si"] + 27.6 * math.sqrt(c["N"]))
    ut_fp = 15.4 * ((1 - pr) ** (1 / 3) * (16 + 74.2 * math.sqrt(c["N"]) + 1.18 * d) + (1 - (1 - pr) ** (1 / 3)) * 61.3 + 6.3 * c["Si"])
    vb = 0.0 if c["V"] <= 0 else 1000 * c["V"] * 0.9
    ys_fp, ut_fp = ys_fp + vb, ut_fp + vb * .9
    ht = hv["HV_martensite_tempered"]
    hb = np.clip(hv["HV"], 180, 420)
    ys = (X[:, 0] + X[:, 1]) * ys_fp + X[:, 2] * 2.35 * hb + (X[:, 3] + bar.g) * 2.75 * ht
    ut = (X[:, 0] + X[:, 1]) * ut_fp + X[:, 2] * 3.15 * hb + (X[:, 3] + bar.g) * 3.15 * ht
    Y, U = float(bar.w @ ys), uts * float(bar.w @ ut)
    return {"YS_MPa": Y, "UTS_MPa": U, "ratio": U / Y if Y else None, "band_MPa": 0.10 * Y, "HV_profile": hv["HV"].tolist(),
            "YS_profile": ys.tolist(), "label": "uncalibrated screening estimate; laboratory tensile data required",
            "elongation": None, "bend": None, "weldability": None}
