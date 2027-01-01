"""Literature check: solved plant against published ranges, and the quench model against published plant cases.

Agreement with a range shows that a result is ordinary, not that it is right for a given mill.
"""
from __future__ import annotations
import math
from functools import lru_cache
from types import SimpleNamespace as NS
from typing import Any
import numpy as np
from .engine import steel as S
from .engine.bar import Bar, properties
from .plant.catalog import UNITS
from .plant.flowsheet import solve
from .plant.mill import air_h, h_wet
from .references import BY_ID

KIND = {"plant": "published plant data", "rule": "regulation", "vendor": "supplier claim", "typical": "typical range, no primary source found", "lab": "laboratory"}


def row(where, name, val, lo, hi, unit, src, kind, note="", applies=True):
    if val is None or not applies:
        st = "not compared"
    else:
        st = "inside" if (lo is None or val >= lo - 1e-9) and (hi is None or val <= hi + 1e-9) else "outside"
    r = BY_ID.get(src)
    return {"where": where, "quantity": name, "value": val, "low": lo, "high": hi, "unit": unit, "result": st, "source": src,
            "source_text": f"{r['authors'].split(',')[0].split(' ')[0] if r['year'] else r['authors']} {r['year'] or ''}".strip() if r else "Literature study",
            "basis": KIND[kind], "note": note}


def benchmark(plant: dict) -> dict[str, Any]:
    res = solve(plant)
    rows, mill = [], res["plant"]["mill"]
    for ln in res["lines"]:
        w, q, P, d, m = ln["id"], ln["qst"], ln["passes"], ln["diameter_mm"], ln["strands"]
        if q:
            rows += [
                row(w, "Self-tempering temperature", q["recovery_C"], 550, 650, "°C", None, "typical", "Four bars in Ahmed 2021 ran hotter, at 655 to 670 °C"),
                row(w, "Time in water", q["wet_s"], .4, 1.7, "s", None, "typical", "Short times belong to small, fast bars"),
                row(w, "Area below Ms at cutoff", q["ms_area_pct"], 25, 35, "%", None, "typical", "One plant example gives 33.1 %. A colder aim than 650 °C gives a larger share, more strength and more water"),
                row(w, "Martensite formed", q["martensite_pct"], 22.5, 29.5, "%", "ahmed2021", "plant", "Range of four bars tempered at 655 to 670 °C"),
                row(w, "Mean heat transfer in water", q["h_mean"] / 1000, 15, 40, "kW/m²K", "ahmed2021", "plant", "Quoted for 16 and 32 mm. Four plant bars in the same paper need about 50 to 60 in this model")]
        if ln["props"] and q:
            rows.append(row(w, "Yield strength, screening", ln["props"]["YS_MPa"], 450, 650, "MPa", "crm1984", "plant", "Band read from a chart for 16 to 28 mm, 0.16 % C and 0.70 % Mn", 16 <= d <= 28))
        el = [p["elongation"] for p in P]
        rows += [row(w, "Mean elongation per stand", math.exp(float(np.mean(np.log(el)))), 1.20, 1.35, "", None, "typical"),
                 row(w, "Largest elongation of any stand", max(el), None, 1.35, "", None, "typical", f"{sum(e > 1.35 for e in el)} of {len(el)} stands are above 1.35. The program spreads the reduction; your roll drawings decide it"),
                 row(w, "Mean forward slip, finishing stands", float(np.mean([p["forward_slip_pct"] for p in P if p["node"] == w])), 2, 8, "%", None, "typical")]
        cap = 20.0 if m == 2 else 15.0 if m > 2 else 50.0
        rows.append(row(w, f"Finishing speed on {m} strand{'s' if m > 1 else ''}", ln["speed_m_s"], None, cap, "m/s", "aist212" if m > 1 else "danieli", "vendor"))
    fuel = 0.0
    for n in res["nodes"].values():
        kv = {k["key"]: k["value"] for k in n["kpi"]}
        if n["type"] == "reheat_furnace" and n["detail"]:
            cold, f = kv["T_in"] < 100, kv["fuel"] * 1000
            fuel += 1
            rows += [row(n["id"], "Furnace fuel", f, 600, 1900, "MJ/t", "eu2110", "rule", "Yearly average for bars and rods. This model runs steadily, so it leaves out delays, idling and start-up"),
                     row(n["id"], "Metal lost to scale", kv["scale"], .6, 2.5, "%", "undp2007", "plant", "0.6 to 0.8 in improved furnaces, 2 to 2.5 in conventional ones"),
                     row(n["id"], "Hottest skin in furnace", n["detail"]["peak_surface_C"], None, 1177, "°C", "melfo2013", "lab", "Limit matters when silicon is about 0.2 % or more: liquid fayalite forms in the scale", res["chemistry"]["Si"] >= .2 - 1e-9)]
            if cold:
                rows.append(row(n["id"], "Fuel on a cold charge", f, 1000, None, "MJ/t", None, "typical", "Steel alone takes about 780 to 800 MJ/t"))
        if n["type"] == "induction_heater" and n["energy"]:
            rows.append(row(n["id"], "Heater electricity, direct rolling", n["energy"]["kWh_t"], None, None, "kWh/t", "jisf2025", "plant", "Single published figure: 40 kWh/t for heating from 950 to 1050 °C. Billets here may arrive hotter", False))
    rows.append(row("Mill", "Electricity for rolling and services", mill["kWh_t"] * 3.6, 100, 500, "MJ/t", "eu2110", "rule", "Includes an induction heater when one is fitted"))
    n_in, n_out = (sum(r["result"] == k for r in rows) for k in ("inside", "outside"))
    stress = [{"line": ln["id"], "stand": p["stand"], "T_C": p["T_in_C"], "rate": p["rate_1_s"], "shida_MPa": p["stress_shida_MPa"], "misaka_MPa": p["stress_misaka_MPa"],
               "ratio": p["stress_misaka_MPa"] / p["stress_shida_MPa"]} for ln in res["lines"] for p in ln["passes"]]
    return {"rows": rows, "inside": n_in, "outside": n_out, "not_compared": len(rows) - n_in - n_out, "flow_stress": stress, "model_options": res["model_options"],
            "calibration": CALIBRATION, "quality_release": False, "simulation_only": True,
            "notice": "A value inside a published range is ordinary, not proven. Only readings from your own mill can qualify the model."}


