"""Receding-horizon search on the reference model (section 10.2). Virtual actuators only."""
from __future__ import annotations
import itertools
from typing import Any
from .process import simulate
from .schema import Recipe

MOVES = list(itertools.product((-1, 0, 1), repeat=4))  # (dW1, dS1, dW2, dS2)


def mpc(req) -> dict[str, Any]:
    r0 = req.recipe
    base = r0.model_dump()
    roll_cache: dict[int, Any] = {}
    cache: dict[tuple, dict] = {}

    def evaluate(W, S, shock):
        key = (W, S, shock)
        if key in cache:
            return cache[key]
        try:
            rr = Recipe(**{**base, "water": r0.water * (1 + 0.05 * W), "speed": r0.speed * (1 + 0.02 * S)})
        except ValueError:
            cache[key] = {"ok": False, "why": ["recipe_bounds"], "J": None}
            return cache[key]
        res = simulate(rr, detail=False, shock=shock, _roll=roll_cache.get(S))
        roll_cache[S] = res["_roll"]
        s = res["summary"]
        Tr, A = s["rebound_observed_C"], s["ms_area_pct"]
        J = ((Tr - req.target_C) / 12) ** 2 + ((A - req.target_area) / 4) ** 2
        cache[key] = {"ok": res["feasible"], "why": [b["code"] for b in res["violations"]],
                      "messages": [b["message"] for b in res["violations"]], "J": J,
                      "rebound_C": Tr, "area_pct": A, "rate_t_h": s["rate_t_h"],
                      "water_m3_h": rr.water, "speed_m_s": rr.speed, "skin_exit_C": s["skin_exit_C"],
                      "core_exit_C": s["core_exit_C"], "max_force_MN": s["max_force_MN"],
                      "max_power_kW": s["max_power_kW"], "pump_kW": s["pump_kW"]}
        return cache[key]

    def shock(k):  # k is the 1-based parcel index
        return req.shock_C if k >= 3 else 0.0

    head = {"simulation_only": True, "horizon": 4, "move_horizon": 2, "candidates": len(MOVES),
            "target_C": req.target_C, "target_area_pct": req.target_area, "plant_write": False}
    start = evaluate(0, 0, 0.0)
    if not start["ok"]:
        return {**head, "status": "blocked", "reason": "Initial recipe is invalid: " + "; ".join(start["messages"]),
                "violations": start["why"], "first_move": None, "trace": []}

    W = S = 0
    trace, first, status, reason = [], None, "ok", ""
    for k in range(1, req.ticks + 1):
        best, feasible, rejects = None, 0, {}
        for mv in MOVES:
            w, s, J, good, why = W, S, 0.0, True, None
            for j in range(4):
                dw, ds = (mv[0], mv[1]) if j == 0 else (mv[2], mv[3]) if j == 1 else (0, 0)
                w, s = w + dw, s + ds
                if abs(w) > 5 or abs(s) > 4:
                    good, why = False, "count_limit"
                    break
                e = evaluate(w, s, shock(k + j))
                if not e["ok"]:
                    good, why = False, e["why"][0]
                    break
                J += e["J"] * (2 if j == 3 else 1)
                J += 0.08 * (dw * dw + ds * ds) + 0.02 * s * s + 0.007 * w * w
            if not good:
                rejects[why] = rejects.get(why, 0) + 1
                continue
            feasible += 1
            key = (round(J, 10), sum(map(abs, mv)), mv)
            if best is None or key < best[0]:
                best = (key, mv, J)
        if best is None:
            status, reason = "blocked", "No feasible plan: " + ", ".join(f"{a} ({b})" for a, b in sorted(rejects.items()))
            first = None
            trace.append({"parcel": k, "status": "NO_PROPOSAL", "rejected": rejects})
            break
        mv, J = best[1], best[2]
        W, S = W + mv[0], S + mv[1]
        now, still = evaluate(W, S, shock(k)), evaluate(0, 0, shock(k))
        fc = []
        w, s = W, S
        for j in range(1, 4):
            if j == 1:
                w, s = w + mv[2], s + mv[3]
            f = evaluate(w, s, shock(k + j))
            fc.append({"parcel": k + j, "rebound_C": f["rebound_C"], "area_pct": f["area_pct"]})
        row = {"parcel": k, "status": "ok", "shock_C": shock(k), "dW": mv[0], "dS": mv[1], "W": W, "S": S,
               "water_m3_h": now["water_m3_h"], "speed_m_s": now["speed_m_s"], "rebound_C": now["rebound_C"],
               "area_pct": now["area_pct"], "rate_t_h": now["rate_t_h"], "pump_kW": now["pump_kW"],
               "max_force_MN": now["max_force_MN"], "baseline_rebound_C": still.get("rebound_C"),
               "baseline_area_pct": still.get("area_pct"), "baseline_rate_t_h": still.get("rate_t_h"),
               "baseline_feasible": still["ok"], "objective": J, "feasible_plans": feasible,
               "rejected": rejects, "forecast": fc}
        trace.append(row)
        if first is None:
            first = {"dW": mv[0], "dS": mv[1], "water_m3_h": row["water_m3_h"], "speed_m_s": row["speed_m_s"],
                     "expected_rebound_C": row["rebound_C"], "expected_area_pct": row["area_pct"],
                     "objective": J, "target_parcel": k, "expires_after_parcel": k}
    done = [t for t in trace if t["status"] == "ok"]
    miss = None
    if done:
        z = done[-1]
        miss = {"rebound_C": z["rebound_C"] - req.target_C, "area_pct": z["area_pct"] - req.target_area}
    return {**head, "status": status, "reason": reason, "first_move": first, "trace": trace,
            "target_miss": miss, "target_met": bool(miss and abs(miss["rebound_C"]) <= 12 and abs(miss["area_pct"]) <= 4),
            "evaluations": len(cache),
            "scope": "Quasi-steady parcels with a known disturbance. No transport delay, hydraulic inertia or plant stability claim."}
