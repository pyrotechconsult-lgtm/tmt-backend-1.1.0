"""Groove geometry, spread, load, torque and grain evolution for bar passes.

Spread uses the Shinokura-Takai functional form with the removed area taken from a numerical
overlay of the incoming section and the groove. Coefficients need plant pass samples.

Release 1.0.0 held the oval and round coefficients the wrong way round against the published
pass-by-pass values (round to oval 0.97, oval to round 0.83). Release 1.1.0 corrects this and
keeps the old set selectable so earlier studies can be repeated.
"""
from __future__ import annotations
import math
from functools import lru_cache
from typing import Any
import numpy as np
from . import steel as S

NP = 81
FLAT = {"box": 0.55, "leader": 0.60, "slit": 0.45}      # demonstration values, no published pair found
SPREAD_SETS = {"pass_specific": {"oval": 0.97, "oval_from_square": 0.92, "round": 0.83},
               "common_083": {"oval": 0.83, "oval_from_square": 0.83, "round": 0.83},
               "release_1_0": {"oval": 0.83, "oval_from_square": 0.83, "round": 0.97}}


def gamma(src: str, dst: str, sset: str = "pass_specific", factor: float = 1.0) -> float:
    """Spread coefficient for a section of kind src entering a groove of kind dst."""
    if dst in FLAT:
        return FLAT[dst] * factor
    s = SPREAD_SETS[sset]
    return s["oval_from_square" if dst == "oval" and src in ("box", "leader", "slit") else dst] * factor


class Shape:
    """Symmetric section given by half-height y(x) on |x| <= W/2."""

    def __init__(self, kind, W, H, R=0.0, D=0.0, lobes=1):
        self.kind, self.W, self.H, self.R, self.D, self.lobes = kind, W, H, R, D, lobes

    def y(self, x):
        x = np.abs(x)
        ins = x <= self.W / 2 + 1e-12
        if self.kind in ("box", "leader", "slit"):
            return np.where(ins, self.H / 2, 0.0)
        R = self.R if self.kind == "oval" else self.D / 2
        return np.where(ins, np.clip(np.sqrt(np.maximum(R * R - x * x, 0)) - (R - self.H / 2), 0, None), 0.0)

    def area(self) -> float:
        if self.kind in ("box", "leader"):
            return self.W * self.H * 0.985
        if self.kind == "slit":
            return self.W * self.H * 0.86
        R = self.R if self.kind == "oval" else self.D / 2
        w = min(self.W / 2, R)
        ph = math.asin(w / R)
        return 2 * (R * R * (ph + math.sin(ph) * math.cos(ph)) - 2 * (R - self.H / 2) * w) if R > self.H / 2 \
            else 2 * R * R * (ph + math.sin(ph) * math.cos(ph))

    def perimeter(self):
        if self.kind in ("box", "leader"):
            return 2 * (self.W + self.H) * 0.97
        if self.kind == "slit":
            return 2 * (self.W + self.H) + 1.2 * self.H * (self.lobes - 1)
        x = np.linspace(-self.W / 2, self.W / 2, NP)
        y = self.y(x)
        return 2 * float(np.hypot(np.diff(x), np.diff(y)).sum() + y[0] + y[-1])

    def rotated(self):
        """Half-height profile after a 90 degree turn, as (x, y)."""
        x = np.linspace(-self.W / 2, self.W / 2, 2 * NP)
        y = self.y(x)
        xn = np.linspace(0, self.H / 2, NP)
        half = self.W / 2
        # for every new abscissa (old height) find the old half width still inside
        order = np.argsort(y[NP:])
        yn = np.interp(xn, y[NP:][order], x[NP:][order], left=half, right=0.0)
        return np.concatenate((-xn[::-1], xn[1:])), np.concatenate((yn[::-1], yn[1:]))

    def outline(self, n=41):
        x = np.linspace(-self.W / 2, self.W / 2, n)
        y = self.y(x)
        if self.kind == "slit":
            p = self.W / self.lobes
            y = self.H / 2 * (0.25 + 0.75 * np.abs(np.sin(np.pi * (x + self.W / 2) / p)) ** 0.6)
        pts = np.concatenate((np.c_[x, y], np.c_[x[::-1], -y[::-1]]))
        return np.round(pts, 2).tolist()


