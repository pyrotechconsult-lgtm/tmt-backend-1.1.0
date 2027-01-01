"""Transient 2D billet section, oxidation, decarburisation, carbide dissolution and firing balance."""
from __future__ import annotations
import math
from typing import Any
import numpy as np
from . import steel as S

FUELS = {  # mole fractions
    "natural_gas": {"CH4": .95, "C2H6": .03, "N2": .02},
    "coke_oven_gas": {"H2": .55, "CH4": .25, "CO": .07, "CO2": .03, "C2H4": .03, "N2": .07},
    "blast_furnace_gas": {"CO": .23, "CO2": .20, "H2": .03, "N2": .54},
    "mixed_gas": {"CO": .166, "CO2": .132, "H2": .238, "N2": .352, "CH4": .10, "C2H4": .012},
    "producer_gas": {"CO": .22, "H2": .15, "CH4": .02, "CO2": .08, "N2": .53},
    "furnace_oil": {"OIL": 1.0},
}
ATOMS = {"CH4": (1, 4, 0, 0), "C2H6": (2, 6, 0, 0), "C2H4": (2, 4, 0, 0), "CO": (1, 0, 1, 0), "CO2": (1, 0, 2, 0),
         "H2": (0, 2, 0, 0), "N2": (0, 0, 0, 2), "OIL": (1, 1.67, 0, 0)}
LHV = {"CH4": 802.3, "C2H6": 1428.6, "C2H4": 1323.0, "CO": 283.0, "H2": 241.8, "OIL": 555.0}  # kJ/mol
CPG = {"CO2": (41.0, .0150), "H2O": (33.5, .0098), "N2": (28.9, .0042), "O2": (30.2, .0047)}
MW = {"CO2": 44.01, "H2O": 18.015, "N2": 28.014, "O2": 31.998}


def gas_h(x: dict, T: float) -> float:
    """kJ per mole of fuel, referenced to 25 C."""
    return sum(n * (CPG[g][0] * (T - 25) + CPG[g][1] * (T**2 - 625) / 2) for g, n in x.items()) / 1000


def combustion(fuel: str, excess: float, air_C: float, offgas_C: float) -> dict[str, Any]:
    f = FUELS[fuel]
    s = sum(f.values())
    f = {k: v / s for k, v in f.items()}
    C, H, O, N = (sum(v * ATOMS[k][i] for k, v in f.items()) for i in range(4))
    lhv = sum(v * LHV.get(k, 0) for k, v in f.items())
    o2 = C + H / 4 - O / 2
    air = o2 * (1 + excess) / 0.21
    prod = {"CO2": C, "H2O": H / 2, "N2": N / 2 + 0.79 * air, "O2": o2 * excess}
    pre = gas_h({"N2": .79 * air, "O2": .21 * air}, air_C)
    lo, hi = 200.0, 3200.0
    for _ in range(50):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if gas_h(prod, m) < lhv + pre else (lo, m)
    tot = sum(prod.values())
    dry = tot - prod["H2O"]
    mol = {k: v / tot for k, v in prod.items()}
    return {"fuel": fuel, "lhv_kJ_mol": lhv, "lhv_MJ_Nm3": lhv / 22.414, "air_ratio_mol": air,
            "air_preheat_kJ_mol": pre, "offgas_kJ_mol": gas_h(prod, offgas_C), "products_mol": prod,
            "offgas_mol_frac": mol, "o2_dry_pct": 100 * prod["O2"] / dry, "adiabatic_C": lo,
            "C_mol": C, "H_mol": H, "O_mol": O, "N_mol": N,
            "element_residual_mol": {"C": C - prod["CO2"], "H": H - 2 * prod["H2O"],
                                     "O": O + .42 * air - 2 * prod["CO2"] - prod["H2O"] - 2 * prod["O2"],
                                     "N": N + 1.58 * air - 2 * prod["N2"]},
            "co2_kg_GJ": C * 44.01 / lhv}


