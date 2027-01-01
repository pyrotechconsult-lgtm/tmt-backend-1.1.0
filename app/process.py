"""Reference billet-to-cut-bar chain. Section 12 equations, illustrative coefficients."""
from __future__ import annotations
import math
from typing import Any
from .radial import CP, K, RHO, ms_temperature, quench
from . import ml

SB = 5.670374419e-8
AIR = 30.0
MODEL = {"id": "tmt-reference", "version": "1.0.0", "evidence": "reference simulation",
         "plant_write": False}


def presets() -> dict[str, dict[str, Any]]:
    from .schema import Recipe
    return {"hot": Recipe().model_dump(),
            "cold": Recipe(route="cold", receipt_C=30, scale_pct=1.6).model_dump(),
            "direct": Recipe(route="direct", receipt_C=1140, transfer_s=45, scale_pct=0.5).model_dump()}


def furnace(r) -> dict[str, Any]:
    cap = RHO * CP * r.side / 4000.0
    Tr, Ta = r.receipt_C + 273.15, AIR + 273.15
    h = 12 + 0.78 * SB * (Tr**2 + Ta**2) * (Tr + Ta)
    arrive = AIR + (r.receipt_C - AIR) * math.exp(-h * r.transfer_s / cap)
    if r.route == "direct":
        return {"bypass": True, "arrival_C": arrive, "discharge_C": arrive, "minutes": 0.0,
                "needed_minutes": 0.0, "shortfall_C": max(0.0, r.aim_C - arrive),
                "fuel_GJ_t_input": 0.0, "short": False, "h_transfer": h}
    env, hf = 1300.0, 175.0
    need = max(0.0, -cap / hf * math.log((env - r.aim_C) / (env - arrive))) / 60 if arrive < r.aim_C else 0.0
    t = min(need, r.max_minutes)
    out = env + (arrive - env) * math.exp(-hf * t * 60 / cap) if t > 0 else arrive
    fuel = CP * max(0.0, out - arrive) / 1e6 / r.efficiency
    return {"bypass": False, "arrival_C": arrive, "discharge_C": out, "minutes": t,
            "needed_minutes": need, "shortfall_C": max(0.0, r.aim_C - out),
            "fuel_GJ_t_input": fuel, "short": need > r.max_minutes, "h_transfer": h}


def flow_stress(strain, rate, T_C):
    return (165 * (0.04 + strain / 2) ** 0.16 * (max(rate, 1e-6) / 10) ** 0.095
            * math.exp(0.0026 * (1000 - T_C)))


def rolling(r, T0: float) -> dict[str, Any]:
    N, a0 = r.stands, r.side**2
    a_end = r.strands * math.pi * r.diameter**2 / 4
    total = math.log(a0 / a_end)
    g1, g2 = N // 3, (2 * N) // 3
    w = [1.05 if i < g1 else 0.82 if i >= N - 3 else 1.0 for i in range(N)]
    sw = sum(w)
    mdot = RHO * a_end * 1e-6 * r.speed
    rc = RHO * CP
    T, a_in, rows = T0, a0, []
    for i in range(N):
        e = total * w[i] / sw
        a_out = a_in * math.exp(-e)
        lanes = r.strands if i >= N - 3 else 1
        b0, b1 = math.sqrt(a_in / lanes), math.sqrt(a_out / lanes)
        R = 320.0 if i < g1 else 230.0 if i < g2 else 170.0
        L = math.sqrt(R * (b0 - b1))
        v0, v1 = mdot / (RHO * a_in * 1e-6), mdot / (RHO * a_out * 1e-6)
        tb = 0.002 * L / (v0 + v1)
        rate = e / tb
        s = flow_stress(e, rate, T)
        F = lanes * s * (1.15 + r.friction * L / (b0 + b1)) * L * (b0 + b1) / 2e6
        P = 1.22 * 1000 * s * e * mdot / RHO
        omega = v1 / (1.03 * R / 1000)
        heat = 0.90 * s * 1e6 * e / rc
        chill = (T - 65) * (1 - math.exp(-2 * 14000 * tb / (rc * b0 / 1000)))
        T_exit = T + heat - chill
        gap = 1.8 if i == N - 1 else 4.0 if i < g1 else 2.5
        Tk, Ta = T_exit + 273.15, AIR + 273.15
        h = 25 + 0.78 * SB * (Tk**2 + Ta**2) * (Tk + Ta)
        T_next = AIR + (T_exit - AIR) * math.exp(-h * 4 / (b1 / 1000) * (gap / v1) / rc)
        draft = b0 - b1
        rows.append({
            "stand": i + 1, "group": "rough" if i < g1 else "intermediate" if i < g2 else "finish",
            "lanes": lanes, "area_in_mm2": a_in, "area_out_mm2": a_out,
            "reduction_pct": 100 * (1 - a_out / a_in), "strain": e, "contact_mm": L,
            "bite_s": tb, "rate_1_s": rate, "stress_MPa": s, "force_MN": F, "power_kW": P,
            "torque_per_roll_kNm": P / (2 * omega), "rpm": omega * 60 / (2 * math.pi),
            "speed_in_m_s": v0, "speed_out_m_s": v1, "T_in_C": T, "T_out_C": T_exit,
            "T_next_C": T_next, "draft_mm": draft,
            "bite_margin_mm": r.friction**2 * R - draft,
            "force_margin_MN": r.force_limit - F, "power_margin_kW": 1000 * r.drive_limit - P})
        T, a_in = T_next, a_out
    return {"passes": rows, "mdot_kg_s": mdot, "finish_C": rows[-1]["T_out_C"], "inlet_C": T}


