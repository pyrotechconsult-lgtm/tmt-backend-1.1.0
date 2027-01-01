"""Flowsheet validation, execution and plant-wide balances."""
from __future__ import annotations
import copy, json, math, time
from collections import OrderedDict, defaultdict
from types import SimpleNamespace as NS
from typing import Any
from ..engine import steel as S
from .catalog import FACTORS, MATERIALS, MODEL, PRODUCT, UNITS, params
from .mill import HANDLERS, Infeasible, kpi, mark, mix, new_state

ENGINE = {"id": "tmt-engineering", "version": "1.1.0", "evidence": "engineering model structure with demonstration coefficients", "plant_write": False}
_CACHE: "OrderedDict[str, Any]" = OrderedDict()


class PlantError(ValueError):
    def __init__(self, issues):
        super().__init__("; ".join(i["message"] for i in issues))
        self.issues = issues


def accepts(node, material) -> str | None:
    u = UNITS[node.type]
    if u["kind"] == "mill":
        return "billet" if material in ("billet", "mill") else None
    return material if material in u["slots"] else None


def prepare(plant: dict) -> NS:
    """Check the graph and merge parameters. Raises PlantError with every issue found."""
    issues, nodes = [], OrderedDict()
    add = lambda n, m: issues.append({"node": n, "message": m})
    for n in plant["nodes"]:
        if n["id"] in nodes:
            add(n["id"], f"Duplicate node id {n['id']}")
            continue
        if n["type"] not in UNITS:
            add(n["id"], f"Unknown unit type {n['type']}")
            continue
        try:
            p = params(UNITS[n["type"]]["params"], n.get("params"), n["id"])
        except ValueError as ex:
            add(n["id"], str(ex))
            p = params(UNITS[n["type"]]["params"], {}, n["id"])
        nodes[n["id"]] = NS(id=n["id"], type=n["type"], label=n.get("label") or UNITS[n["type"]]["label"], p=p, kind=UNITS[n["type"]]["kind"],
                            stage=UNITS[n["type"]]["stage"], ins=[], outs=[], kpi=[], energy=None, detail=None, t_y=0.0, util=None)
    edges, seen = [], set()
    for e in plant["edges"]:
        a, b = nodes.get(e["source"]), nodes.get(e["target"])
        if not a or not b:
            add(None, f"Connection {e['source']} to {e['target']} points at a missing node")
            continue
        if a is b or (a.id, b.id) in seen:
            add(a.id, f"Connection {a.id} to {b.id} is a loop or duplicate")
            continue
        seen.add((a.id, b.id))
        if a.kind == "utility" or b.kind == "utility":
            add(a.id, "Utilities serve the whole plant and take no connections")
            continue
        mat = "mill" if a.kind == "mill" else UNITS[a.type]["makes"]
        slot = accepts(b, mat)
        if a.type == "ore_yard" and b.type == "pellet_plant":
            slot = "pellet_feed"
        if a.type == "ore_yard" and b.type in ("blast_furnace", "coal_dri"):
            slot = "lump_ore"
        if slot is None:
            add(b.id, f"{b.label} cannot take {mat.replace('_', ' ')} from {a.label}")
            continue
        ed = NS(a=a, b=b, share=float(e.get("share", 1)), slot=slot, mat=mat, t_y=0.0)
        edges.append(ed)
        a.outs.append(ed)
        b.ins.append(ed)
    indeg = {k: len(n.ins) for k, n in nodes.items()}
    q, order = [k for k, d in indeg.items() if d == 0], []
    while q:
        k = q.pop(0)
        order.append(k)
        for ed in nodes[k].outs:
            indeg[ed.b.id] -= 1
            if indeg[ed.b.id] == 0:
                q.append(ed.b.id)
    if len(order) != len(nodes):
        add(None, "The flowsheet contains a closed loop: " + ", ".join(k for k, d in indeg.items() if d > 0))
    lines, line_of, down = [], {}, {}
    for n in nodes.values():
        if n.kind == "mill" and len(n.ins) > 1 and not UNITS[n.type].get("mix"):
            add(n.id, f"{n.label} accepts one feed only")
        if n.kind == "mill" and not n.ins:
            add(n.id, f"{n.label} has no feed connection")
        if n.type == "finishing_mill":
            ln = NS(id=n.id, node=n, blocks=[n], d=n.p["diameter_mm"], m=int(n.p["strands"]), v=n.p["speed_m_s"], passes=[], dia=[], nbox=0)
            cur = n
            while cur.ins and cur.ins[0].a.kind == "mill":
                cur = cur.ins[0].a
                if cur.type in ("roughing_mill", "intermediate_mill"):
                    ln.blocks.insert(0, cur)
                if cur.type == "finishing_mill":
                    add(n.id, "Two finishing mills cannot run in series on one line")
                    break
            for b in ln.blocks:
                if b.id in line_of:
                    add(b.id, f"{b.label} is shared by two finishing mills; give each line its own train or use slit strands")
                line_of[b.id] = ln
                ln.dia += [b.p["roll_mm"]] * int(b.p["stands"])
                if b.type == "roughing_mill":
                    ln.nbox += int(b.p["stands"])
            lines.append(ln)
            st = [n]
            while st:
                c = st.pop()
                for ed in c.outs:
                    if ed.b.id not in down:
                        down[ed.b.id] = ln
                        st.append(ed.b)
    if not lines:
        add(None, "Add a finishing mill: the plant has no rolling line")
    if issues:
        raise PlantError(issues)
    return NS(nodes=nodes, edges=edges, order=order, lines=lines, line_of=line_of, down=down)


