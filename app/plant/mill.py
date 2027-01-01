"""Mill equipment handlers. Each transforms one representative billet and books its own losses."""
from __future__ import annotations
import math
from types import SimpleNamespace as NS
from typing import Any
import numpy as np
from ..engine import steel as S
from ..engine.bar import Bar, properties
from ..engine.furnace import Section, air_bc, cool, dissolution, firing, oxide_equilibria, reheat, OX_HEAT, SCALE
from ..engine.passes import Shape, design, grain_step, one_pass

NR = 24
_RH: dict = {}          # reheating results keyed on full inputs


class Infeasible(Exception):
    def __init__(self, node, msg):
        super().__init__(msg)
        self.node, self.msg = node, msg


def kpi(k, label, value, unit, flag=None):
    return {"key": k, "label": label, "value": None if value is None else float(value), "unit": unit, "flag": flag}


def new_state(ctx, T0):
    pr, ch = ctx.product, ctx.chem
    b, h = pr["side_mm"] / 1000, pr["height_mm"] / 1000
    m = S.RHO * b * h * pr["length_m"]
    return NS(sec=Section(b, h, T0, ctx.tab), bar=None, shape=None, lanes=1, mass=m, m0=m, t=0.0, x=0.0, grain=120.0, ret=0.0,
              el={k: m * v / 100 for k, v in ch.items()}, lost={"scale_metal": 0.0, "crops": 0.0, "tails": 0.0, "cobbles": 0.0, "rejects": 0.0, "samples": 0.0, "carbon_to_gas": 0.0},
              lost_el={}, oxygen=0.0, trace=[], q={}, v=0.0, idx=0, scale_mm=0.0, route=[], h0=None, c0=None, peak=None, wet=None)


def mix(states, w):
    """Enthalpy average of charge classes; the cold-charge worst case should also be run alone."""
    w = np.array(w) / sum(w)
    a = states[int(np.argmax(w))]
    if a.sec is None:
        return a
    a.sec.H = sum(x * s.sec.H for x, s in zip(w, states))
    a.sec.T = a.sec.tab.t(a.sec.H)
    a.t = float(sum(x * s.t for x, s in zip(w, states)))
    a.scale_mm = float(sum(x * s.scale_mm for x, s in zip(w, states)))
    for k in a.lost:
        a.lost[k] = float(sum(x * s.lost[k] for x, s in zip(w, states)))
    a.mass = float(sum(x * s.mass for x, s in zip(w, states)))
    for k in a.el:
        a.el[k] = float(sum(x * s.el[k] for x, s in zip(w, states)))
    a.oxygen = float(sum(x * s.oxygen for x, s in zip(w, states)))
    le: dict = {}
    for x, s in zip(w, states):
        for bk, els in s.lost_el.items():
            for k, v in els.items():
                le.setdefault(bk, {})[k] = le.setdefault(bk, {}).get(k, 0.0) + float(x * v)
    a.lost_el = le
    return a


def remove(st, kg, bucket, elements=None):
    """Take metal out of the billet at current composition (or a given element split)."""
    if kg <= 0:
        return
    kg = min(kg, st.mass)
    part = elements or {k: v / st.mass for k, v in st.el.items()}
    for k, f in part.items():
        d = min(st.el.get(k, 0), kg * f)
        st.el[k] -= d
        st.lost_el.setdefault(bucket, {})
        st.lost_el[bucket][k] = st.lost_el[bucket].get(k, 0) + d
    st.lost[bucket] += kg
    st.mass = sum(st.el.values())


def mark(st, node, T=None):
    if T is None:
        if st.bar is not None:
            T = (float(st.bar.T[-1]), st.bar.mean_T(), float(st.bar.T[0]))
        else:
            s = st.sec.stats()
            T = (s["surface"], s["mean"], s["core"])
    st.trace.append((st.t, st.x, node, *map(float, T)))


def secondary_scale(ctx, st, seconds):
    Ts = float(st.bar.T[-1]) if st.bar is not None else st.sec.stats()["surface"]
    if Ts < 650 or seconds <= 0:
        return
    from ..engine.furnace import scale_kp
    x1 = st.scale_mm / 1000
    x2 = math.sqrt(x1**2 + 2 * float(scale_kp(Ts, 5.0, ctx.model["scale_law"], ctx.chem["C"], ctx.model["scale_factor"])) * seconds)
    if st.bar is not None:
        surf = 2 * math.pi * st.bar.R * st.lanes * st.mass / (st.bar.A.sum() * S.RHO * st.lanes)
    else:
        surf = 2 * (st.sec.b + st.sec.h) * ctx.product["length_m"]
    kg = (x2 - x1) * SCALE["rho"] * SCALE["Fe"] * surf
    st.scale_mm = 1000 * x2
    book_scale(st, kg)


def book_scale(st, kg):
    tot = sum(st.el[k] for k in ("Fe", "Mn", "Si"))
    remove(st, kg, "scale_metal", {k: st.el[k] / tot for k in ("Fe", "Mn", "Si")})
    st.oxygen += kg * SCALE["O"] / SCALE["Fe"]


# ------------------------------------------------------------------ charge
def billet_yard(ctx, nd, st):
    p = nd.p
    T0 = st.sec.stats()["mean"]
    hc = 18.0
    tau = S.RHO * 560 * (st.sec.b / 4) / hc
    f = math.exp(-p["hours"] * 3600 / tau)
    st.sec = Section(st.sec.b, st.sec.h, p["ambient_C"] + (T0 - p["ambient_C"]) * f, ctx.tab)
    st.t += p["hours"] * 3600
    mark(st, nd.id)
    nd.kpi = [kpi("T", "Billet temperature", st.sec.stats()["mean"], "°C"), kpi("hold", "Holding time", p["hours"], "h"), kpi("stock", "Yard capacity", p["capacity_t"], "t")]
    return st