def violations(r, fur, roll, q) -> list[dict[str, Any]]:
    v = []
    def add(code, msg, excess=0.0):
        v.append({"code": code, "message": msg, "excess": excess})
    if fur["short"]:
        add("insufficient_reheat", f"Billet is {fur['shortfall_C']:.0f} °C short at the residence cap", fur["shortfall_C"])
    if r.route == "direct" and fur["discharge_C"] < 1000:
        add("insufficient_entry_heat", f"Direct entry {fur['discharge_C']:.0f} °C is below the 1000 °C demo floor", 1000 - fur["discharge_C"])
    if r.water * r.strands > r.header_limit + 1e-9:
        add("header_limit", f"Water demand {r.water * r.strands:.0f} m³/h exceeds header {r.header_limit:.0f} m³/h", r.water * r.strands - r.header_limit)
    for p in roll["passes"]:
        if p["force_margin_MN"] < 0:
            add("force_limit", f"Stand {p['stand']}: {p['force_MN']:.2f} MN exceeds {r.force_limit:.2f} MN", -p["force_margin_MN"]); break
    for p in roll["passes"]:
        if p["power_margin_kW"] < 0:
            add("drive_limit", f"Stand {p['stand']}: {p['power_kW']:.0f} kW exceeds {1000 * r.drive_limit:.0f} kW", -p["power_margin_kW"]); break
    for p in roll["passes"]:
        if p["bite_margin_mm"] < 0:
            add("bite", f"Stand {p['stand']}: draft {p['draft_mm']:.1f} mm fails the small-angle bite screen", -p["bite_margin_mm"]); break
    if not 750 <= roll["inlet_C"] <= 1200:
        add("material_domain", f"Water-box inlet {roll['inlet_C']:.0f} °C is outside the 750–1200 °C demo domain")
    if q["crossing"] == "no_surface_crossing":
        add("no_surface_crossing", "Skin never falls below Ms, so no hardened ring is indicated")
    if q["crossing"] == "core_below_ms":
        add("core_below_ms", "Core falls below Ms in the water box")
    if q["edge_peak"] or q["recovery_rise_C"] < 30:
        add("weak_recovery", "No resolved surface recovery peak of at least 30 °C")
    return v