class Ctx:
    def __init__(self, plant, g):
        self.g = g
        self.product = params(PRODUCT, plant.get("product"), "product")
        self.factors = params(FACTORS, plant.get("factors"), "factors")
        self.model = params(MODEL, plant.get("model"), "model")
        self.chem = S.chemistry(plant.get("chemistry"))
        self.tab = S.EqTable(self.chem)
        self.warnings: list[dict[str, str]] = []
        self.line_of = g.line_of
        pr = self.product
        self.m0 = S.RHO * pr["side_mm"] * pr["height_mm"] / 1e6 * pr["length_m"]
        self.water_cap = sum(n.p["capacity_m3_h"] for n in g.nodes.values() if n.type == "water_plant") or float("inf")
        for ln in g.lines:
            A = math.pi * (ln.d / 2000) ** 2 * ln.m
            ln.mdot = S.RHO * A * ln.v
            ln.tph = 3.6 * ln.mdot
            ln.roll_s = self.m0 * .985 / ln.mdot
            ln.cycle_s = ln.roll_s + ln.node.p["gap_s"]
            ln.tph_eff = self.m0 * 3.6 / ln.cycle_s
            ln.hours = pr["hours_y"] * pr["availability_pct"] / 100
            ln.cap_in = ln.tph_eff * ln.hours

    def warn(self, node, msg):
        self.warnings.append({"node": node, "message": msg})

    def lines_from(self, nid):
        out, st, seen = [], [self.g.nodes[nid]], set()
        while st:
            n = st.pop()
            if n.id in seen:
                continue
            seen.add(n.id)
            if n.type == "finishing_mill":
                out.append(self.line_of[n.id])
                continue
            st += [e.b for e in n.outs]
        return out

    def billet_rate(self, nid):
        r = sum(1 / ln.cycle_s for ln in self.lines_from(nid))
        if r <= 0:
            raise Infeasible(nid, "No rolling line is connected downstream")
        return r

    def line_of_down(self, nid):
        ln = self.g.down.get(nid)
        if ln is None:
            raise Infeasible(nid, "This unit must be placed after a finishing mill")
        return ln

    def tph_of(self, nid):
        ls = self.lines_from(nid)
        return ls[0].tph if ls else self.line_of_down(nid).tph

    def down_param(self, nid, typ, key, default):
        st, seen = [self.g.nodes[nid]], set()
        while st:
            n = st.pop()
            if n.id in seen:
                continue
            seen.add(n.id)
            if n.type == typ:
                return n.p[key]
            st += [e.b for e in n.outs]
        return default