def wall_loss(T_in: float, area: float, t_ref=0.25, k_ref=1.3, t_ins=0.15, k_ins=0.18, amb=35.0) -> dict[str, float]:
    """Series conduction through refractory and insulation, then shell convection plus radiation."""
    Ts = 90.0
    for _ in range(60):
        hc = 1.6 * max(Ts - amb, 1.0) ** (1 / 3)
        hr = 0.85 * S.SB * ((Ts + 273.15) ** 2 + (amb + 273.15) ** 2) * (Ts + amb + 546.3)
        q = (T_in - amb) / (t_ref / k_ref + t_ins / k_ins + 1 / (hc + hr))
        Tn = amb + q / (hc + hr)
        if abs(Tn - Ts) < 1e-6:
            break
        Ts = 0.5 * (Ts + Tn)
    return {"flux_W_m2": q, "shell_C": Ts, "interface_C": T_in - q * t_ref / k_ref, "loss_kW": q * area / 1000,
            "conv_share": hc / (hc + hr)}


class Section:
    """Square/rectangular billet section. Explicit conservative enthalpy control volumes."""

    def __init__(self, b: float, h: float, T, tab: S.EqTable, n: int = 10):
        self.b, self.h, self.n, self.tab = b, h, n, tab
        self.dx, self.dy = b / n, h / n
        T = np.full((n, n), float(T)) if np.isscalar(T) else np.array(T, float)
        self.H = tab.h(T)
        self.T = T
        self.m = S.RHO * self.dx * self.dy
        x = (np.arange(n) + .5) * self.dx
        y = (np.arange(n) + .5) * self.dy
        self._d = np.repeat([self.dy, self.dy, self.dx, self.dx], n)
        self._w = np.repeat([self.dx, self.dx, self.dy, self.dy], n)
        self.depth = np.minimum(np.minimum(x, b - x)[None, :], np.minimum(y, h - y)[:, None])

    def dt_max(self):
        a = float(np.max(self.tab.k(self.T))) / (S.RHO * self.tab.cmin)
        return 0.4 / (2 * a * (1 / self.dx**2 + 1 / self.dy**2))

    def step(self, dt: float, bc, qvol=None) -> float:
        """bc(None, Ts) -> inward flux W/m2 over [top, bottom, left, right] face cells.
        Returns heat absorbed per metre, J/m."""
        T, k, n, dx, dy = self.T, self.tab.k(self.T), self.n, self.dx, self.dy
        q = np.zeros_like(T)
        fx = 2 * k[:, 1:] * k[:, :-1] / (k[:, 1:] + k[:, :-1]) * (T[:, 1:] - T[:, :-1]) * (dy / dx)
        q[:, :-1] += fx
        q[:, 1:] -= fx
        fy = 2 * k[1:] * k[:-1] / (k[1:] + k[:-1]) * (T[1:] - T[:-1]) * (dx / dy)
        q[:-1] += fy
        q[1:] -= fy
        Tc = np.concatenate((T[-1], T[0], T[:, 0], T[:, -1]))
        kc = np.concatenate((k[-1], k[0], k[:, 0], k[:, -1]))
        a = 2 * kc / self._d
        Ts = Tc                              # Newton on the half-cell flux balance
        for _ in range(2):
            f0 = bc(None, Ts)
            df = bc(None, Ts + 1.0) - f0
            Ts = Ts - (a * (Ts - Tc) - f0) / (a - df)
        f = a * (Ts - Tc) * self._w
        self.surf = Ts
        q[-1] += f[:n]
        q[0] += f[n:2 * n]
        q[:, 0] += f[2 * n:3 * n]
        q[:, -1] += f[3 * n:]
        tot = float(f.sum())
        if qvol is not None:
            q = q + qvol * dx * dy
            tot += float(qvol.sum()) * dx * dy
        self.H = self.H + dt * q / self.m
        self.T = self.tab.t(self.H)
        return tot * dt

    def mean_h(self):
        return float(self.H.mean())

    def stats(self):
        T, n = self.T, self.n
        s = getattr(self, "surf", None)
        surf = float(s.mean()) if s is not None else float(np.mean([T[0].mean(), T[-1].mean(), T[:, 0].mean(), T[:, -1].mean()]))
        corner = float(np.mean([T[0, 0], T[0, -1], T[-1, 0], T[-1, -1]]))
        c = n // 2
        return {"surface": surf, "corner": corner, "core": float(T[c - 1:c + 1, c - 1:c + 1].mean()),
                "mean": float(self.tab.t(self.H.mean()))}