def hot_transfer(ctx, nd, st):
    p, a = nd.p, st.sec.stats()
    L = ctx.product["length_m"]
    q = cool(st.sec, p["time_s"], air_bc(p["ambient_C"], .8, 10, p["cover"]))
    st.t += p["time_s"]
    st.q["transfer"] = st.q.get("transfer", 0) + q * L / 1000
    secondary_scale(ctx, st, p["time_s"])
    b = st.sec.stats()
    mark(st, nd.id)
    nd.kpi = [kpi("T_in", "Arrival mean", a["mean"], "°C"), kpi("T", "Charge mean", b["mean"], "°C"), kpi("corner", "Corner", b["corner"], "°C"), kpi("loss", "Heat lost", q * L / 1e6 / (st.mass / 1000), "MJ/t")]
    return st


# ------------------------------------------------------------------ heat
def reheat_furnace(ctx, nd, st):
    p, pr = nd.p, ctx.product
    if p["pitch_mm"] < pr["side_mm"] + 5:
        raise Infeasible(nd.id, f"Billet pitch {p['pitch_mm']:.0f} mm leaves no slot for a {pr['side_mm']:.0f} mm billet")
    rows = max(0, int(p["width_m"] // (pr["length_m"] + .25)))
    if rows < 1:
        raise Infeasible(nd.id, f"Billet length {pr['length_m']:.1f} m does not fit the {p['width_m']:.1f} m furnace width")
    n = int(p["length_m"] / (p["pitch_mm"] / 1000)) * rows
    rate = ctx.billet_rate(nd.id)
    minutes = min(320.0, n / rate / 60)
    a = st.sec.stats()
    eO2 = p["excess_air_pct"] / 100
    from ..engine.furnace import combustion
    o2 = combustion(p["fuel"], eO2, p["air_preheat_C"], p["offgas_C"])["o2_dry_pct"]
    key = (st.sec.H.tobytes(), tuple(sorted((k, v) for k, v in p.items())), round(minutes, 6), tuple(ctx.chem.values()), ctx.model["scale_law"], ctx.model["scale_factor"])
    hit = _RH.get(key)
    if hit is None:
        r = reheat(st.sec, {**p, "_o2": o2, "_law": ctx.model["scale_law"], "_sf": ctx.model["scale_factor"]}, minutes, ctx.chem)
        if len(_RH) > 40:
            _RH.pop(next(iter(_RH)))
        _RH[key] = (r, st.sec.H.copy(), st.sec.T.copy(), st.sec.surf.copy())
    else:
        r = hit[0]
        st.sec.H, st.sec.T, st.sec.surf = hit[1].copy(), hit[2].copy(), hit[3].copy()
    L = pr["length_m"]
    st.q["furnace"] = st.q.get("furnace", 0) - r["absorbed_J_m"] * L / 1000
    c_loss = min(r["c_loss_kg_m"] * L, .05 * st.el["C"])
    book_scale(st, r["fe_loss_kg_m"] * L)
    remove(st, c_loss, "carbon_to_gas", {"C": 1.0})
    st.scale_mm = r["scale_mm"]
    area = 2 * (p["length_m"] * p["width_m"] + p["length_m"] * p["height_m"] + p["width_m"] * p["height_m"])
    Tm = p["T_preheat"] * p["f_preheat"] + p["T_heating"] * p["f_heating"] + p["T_soak"] * max(.05, 1 - p["f_preheat"] - p["f_heating"])
    try:
        f = firing(p, r["absorbed_J_m"] * L * rate / 1000, r["fe_loss_kg_m"] * L * OX_HEAT * rate / 1000, area, Tm)
    except ValueError as ex:
        raise Infeasible(nd.id, str(ex)) from None
    tph = st.m0 * rate * 3.6
    e = r["exit"]
    t0 = st.t
    for i, tm in enumerate(r["history"]["t_min"]):
        if i % 6 == 0:
            st.trace.append((t0 + tm * 60, st.x, nd.id, r["history"]["surface"][i], r["history"]["mean"][i], r["history"]["core"][i]))
    st.t += minutes * 60
    st.x += p["length_m"]
    mark(st, nd.id)
    st.grain = min(400.0, 35 * math.exp(max(0, e["mean"] - 900) / 210) * (1 - .35 * min(1, ctx.chem["Nb"] / .03)))
    diff = e["surface"] - e["core"]
    fl = "warn" if abs(diff) > 30 or e["mean"] < 1000 else None
    if e["mean"] < 1000:
        ctx.warn(nd.id, f"Mean discharge {e['mean']:.0f} °C is below 1000 °C; residence is only {minutes:.0f} min")
    if abs(diff) > 30:
        ctx.warn(nd.id, f"Surface-core difference {diff:.0f} °C at discharge exceeds the 30 °C demonstration limit")
    if r["minutes_above_fayalite"] > 1 and ctx.chem["Si"] >= 0.2:
        ctx.warn(nd.id, f"Skin is above 1177 °C for {r['minutes_above_fayalite']:.0f} min with {ctx.chem['Si']:.2f} % Si: a liquid fayalite layer can form and make scale hard to remove")
    fuel_t = f["fuel_kW"] * 3.6 / 1000 / tph
    if a["mean"] < 100 and fuel_t < 1.0:
        ctx.warn(nd.id, f"Fuel of {fuel_t:.2f} GJ/t on a cold charge is below published practice: check furnace losses and meters")
    nd.energy = {"fuel_GJ_t": fuel_t, "kWh_t": 4.0, "co2_kg_t": 0.0 if p["site_gas"] else f["co2_kg_s"] * 3600 / tph, "water_m3_t": .5}
    nd.kpi = [kpi("T_in", "Charge mean", a["mean"], "°C"), kpi("T", "Discharge mean", e["mean"], "°C", fl), kpi("dT", "Surface minus core", diff, "°C", fl), kpi("res", "Residence", minutes, "min"),
              kpi("fuel", "Fuel", fuel_t, "GJ/t"), kpi("eff", "Thermal efficiency", f["efficiency_pct"], "%"), kpi("scale", "Metal loss to scale", r["metal_loss_pct"], "%"), kpi("rate", "Rolling-rate demand", tph, "t/h")]
    nd.detail = {**r, "firing": f, "billets_inside": n, "rows": rows, "zones_geometry": {"length_m": p["length_m"], "f": [p["f_preheat"], p["f_heating"], max(.05, 1 - p["f_preheat"] - p["f_heating"])]},
                 "oxides": oxide_equilibria(e["surface"], o2 / 100), "dissolution": dissolution(ctx.chem, r["history"])}
    return st


def induction_heater(ctx, nd, st):
    p, L = nd.p, ctx.product["length_m"]
    a, rate = st.sec.stats(), ctx.billet_rate(nd.id)
    need = max(0.0, float(ctx.tab.h(p["target_C"]) - st.sec.mean_h())) * st.mass
    kW = need * rate / 1000 / p["efficiency"]
    frac = min(1.0, p["power_MW"] * 1000 / kW) if kW > 0 else 0.0
    secs = 45.0
    delta = 503 * math.sqrt(1.15e-6 / p["freq_Hz"])
    w = np.exp(-2 * st.sec.depth / delta)
    qv = w / w.sum() * (need * frac / L) / secs / (st.sec.dx * st.sec.dy)
    n = math.ceil(secs / st.sec.dt_max())
    lost = 0.0
    bc = air_bc(60, .5, 5)
    Q0 = st.sec.mean_h()
    for _ in range(n):
        st.sec.step(secs / n, bc, qv)
    cool(st.sec, 15, air_bc(60, .4, 5))
    got = (st.sec.mean_h() - Q0) * st.mass
    st.q["furnace"] = st.q.get("furnace", 0) - got / 1000
    st.t += secs + 15
    st.x += 6
    secondary_scale(ctx, st, 60)
    e = st.sec.stats()
    mark(st, nd.id)
    st.grain = 300.0
    if frac < 1:
        ctx.warn(nd.id, f"Heater is short of power: {kW/1000:.1f} MW needed, {p['power_MW']:.1f} MW installed")
    tph = st.m0 * rate * 3.6
    nd.energy = {"fuel_GJ_t": 0, "kWh_t": kW * frac / tph, "co2_kg_t": 0, "water_m3_t": .3}
    nd.kpi = [kpi("T_in", "Entry mean", a["mean"], "°C"), kpi("T", "Exit mean", e["mean"], "°C"), kpi("dT", "Surface minus core", e["surface"] - e["core"], "°C"), kpi("kW", "Meter power", kW * frac, "kW", "warn" if frac < 1 else None),
              kpi("kwh", "Specific power", kW * frac / tph, "kWh/t"), kpi("skin", "Skin depth", delta * 1000, "mm")]
    return st


def descaler(ctx, nd, st):
    p, L = nd.p, ctx.product["length_m"]
    a = st.sec.stats()
    q = cool(st.sec, p["contact_s"], lambda f, Ts: -16500.0 * (Ts - 30))
    st.t += 4
    st.x += 3
    q2 = cool(st.sec, 4, air_bc())
    st.q["descale"] = st.q.get("descale", 0) + (q + q2) * L / 1000
    st.scale_mm *= 1 - p["removal"]
    e = st.sec.stats()
    mark(st, nd.id)
    hyd = p["pressure_bar"] * 1e5 * p["flow_m3_h"] / 3600 / .75 / 1000
    duty = L / max(.5, 1.0) * ctx.billet_rate(nd.id)
    tph = st.m0 * ctx.billet_rate(nd.id) * 3.6
    nd.energy = {"kWh_t": hyd * min(1, duty + .15) / tph, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": p["flow_m3_h"] * min(1, duty + .15) / tph}
    nd.kpi = [kpi("T", "Mean after descaling", e["mean"], "°C"), kpi("drop", "Mean temperature drop", a["mean"] - e["mean"], "°C"), kpi("surf", "Surface after rebound", e["surface"], "°C"), kpi("pw", "Pump power", hyd, "kW"), kpi("scale", "Scale left", st.scale_mm * 1000, "µm")]
    return st


# ------------------------------------------------------------------ rolling
def to_bar(ctx, st):
    """Map the 2D section onto equal-area rings by depth, conserving enthalpy."""
    if st.bar is not None:
        return
    sec = st.sec
    order = np.argsort(-sec.depth.ravel(), kind="stable")
    H = sec.H.ravel()[order]
    f = np.linspace(0, 1, NR + 1) ** 2
    cum = np.concatenate(([0], np.cumsum(H) / H.size))
    gx = np.linspace(0, 1, H.size + 1)
    Hr = np.diff(np.interp(f, gx, cum)) / np.diff(f)
    b, h = ctx.product["side_mm"], ctx.product["height_mm"]
    st.shape = Shape("box", b, h)
    b_ = Bar(st.shape.area() / 1e6, sec.tab.t(Hr), ctx.chem, st.grain)
    b_.H = Hr.copy()
    b_.T = S.temperature(Hr, b_.g, np.clip(sec.tab.t(Hr), 300, 1400))
    st.bar = b_
    st.h0 = float(b_.w @ b_.H)
    st.sec = None
    st.qkg = {"air": 0.0, "rolls": 0.0, "deformation": 0.0, "water": 0.0, "bed": 0.0}


def air_h(Ts, amb=35.0, eps=.8, hc=20.0):
    a, b = Ts + 273.15, amb + 273.15
    return hc + eps * S.SB * (a * a + b * b) * (a + b)


def air_run(st, secs, n, amb=35.0, per=None, hc=20.0, eps=.8, key="air", xf=False):
    if secs <= 0:
        return float(st.bar.T[-1])
    Ts, m = float(st.bar.T[-1]), st.bar.m.sum()
    for _ in range(n):
        q, Ts = st.bar.step(secs / n, air_h(Ts, amb, eps, hc), amb, per)
        st.qkg[key] += q / m
        if xf:
            st.bar.transform(secs / n)
    st.t += secs
    return Ts


def rolling_block(ctx, nd, st):
    p, line = nd.p, ctx.line_of[nd.id]
    to_bar(ctx, st)
    if st.idx == 0:
        try:
            line.design = design(ctx.product["side_mm"], ctx.product["height_mm"], line.d, line.nbox, line.m, tuple(line.dia), ctx.model["spread_set"], ctx.model["spread_factor"])
        except ValueError as ex:
            raise Infeasible(nd.id, str(ex)) from None
        mark(st, nd.id)
    rows = []
    for j in range(int(p["stands"])):
        i = st.idx
        g = dict(line.design[i])
        g["lobes"] = line.m
        lanes = g["lanes"]
        md = line.mdot / lanes
        bar, T0 = st.bar, st.bar.mean_T()
        core0, surf0 = float(bar.T[0]), float(bar.T[-1])
        r = one_pass(st.shape, g, p["trim_mm"], T0, st.ret, ctx.chem["C"], p["friction"], md, lanes, ctx.model, ctx.chem)
        if "error" in r:
            raise Infeasible(nd.id, f"Stand {i+1} makes no reduction at the chosen gap trim")
        bar.set_area(r["A1"] / 1e6)
        m = bar.m.sum()
        dq = .92 * r["km"] * 1e6 * r["e"] / S.RHO
        bar.add_heat(np.full(bar.n, dq))
        st.qkg["deformation"] -= dq
        cf = min(.8, 2 * r["W1"] / (1000 * r["per"]) * .85)
        for _ in range(3):
            q, _s = bar.step(r["tb"] / 3, 22000 * cf, 95.0, r["per"])
            st.qkg["rolls"] += q / m
        st.t += r["tb"]
        T1 = bar.mean_T()
        gap = p["pitch_m"] / r["v1"]
        Tsx = float(bar.T[-1])
        air_run(st, gap, 4, per=r["per"])
        gr = grain_step(st.grain, st.ret, r["e"], r["rate"], T1, gap, 1e4 * ctx.chem["Nb"])
        st.grain, st.ret = gr["d_um"], gr["retained"]
        st.x += p["pitch_m"]
        mark(st, nd.id)
        motor = r["P"] * lanes / ctx.product["drive_eff"]
        lim = []
        if motor > p["motor_kW"]:
            lim.append("power")
        if r["F"] * lanes > p["force_MN"]:
            lim.append("load")
        if not r["bite_ok"]:
            lim.append("bite")
        if r["overfill"]:
            lim.append("overfill")
        if r["underfill"]:
            lim.append("underfill")
        # momentum: net roll traction accelerates the bar; front/back pull neglected at minimum tension
        thrust = line.mdot * (r["v1"] - r["v0"])
        rows.append({"stand": i + 1, "node": nd.id, "groove": g["kind"], "orientation": "H" if i % 2 == 0 else "V", "lanes": lanes,
                     "area_in_mm2": r["A0"], "area_out_mm2": r["A1"], "width_mm": r["W1"], "height_mm": r["H1"], "fill_pct": 100 * r["fill"],
                     "reduction_pct": 100 * (1 - r["A1"] / r["A0"]), "elongation": r["A0"] / r["A1"], "strain": r["e"], "rate_1_s": r["rate"], "contact_mm": r["L"],
                     "bite_deg": r["bite_deg"], "stress_MPa": r["km"], "stress_shida_MPa": r["km_shida"], "stress_misaka_MPa": r["km_misaka"], "spread_coeff": r["gamma"], "force_MN": r["F"] * lanes, "torque_kNm": r["G"] * lanes, "power_kW": r["P"] * lanes, "motor_kW": motor,
                     "motor_load_pct": 100 * motor / p["motor_kW"], "load_pct": 100 * r["F"] * lanes / p["force_MN"], "ideal_power_kW": r["ideal_kW"] * lanes, "load_basis": r["basis"],
                     "rpm": r["omega"] * 30 / math.pi, "forward_slip_pct": 100 * r["sf"], "speed_in_m_s": r["v0"], "speed_out_m_s": r["v1"], "T_in_C": T0, "T_out_C": T1,
                     "core_in_C": core0, "surface_in_C": surf0, "surface_exit_C": Tsx, "grain_um": gr["d_um"], "retained_strain": gr["retained"], "softened_pct": 100 * gr["X"], "softening": gr["mode"],
                     "lnZ": gr["lnZ"], "thrust_N": thrust, "gap_s": gap, "limits": lim, "outline": r["shape"].outline(), "groove_geom": {"R": g["R"], "D": g["D"], "Wg": g["Wg"], "H": r["H1"]}, "roll_mm": g["dia"], "dist_m": p["pitch_m"]})
        for z in lim:
            ctx.warn(nd.id, {"power": f"Stand {i+1}: motor {motor:.0f} kW exceeds {p['motor_kW']:.0f} kW", "load": f"Stand {i+1}: load {r['F']*lanes:.2f} MN exceeds {p['force_MN']:.2f} MN",
                             "bite": f"Stand {i+1}: bite angle {r['bite_deg']:.0f}° is beyond the friction screen", "overfill": f"Stand {i+1}: groove overfill, fin risk ({100*r['fill']:.0f} % width fill)",
                             "underfill": f"Stand {i+1}: groove underfill ({100*r['fill']:.0f} % width fill)"}[z])
        st.shape, st.v, st.lanes = r["shape"], r["v1"], lanes
        if g["kind"] == "slit":
            A = r["A1"] / line.m
            s = 2 * math.sqrt(A / math.pi)
            st.shape, st.lanes = Shape("round", s, s, D=s), line.m
            st.bar.set_area(A / 1e6)
        st.idx += 1
    line.passes += rows
    kwh = sum(r["motor_kW"] for r in rows) / line.tph
    nd.energy = {"kWh_t": kwh, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": 1.2}
    worst = max(rows, key=lambda r: r["motor_load_pct"])
    nd.kpi = [kpi("T_in", "Entry mean", rows[0]["T_in_C"], "°C"), kpi("T", "Exit mean", rows[-1]["T_out_C"], "°C"), kpi("v", "Exit speed", rows[-1]["speed_out_m_s"], "m/s"), kpi("F", "Peak load", max(r["force_MN"] for r in rows), "MN", "warn" if any("load" in r["limits"] for r in rows) else None),
              kpi("P", "Motor power", sum(r["motor_kW"] for r in rows), "kW"), kpi("ml", "Highest motor load", worst["motor_load_pct"], "%", "warn" if worst["motor_load_pct"] > 100 else None), kpi("kwh", "Specific power", kwh, "kWh/t"), kpi("d", "Austenite grain", rows[-1]["grain_um"], "µm")]
    return st


def finishing_mill(ctx, nd, st):
    st = rolling_block(ctx, nd, st)
    line = ctx.line_of[nd.id]
    A = line.passes[-1]["area_out_mm2"]
    line.unit = A * S.RHO / 1e6
    nom = math.pi * line.d**2 / 4 * S.RHO / 1e6
    line.finish_C = line.passes[-1]["T_out_C"]
    cap = 20.0 if line.m == 2 else 15.0 if line.m > 2 else None
    if cap and line.v > cap:
        ctx.warn(nd.id, f"{line.v:.1f} m/s on {line.m} strands is above the {cap:.0f} m/s that mill suppliers quote for slit rolling")
    line.mass_dev = 100 * (line.unit / nom - 1)
    nd.kpi = [kpi("fin", "Finishing temperature", line.finish_C, "°C"), kpi("rate", "Rolling rate", line.tph, "t/h"), kpi("kgm", "Linear mass", line.unit, "kg/m"), kpi("dev", "Deviation from nominal", line.mass_dev, "%", "warn" if abs(line.mass_dev) > 3 else None)] + nd.kpi[2:]
    return st


def crop_shear(ctx, nd, st):
    p = nd.p
    A = (st.bar.A.sum() if st.bar is not None else st.sec.b * st.sec.h) * st.lanes
    kg = S.RHO * A * (p["head_mm"] + p["tail_mm"]) / 1000
    remove(st, kg, "crops")
    st.x += 1.5
    if st.bar is not None and st.v:
        air_run(st, 1.5 / st.v, 3)
    nd.energy = {"kWh_t": .3, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": 0}
    nd.kpi = [kpi("crop", "Crop mass", kg, "kg/billet"), kpi("pct", "Crop share", 100 * kg / st.m0, "%"), kpi("sec", "Section area", A * 1e6, "mm²")]
    return st


def interstand_cooling(ctx, nd, st):
    p = nd.p
    if st.bar is None:
        raise Infeasible(nd.id, "Interstand cooling must follow a rolling block")
    a, tw, m = st.bar.mean_T(), p["length_m"] / max(st.v, .05), st.bar.m.sum()
    n = max(10, int(tw / .02))
    n = min(n, 80)
    mn = 9e9
    for _ in range(n):
        q, Ts = st.bar.step(tw / n, p["h_W"], p["water_C"])
        st.qkg["water"] += q / m
        mn = min(mn, Ts)
    st.t += tw
    mark(st, nd.id)
    air_run(st, p["equalise_m"] / max(st.v, .05), 12)
    st.x += p["length_m"] + p["equalise_m"]
    mark(st, nd.id)
    if mn < st.bar.cr["Ms"]:
        ctx.warn(nd.id, f"Skin falls to {mn:.0f} °C, below Ms, before the last stands")
    nd.energy = {"kWh_t": 1.5, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": p["flow_m3_h"] / ctx.tph_of(nd.id)}
    nd.kpi = [kpi("T_in", "Entry mean", a, "°C"), kpi("T", "Exit mean", st.bar.mean_T(), "°C"), kpi("skin", "Lowest skin", mn, "°C"), kpi("dt", "Wet time", tw, "s")]
    return st


# ------------------------------------------------------------------ cooling
def hydraulics(p, active, lanes, opening):
    """Parallel banks on one pump header: Q = K sqrt(p), p = p0 (1 - 0.35 (Q/Qr)^2)."""
    K = active * lanes * p["cv"] * opening / 100
    Q = K * math.sqrt(p["pump_bar"] / (1 + K * K * p["pump_bar"] * .35 / p["pump_m3_h"] ** 2)) if K > 0 else 0.0
    pr = (Q / K) ** 2 if K > 0 else p["pump_bar"]
    return Q, pr


def h_wet(p, q12, pr, Ts):
    """Boiling-regime shape on a flow-based reference. Calibrate h_ref and effect by inverse conduction."""
    f = np.interp(Ts, [60, 120, 250, 400, 600, 800, 1000], [.55, .80, 1.15, 1.20, 1.05, .88, .80])
    return p["h_ref"] * p["effect"] * (q12 / 220) ** .68 * (pr / 9) ** .08 * float(f)


def quench_run(bar, p, v, lanes, active, opening, d_mm, st=None, curve=None, window=1.0, coarse=1.0):
    """March through wet banks and dry gaps, then watch the skin recover."""
    Q, pr = hydraulics(p, active, lanes, opening)
    qb = Q / max(active * lanes, 1)
    q12 = qb / p["bank_m"] * 12
    m, t = bar.m.sum(), 0.0
    Ts = float(bar.T[-1])
    mn, qw, heat_air, hs = Ts, 0.0, 0.0, []
    dtr = .004 * coarse * (d_mm / 16) ** 2
    def rec(w):
        if curve is not None:
            curve.append((t, Ts, *bar.T[[-1, int(bar.n * .85), bar.n // 2, 0]], bar.mean_T(), *(bar.w @ bar.X), w))
    rec(0)
    for b in range(active):
        tb = p["bank_m"] / v
        n = max(int(10 / coarse) + 1, min(60, math.ceil(tb / dtr)))
        for _ in range(n):
            h = h_wet(p, q12, pr, Ts)
            q, Ts = bar.step(tb / n, h, p["water_C"])
            hs.append(h)
            qw += q
            t += tb / n
            bar.transform(tb / n)
            mn = min(mn, Ts)
            rec(1)
        if b < active - 1 and p["dry_m"] > 0:
            td = p["dry_m"] / v
            for _ in range(3):
                q, Ts = bar.step(td / 3, air_h(Ts), 35.0)
                heat_air += q
                t += td / 3
                bar.transform(td / 3)
                rec(0)
    cut = t
    exitT = bar.T.copy()
    exit_skin = Ts
    exitX = bar.X.copy()
    dt, peak, tp = dtr * .25 / coarse, Ts, t
    end = cut + window * 14 * (d_mm / 16) ** 2
    while t < end:
        q, Ts = bar.step(dt, air_h(Ts), 35.0)
        heat_air += q
        t += dt
        bar.transform(dt)
        rec(0)
        if Ts > peak:
            peak, tp = Ts, t
        elif curve is None and peak - Ts > 2:
            break
        dt = min(dt * (1.09 if coarse == 1 else 1.18), (.06 if coarse == 1 else .25) * (d_mm / 16) ** 2)
    return NS(Q=Q, p=pr, qb=qb, cut=cut, exitT=exitT, exit_skin=exit_skin, exitX=exitX, min_skin=mn, peak=peak, t_peak=tp - cut, edge=tp >= end - dt or tp <= cut, rise=peak - exit_skin,
              qw=qw / m, qa=heat_air / m, h_mean=float(np.mean(hs)) if hs else 0.0, t=t)


def clone(bar, n=14):
    f = np.linspace(0, 1, n + 1) ** 2
    g = np.linspace(0, 1, bar.n + 1) ** 2
    c = np.concatenate(([0], np.cumsum(bar.w * bar.H)))
    H = np.diff(np.interp(f, g, c)) / np.diff(f)
    b = Bar(bar.A.sum(), np.interp((np.arange(n) + .5) / n, (np.arange(bar.n) + .5) / bar.n, bar.T), bar.c, bar.grain)
    b.H = H
    b.T = S.temperature(H, b.g, b.T)
    return b


def qst_box(ctx, nd, st):
    p, line = dict(nd.p), ctx.line_of_down(nd.id)
    if st.bar is None:
        raise Infeasible(nd.id, "The water box must follow the finishing mill")
    v, d = st.v, line.d
    air_run(st, p["distance_m"] / v, 4, xf=True)
    st.x += p["distance_m"]
    st.bar.grain = st.grain
    inlet = st.bar.mean_T()
    need = d + 4
    if p["bore_mm"] < need:
        raise Infeasible(nd.id, f"Cooling pipe bore {p['bore_mm']:.0f} mm is too small for a {d:.0f} mm bar")
    act, op = min(int(p["active"]), int(p["banks"])), p["opening_pct"]
    auto = None
    if p["auto"]:
        def rec(a, o):
            return quench_run(clone(st.bar), p, v, st.lanes, a, o, d, coarse=2.5).peak
        pick, lo, hi = None, 1, int(p["banks"])
        while lo <= hi:                       # recovery falls monotonically with wet length
            a = (lo + hi) // 2
            if rec(a, 75.0) <= p["aim_C"]:
                pick, hi = a, a - 1
            else:
                lo = a + 1
        if pick is None:
            act, op = int(p["banks"]), 100.0
            auto = {"reached": rec(act, op) <= p["aim_C"], "message": f"All {act} banks fully open: no valve reserve at an aim of {p['aim_C']:.0f} °C"}
            ctx.warn(nd.id, auto["message"])
        else:
            lo, hi = 15.0, 75.0
            for _ in range(6):
                mid = .5 * (lo + hi)
                lo, hi = (mid, hi) if rec(pick, mid) > p["aim_C"] else (lo, mid)
            act, op = pick, .5 * (lo + hi)
            auto = {"reached": True, "message": f"{act} banks at {op:.0f} % opening"}
    curve: list = []
    line.qst_entry = (clone(st.bar, 18), dict(p), v, st.lanes, act, op)
    r = quench_run(st.bar, p, v, st.lanes, act, op, d, st, curve)
    st.qkg["water"] += r.qw
    st.qkg["air"] += r.qa
    t0 = st.t
    st.core_hist = [(c[0], c[5]) for c in curve]
    for c in curve[::6]:
        st.trace.append((t0 + c[0], st.x + min(c[0], r.cut) * v, nd.id, c[1], c[6], c[5]))
    st.t += r.t
    st.x += act * p["bank_m"] + max(0, act - 1) * p["dry_m"]
    mark(st, nd.id)
    R, bar, Ms = st.bar.R, st.bar, st.bar.cr["Ms"]
    rr = np.concatenate(([0], bar.rc, [R]))
    Te = np.concatenate((r.exitT[:1], r.exitT, [r.exit_skin]))
    below = np.nonzero(Te > Ms)[0]
    if Te[-1] >= Ms:
        depth = 0.0
    elif len(below) == 0:
        depth = R
    else:
        j = int(below.max())
        depth = R - (rr[j] + (Te[j] - Ms) / (Te[j] - Te[j + 1]) * (rr[j + 1] - rr[j]))
    ring = 100 * (1 - (1 - depth / R) ** 2)
    mart = 100 * float(bar.w @ bar.X[:, 3])
    tph = line.tph
    pump = r.p * 1e5 * r.Q / 3600 / .74 / 1000
    vw = r.qb / 3600 / (math.pi / 4 * max((p["bore_mm"] / 1000) ** 2 - (d / 1000) ** 2, 1e-6))
    drag = .5 * 1000 * .006 * math.pi * d / 1000 * act * p["bank_m"] * (vw - v) * abs(vw - v)
    dTw = r.qw * line.mdot / 1000 / max(r.Q / 3.6 * 4.186, 1e-6)
    line.qst = {"inlet_C": inlet, "active": act, "opening_pct": op, "auto": auto, "flow_m3_h": r.Q, "flow_bank_m3_h": r.qb, "header_bar": r.p, "pump_kW": pump, "wet_s": act * p["bank_m"] / v, "h_mean": r.h_mean,
                "skin_exit_C": r.exit_skin, "min_skin_C": r.min_skin, "core_exit_C": float(r.exitT[0]), "recovery_C": r.peak, "recovery_s": r.t_peak, "recovery_dist_m": r.t_peak * v, "recovery_rise_C": r.rise, "edge_peak": bool(r.edge),
                "Ms_C": Ms, "ms_depth_mm": depth * 1000, "ms_area_pct": ring, "martensite_pct": mart, "water_rise_C": dTw, "water_velocity_m_s": vw, "drag_N": drag, "heat_removed_MJ_t": r.qw / 1000,
                "curve": {k: [round(float(c[i]), 4) for c in curve] for i, k in enumerate(["t_s", "skin_C", "outer_C", "sub_C", "mid_C", "core_C", "mean_C", "ferrite", "pearlite", "bainite", "martensite", "wet"])}, "cutoff_s": r.cut,
                "profile": {"r_mm": (bar.rc * 1000).tolist(), "exit_C": r.exitT.tolist(), "martensite_exit": r.exitX[:, 3].tolist()}}
    fl = None
    if depth <= 0:
        ctx.warn(nd.id, "Skin stays above Ms: no hardened ring is indicated"); fl = "warn"
    if depth >= R:
        ctx.warn(nd.id, "Core falls below Ms: through-hardening risk"); fl = "warn"
    if r.rise < 30:
        ctx.warn(nd.id, "Weak self-tempering: surface recovers by less than 30 °C"); fl = "warn"
    if r.Q > ctx.water_cap + 1e-6:
        ctx.warn(nd.id, f"Flow {r.Q:.0f} m³/h exceeds the water plant at {ctx.water_cap:.0f} m³/h")
    nd.energy = {"kWh_t": pump / tph, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": r.Q / tph}
    nd.kpi = [kpi("in", "Box inlet", inlet, "°C"), kpi("rec", "Surface recovery", r.peak, "°C", fl), kpi("skin", "Skin at cutoff", r.exit_skin, "°C"), kpi("ring", "Area below Ms", ring, "%", fl), kpi("m", "Martensite formed", mart, "%"),
              kpi("Q", "Water flow", r.Q, "m³/h"), kpi("p", "Header pressure", r.p, "bar"), kpi("bk", "Active banks", act, "")]
    return st


def cooling_bed(ctx, nd, st):
    p, line = nd.p, ctx.line_of_down(nd.id)
    if st.bar is None:
        raise Infeasible(nd.id, "The cooling bed must follow rolling")
    cut = ctx.down_param(nd.id, "cold_shear", "cut_m", 12)
    nb = int(p["length_m"] // cut)
    if nb < 1:
        raise Infeasible(nd.id, f"Bed length {p['length_m']:.0f} m is shorter than one {cut:.0f} m bar")
    piece = nb * cut
    notches = int(p["width_m"] * 1000 / p["pitch_mm"])
    per_bar = piece / (st.v * st.lanes)
    hold = notches * per_bar
    bar, Tin = st.bar, st.bar.mean_T()
    bar.grain = st.grain
    dt, t, Ts = .05 * (line.d / 16) ** 2, 0.0, float(bar.T[-1])
    tr, m, cap = [], bar.m.sum(), max(2.0, hold / 120)
    while t < hold:
        dt = min(dt, hold - t)
        q, Ts = bar.step(dt, air_h(Ts, p["ambient_C"], .8 * p["shield"], p["h_conv"]), p["ambient_C"])
        st.qkg["bed"] += q / m
        bar.transform(dt)
        t += dt
        tr.append((t, Ts, bar.mean_T(), float(bar.T[0]), *(bar.w @ bar.X)))
        dt = min(dt * 1.06, cap)
        if t >= hold - 1e-9:
            break
    for c in tr[:: max(1, len(tr) // 25)]:
        st.trace.append((st.t + c[0], st.x, nd.id, c[1], c[2], c[3]))
    st.t += t
    st.x += 10
    mark(st, nd.id)
    hist = list(getattr(st, "core_hist", []))
    t0h = hist[-1][0] if hist else 0.0
    hist += [(t0h + z[0], z[3]) for z in tr]
    a = next((x[0] for x in hist if x[1] <= 800), None)        # core cooling through the transformation range
    b = next((x[0] for x in hist if x[1] <= 650), None)
    core_rate = min(30.0, 150 / max(b - a, 1e-3)) if a is not None and b is not None else 200 / max(hold, 1) * 4
    line.core_rate = float(core_rate)
    c = ctx.chem
    ceq = c["C"] + c["Mn"] / 6
    er = min(.8, st.ret)
    da = (1 - .45 * math.sqrt(er)) * ((-.4 + 6.37 * ceq) + (24.2 - 59 * ceq) / math.sqrt(max(core_rate, .05)) + 22 * (1 - math.exp(-.015 * st.grain)))
    line.d_alpha = max(2.0, da)
    rates = np.where(bar.X[:, 3] > .3, 400.0, core_rate)
    line.props = properties(bar, rates, line.d_alpha, ctx.model["rim_hardness_factor"], ctx.model["uts_factor"])
    X = bar.w @ bar.X
    line.bed = {"hold_s": hold, "notches": notches, "piece_m": piece, "bars_on_bed": notches, "interval_s": per_bar, "T_in_C": Tin, "T_out_C": bar.mean_T(), "core_rate_C_s": line.core_rate,
                "curve": {k: [float(z[i]) for z in tr] for i, k in enumerate(["t_s", "skin_C", "mean_C", "core_C", "ferrite", "pearlite", "bainite", "martensite"])}}
    line.micro = {"r_mm": (bar.rc * 1000).tolist(), "ferrite": bar.X[:, 0].tolist(), "pearlite": bar.X[:, 1].tolist(), "bainite": bar.X[:, 2].tolist(), "martensite": bar.X[:, 3].tolist(), "austenite": bar.g.tolist(),
                  "temper_peak_C": bar.tpk.tolist(), "hollomon_jaffe": (bar.hjp / 1000).tolist(), "HV": line.props["HV_profile"],
                  "average": {"ferrite": X[0], "pearlite": X[1], "bainite": X[2], "martensite": X[3], "austenite": float(bar.w @ bar.g)}, "austenite_grain_um": st.grain, "ferrite_grain_um": line.d_alpha,
                  "critical_C": bar.cr}
    hot = bar.mean_T() > 300
    if hot:
        ctx.warn(nd.id, f"Bars leave the bed at {bar.mean_T():.0f} °C mean, above the 300 °C demonstration limit")
    nd.energy = {"kWh_t": 1.5, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": 0}
    nd.kpi = [kpi("T_in", "Entry mean", Tin, "°C"), kpi("T", "Exit mean", bar.mean_T(), "°C", "warn" if hot else None), kpi("hold", "Time on bed", hold / 60, "min"), kpi("piece", "Bed length cut", piece, "m"), kpi("n", "Bars on bed", notches, ""), kpi("cr", "Core cooling rate", line.core_rate, "°C/s")]
    return st


# ------------------------------------------------------------------ finishing
def cold_shear(ctx, nd, st):
    p, line = nd.p, ctx.line_of_down(nd.id)
    if st.bar is None or not hasattr(line, "unit"):
        raise Infeasible(nd.id, "The cold shear must follow the finishing mill")
    piece = line.bed["piece_m"] if hasattr(line, "bed") else 6 * p["cut_m"]
    lane_kg = st.mass / st.lanes
    Lb = lane_kg / line.unit
    step = piece + p["trim_mm"] / 1000
    full = int(Lb // step)
    n_bars = full * int(round(piece / p["cut_m"]))
    rest = Lb - full * step
    extra = max(0, int((rest - p["trim_mm"] / 1000) // p["cut_m"]))
    n_bars += extra
    good = n_bars * p["cut_m"] * line.unit * st.lanes
    tails = st.mass - good
    remove(st, tails, "tails")
    line.bars = n_bars * st.lanes
    T = st.bar.mean_T()
    eps = float(S.expansion(T) - S.expansion(20.0))
    cap = p["strokes_min"] * 60 * (p["blade_mm"] / (1.3 * line.d)) * p["cut_m"] * line.unit / 1000
    if cap < line.tph_eff:
        ctx.warn(nd.id, f"Cold shear capacity {cap:.0f} t/h is below the line rate {line.tph_eff:.0f} t/h")
    line.cut = {"bars": line.bars, "cut_m": p["cut_m"], "hot_length_m": p["cut_m"] * (1 + eps), "tail_kg": tails, "lane_length_m": Lb}
    nd.energy = {"kWh_t": 1.0, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": 0}
    nd.kpi = [kpi("n", "Bars per billet", line.bars, ""), kpi("tail", "Tails and trims", tails, "kg/billet"), kpi("hot", "Hot cut length", p["cut_m"] * (1 + eps), "m"), kpi("cap", "Shear capacity", cap, "t/h", "warn" if cap < line.tph_eff else None)]
    return st


def bundling(ctx, nd, st):
    p = nd.p
    remove(st, st.m0 * p["cobble_pct"] / 100, "cobbles")
    remove(st, st.mass * p["reject_pct"] / 100, "rejects")
    remove(st, p["sample_kg"], "samples")
    nd.energy = {"kWh_t": .8, "fuel_GJ_t": 0, "co2_kg_t": 0, "water_m3_t": 0}
    nd.kpi = [kpi("good", "Accepted mass", st.mass, "kg/billet"), kpi("yield", "Billet to bar yield", 100 * st.mass / st.m0, "%"), kpi("b", "Bundles per billet", st.mass / 1000 / p["bundle_t"], "")]
    return st


def dispatch(ctx, nd, st):
    nd.kpi = [kpi("stock", "Finished stock", nd.p["stock_t"], "t")]
    return st


HANDLERS = {"billet_yard": billet_yard, "hot_transfer": hot_transfer, "reheat_furnace": reheat_furnace, "induction_heater": induction_heater, "descaler": descaler, "roughing_mill": rolling_block,
            "intermediate_mill": rolling_block, "finishing_mill": finishing_mill, "crop_shear": crop_shear, "interstand_cooling": interstand_cooling, "qst_box": qst_box, "cooling_bed": cooling_bed,
            "cold_shear": cold_shear, "bundling": bundling, "dispatch": dispatch}