def caster_state(ctx, n):
    """Lumped strand: solidification distance, productivity and billet heat content."""
    p, pr = n.p, ctx.product
    half = min(pr["side_mm"], pr["height_mm"]) / 2
    tsol = (half / p["mould_kf"]) ** 2
    Lsol = tsol * p["cast_speed"]
    tph = p["strands"] * pr["side_mm"] * pr["height_mm"] / 1e6 * p["cast_speed"] * 60 * S.RHO / 1000
    if Lsol > p["metallurgical_length_m"]:
        ctx.warn(n.id, f"Liquid core ends at {Lsol:.1f} m, beyond the {p['metallurgical_length_m']:.1f} m support length")
    n.detail = {"solid_length_m": Lsol, "solid_min": tsol, "cast_t_h": tph, "shell_curve": {"x_m": [Lsol * i / 30 for i in range(31)], "shell_mm": [min(half, p["mould_kf"] * math.sqrt(tsol * i / 30)) for i in range(31)]}}
    n.kpi = [kpi("T", "Billet exit temperature", p["exit_C"], "°C"), kpi("Ls", "Liquid core length", Lsol, "m"), kpi("v", "Casting speed", p["cast_speed"], "m/min"), kpi("t", "Casting rate", tph, "t/h")]
    st = new_state(ctx, p["exit_C"])
    return st


def run_mill(ctx):
    g, states, blocked = ctx.g, {}, {}
    for k in g.order:
        n = g.nodes[k]
        if n.type == "caster":
            states[k] = caster_state(ctx, n)
            mark(states[k], k)
        elif n.type == "billet_purchase":
            states[k] = new_state(ctx, n.p["billet_C"])
            mark(states[k], k)
        elif n.kind == "mill":
            src = [(states.get(e.a.id), e.share) for e in n.ins]
            bad = [e.a.id for e in n.ins if e.a.id not in states]
            if bad:
                blocked[k] = blocked.get(bad[0]) or f"No feed from {bad[0]}"
                continue
            st = mix([copy.deepcopy(s) for s, _ in src], [w for _, w in src]) if len(src) > 1 else copy.deepcopy(src[0][0])
            st.route.append(k)
            n.in_mass = st.mass
            try:
                states[k] = HANDLERS[n.type](ctx, n, st)
            except Infeasible as ex:
                blocked[k] = ex.msg
                ctx.warn(k, ex.msg)
    return states, blocked