def spread(prof, W0, H0, A0, groove: Shape, R_nom: float, gam: float):
    """Exit width, removed area, projected contact and mean heights."""
    x, y0 = prof
    wide = Shape(groove.kind, max(W0, groove.W), groove.H, groove.R, groove.D)
    g = wide.y(x)
    if groove.kind in ("box", "leader", "slit"):
        g = np.full_like(x, groove.H / 2)
    d = np.maximum(y0 - g, 0)
    dx = x[1] - x[0]
    Ah = 2 * float(d.sum()) * dx
    hit = d > 1e-9
    Wc = float(hit.sum()) * dx
    if Wc <= 0:
        return W0, 0.0, 0.0, 0.0, H0, H0
    h0 = 2 * float(y0[hit].mean())
    h1 = 2 * float(g[hit].mean())
    Rm = max(20.0, R_nom - 0.0)
    L = math.sqrt(max(Rm * (h0 - h1), 0))
    W1 = W0 * (1 + gam * L / (W0 + 0.5 * H0) * Ah / A0)
    Ap = float(np.sqrt(2 * Rm * d).sum()) * dx
    return float(W1), Ah, Ap, L, h0, h1


def _prof(shape: Shape, turn=True):
    if turn:
        return shape.rotated(), shape.H, shape.W
    x = np.linspace(-shape.W / 2, shape.W / 2, 2 * NP - 1)
    return (x, shape.y(x)), shape.W, shape.H


def _bis(f, lo, hi, n=26):
    flo = f(lo)
    for _ in range(n):
        m = 0.5 * (lo + hi)
        fm = f(m)
        if (fm > 0) == (flo > 0):
            lo, flo = m, fm
        else:
            hi = m
    return 0.5 * (lo + hi)