def simulate(r, detail: bool = True, shock: float = 0.0, _roll=None) -> dict[str, Any]:
    fur = furnace(r)
    roll = _roll or rolling(r, fur["discharge_C"])
    inlet = roll["inlet_C"] + shock
    Ms = ms_temperature(r.carbon, r.manganese, r.nickel, r.chromium, r.moly)
    q = quench(r.diameter, r.speed, inlet, r.water, r.water_C, r.box_m, r.bed_s, Ms, detail=detail)
    roll2 = {**roll, "inlet_C": inlet}
    bad = violations(r, fur, roll2, q)
    corr = ml.reference_correction(r.diameter, r.speed, r.water, inlet, r.hybrid)
    if r.hybrid and not corr["valid"]:
        bad.append({"code": "ml_domain", "message": "Residual model is outside its feature box; hybrid advice blocked", "excess": 0.0})
    # mass
    m_in = RHO * (r.side / 1000) ** 2 * r.length
    scale = m_in * r.scale_pct / 100
    crop = (m_in - scale) * r.crop_pct / 100
    rest = m_in - scale - crop
    unit = math.pi * r.diameter**2 * RHO / 4e6
    lane_len = rest / r.strands / unit
    per_lane = math.floor(lane_len / r.cut_m + 1e-9)
    bars = per_lane * r.strands
    good = bars * r.cut_m * unit
    tail = rest - good
    tph = 3.6 * roll["mdot_kg_s"]
    shaft = sum(p["power_kW"] for p in roll["passes"])
    pump = r.pressure_bar * 1e5 * r.water * r.strands / 3600 / 0.74 / 1000
    drive_t, pump_t = shaft / 0.93 / tph, pump / tph
    rolled_t = (m_in - scale) / 1000
    good_t = good / 1000
    warn = ["Reference simulation with illustrative coefficients. Not a plant prediction."]
    intens: dict[str, Any] = {"fuel_GJ_t_good": None, "electric_kWh_t_good": None, "co2_kg_t_good": None}
    fuel_total = fur["fuel_GJ_t_input"] * m_in / 1000
    kwh = (drive_t + pump_t) * rolled_t
    if good_t > 0:
        intens = {"fuel_GJ_t_good": fuel_total / good_t, "electric_kWh_t_good": kwh / good_t,
                  "co2_kg_t_good": (fuel_total * r.fuel_kg_GJ + kwh * r.grid) / good_t}
    else:
        warn.append("No full-length bar was produced. Intensities are unavailable.")
    warn += [b["message"] for b in bad]
    summary = {
        "input_kg": m_in, "scale_kg": scale, "crop_kg": crop, "tail_kg": tail, "good_kg": good,
        "mass_residual_kg": m_in - scale - crop - tail - good, "bars": bars,
        "cut_yield_pct": 100 * good / m_in, "kg_per_m": unit, "rate_t_h": tph,
        "finish_C": roll["finish_C"], "box_inlet_C": inlet, "Ms_C": Ms,
        "skin_exit_C": q["skin_exit_C"], "core_exit_C": q["core_exit_C"],
        "rebound_C": q["rebound_C"], "rebound_s": q["rebound_s"],
        "rebound_observed_C": q["rebound_C"] + corr["applied_C"],
        "ms_depth_mm": q["ms_depth_mm"], "ms_area_pct": q["ms_area_pct"],
        "martensite_index_pct": q["martensite_index_pct"], "bed_mean_C": q["bed_mean_C"],
        "shaft_kW": shaft, "pump_kW": pump, "drive_kWh_t": drive_t, "pump_kWh_t": pump_t,
        "max_force_MN": max(p["force_MN"] for p in roll["passes"]),
        "max_power_kW": max(p["power_kW"] for p in roll["passes"]),
        "water_m3_t": r.water * r.strands / tph, **intens}
    return {"status": "ok" if not bad else "infeasible", "feasible": not bad, "violations": bad,
            "furnace": fur, "passes": roll["passes"], "quench": q, "summary": summary,
            "warnings": warn, "model": MODEL, "ml": corr, "quality_release": False,
            "simulation_only": True, "recipe": r.model_dump(), "_roll": roll}


def public(res: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in res.items() if not k.startswith("_")}


def sweep(r, speeds, water) -> list[dict[str, Any]]:
    from .schema import Recipe
    base, out = r.model_dump(), []
    for v in speeds:
        roll = None
        for w in water:
            rr = Recipe(**{**base, "speed": v, "water": w})
            res = simulate(rr, detail=False, _roll=roll)
            roll = res["_roll"]
            s = res["summary"]
            out.append({"speed": v, "water": w, "feasible": res["feasible"],
                        "violations": [b["code"] for b in res["violations"]],
                        **{k: s[k] for k in ("rate_t_h", "rebound_C", "ms_area_pct", "skin_exit_C",
                                             "core_exit_C", "max_force_MN", "max_power_kW", "box_inlet_C",
                                             "electric_kWh_t_good")}})
    return out