def line_result(ctx, ln, st):
    pr = ctx.product
    el_in = {k: ctx.m0 * v / 100 for k, v in ctx.chem.items()}
    good = st.mass
    lost = dict(st.lost)
    resid = ctx.m0 - good - sum(lost.values())
    els = []
    for k in S.ELEMENTS:
        out = {b: st.lost_el.get(b, {}).get(k, 0.0) for b in st.lost}
        els.append({"element": k, "in_kg": el_in[k], "bar_kg": st.el[k], **out, "residual_kg": el_in[k] - st.el[k] - sum(out.values()),
                    "billet_pct": ctx.chem[k], "bar_pct": 100 * st.el[k] / good if good else None})
    q = st.qkg if hasattr(st, "qkg") else {}
    bar = st.bar
    dH = (st.h0 - float(bar.w @ bar.H)) / 1000 if bar is not None else 0
    sumq = sum(q.values()) / 1000
    heat = {k: v / 1000 for k, v in q.items()}
    d = ln.d
    h, c, w, ang = .065 * d, .60 * d, .10 * d, math.radians(60)
    Lr = math.pi * d * .8
    rib_vol = Lr / math.sin(ang) * h * w * .66
    core = math.sqrt(d * d - 4 * rib_vol / (math.pi * c))
    rib = {"core_mm": core, "envelope_mm": core + 2 * h, "nominal_mm": d, "height_mm": h, "pitch_mm": c, "relative_rib_area": Lr * h * .66 / (math.pi * d * c), "basis": "assumed demonstration ribs; equal-mass core"}
    res = {"id": ln.id, "label": f"{ln.node.label} {d:g} mm x {ln.m}", "diameter_mm": d, "strands": ln.m, "speed_m_s": ln.v, "rate_t_h": ln.tph, "rate_with_gap_t_h": ln.tph_eff, "roll_time_s": ln.roll_s, "billet_kg": ctx.m0,
           "route": st.route, "passes": ln.passes, "qst": getattr(ln, "qst", None), "bed": getattr(ln, "bed", None), "micro": getattr(ln, "micro", None), "props": getattr(ln, "props", None), "cut": getattr(ln, "cut", None), "rib": rib,
           "unit_kg_m": getattr(ln, "unit", None), "mass_deviation_pct": getattr(ln, "mass_dev", None), "finish_C": getattr(ln, "finish_C", None),
           "mass": {"input_kg": ctx.m0, "accepted_kg": good, **{k + "_kg": v for k, v in lost.items()}, "residual_kg": resid, "gross_scale_kg": lost["scale_metal"] + st.oxygen, "oxygen_in_scale_kg": st.oxygen},
           "yield_pct": 100 * good / ctx.m0, "elements": els, "heat_kJ_kg": heat, "heat_state_change_kJ_kg": dH, "heat_residual_kJ_kg": dH - sumq,
           "trace": {k: [z[i] for z in st.trace] for i, k in enumerate(["t_s", "x_m", "node", "surface_C", "mean_C", "core_C"])}}
    ps = ln.passes
    if ps:
        res["momentum"] = {"mass_flow_kg_s": ln.mdot, "momentum_in_N": ln.mdot * ps[0]["speed_in_m_s"], "momentum_out_N": ln.mdot * ps[-1]["speed_out_m_s"],
                           "net_roll_thrust_N": sum(p["thrust_N"] for p in ps), "water_drag_N": getattr(ln, "qst", {}).get("drag_N") if hasattr(ln, "qst") else None}
        res["momentum"]["residual_N"] = res["momentum"]["momentum_out_N"] - res["momentum"]["momentum_in_N"] - res["momentum"]["net_roll_thrust_N"]
    return res


