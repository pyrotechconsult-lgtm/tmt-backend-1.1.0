"""Shadow scoring, controlled rule packs and genealogy. Nothing here can release product."""
from __future__ import annotations
import csv, hashlib, io, math
from datetime import datetime
from typing import Any
import numpy as np

LONG = ["site", "line", "heat_id", "billet_id", "parent_id", "parcel_id", "strand", "stand", "zone", "position_m", "event_utc", "available_utc", "sequence", "tag",
        "value", "unit", "source", "quality", "uncertainty", "calibration_id", "mode", "recipe_version", "roll_campaign", "nozzle_campaign"]
UNITS = {"discharge_C": "C", "finish_C": "C", "box_inlet_C": "C", "recovery_C": "C", "water_m3_h": "m3/h", "force_MN": "MN", "motor_kW": "kW", "speed_m_s": "m/s"}


def predictions(res) -> dict[tuple[str, str], float]:
    l = res["lines"][0]
    out = {("discharge_C", ""): l["passes"][0]["T_in_C"], ("finish_C", ""): l["finish_C"]}
    if l["qst"]:
        out |= {("box_inlet_C", ""): l["qst"]["inlet_C"], ("recovery_C", ""): l["qst"]["recovery_C"], ("water_m3_h", ""): l["qst"]["flow_m3_h"]}
    for p in l["passes"]:
        s = str(p["stand"])
        out |= {("force_MN", s): p["force_MN"], ("motor_kW", s): p["motor_kW"], ("speed_m_s", s): p["speed_out_m_s"]}
    return out


def score(text: str, res) -> dict[str, Any]:
    rows = list(csv.DictReader(io.StringIO(text.strip())))
    if not rows or list(rows[0]) != LONG:
        raise ValueError("header must be exactly " + ",".join(LONG))
    if len(rows) > 20000:
        raise ValueError("at most 20000 rows")
    pred, last, vals, err, rej, frozen = predictions(res), {}, {}, {}, {}, {}
    def no(why):
        rej[why] = rej.get(why, 0) + 1
    for r in rows:
        tag, st = r["tag"].strip(), r["stand"].strip()
        try:
            v = float(r["value"])
            te, ta = datetime.fromisoformat(r["event_utc"].replace("Z", "+00:00")), datetime.fromisoformat(r["available_utc"].replace("Z", "+00:00"))
        except ValueError:
            no("unreadable value or time"); continue
        if not math.isfinite(v):
            no("non-finite value"); continue
        if tag not in UNITS:
            no("unknown tag"); continue
        if r["unit"].strip() != UNITS[tag]:
            no("unit mismatch"); continue
        if r["quality"].strip().upper() not in ("GOOD", "OK"):
            no("bad quality flag"); continue
        if ta < te:
            no("available before event"); continue
        k = (tag, st)
        if k in last and te < last[k]:
            no("timestamp reversal"); continue
        last[k] = te
        if frozen.get(k, (None, 0))[0] == v:
            frozen[k] = (v, frozen[k][1] + 1)
            if frozen[k][1] >= 5:
                no("frozen sensor"); continue
        else:
            frozen[k] = (v, 0)
        if k not in pred:
            no("no matching stand in this flowsheet"); continue
        err.setdefault(k, {}).setdefault(r["heat_id"], []).append(v - pred[k])
    out = []
    for (tag, st), heats in sorted(err.items(), key=lambda z: (z[0][0], int(z[0][1] or 0))):
        e = np.concatenate([np.array(x) for x in heats.values()])
        hm = [float(np.mean(x)) for x in heats.values()]
        out.append({"tag": tag, "stand": st, "unit": UNITS[tag], "predicted": pred[(tag, st)], "rows": len(e), "heats": len(heats), "bias": float(e.mean()), "mae": float(np.abs(e).mean()),
                    "rmse": float(np.sqrt((e**2).mean())), "worst_heat_bias": max(hm, key=abs)})
    return {"status": "ok", "mode": "read-only shadow scoring", "plant_write": False, "rows": len(rows), "used": int(sum(o["rows"] for o in out)), "rejected": rej, "tags": out}


def shadow_template(res, heats=4, per=6, seed=713) -> str:
    rng, out, seq = np.random.default_rng(seed), [",".join(LONG)], 0
    for h in range(heats):
        off = rng.normal(0, 4)
        for b in range(per):
            for (tag, st), v in predictions(res).items():
                if tag in ("force_MN", "motor_kW", "speed_m_s") and int(st) % 4:
                    continue
                seq += 1
                s = {"C": off + rng.normal(0, 4), "m3/h": rng.normal(0, 5)}.get(UNITS[tag], v * rng.normal(0, .03))
                t = f"2027-01-01T{h:02d}:{(seq // 60) % 60:02d}:{seq % 60:02d}"
                out.append(f"INDUSTRY-X,L1,SYN{h+1:03d},SYN{h+1:03d}-B{b+1:02d},,body,1,{st},,,{t}Z,{t}Z,{seq},{tag},{v + s:.4f},{UNITS[tag]},synthetic,GOOD,,CAL-DEMO,steady,demo,R1,N1")
    return "\n".join(out) + "\n"


def carbon_equivalents(c: dict) -> dict[str, float]:
    return {"CE_IIW": c["C"] + c["Mn"] / 6 + (c["Cr"] + c["Mo"] + c["V"]) / 5 + (c["Ni"] + c["Cu"]) / 15, "P_plus_S": c["P"] + c["S"]}


def check_rules(rules: list[dict], measured: dict[str, float]) -> dict[str, Any]:
    """Compare laboratory values with limits typed in from the controlled standard. Missing data blocks."""
    out = []
    for r in rules[:60]:
        lo, hi, v = r.get("min"), r.get("max"), measured.get(r["property"])
        if lo is None and hi is None:
            s = "limit missing"
        elif not r.get("source"):
            s = "source missing"
        elif v is None or not math.isfinite(v):
            s = "no measurement"
        elif (lo is not None and v < lo) or (hi is not None and v > hi):
            s = "out of range"
        else:
            s = "within limits"
        out.append({**r, "measured": v, "state": s})
    clear = bool(out) and all(o["state"] == "within limits" for o in out)
    return {"status": "ok", "rows": out, "screen": "ready for authorised review" if clear else "on hold", "quality_release": False,
            "note": "Only the plant's authorised quality system can release product."}


def genealogy(res) -> dict[str, Any]:
    l = res["lines"][0]
    key = hashlib.sha256(repr((l["id"], l["billet_kg"], l["diameter_mm"])).encode()).hexdigest()[:6].upper()
    heat, m = f"DEMO-{key}", int(l["strands"])
    nb = l["cut"]["bars"] if l["cut"] else 0
    per = nb // m if m else 0
    lanes = [{"id": f"{heat}-S1-B01-L{i+1}", "bars": per, "mass_kg": l["mass"]["accepted_kg"] / m} for i in range(m)]
    return {"synthetic": True, "heat": heat, "cast_strand": f"{heat}-S1", "billet": f"{heat}-S1-B01", "billet_kg": l["billet_kg"], "route": l["route"], "lanes": lanes, "bars": nb,
            "bundle": f"{heat}-BD001", "samples": [{"id": f"{heat}-T1", "from": lanes[0]["id"] if lanes else None, "position": "body", "test": "tensile", "state": "no measurement"}, {"id": f"{heat}-M1", "from": lanes[0]["id"] if lanes else None, "position": "body", "test": "macroetch", "state": "no measurement"}],
            "losses_kg": {k: v for k, v in l["mass"].items() if k not in ("input_kg", "accepted_kg")}, "hold_reason": "No laboratory results are linked"}