@lru_cache(maxsize=64)
def design(b: float, h: float, d: float, nbox: int, m: int, dia: tuple, sset: str = "pass_specific", factor: float = 1.0) -> tuple:
    """Nominal groove set: box roughing, oval-round pairs, leader and slit ahead of the last pair.

    dia holds the nominal roll diameter of every stand, so N = len(dia).
    """
    N = len(dia)
    if N < (8 if m > 1 else 4):
        raise ValueError("at least 4 stands are required, or 8 when slitting")
    nb = max(0, min(nbox, N - (6 if m > 1 else 2)))
    if (N - nb) % 2:
        nb += 1
    a0, af = b * h * 0.985, math.pi * d * d / 4
    w = [1.05 if i < nb else 0.82 if i >= N - 3 else 1.0 for i in range(N)]
    w[0], w[1] = 0.92, 0.95
    if m > 1:
        w[N - 2] = w[N - 1] = 0.60
    total = math.log(a0 / (m * af))
    if total / sum(w) < 0.05 or total / sum(w) > 0.46:
        raise ValueError(f"{N} stands cannot roll {b:.0f} mm billet to {m} x {d:.0f} mm: mean ln elongation per stand "
                         f"{total / N:.2f} is outside 0.05-0.46")
    lam, acc, targets = total / sum(w), a0, []
    for q in w:
        acc *= math.exp(-lam * q)
        targets.append(acc)
    kinds = ["box"] * nb + ["oval", "round"] * ((N - nb) // 2)
    if m > 1:
        kinds[N - 4], kinds[N - 3] = "leader", "slit"
    cur, lanes, out, i = Shape("box", b, h), 1, [], 0
    while i < N:
        R, k = dia[i] / 2, kinds[i]
        if k in ("box", "leader", "slit"):
            turn = not (k == "slit")
            prof, W0, H0 = _prof(cur, turn)
            A0, gm = cur.area(), gamma(cur.kind, k, sset, factor)
            def area_at(H):
                W1 = spread(prof, W0, H0, A0, Shape(k, W0, H), R, gm)[0]
                return Shape(k, W1, H, lobes=m).area()
            H = _bis(lambda z: area_at(z) - targets[i], 0.25 * H0, H0 * 0.999)
            W1 = spread(prof, W0, H0, A0, Shape(k, W0, H), R, gm)[0]
            s = Shape(k, W1, H, lobes=m if k == "slit" else 1)
            out.append({"kind": k, "H": H, "R": 0.0, "D": 0.0, "Wg": W1 * 1.04, "dia": dia[i], "lanes": 1})
            cur = s
            i += 1
            if k == "slit":
                side = math.sqrt(s.area() / m)
                lanes, cur = m, Shape("round", 2 * side / math.sqrt(math.pi), 2 * side / math.sqrt(math.pi), D=2 * side / math.sqrt(math.pi))
            continue
        # oval then round: choose the oval height so that the round fills to 97 %
        prof, W0, H0 = _prof(cur)
        A0, go, gr = cur.area(), gamma(cur.kind, "oval", sset, factor), gamma("oval", "round", sset, factor)
        A2 = targets[i + 1] / lanes
        fill = 0.97
        ph = math.asin(fill)
        D2 = 2 * math.sqrt(A2 / (2 * (ph + math.sin(ph) * math.cos(ph))))
        def oval(Ho):
            b_g = W0 * 1.35
            for _ in range(6):
                Ro = (b_g**2 + Ho**2) / (4 * Ho)
                W1 = spread(prof, W0, H0, A0, Shape("oval", b_g, Ho, R=Ro), R, go)[0]
                b_g = W1 / 0.90
            Ro = (b_g**2 + Ho**2) / (4 * Ho)
            return Shape("oval", W1, Ho, R=Ro), b_g
        def err(Ho):
            o, _ = oval(Ho)
            p2, w2, h2 = _prof(o)
            return spread(p2, w2, h2, o.area(), Shape("round", D2, D2, D=D2), dia[i + 1] / 2, gr)[0] - fill * D2
        grid = np.linspace(0.40 * D2, 0.99 * min(D2, H0), 30)
        ok = [oval(z)[0].area() > 1.06 * A2 for z in grid]
        ev = [err(z) if q else float("nan") for z, q in zip(grid, ok)]
        br = [j for j in range(29) if ok[j] and ok[j + 1] and (ev[j] > 0) != (ev[j + 1] > 0)]
        if br:
            Ho = _bis(err, grid[br[0]], grid[br[0] + 1], 14)
        elif any(ok):
            Ho = float(grid[int(np.nanargmin(np.abs(ev)))])
        else:
            raise ValueError(f"no feasible oval ahead of stand {i + 2}; change stand count, roll diameter or strands")
        o, bg = oval(Ho)
        out.append({"kind": "oval", "H": Ho, "R": o.R, "D": 0.0, "Wg": bg, "dia": dia[i], "lanes": lanes})
        out.append({"kind": "round", "H": D2, "R": 0.0, "D": D2, "Wg": D2, "dia": dia[i + 1], "lanes": lanes})
        p2, w2, h2 = _prof(o)
        W2 = spread(p2, w2, h2, o.area(), Shape("round", D2, D2, D=D2), dia[i + 1] / 2, gr)[0]
        cur = Shape("round", min(W2, D2), D2, D=D2)
        i += 2
    return tuple(out)


def grain_step(d, er, e, rate, T_C, t, nb_ppm=0.0):
    """Hodgson-Gibbs / Sellars C-Mn forms. d in um. Returns state after interpass time t."""
    Tk = T_C + 273.15
    RT = S.RGAS * Tk
    ea = er + e
    lnZ = math.log(max(rate, 1e-6)) + 312000 / RT
    ec = 0.8 * 6.97e-4 * d**0.3 * math.exp(0.17 * lnZ)
    if ea > ec:
        mode, n = "metadynamic", 1.5
        t50 = 1.1 * math.exp(-0.8 * lnZ + 230000 / RT)
        drx = 2.6e4 * math.exp(-0.23 * lnZ)
    else:
        mode, n = "static", 1.0
        t50 = 2.3e-15 * ea**-2.5 * d**2 * math.exp(230000 / RT)
        drx = 343 * ea**-0.5 * d**0.4 * math.exp(-45000 / RT)
    t50 *= 1 + 60 * nb_ppm / 300 * max(0, (1050 - T_C) / 150) if nb_ppm else 1
    X = 1 - math.exp(-math.log(2) * min(700.0, (t / max(t50, 1e-9)) ** n))
    drx = max(2.0, min(drx, d))
    dn = X ** (4 / 3) * drx + (1 - X) ** 2 * d
    if X > 0.95:
        tg = max(0.0, t - 3 * t50)
        if tg > 1:
            dn = (dn**7 + 1.45e27 * tg * math.exp(-400000 / RT)) ** (1 / 7)
        else:
            dn = (dn**2 + 4e7 * tg * math.exp(-113000 / RT)) ** 0.5
    return {"d_um": dn, "retained": ea * (1 - X), "X": X, "mode": mode, "t50_s": t50, "lnZ": lnZ, "ec": ec}


def one_pass(cur: Shape, g: dict, trim_mm: float, T_mean: float, er: float, C: float, mu: float, mdot_lane: float, lanes: int, mdl: dict | None = None, chem: dict | None = None):
    """Mechanics of one stand at the actual gap. mdot_lane is kg/s per strand."""
    turn = g["kind"] != "slit"
    prof, W0, H0 = _prof(cur, turn)
    A0 = cur.area()
    H = max(0.3 * g["H"], g["H"] + trim_mm)
    kind = g["kind"]
    gs = Shape(kind, g["Wg"], H, R=g["R"], D=g["D"])
    Rn = g["dia"] / 2
    o = mdl or {}
    gm = gamma(cur.kind, kind, o.get("spread_set", "pass_specific"), o.get("spread_factor", 1.0))
    W1, Ah, Ap, L, h0, h1 = spread(prof, W0, H0, A0, gs, Rn, gm)
    fill = W1 / g["Wg"]
    over = max(0.0, fill - 1.0)
    W1c = min(W1, g["Wg"]) if kind in ("oval", "round") else W1
    sh = Shape(kind, W1c, H, R=g["R"], D=g["D"], lobes=lanes if kind != "slit" else max(2, g.get("lobes", 2)))
    A1 = sh.area() + over * g["Wg"] * 0.08 * H
    if A1 >= A0 or L <= 0:
        return {"error": "no reduction", "A0": A0, "A1": A1}
    eh, ew, el = math.log(max(h0 / h1, 1.0001)), math.log(W1 / W0), math.log(A0 / A1)
    e = math.sqrt(2 / 3 * (eh**2 + ew**2 + el**2))
    hm = 0.5 * (h0 + h1)
    Rw = Rn - 0.5 * (A1 / W1c)                                  # mean groove depth below the collar
    al = L / Rw
    pn = max(0.0, al / 2 - al**2 / (4 * mu))
    sf = 0.5 * pn**2 * max(0.0, 2 * Rw / h1 - 1)
    v0, v1 = mdot_lane / (S.RHO * A0 * 1e-6), mdot_lane / (S.RHO * A1 * 1e-6)
    tb = L / 1000 / (0.5 * (v0 + v1))
    rate = e / tb
    ea = min(0.7, er * 0.7 + e)
    ks, kmis = S.shida(T_mean, ea, rate, C), S.misaka(T_mean, ea, rate, chem or {"C": C})
    km = (kmis if o.get("flow_stress") == "misaka" else ks) * o.get("flow_factor", 1.0)
    r = L / hm
    Qp = math.pi / 4 + 0.25 * r if r >= 1 else math.pi / 4 + 0.25 + 0.25 * (1 / max(r, .2) - 1)
    F = km * Qp * Ap / 1e6                                      # MN per strand
    G = 2 * F * 0.45 * L                                        # kN m, both rolls (MN*mm = kN m)
    om = v1 / ((1 + sf) * Rw / 1000)
    P = G * om
    ideal = km * el * mdot_lane / S.RHO * 1000                  # kW
    basis = "contact"
    if P < 1.25 * ideal:                                        # knife and lobe contact is not in the overlay
        P, basis = 1.25 * ideal, "work"
        G = P / om
        F = G / (2 * 0.45 * L)
    return {"shape": sh, "A0": A0, "A1": A1, "W0": W0, "H0": H0, "W1": W1c, "H1": H, "free_width": W1, "fill": fill,
            "overfill": over > 0.005, "underfill": kind in ("oval", "round") and fill < 0.85, "Ah": Ah, "Ap": Ap, "L": L,
            "eh": eh, "ew": ew, "el": el, "e": e, "rate": rate, "tb": tb, "km": km, "km_shida": ks, "km_misaka": kmis, "gamma": gm, "Qp": Qp, "F": F, "G": G, "P": P,
            "ideal_kW": ideal, "basis": basis, "omega": om, "sf": sf, "Rw": Rw, "v0": v0, "v1": v1, "bite_deg": math.degrees(al),
            "bite_ok": math.tan(al) <= mu * 1.35, "per": sh.perimeter() / 1000}