def air_bc(amb=30.0, eps=0.8, hc=10.0, cover=0.0):
    f = 1 - cover
    Ta4 = (amb + 273.15) ** 4
    return lambda face, Ts: -f * (eps * S.SB * ((Ts + 273.15) ** 4 - Ta4) + hc * (Ts - amb))


def cool(sec: Section, seconds: float, bc) -> float:
    """Returns heat lost per metre (positive), J/m."""
    if seconds <= 0:
        return 0.0
    n = max(1, math.ceil(seconds / sec.dt_max()))
    return -sum(sec.step(seconds / n, bc) for _ in range(n))


# Measured weight-gain constants, g2 cm-4 s-1, 6 vol % O2 in N2 (Abuluwefa 2012): carbon -> 1000, 1100, 1200 C
LAB_KP = {0.18: (4.2e-8, 2.38e-7, 8.87e-7), 0.32: (5.1e-8, 3.75e-7, 1.12e-6)}
LAB_Q = {0.18: 238000.0, 0.32: 242000.0}


def lab_weight_kp(T_C, C: float):
    """Oxygen uptake constant W2 = kp t: exact at the three test temperatures, reported activation energy outside them."""
    x = 1 / (np.asarray(T_C, float) + 273.15)
    ref = [1 / (t + 273.15) for t in (1200, 1100, 1000)]
    ln = []
    for c, k in LAB_KP.items():
        y = [math.log(v) for v in k[::-1]]
        b = LAB_Q[c] / S.RGAS
        ln.append(np.interp(x, ref, y) - b * np.maximum(x - ref[-1], 0) + b * np.maximum(ref[0] - x, 0))
    w = min(1.0, max(0.0, (C - 0.18) / 0.14))
    return np.exp((1 - w) * ln[0] + w * ln[1])


def scale_kp(T_C, o2_pct: float, law: str = "furnace_1_0", C: float = 0.20, factor: float = 1.0):
    """Parabolic constant k for scale thickness, m2/s, with x2 = 2 k t. Calibrate by weighed trials.

    furnace_1_0 is an illustrative furnace-gas law. laboratory_2012 converts measured oxygen uptake in dry
    6 % O2 to thickness; it has no term for water vapour, carbon dioxide or scale cracking.
    """
    if law == "laboratory_2012":
        per = (SCALE["O"] * SCALE["rho"] / 1000) ** 2           # (g O cm-2 per cm of scale)2
        return factor * lab_weight_kp(T_C, C) / per / 2 * 1e-4
    atm = min(1.25, max(0.35, 0.55 + 0.12 * o2_pct))
    return factor * 6.1e-5 * atm * np.exp(-169452 / (S.RGAS * (np.asarray(T_C) + 273.15)))


SCALE = {"rho": 5700.0, "Fe": 0.765, "O": 0.235}   # mass fractions, FeO-rich mixed scale
FAYALITE_C = 1177.0                                 # fayalite-wustite eutectic; lower when P is present
OX_HEAT = 4.77e6                                    # J per kg Fe oxidised to FeO