def supply(ctx, states):
    """Demand-pull steady balance from accepted bar back to raw materials."""
    g, pr = ctx.g, ctx.product
    done = [ln for ln in g.lines if ln.out]
    cap_good = sum(ln.cap_in * ln.out["yield_pct"] / 100 for ln in done)
    target = pr["target_t_y"]
    for ln in done:
        ln.good_y = target * ln.cap_in * ln.out["yield_pct"] / 100 / cap_good if cap_good else 0
        ln.in_y = ln.good_y / (ln.out["yield_pct"] / 100)
        ln.node.util = ln.in_y / ln.cap_in
    demand = defaultdict(float)
    for ln in done:
        demand[ln.id] += ln.in_y
        # follow the line downstream for product flow
        st, seen = [ln.node], set()
        while st:
            n = st.pop()
            for e in n.outs:
                if e.b.id in seen:
                    continue
                seen.add(e.b.id)
                e.t_y += ln.in_y
                e.b.t_y += ln.in_y
                st.append(e.b)
    bought, by = defaultdict(float), {}
    for k in reversed(g.order):
        n = g.nodes[k]
        if n.kind == "utility":
            continue
        down = k in g.down
        D = demand[k]
        if not down:
            n.t_y = D
        if D <= 0 or down:
            continue
        if n.kind == "mill":
            w = sum(e.share for e in n.ins)
            for e in n.ins:
                e.t_y = D * e.share / w
                demand[e.a.id] += e.t_y
            continue
        n.util = D / n.p["capacity"]
        if n.type == "caster":
            n.util = max(n.util, D / max(n.detail["cast_t_h"] * pr["hours_y"] * .92, 1))
        fe_in = c_in = mass_in = 0.0
        rows = []
        for s in UNITS[n.type]["slots"]:
            rate = n.p["in_" + s] * (1 + n.p.get("metal_loss_pct", 0) / 100 if MATERIALS[s]["Fe"] > .5 else 1)
            need = D * rate
            feeds = [e for e in n.ins if e.slot == s]
            if feeds:
                w = sum(e.share for e in feeds)
                for e in feeds:
                    e.t_y = need * e.share / w
                    demand[e.a.id] += e.t_y
            elif need > 0:
                bought[s] += need
            fe_in += need * MATERIALS[s]["Fe"]
            c_in += need * MATERIALS[s]["C"]
            mass_in += need
            rows.append({"material": s, "t_t": rate, "t_y": need, "source": ", ".join(e.a.id for e in feeds) or "purchased"})
        out = MATERIALS[UNITS[n.type]["makes"]]
        if n.kind == "source":
            bought[UNITS[n.type]["makes"]] += D
            fe_in, c_in, mass_in = D * out["Fe"], D * out["C"], D
        fe_by, c_gas = fe_in - D * out["Fe"], c_in - D * out["C"]
        by[k] = {"inputs": rows, "fe_in_t": fe_in, "fe_product_t": D * out["Fe"], "fe_byproduct_t": fe_by, "fe_recovery_pct": 100 * D * out["Fe"] / fe_in if fe_in else None,
                 "c_in_t": c_in, "c_product_t": D * out["C"], "c_released_t": c_gas, "mass_in_t": mass_in, "co2_process_t": max(0, c_gas) * 44.01 / 12.011}
        if fe_in and fe_by < -1e-6 * fe_in:
            ctx.warn(k, f"{n.label}: iron leaving in product exceeds iron charged. Raise the metallic input rates.")
        if c_gas < -1e-6 * max(c_in, 1):
            ctx.warn(k, f"{n.label}: carbon leaving in product exceeds carbon charged.")
    return bought, by, target, cap_good