# Ahmed et al. 2021, tables 2 and 3 and section 3.3. Depth and share of tempered martensite as reported there.
_B400 = {"C": .28, "Si": .14, "Mn": .73, "Cr": .05, "Ni": .07, "V": .003, "Cu": .29, "N": .0068}
_B500 = {"C": .22, "Si": .17, "Mn": 1.37, "Cr": .05, "Ni": .08, "V": .067, "Cu": .15, "N": .0057}
CASES = [dict(name="B400B-R, 20 mm", chem=_B400, d=20, v=13.0, t=1.06, Q=600, Te=670, depth=1.52, mart=25.73, YS=455, UTS=580, core=160, rim=222),
         dict(name="B400B-R, 32 mm", chem=_B400, d=32, v=7.0, t=1.57, Q=620, Te=670, depth=1.90, mart=22.53, YS=413, UTS=559, core=135, rim=198),
         dict(name="B500B, 20 mm", chem=_B500, d=20, v=13.0, t=1.06, Q=600, Te=655, depth=1.76, mart=29.44, YS=510, UTS=625, core=165, rim=None),
         dict(name="B500B, 32 mm", chem=_B500, d=32, v=7.0, t=1.57, Q=620, Te=655, depth=2.25, mart=26.15, YS=537, UTS=625, core=175, rim=None)]


def bar_case(c: dict, h=None, n: int = 30) -> dict[str, float]:
    """Run one bar through a box of known wet time and flow. h overrides the flow-based law when given."""
    ch = S.chemistry(c["chem"])
    p = {k: z["default"] for k, z in UNITS["qst_box"]["params"].items()}
    L = c["v"] * c["t"]
    bar = Bar(math.pi * (c["d"] / 2000) ** 2, np.full(n, 1000.0), ch, 30.0)
    k, Ts, hs = max(60, int(c["t"] / .005)), 1000.0, []
    for _ in range(k):
        hh = h or h_wet(p, c["Q"] / L * 12, 12.0, Ts)
        hs.append(hh)
        _, Ts = bar.step(c["t"] / k, hh, 25.0)
        bar.transform(c["t"] / k)
    T, skin = bar.T.copy(), Ts
    t, dt, peak, hist = 0.0, .002, Ts, []
    while t < 900:
        _, Ts = bar.step(dt, air_h(Ts), 35.0)
        bar.transform(dt)
        t += dt
        peak = max(peak, Ts)
        hist.append((t, float(bar.T[0])))
        dt = min(dt * 1.07, 2.0)
    Ms, R = bar.cr["Ms"], bar.R
    r, TT = np.r_[bar.rc, R], np.r_[T, skin]
    hot = np.nonzero(TT > Ms)[0]
    j = int(hot.max()) if len(hot) else 0
    rc = R if j == len(TT) - 1 else r[j] + (TT[j] - Ms) / (TT[j] - TT[j + 1]) * (r[j + 1] - r[j])
    a = next(x for x, y in hist if y <= 800)
    b = next(x for x, y in hist if y <= 650)
    cr = min(30.0, 150 / max(b - a, 1e-3))
    ceq = ch["C"] + ch["Mn"] / 6
    da = max(2.0, (-.4 + 6.37 * ceq) + (24.2 - 59 * ceq) / math.sqrt(cr) + 22 * (1 - math.exp(-.015 * 30)))
    q = properties(bar, np.where(bar.X[:, 3] > .3, 400.0, cr), da)
    return {"h": float(np.mean(hs)), "skin": skin, "Te": peak, "depth": 1000 * (R - rc), "mart": 100 * float(bar.w @ bar.X[:, 3]), "YS": q["YS_MPa"], "UTS": q["UTS_MPa"], "core": q["HV_profile"][0], "rim": q["HV_profile"][-1]}