def reheat(sec: Section, p: dict, minutes: float, chem: dict, history: bool = True) -> dict[str, Any]:
    """March the section through preheat, heating and soak zones."""
    zones = [("preheat", p["T_preheat"], p["f_preheat"]), ("heating", p["T_heating"], p["f_heating"]),
             ("soak", p["T_soak"], max(0.05, 1 - p["f_preheat"] - p["f_heating"]))]
    tot = sum(z[2] for z in zones)
    gap, side = max(p["pitch_mm"] / 1000 - sec.b, 0.005), sec.h
    view = math.sqrt(1 + (side / gap) ** 2) - side / gap      # crossed-strings view out of the slot
    F = np.repeat([1.0, p["bottom_factor"], min(1, view + .10), min(1, view + .10)], sec.n)
    eps, x2, t, q_abs, Dt = p["emissivity"], 0.0, 0.0, 0.0, 0.0
    tmax, t_fay = 0.0, 0.0
    hist = {k: [] for k in ("t_min", "surface", "corner", "core", "mean", "gas", "scale_mm", "flux_kW_m2")}
    h_step = max(5.0, minutes * 60 / 120)
    nxt = 0.0
    zone_rows = []
    for name, Tz, frac in zones:
        dur = minutes * 60 * frac / tot
        n = max(1, math.ceil(dur / sec.dt_max()))
        dt, Tk4, q0 = dur / n, (Tz + 273.15) ** 4, q_abs
        def bc(face, Ts, Tk4=Tk4, Tz=Tz):
            return F * (eps * S.SB * (Tk4 - (Ts + 273.15) ** 4) + 15.0 * (Tz - Ts))
        for i in range(n):
            dq = sec.step(dt, bc)
            q_abs += dq
            Ts = float(sec.surf.mean())
            x2 += 2 * float(scale_kp(Ts, p["_o2"], p.get("_law", "furnace_1_0"), chem["C"], p.get("_sf", 1.0))) * dt
            Dt += 2.343e-5 * math.exp(-148000 / (S.RGAS * (Ts + 273.15))) * dt if Ts > 850 else 0
            t += dt
            tmax = max(tmax, Ts)
            t_fay += dt if Ts > FAYALITE_C else 0
            if history and (t >= nxt or (name == "soak" and i == n - 1)):
                st = sec.stats()
                for a, v in (("t_min", t / 60), ("surface", st["surface"]), ("corner", st["corner"]), ("core", st["core"]),
                             ("mean", st["mean"]), ("gas", Tz), ("scale_mm", 1000 * math.sqrt(x2)),
                             ("flux_kW_m2", dq / dt / (2 * (sec.b + sec.h)) / 1000)):
                    hist[a].append(float(v))
                nxt += h_step
        st = sec.stats()
        zone_rows.append({"zone": name, "gas_C": Tz, "minutes": dur / 60, "exit_surface_C": st["surface"],
                          "exit_core_C": st["core"], "heat_kJ_kg": (q_abs - q0) / (S.RHO * sec.b * sec.h) / 1000})
    x = math.sqrt(x2)
    per = 2 * (sec.b + sec.h)
    fe_loss = x * SCALE["rho"] * SCALE["Fe"] * per            # kg Fe per m billet
    metal_pct = 100 * fe_loss / (S.RHO * sec.b * sec.h)
    # decarburised depth to 0.9 C0, minus recession of the metal surface
    depth = 2 * math.sqrt(Dt) * 1.163 if Dt > 0 else 0.0
    recession = fe_loss / (S.RHO * per)
    decarb = max(0.0, depth - recession)
    c_loss = chem["C"] / 100 * S.RHO * per * 2 * math.sqrt(Dt / math.pi) * 0.35   # limited by scale transport
    return {"minutes": minutes, "zones": zone_rows, "history": hist, "absorbed_J_m": q_abs, "scale_mm": 1000 * x,
            "metal_loss_pct": metal_pct, "fe_loss_kg_m": fe_loss, "decarb_mm": 1000 * decarb,
            "c_loss_kg_m": c_loss, "field_C": np.round(sec.T, 1).tolist(), "slot_view_factor": view, "peak_surface_C": tmax, "minutes_above_fayalite": t_fay / 60, **{"exit": sec.stats()}}


def firing(p: dict, q_steel_kW: float, ox_kW: float, area: float, T_mean: float) -> dict[str, Any]:
    """Zone-lumped heat balance. Fuel rate is the unknown, so the ledger closes by construction."""
    cb = combustion(p["fuel"], p["excess_air_pct"] / 100, p["air_preheat_C"], p["offgas_C"])
    w = wall_loss(T_mean, area)
    skid, opening = p["skid_loss_kW_m2"] * area * 0.25, 0.012 * q_steel_kW
    need = q_steel_kW + w["loss_kW"] + skid + opening - ox_kW
    avail = cb["lhv_kJ_mol"] + cb["air_preheat_kJ_mol"] - cb["offgas_kJ_mol"]
    if avail <= 0:
        raise ValueError("this fuel cannot supply net heat at the chosen offgas temperature and excess air")
    n = max(0.0, need) / avail                                 # kmol/s * 1000 = mol/s ; kJ/mol*mol/s = kW
    fuel_kW = n * cb["lhv_kJ_mol"]
    ledger = {"in": {"fuel_LHV": fuel_kW, "air_preheat": n * cb["air_preheat_kJ_mol"], "oxidation": ox_kW},
              "out": {"steel": q_steel_kW, "walls": w["loss_kW"], "skids": skid, "openings": opening,
                      "offgas": n * cb["offgas_kJ_mol"]}}
    res = sum(ledger["in"].values()) - sum(ledger["out"].values())
    kg = {g: n * v * MW[g] / 1000 for g, v in cb["products_mol"].items()}
    return {"combustion": cb, "wall": w, "ledger_kW": ledger, "residual_kW": res, "fuel_kW": fuel_kW,
            "efficiency_pct": 100 * q_steel_kW / fuel_kW if fuel_kW else None,
            "fuel_Nm3_h": n * 22.414 / 1000 * 3600, "air_Nm3_h": n * cb["air_ratio_mol"] * 22.414 / 1000 * 3600,
            "offgas_kg_s": kg, "co2_kg_s": kg["CO2"]}


