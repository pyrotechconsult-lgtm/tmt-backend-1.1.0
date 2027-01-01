"""Time-domain studies: interstand speed-tension, billet campaign ledgers, supervisory quench control."""
from __future__ import annotations
import copy, itertools, math
from typing import Any
import numpy as np
from ..plant.flowsheet import solve
from ..plant.mill import clone, quench_run
from ..radial import quench as ref_quench
from . import steel as S


def _line(plant):
    r = solve(plant)
    if r["status"] != "ok":
        raise ValueError("Resolve the flowsheet first: " + r["reason"])
    return r, r["_ctx"].g.lines[0], r["lines"][0]


def dynamics(plant: dict, duration: float = 0, gap: float = 5, disturbance: str = "cold_skid") -> dict[str, Any]:
    """Threading, steady body and tail-out with PI drives, tension in every span and minimum-tension trim."""
    r, ln, out = _line(plant)
    P = out["passes"]
    N = len(P)
    v = np.array([p["speed_out_m_s"] for p in P])
    A = np.array([p["area_out_mm2"] for p in P])
    L = np.array([p["dist_m"] for p in P])
    load = np.array([p["motor_load_pct"] for p in P]) / 100
    sy = np.array([p["stress_MPa"] for p in P])
    ta = np.concatenate(([0.5], 0.5 + np.cumsum(L[:-1] / v[:-1])))
    te = ta + out["roll_time_s"]
    T = duration or float(te[-1] + 6)
    dt = max(0.02, T / 9000)
    n = int(T / dt)
    E, a, Tm, kp, ki, taur = 60e3, 0.0035, 1.1, 14.0, 40.0, 3.0
    w, I, sig, trim = np.ones(N), np.zeros(N), np.zeros(N + 1), np.zeros(N)
    mid = ta[-1] + 0.35 * out["roll_time_s"]
    kS = N // 2
    rec = {k: [] for k in ("t", "speed", "load", "tension", "width")}
    every = max(1, n // 360)
    peak_drop = 0.0
    tors = np.zeros(N)
    for s in range(n):
        t = s * dt
        on = (t >= ta) & (t < te)
        d = np.zeros(N)
        q = load * on
        ref = np.ones(N)
        if disturbance == "cold_skid":
            q = q * (1 + 0.06 * np.sin(2 * np.pi * (t - ta) / max(out["roll_time_s"] / 7, 1)))
            d += 0.0015 * np.sin(2 * np.pi * (t - ta) / max(out["roll_time_s"] / 7, 1)) * on
        elif disturbance == "roll_slip" and mid <= t < mid + 3:
            d[kS] -= 0.02
        elif disturbance == "speed_step" and t >= mid:
            ref *= 1.03
        elif disturbance == "gap_step" and t >= mid:
            d[kS] += 0.012
        ref = ref + trim
        err = ref - w
        I = np.clip(I + ki * err * dt, -2.2, 2.2)
        tors = np.clip(kp * err + I, -2.2, 2.2)
        w = w + dt * (tors - q) / Tm
        peak_drop = max(peak_drop, float((err * on).max()))
        # implicit span update: sigma[i] sits between stand i-1 and i
        sp = on[:-1] & on[1:]
        g = E * v[:-1] / L[:-1]
        M = np.eye(N - 1)
        i = np.arange(N - 1)
        M[i, i] += dt * (2 * a * g + 1 / taur)
        M[i[1:], i[:-1]] -= dt * a * g[1:] * sp[:-1]
        M[i[:-1], i[1:]] -= dt * a * g[:-1] * sp[1:]
        b = sig[1:-1] + dt * g * (w[1:] - w[:-1] + d[1:])
        x = np.linalg.solve(M, b)
        sig[1:-1] = np.where(sp, np.clip(x, -0.25 * sy[:-1], 0.5 * sy[:-1]), 0)
        # minimum-tension trim cascades to every stand upstream
        k = 0.00025 * sig[1:-1] * sp * dt
        trim[:-1] = np.clip(trim[:-1] + np.cumsum(k[::-1])[::-1], -.06, .06)
        if s % every == 0:
            rec["t"].append(round(t, 3))
            rec["speed"].append(np.round(100 * w, 3).tolist())
            rec["load"].append(np.round(100 * tors, 2).tolist())
            rec["tension"].append(np.round(sig[1:-1], 3).tolist())
            rec["width"].append(round(float(-8 * sig[-2] / sy[-1] * on[-1]), 4))
    X = np.array(rec["tension"])
    return {"status": "ok", "simulation_only": True, "duration_s": T, "dt_s": dt, "stands": N, "bite_s": ta.tolist(), "tail_s": te.tolist(), "trace": rec,
            "summary": {"threading_s": float(ta[-1]), "roll_time_s": out["roll_time_s"], "impact_drop_pct": 100 * peak_drop, "max_tension_MPa": float(X.max()), "max_compression_MPa": float(-X.min()),
                        "max_linear_mass_dev_pct": float(max(map(abs, rec["width"]))), "disturbance": disturbance},
            "basis": "Demonstration drive and slip constants. Fast speed and loop control belong to Level 1."}


def campaign(plant: dict, billets=6, seed=713, noise=1.0, stop_s=0.0) -> dict[str, Any]:
    """Billet-by-billet ledgers on a fixed time step, with local sensitivities taken from the full model."""
    r, ln, o = _line(plant)
    # one perturbed solve gives temperature sensitivities
    p2 = copy.deepcopy(plant)
    heater = None
    for nd in p2["nodes"]:
        if nd["type"] in ("reheat_furnace", "induction_heater"):
            heater = nd["type"]
            base = r["nodes"][nd["id"]]["params"]
            ks = ("T_preheat", "T_heating", "T_soak") if nd["type"] == "reheat_furnace" else ("target_C",)
            nd["params"] = {**nd.get("params", {}), **{k: base[k] - 25 for k in ks}}
        if nd["type"] == "qst_box":
            q = o["qst"]
            nd["params"] = {**nd.get("params", {}), "auto": 0, **({"active": q["active"], "opening_pct": max(5.0, q["opening_pct"])} if q else {})}
    if heater is None:
        for nd in p2["nodes"]:
            if nd["type"] == "caster":
                nd["params"] = {**nd.get("params", {}), "exit_C": r["nodes"][nd["id"]]["params"]["exit_C"] - 25}
    o2 = solve(p2)["lines"][0]
    dT = o["passes"][0]["T_in_C"] - o2["passes"][0]["T_in_C"] or 1.0
    def sens(f):
        return (f(o) - f(o2)) / dT
    f_fin, f_pow = (lambda z: z["finish_C"]), (lambda z: sum(p["motor_kW"] for p in z["passes"]))
    f_force = lambda z: sum(p["force_MN"] for p in z["passes"])
    f_rec = lambda z: z["qst"]["recovery_C"] if z["qst"] else z["finish_C"]
    f_ring = lambda z: z["qst"]["ms_area_pct"] if z["qst"] else 0.0
    K = {"fin": sens(f_fin), "pow": sens(f_pow), "force": sens(f_force), "rec": sens(f_rec), "ring": sens(f_ring)}
    rng = np.random.default_rng(seed)
    cyc, roll = o["roll_time_s"] + ln.node.p["gap_s"], o["roll_time_s"]
    start = np.arange(billets) * cyc
    if stop_s > 0:
        start[billets // 2:] += stop_s
    dev = rng.normal(0, 9 * noise, billets)
    if stop_s > 0:
        dev[billets // 2:] += min(20, stop_s / 60)
    Ps = o["passes"]
    Lp = np.array([p["dist_m"] for p in Ps])
    vp = np.array([p["speed_out_m_s"] for p in Ps])
    tp = np.cumsum(Lp / vp)
    X = np.concatenate(([0], np.cumsum(Lp)))
    tx = np.concatenate(([0], tp))
    lam = np.array([S.RHO * p["area_out_mm2"] * 1e-6 * p["lanes"] * (ln.m if p["lanes"] == 1 and p["groove"] == "slit" and False else 1) for p in Ps])
    transit = float(tp[-1])
    hold = o["bed"]["hold_s"] if o["bed"] else 60.0
    Tend = float(start[-1] + roll + transit + hold + 30)
    n = min(1500, max(400, int(Tend / 1.0)))
    t = np.linspace(0, Tend, n)
    dt = float(t[1] - t[0])
    m = ln.mdot * roll                                         # mass rolled per billet
    ramp = lambda s, d: np.clip((t[:, None] - s) / d, 0, 1)
    f_in, f_out = ramp(start, roll), ramp(start + transit, roll)
    Min, Mout = m * f_in.sum(1), m * f_out.sum(1)
    inv = np.zeros(n)                                          # independent spatial integral
    dens = np.concatenate(([0], np.cumsum(lam * Lp)))
    for s in start:
        head = np.interp(t - s, tx, X, left=0, right=X[-1])
        tail = np.interp(t - s - roll, tx, X, left=0, right=X[-1])
        inv += np.interp(head, X, dens) - np.interp(tail, X, dens)
    resid = Min - Mout - inv
    acc, fr = o["mass"]["accepted_kg"], ramp(start + transit + hold, roll)
    good = acc * fr.sum(1)
    def parcel(s):
        """Temperature deviation of the metal now at a station delayed by s."""
        u = (t[:, None] - start - s) / roll
        live = (u >= 0) & (u <= 1)
        sk = 7.0 * noise * np.sin(2 * np.pi * 7 * u) - 10 * noise * np.clip(1 - u / .03, 0, 1) - 12 * noise * np.clip((u - .95) / .05, 0, 1)
        d = np.where(live, dev + sk, 0).sum(1)
        return d, live.any(1)
    d1, l1 = parcel(transit)
    lag = transit + (o["qst"]["recovery_s"] + .8 if o["qst"] else 2)
    d2, l2 = parcel(lag)
    meas = rng.normal(0, 2.0 * noise, n)
    fin = np.where(l1, o["finish_C"] + K["fin"] * d1 + meas, np.nan)
    rec = np.where(l2, f_rec(o) + K["rec"] * d2 + .6 * meas, np.nan)
    ring = np.where(l2, f_ring(o) + K["ring"] * d2, np.nan)
    occ = np.zeros((n, len(Ps)), bool)
    for i, x in enumerate(np.concatenate(([0], tp[:-1]))):
        occ[:, i] = (((t[:, None] - start - x) >= 0) & ((t[:, None] - start - x) < roll)).any(1)
    d0, _ = parcel(0)
    pw = occ @ np.array([p["motor_kW"] for p in Ps]) + K["pow"] * d0 * occ.all(1)
    frc = occ @ np.array([p["force_MN"] for p in Ps]) + K["force"] * d0 * occ.all(1)
    heat = {k: v_ * ln.mdot for k, v_ in o["heat_kJ_kg"].items()}
    act = occ.mean(1)
    nodes = r["nodes"]
    fuel_t = sum(nd["energy"]["fuel_GJ_t"] for k, nd in nodes.items() if nd["energy"] and k in o["route"])
    water = o["qst"]["flow_m3_h"] if o["qst"] else 0.0
    wl = (((t[:, None] - start - transit) >= 0) & ((t[:, None] - start - transit) < roll)).any(1)
    grid = r["factors"]["grid_kg_kWh"]
    cum_k = np.cumsum(pw + (o["qst"]["pump_kW"] if o["qst"] else 0) * wl) * dt / 3600
    fuel = fuel_t * o["billet_kg"] / 1000 * f_in.sum(1)
    el = {}
    for z in o["elements"]:
        if z["element"] in ("Fe", "C", "Mn", "Si", "P", "S", "Cr", "Cu"):
            el[z["element"]] = {"in": (z["in_kg"] * f_in.sum(1)).tolist(), "bar": (z["bar_kg"] * fr.sum(1)).tolist()}
    c = o["elements"]
    Cb = next(z for z in c if z["element"] == "C")
    sc = o["mass"]
    nn = lambda a: [None if not math.isfinite(x) else round(float(x), 4) for x in a]
    return {"status": "ok", "simulation_only": True, "dt_s": dt, "billets": billets, "line": o["id"],
            "t_s": nn(t), "signals": {"finish_C": nn(fin), "recovery_C": nn(rec), "ring_pct": nn(ring), "motor_kW": nn(pw), "force_MN": nn(frc), "stands_loaded": nn(occ.sum(1)), "water_m3_h": nn(water * wl)},
            "mass": {"charged_kg": nn(Min), "finished_kg": nn(Mout), "in_mill_kg": nn(inv), "on_bed_kg": nn(Mout - (m * fr.sum(1))), "accepted_kg": nn(good), "closure_kg": nn(resid),
                     "scale_kg": nn(sc["scale_metal_kg"] * f_in.sum(1)), "crops_kg": nn(sc["crops_kg"] * f_in.sum(1)), "tails_kg": nn((sc["tails_kg"] + sc["cobbles_kg"] + sc["rejects_kg"]) * fr.sum(1))},
            "heat_kW": {k: nn(v_ * (act if k != "water" else wl)) for k, v_ in heat.items()},
            "energy": {"electricity_kWh": nn(cum_k), "fuel_GJ": nn(fuel), "co2_kg": nn(cum_k * grid + fuel * 56)},
            "elements_kg": el, "billet_deviation_C": nn(dev), "billet_start_s": nn(start), "sensitivity_per_C": {k: float(v_) for k, v_ in K.items()},
            "summary": {"rate_t_h": float(good[-1] / 1000 / (t[-1] - transit - hold) * 3600), "max_closure_pct": float(np.abs(resid).max() / m * 100), "finish_sd_C": float(np.nanstd(fin)), "recovery_sd_C": float(np.nanstd(rec)), "accepted_kg": float(good[-1]), "carbon_in_bar_pct": Cb["bar_pct"]},
            "basis": "Full model at the operating point, one perturbed solve for temperature sensitivity, seeded variation between and along billets."}


def supervise(plant: dict, billets=24, target=None, fouling=.12, inlet_step=25.0, noise=4.0, delay=1, dropout=False, seed=713) -> dict[str, Any]:
    """Closed loop on a hidden higher-fidelity quench plant. Controller sees only delayed pyrometers."""
    r, ln, o = _line(plant)
    if not o["qst"]:
        raise ValueError("Add a quench box to run supervisory control")
    bar0, p, v, lanes, act, op0 = ln.qst_entry
    ref = target or o["qst"]["recovery_C"]
    d = ln.d
    cp = 640.0
    rng = np.random.default_rng(seed)
    step_at = max(3, billets // 3)
    dTin = np.where(np.arange(billets) >= step_at, inlet_step, 0.0) + rng.normal(0, noise * .8, billets)
    foul = np.clip((np.arange(billets) - 1) / max(1, step_at), 0, 1) * fouling
    m_in, m_out = rng.normal(0, noise * .5, billets), rng.normal(0, noise, billets)
    cache: dict = {}
    def plant_peak(op, dT, eff, sp=1.0):
        key = (round(op, 3), round(dT, 2), round(eff, 4), round(sp, 4))
        if key not in cache:
            b = clone(bar0, 12)
            b.H = b.H + cp * dT
            b.T = S.temperature(b.H, b.g, b.T + dT)
            q = quench_run(b, {**p, "effect": p["effect"] * eff}, v * sp, lanes, act, op, d, coarse=2.5)
            cache[key] = (q.peak, q.Q, 100 * float(b.w @ b.X[:, 3]))
        return cache[key]
    # reduced controller model: local fit of the nominal engineering model (4 off-line runs)
    T0 = plant_peak(op0, 0, 1)[0]
    lo, hi = max(10, op0 - 12), min(100, op0 + 12)
    g_op = (plant_peak(hi, 0, 1)[0] - plant_peak(lo, 0, 1)[0]) / (math.log(hi) - math.log(lo))
    g_T = (plant_peak(op0, 20, 1)[0] - plant_peak(op0, -20, 1)[0]) / 40
    g_eff = (plant_peak(op0, 0, 1)[0] - plant_peak(op0, 0, .85)[0]) / .15
    g_v = (plant_peak(op0, 0, 1, 1.05)[0] - plant_peak(op0, 0, 1, .95)[0]) / .10
    model = lambda op, dT, sp=1.0: T0 + g_op * math.log(op / op0) + g_T * dT + g_v * (sp - 1)
    lost = lambda k: dropout and step_at + 3 <= k < step_at + 8
    runs = {}
    for mode in ("no_action", "operator_rule", "mpc"):
        op, sp, bias, Pb, eff, Pe = op0, 1.0, 0.0, 25.0, 1.0, .02**2
        rows, queue = [], []
        for k in range(billets):
            note = ""
            while queue and queue[0][0] <= k:
                _, y, op_k, dt_k, sp_k = queue.pop(0)
                if mode == "operator_rule" and y is not None and abs(y - ref) > 12:
                    op = min(100.0, max(10.0, op * (1 + .05 * math.copysign(1, y - ref))))
                if mode == "mpc" and y is not None:
                    Pb += 9.0
                    e = y - model(op_k, dt_k, sp_k) - bias
                    Sg = Pb + noise**2 + 4
                    if e * e > 25 * Sg + 2500:
                        note = "innovation rejected"
                    else:
                        G = Pb / Sg
                        bias += G * e
                        Pb *= 1 - G
                        Pe += .01**2
                        res = y - model(op_k, dt_k, sp_k) - g_eff * (eff - 1)
                        Ge = Pe * g_eff / (g_eff**2 * Pe + noise**2 + 9)
                        eff += Ge * res
                        Pe *= 1 - Ge * g_eff
            seen = dTin[k] + m_in[k]
            status = "ok"
            if mode == "mpc":
                if lost(k):
                    status, note = "NO_PROPOSAL", "inlet pyrometer lost; setting held"
                else:
                    best = None
                    for a, b, c in itertools.product((-.12, -.08, -.04, 0, .04, .08, .12), (-.08, 0, .08), (-.01, 0, .01)):
                        o1, s1 = op * (1 + a), sp + c
                        o2_ = o1 * (1 + b)
                        if not (10 <= o1 <= 100 and 10 <= o2_ <= 100 and .94 <= s1 <= 1.03):
                            continue
                        J = (((model(o1, seen, s1) + bias - ref) / 8) ** 2 + 2 * ((model(o2_, seen, s1) + bias - ref) / 8) ** 2 + 20 * (a * a + .5 * b * b)
                             + 400 * c * c + 250 * (s1 - 1) ** 2)
                        if best is None or J < best[0] - 1e-12:
                            best = (J, a, o1, s1)
                    if best is None:
                        status, note = "NO_PROPOSAL", "valve limit"
                    else:
                        op, sp = best[2], round(best[3], 4)
            pk, Q, mt = plant_peak(op, float(dTin[k]), 1 - float(foul[k]), sp)
            y = None if lost(k) else pk + float(m_out[k])
            queue.append((k + 1 + delay, y, op, seen, sp))
            rows.append({"billet": k + 1, "recovery_C": pk, "reading_C": y, "opening_pct": op, "speed_m_s": v * sp, "water_m3_h": Q, "martensite_pct": mt, "inlet_dev_C": float(dTin[k]), "effect_true": 1 - float(foul[k]),
                         "effect_est": eff if mode == "mpc" else None, "effect_sd": math.sqrt(Pe) if mode == "mpc" else None, "bias_C": bias if mode == "mpc" else None, "status": status, "note": note})
        e = np.array([z["recovery_C"] - ref for z in rows])
        ops = np.array([z["opening_pct"] for z in rows])
        runs[mode] = {"rows": rows, "rms_C": float(np.sqrt((e**2).mean())), "bias_C": float(e.mean()), "worst_C": float(np.abs(e).max()), "outside_band": int((np.abs(e) > 15).sum()),
                      "moves": int((np.abs(np.diff(ops)) > 1e-9).sum()), "water_mean_m3_h": float(np.mean([z["water_m3_h"] for z in rows])), "speed_mean_m_s": float(np.mean([z["speed_m_s"] for z in rows])), "withheld": sum(z["status"] != "ok" for z in rows)}
    last = runs["mpc"]["rows"]
    return {"status": "ok", "simulation_only": True, "plant_write": False, "target_C": ref, "band_C": 15, "step_at": step_at + 1, "runs": runs,
            "first_move": {"opening_from_pct": op0, "opening_to_pct": last[0]["opening_pct"], "speed_m_s": last[0]["speed_m_s"], "expected_C": last[0]["recovery_C"], "parcel": 1},
            "model": {"gain_per_ln_opening": g_op, "gain_inlet": g_T, "gain_effect": g_eff, "gain_speed": g_v, "nominal_C": T0},
            "identifiability": "Spray effectiveness and a constant pyrometer offset give the same signature here. The estimate is valid only if the recovery pyrometer is independently checked.",
            "basis": "Hidden plant: coupled phase-change bar model with fouling and inlet disturbance. Controller: local gain model for valve and speed, offset-free bias filter, two-move search."}


def plant_sweep(plant: dict, x: str, xv: list[float], y: str | None, yv: list[float]) -> dict[str, Any]:
    if len(xv) * max(1, len(yv)) > 48:
        raise ValueError("At most 48 cases per sweep")
    def put(pl, path, val):
        nid, _, key = path.partition(".")
        if nid in ("product", "factors", "chemistry"):
            pl[nid] = {**pl.get(nid, {}), key: val}
            return
        for nd in pl["nodes"]:
            if nd["id"] == nid:
                nd["params"] = {**nd.get("params", {}), key: val}
                return
        raise ValueError(f"No unit named {nid}")
    out = []
    for b in (yv or [None]):
        for a in xv:
            q = copy.deepcopy(plant)
            put(q, x, a)
            if y and b is not None:
                put(q, y, b)
            row: dict[str, Any] = {"x": a, "y": b}
            try:
                r = solve(q)
                l = r["lines"][0] if r["lines"] else None
                row.update(status=r["status"], reason=r["reason"], warnings=len(r["warnings"]))
                if l:
                    row.update(rate_t_h=l["rate_t_h"], finish_C=l["finish_C"], yield_pct=l["yield_pct"], recovery_C=l["qst"]["recovery_C"] if l["qst"] else None, ring_pct=l["qst"]["ms_area_pct"] if l["qst"] else None,
                               peak_load_pct=max(p["motor_load_pct"] for p in l["passes"]), YS_MPa=l["props"]["YS_MPa"] if l["props"] else None, mill_kWh_t=r["plant"]["mill"]["kWh_t"], mill_fuel_GJ_t=r["plant"]["mill"]["fuel_GJ_t"],
                               co2_t_t=r["plant"]["co2_t_t"], feasible_t_y=r["plant"]["feasible_t_y"], cost_per_t=(r["plant"]["cost_per_t"] or {}).get("total"))
            except ValueError as ex:
                row.update(status="invalid", reason=str(ex))
            out.append(row)
    return {"status": "ok", "x": x, "y": y, "rows": out}


def cut_plan(parent_m: float, orders: list[dict], kerf_mm: float, head_tail_m: float, cut_C: float) -> dict[str, Any]:
    """Bounded integer knapsack on a 10 mm grid. Maximises value-weighted good length."""
    eps = float(S.expansion(cut_C) - S.expansion(20.0))
    it = []
    for i, o in enumerate(orders):
        if set(o) - {"length_m", "quantity", "weight"} or o.get("length_m", 0) <= 0 or o["length_m"] > 30 or not 0 <= o.get("quantity", 1e6) <= 1e6 or o.get("weight", 1) <= 0:
            raise ValueError(f"order {i+1}: give length_m (0-30), optional quantity and positive weight")
        it.append((o["length_m"], int(o.get("quantity", 10**6)), float(o.get("weight", 1.0))))
    use = max(0.0, parent_m - head_tail_m)
    step = .01 if use <= 600 else .02 if use <= 1500 else .05
    cap = int(use / step)
    hot = [l * (1 + eps) + kerf_mm / 1000 for l, _, _ in it]
    sz = [max(1, math.ceil(h / step - 1e-9)) for h in hot]
    best = np.zeros(cap + 1)
    pick = []
    for (l, qn, wt), s in zip(it, sz):
        cnt = np.zeros(cap + 1, int)
        new = best.copy()
        left, k = min(qn, cap // s), 1
        chunks = []
        while left > 0:                      # binary splitting
            c = min(k, left)
            left -= c
            k *= 2
            z = c * s
            cand = new.copy()
            if z <= cap:
                cand[z:] = new[:-z] + c * l * wt
            better = cand > new + 1e-12
            chunks.append((c, better))
            new = np.where(better, cand, new)
        pick.append(chunks)
        best = new
    j, counts = int(np.argmax(best)), [0] * len(it)
    for i in range(len(it) - 1, -1, -1):
        for c, better in reversed(pick[i]):
            if better[j]:
                counts[i] += c
                j -= c * sz[i]
    used = sum(n * h for n, h in zip(counts, hot))
    good = sum(n * l for n, (l, _, _) in zip(counts, it))
    return {"status": "ok" if good else "blocked", "reason": "" if good else "No order length fits the usable parent length", "usable_hot_m": use, "counts": [{"length_m": l, "pieces": n, "hot_cut_m": l * (1 + eps)} for n, (l, _, _) in zip(counts, it)],
            "good_cold_m": good, "residual_hot_m": use - used, "yield_pct": 100 * good * (1 + eps) / parent_m, "strain_pct": 100 * eps, "grid_mm": step * 1000}