@lru_cache(maxsize=1)
def validation() -> dict[str, Any]:
    """Blind test: constants were fixed in release 1.0.0, before these cases were found."""
    keys = [("Te", "Self-tempering temperature", "°C"), ("depth", "Hardened depth", "mm"), ("mart", "Tempered martensite", "%"), ("YS", "Yield strength", "MPa"), ("UTS", "Tensile strength", "MPa"), ("core", "Core hardness", "HV"), ("rim", "Rim hardness", "HV")]
    cases, err = [], {k: [] for k, _, _ in keys}
    for c in CASES:
        m = bar_case(c)
        for k, _, _ in keys:
            if c[k] is not None:
                err[k].append(m[k] - c[k])
        low = bar_case(c, 15000.0 if c["d"] < 26 else 40000.0)
        cases.append({"name": c["name"], "diameter_mm": c["d"], "speed_m_s": c["v"], "wet_s": c["t"], "flow_m3_h": c["Q"], "h_model": m["h"], "skin_C": m["skin"],
                      "reported": {k: c[k] for k, _, _ in keys}, "model": {k: m[k] for k, _, _ in keys},
                      "quoted_h": {"h": 15000.0 if c["d"] < 26 else 40000.0, "Te": low["Te"], "depth": low["depth"]}})
    stats = [{"key": k, "quantity": n, "unit": u, "n": len(err[k]), "bias": float(np.mean(err[k])), "rms": float(np.sqrt(np.mean(np.square(err[k])))), "worst": float(max(err[k], key=abs))} for k, n, u in keys]
    ru = np.array([c["reported"]["UTS"] / c["model"]["UTS"] for c in cases])
    mu = np.array([c["model"]["UTS"] for c in cases])
    ob = np.array([c["reported"]["UTS"] for c in cases])
    loo = [float(mu[i] * np.delete(ru, i).mean() - ob[i]) for i in range(4)]
    return {"cases": cases, "stats": stats, "source": BY_ID["ahmed2021"],
            "uts_factor": {"suggested": float(ru.mean()), "left_out_errors_MPa": loo, "applied": False, "note": "Each bar was predicted with a factor taken from the other three. Apply it only if your own tensile results agree"},
            "assumed": "Uniform 1000 °C entry, 30 µm austenite, 12 bar header, still air after the box; not stated in the paper or simplified here",
            "reading": ["Hardened depth agrees closely with no fitting, so the water law is left unchanged.",
                        "Self-tempering temperature reads high on 32 mm bars, and the martensite share reads low on every bar.",
                        "Yield strength agrees on three bars partly because two errors cancel: the modelled rim is too hard and too thin in martensite.",
                        "Tensile strength reads high on every bar. Correct it with your own tensile results before using it.",
                        "Yield of the 32 mm vanadium bar is missed: precipitation during self-tempering is represented only by a simple term.",
                        "The 15 kW/m²K quoted for 16 mm gives less than a third of the depth reported on 20 mm bars. The 40 quoted for 32 mm comes much closer."]}


CALIBRATION = [
    dict(rank=1, parameter="Water box heat transfer by bar size, flow and water temperature", measure="Pyrometers at box exit and bed entry, flow and pressure logs, etched rim depth", setting="Water quench box: reference heat transfer, spray effectiveness"),
    dict(rank=2, parameter="Strength against self-tempering temperature, size and steel", measure="Tensile tests tagged with heat, size and recovery temperature", setting="Model options: rim hardness and tensile corrections"),
    dict(rank=3, parameter="Furnace radiation exchange by zone and skid loss", measure="Billet with thermocouples, discharge scan, skid water temperature rise", setting="Reheating furnace: emissivity, bottom factor, skid loss"),
    dict(rank=4, parameter="Scale growth and descaling efficiency", measure="Billets weighed in and out, flue oxygen log, scale thickness", setting="Model options: scale law and correction"),
    dict(rank=5, parameter="Forward slip and section area at each stand", measure="Motor speeds, hot gauge, loop heights", setting="Mill blocks: friction, gap trim"),
    dict(rank=6, parameter="Flow stress at each stand", measure="Stand load or motor power", setting="Model options: flow-stress law and correction"),
    dict(rank=7, parameter="Temperature rise through finishing", measure="Pyrometers before and after the finishing mill", setting="Follows from ranks 5 and 6"),
    dict(rank=8, parameter="Spread in each groove", measure="Cold samples from a stopped mill", setting="Model options: spread set and correction"),
    dict(rank=9, parameter="Recrystallisation and grain growth", measure="Double-hit tests, quenched stop-mill samples", setting="Source code: engine/passes.py"),
    dict(rank=10, parameter="Roll wear", measure="Groove profiles against tonnage", setting="Not modelled"),
]