def solve(plant: dict, use_cache=True) -> dict[str, Any]:
    key = json.dumps(plant, sort_keys=True)
    if use_cache and key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    g = prepare(plant)
    ctx = Ctx(plant, g)
    states, blocked = run_mill(ctx)
    for ln in g.lines:
        end, cur, seen = None, [ln.node], set()
        while cur:
            n = cur.pop()
            if n.id in seen:
                continue
            seen.add(n.id)
            if n.id in states:
                end = n.id if end is None or g.order.index(n.id) > g.order.index(end) else end
            cur += [e.b for e in n.outs]
        last_solo = [k for k in g.order if k in seen and k in states and not UNITS[g.nodes[k].type].get("mix")]
        ln.out = line_result(ctx, ln, states[last_solo[-1]]) if last_solo and ln.id in states else None
        if ln.out:
            ln.out["complete"] = not any(k in blocked for k in seen)
    bought, by, target, cap_good = supply(ctx, states)
    F, pr = ctx.factors, ctx.product
    done = [ln for ln in g.lines if ln.out]
    good = sum(ln.good_y for ln in done)
    tot = defaultdict(float)
    nodes_out = {}
    for k, n in g.nodes.items():
        kwh = fuel = co2 = water = 0.0
        if n.kind in ("process", "source"):
            kwh, fuel, water = n.t_y * n.p["kWh_t"], n.t_y * n.p["fuel_GJ_t"], n.t_y * n.p["water_m3_t"]
            co2 = by.get(k, {}).get("co2_process_t", 0) + fuel * 56 / 1000
            tot["makeup"] += water
            if not n.kpi:
                n.kpi = []
            n.kpi = n.kpi + [kpi("ty", "Output", n.t_y, "t/y"), kpi("util", "Utilisation", 100 * n.util if n.util is not None else None, "%", "warn" if (n.util or 0) > 1 else None), kpi("kwh", "Electricity", n.p["kWh_t"], "kWh/t")]
            if k in by and by[k]["fe_recovery_pct"]:
                n.kpi.append(kpi("fe", "Iron recovery", by[k]["fe_recovery_pct"], "%"))
        elif n.kind == "mill" and n.energy:
            kwh, fuel = n.t_y * n.energy["kWh_t"], n.t_y * n.energy["fuel_GJ_t"]
            co2, water = n.t_y * n.energy["co2_kg_t"] / 1000, n.t_y * n.energy["water_m3_t"]
            tot["circulating"] += water
            tot["mill_kwh"] += kwh
            tot["mill_fuel"] += fuel
            tot["mill_co2"] += co2
            if n.detail is not None and n.type == "reheat_furnace" and n.p["site_gas"]:
                tot["site_gas_GJ"] += fuel
                fuel = 0
        tot["kwh"] += kwh
        tot["fuel"] += fuel
        tot["co2_direct"] += co2
        nodes_out[k] = {"id": k, "type": n.type, "label": n.label, "stage": n.stage, "kind": n.kind, "t_y": n.t_y, "utilisation": n.util, "kpi": n.kpi, "params": n.p, "energy": n.energy,
                        "MWh_y": kwh / 1000, "fuel_GJ_y": fuel, "co2_t_y": co2, "balance": by.get(k), "detail": n.detail, "blocked": blocked.get(k)}
    aux = sum(ln.in_y for ln in done) * pr["aux_kWh_t"]
    tot["kwh"] += aux
    tot["mill_kwh"] += aux
    o2_need = sum(n.t_y * {"bof": 52, "eaf": 32}.get(n.type, 0) for n in g.nodes.values())
    hours = pr["hours_y"] * pr["availability_pct"] / 100
    wp = [n for n in g.nodes.values() if n.type == "water_plant"]
    for n in g.nodes.values():
        if n.type == "oxygen_plant":
            need = o2_need / 1000 / max(pr["hours_y"], 1)
            tot["kwh"] += o2_need / 1000 * n.p["kWh_kNm3"]
            n.util = need / n.p["capacity_kNm3_h"]
            nodes_out[n.id]["MWh_y"] = o2_need / 1e6 * n.p["kWh_kNm3"]
            nodes_out[n.id].update(utilisation=n.util, kpi=[kpi("d", "Oxygen demand", need, "kNm³/h"), kpi("util", "Utilisation", 100 * n.util, "%", "warn" if n.util > 1 else None)])
        if n.type == "water_plant":
            need = tot["circulating"] / max(hours, 1)
            cap = sum(z.p["capacity_m3_h"] for z in wp)
            n.util = need / cap
            tot["makeup"] += tot["circulating"] * n.p["makeup_pct"] / 100 / len(wp)
            nodes_out[n.id].update(utilisation=n.util, kpi=[kpi("d", "Mill circulation", need, "m³/h"), kpi("util", "Utilisation", 100 * n.util, "%", "warn" if n.util > 1 else None)])
    cpp = [n for n in g.nodes.values() if n.type == "power_plant"]
    own = min(tot["kwh"], sum(n.p["capacity_MW"] for n in cpp) * 1000 * pr["hours_y"])
    own_f = sum(n.p["capacity_MW"] * n.p["co2_kg_kWh"] for n in cpp) / max(sum(n.p["capacity_MW"] for n in cpp), 1e-9) if cpp else 0
    for n in cpp:
        n.util = own / (sum(z.p["capacity_MW"] for z in cpp) * 1000 * pr["hours_y"])
        nodes_out[n.id].update(utilisation=n.util, kpi=[kpi("d", "Average output", own / pr["hours_y"] / 1000, "MW"), kpi("util", "Utilisation", 100 * n.util, "%")])
    grid = tot["kwh"] - own
    tot["co2_power"] = (grid * F["grid_kg_kWh"] + own * own_f) / 1000
    utils = {k: v["utilisation"] for k, v in nodes_out.items() if v["utilisation"] is not None and v["type"] != "power_plant"}
    worst = max(utils, key=utils.get) if utils else None
    feas = target / max(1.0, utils[worst]) if worst else 0
    per = lambda v: v / good if good else None
    mill_kwh, mill_fuel = per(tot["mill_kwh"]), per(tot["mill_fuel"])
    yb = good / sum(ln.in_y for ln in done) if done else None
    cost = None
    if good:
        loss = (1 / yb - 1)
        scrap = sum(ln.in_y * (ln.out["mass"]["crops_kg"] + ln.out["mass"]["tails_kg"] + ln.out["mass"]["cobbles_kg"] + ln.out["mass"]["rejects_kg"]) / ctx.m0 for ln in done) / good
        cost = {"fuel": mill_fuel * F["price_fuel"], "electricity": mill_kwh * F["price_power"], "water": sum(n.p["makeup_pct"] for n in wp) / max(len(wp), 1) / 100 * per(tot["circulating"]) * F["price_water"],
                "rolls_guides": F["price_rolls"], "labour_overhead": F["price_labour"], "yield_loss": loss * F["price_billet"], "scrap_credit": -scrap * F["price_scrap"]}
        cost["total"] = sum(cost.values())
    lines = [ln.out for ln in done]
    fe_in = sum(v * MATERIALS[m]["Fe"] for m, v in bought.items())
    c_in = sum(v * MATERIALS[m]["C"] for m, v in bought.items())
    status = "blocked" if blocked or not lines else "ok"
    res = {"status": status, "reason": "; ".join(dict.fromkeys(blocked.values())), "model": ENGINE, "quality_release": False, "simulation_only": True,
           "warnings": ctx.warnings, "nodes": nodes_out, "edges": [{"source": e.a.id, "target": e.b.id, "material": e.mat if e.mat != "mill" else ("bar" if e.a.id in g.down or e.a.type == "finishing_mill" else "billet"), "t_y": e.t_y, "share": e.share} for e in g.edges],
           "order": g.order, "lines": lines,
           "plant": {"target_t_y": target, "line_capacity_t_y": cap_good, "feasible_t_y": feas, "bottleneck": worst, "bottleneck_utilisation": utils.get(worst), "purchased_t_y": dict(bought), "iron_in_t_y": fe_in, "iron_yield_pct": 100 * good * .985 / fe_in if fe_in else None, "carbon_in_t_y": c_in,
                     "electricity_MWh_y": tot["kwh"] / 1000, "captive_MWh_y": own / 1000, "grid_MWh_y": grid / 1000, "fuel_GJ_y": tot["fuel"], "site_gas_GJ_y": tot["site_gas_GJ"], "co2_direct_t_y": tot["co2_direct"], "co2_power_t_y": tot["co2_power"],
                     "co2_t_t": per(tot["co2_direct"] + tot["co2_power"]), "kWh_t": per(tot["kwh"]), "makeup_m3_t": per(tot["makeup"]), "circulating_m3_t": per(tot["circulating"]),
                     "mill": {"kWh_t": mill_kwh, "fuel_GJ_t": mill_fuel, "co2_t_t": per(tot["mill_co2"] + tot["mill_kwh"] * F["grid_kg_kWh"] / 1000), "yield_pct": 100 * yb if yb else None}, "cost_per_t": cost},
           "chemistry": ctx.chem, "product": ctx.product, "factors": ctx.factors, "model_options": ctx.model}
    ctx.states = states
    res["_ctx"] = ctx
    if use_cache:
        _CACHE[key] = res
        while len(_CACHE) > 24:
            _CACHE.popitem(last=False)
    return res


def public(r):
    return {k: v for k, v in r.items() if not k.startswith("_")}