def oxide_equilibria(T_C: float, o2_frac: float) -> list[dict[str, Any]]:
    """Per mole O2. dG = A + B T (linear fits of standard Ellingham data)."""
    T = T_C + 273.15
    data = [("2Fe + O₂ → 2FeO", -528000, 129.2), ("2Mn + O₂ → 2MnO", -769500, 145.6), ("Si + O₂ → SiO₂", -905800, 175.7),
            ("4/3Cr + O₂ → 2/3Cr₂O₃", -746800, 173.2), ("2C + O₂ → 2CO", -223400, -175.3), ("2Ni + O₂ → 2NiO", -468000, 169.9)]
    out = []
    for r, A, B in data:
        g = A + B * T
        lp = g / (math.log(10) * S.RGAS * T)
        out.append({"reaction": r, "dG_kJ_mol_O2": g / 1000, "log10_pO2_eq": lp,
                    "driving_decades": math.log10(max(o2_frac, 1e-6)) - lp, "oxidises": math.log10(max(o2_frac, 1e-6)) > lp})
    return out


def dissolution(chem: dict, hist: dict, r0_nm: float = 60.0) -> list[dict[str, Any]]:
    """Solubility product plus diffusion-limited shrinkage of Nb(C,N) and VN during reheating."""
    out = []
    t = np.array(hist["t_min"]) * 60
    T = np.array(hist["core"])
    for sp, M, D0, Q, rho_p in (("Nb(C,N)", chem["Nb"], 0.83e-4, 266500, 7800.0), ("VN", chem["V"], 0.25e-4, 264000, 6100.0)):
        if M <= 0:
            continue
        frac_m = 0.886 if sp.startswith("Nb") else 0.784
        fv0 = M / 100 * S.RHO / (rho_p * frac_m)
        r, tr, sol = r0_nm * 1e-9, [], []
        def eq(Tk):
            if sp.startswith("Nb"):
                return 10 ** (2.26 - 6770 / Tk) / (chem["C"] + 12 / 14 * chem["N"])
            return 10 ** (3.46 - 8330 / Tk) / max(chem["N"], 1e-4)
        for i in range(len(t)):
            dt = t[i] - (t[i - 1] if i else 0)
            Tk = T[i] + 273.15
            diss = 1 - (r / (r0_nm * 1e-9)) ** 3
            if T[i] > 850 and r > 0:
                D = D0 * math.exp(-Q / (S.RGAS * Tk))
                for _ in range(20):
                    diss = 1 - (r / (r0_nm * 1e-9)) ** 3
                    drv = min(eq(Tk), 5.0) - M * diss
                    dr = -D * drv / 100 * S.RHO / (rho_p * frac_m) / max(r, 1e-10) * dt / 20
                    r = min(r0_nm * 1e-9, max(0.0, r + dr))
                    if r <= 1e-10:
                        r = 0.0
                        break
            tr.append(r * 1e9)
            sol.append(100 * (1 - (r / (r0_nm * 1e-9)) ** 3))
        Ts = (6770 / (2.26 - math.log10(M * (chem["C"] + 12 / 14 * chem["N"])))) if sp.startswith("Nb") else 8330 / (3.46 - math.log10(M * max(chem["N"], 1e-4)))
        alt = None if sp.startswith("Nb") else 8700 / (3.63 - math.log10(M * max(chem["N"], 1e-4))) - 273.15
        out.append({"phase": sp, "solution_temperature_C": Ts - 273.15, "solution_temperature_alt_C": alt, "dissolved_pct": sol[-1], "radius_nm": tr,
                    "dissolved_curve_pct": sol, "initial_volume_fraction": fv0})
    return out
