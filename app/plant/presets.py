"""Starter plants. Every one is an ordinary flowsheet that users can edit node by node."""
from __future__ import annotations
from typing import Any

MILL = ["reheat_furnace", "descaler", "roughing_mill", "crop_shear", "intermediate_mill", "finishing_mill", "qst_box", "cooling_bed", "cold_shear", "bundling", "dispatch"]
SHORT = {"reheat_furnace": "RHF", "induction_heater": "IH", "descaler": "DSC", "roughing_mill": "RM", "crop_shear": "CS1", "intermediate_mill": "IM",
         "interstand_cooling": "ISC", "finishing_mill": "FM", "qst_box": "QST", "cooling_bed": "BED", "cold_shear": "CSH", "bundling": "BND", "dispatch": "DSP",
         "billet_yard": "YARD", "hot_transfer": "HOT", "caster": "CCM", "ladle_furnace": "LF", "bof": "BOF", "eaf": "EAF", "induction_furnace": "IF",
         "blast_furnace": "BF", "sinter_plant": "SP", "pellet_plant": "PP", "coke_ovens": "CO", "coal_dri": "DRI", "gas_dri": "DRI", "ore_yard": "ORE",
         "coal_yard": "COAL", "scrap_yard": "SCRAP", "billet_purchase": "BUY", "oxygen_plant": "O2", "power_plant": "CPP", "water_plant": "WTP"}


def chain(types, suffix="", over=None):
    over = over or {}
    nodes = [{"id": SHORT[t] + suffix, "type": t, "params": over.get(t, {})} for t in types]
    return nodes, [{"source": a["id"], "target": b["id"], "share": 1.0} for a, b in zip(nodes, nodes[1:])]


def E(*pairs):
    return [{"source": a, "target": b, "share": s} for a, b, s in pairs]


def N(t, **p):
    return {"id": SHORT[t], "type": t, "params": p}


def _bf():
    m, e = chain(MILL, over={"reheat_furnace": {"fuel": "mixed_gas", "site_gas": 1, "length_m": 14, "air_preheat_C": 450}})
    nodes = [N("ore_yard"), N("coal_yard"), N("scrap_yard", capacity=4e5), N("sinter_plant", capacity=9e5), N("pellet_plant", capacity=3e5), N("coke_ovens", capacity=4e5),
             N("blast_furnace", capacity=6.5e5, volume_m3=850), N("bof", capacity=7e5, heat_t=70), N("ladle_furnace", capacity=7.5e5), N("caster", capacity=7e5, strands=6),
             N("hot_transfer"), N("billet_yard"), N("oxygen_plant"), N("power_plant", capacity_MW=18), N("water_plant")] + m
    edges = E(("ORE", "SP", 1), ("COAL", "CO", 1), ("CO", "SP", 1), ("CO", "BF", 1), ("SP", "BF", 1), ("PP", "BF", 1), ("BF", "BOF", 1), ("SCRAP", "BOF", 1),
              ("BOF", "LF", 1), ("LF", "CCM", 1), ("CCM", "HOT", 1), ("CCM", "YARD", 1), ("HOT", "RHF", .75), ("YARD", "RHF", .25)) + e
    return {"name": "Integrated BF-BOF with hot charging", "product": {"target_t_y": 4.5e5}, "nodes": nodes, "edges": edges}


def _if():
    types = ["induction_heater", "descaler", "roughing_mill", "crop_shear", "intermediate_mill", "finishing_mill", "qst_box", "cooling_bed", "cold_shear", "bundling", "dispatch"]
    m, e = chain(types, over={"induction_heater": {"target_C": 1080, "power_MW": 5}, "roughing_mill": {"roll_mm": 520, "motor_kW": 350}, "intermediate_mill": {"roll_mm": 400, "motor_kW": 450},
                              "finishing_mill": {"diameter_mm": 12, "speed_m_s": 13, "roll_mm": 320, "motor_kW": 600, "gap_s": 5}, "qst_box": {"active": 4, "bore_mm": 32}, "cooling_bed": {"length_m": 60, "width_m": 9, "pitch_mm": 80}})
    nodes = [N("scrap_yard", capacity=3e5), N("coal_dri", capacity=2.2e5), N("induction_furnace", capacity=3e5), N("ladle_furnace", capacity=3.2e5), N("caster", capacity=3e5, strands=3, exit_C=1040, cast_speed=3.6),
             N("hot_transfer", time_s=60, cover=.5), N("water_plant", capacity_m3_h=1200)] + m
    edges = E(("SCRAP", "IF", 1), ("DRI", "IF", 1), ("IF", "LF", 1), ("LF", "CCM", 1), ("CCM", "HOT", 1), ("HOT", "IH", 1)) + e
    return {"name": "Coal DRI - induction furnace, direct rolling", "product": {"target_t_y": 2.2e5, "side_mm": 130, "height_mm": 130, "length_m": 6}, "nodes": nodes, "edges": edges}


def _eaf():
    m, e = chain(MILL, over={"finishing_mill": {"diameter_mm": 12, "strands": 2, "speed_m_s": 13.5, "motor_kW": 1000}, "qst_box": {"bore_mm": 32, "active": 4, "pump_m3_h": 1800}, "cooling_bed": {"length_m": 96, "width_m": 12}})
    nodes = [N("scrap_yard", capacity=7e5), N("gas_dri", capacity=5e5), N("eaf", capacity=7e5), N("ladle_furnace", capacity=7.5e5), N("caster", capacity=7e5, strands=5), N("hot_transfer", time_s=240),
             N("oxygen_plant", capacity_kNm3_h=8), N("water_plant")] + m
    edges = E(("SCRAP", "EAF", 1), ("DRI", "EAF", 1), ("EAF", "LF", 1), ("LF", "CCM", 1), ("CCM", "HOT", 1), ("HOT", "RHF", 1)) + e
    return {"name": "Gas DRI - EAF, two-strand slit rolling", "product": {"target_t_y": 4.5e5}, "nodes": nodes, "edges": edges}


def _reroll():
    m, e = chain(MILL, over={"reheat_furnace": {"fuel": "producer_gas", "length_m": 15, "pitch_mm": 150, "T_preheat": 950, "air_preheat_C": 300, "width_m": 6.6, "offgas_C": 720}, "roughing_mill": {"roll_mm": 450, "motor_kW": 250, "stands": 6},
                             "intermediate_mill": {"roll_mm": 360, "motor_kW": 300, "stands": 6}, "finishing_mill": {"roll_mm": 300, "motor_kW": 400, "stands": 4, "diameter_mm": 12, "speed_m_s": 11, "gap_s": 5},
                             "qst_box": {"banks": 5, "active": 4, "bore_mm": 32, "pump_m3_h": 700}, "cooling_bed": {"length_m": 48, "width_m": 8, "pitch_mm": 75}})
    nodes = [N("billet_purchase", capacity=2.5e5), N("billet_yard", hours=72), N("water_plant", capacity_m3_h=900)] + m
    return {"name": "Stand-alone re-rolling mill, cold charge", "product": {"target_t_y": 1.5e5, "side_mm": 110, "height_mm": 110, "length_m": 6}, "nodes": nodes, "edges": E(("BUY", "YARD", 1), ("YARD", "RHF", 1)) + e}


def _two():
    a, ea = chain(MILL, "-A", {"finishing_mill": {"diameter_mm": 10, "strands": 3, "speed_m_s": 13, "motor_kW": 1100, "roll_mm": 330}, "qst_box": {"bore_mm": 28, "active": 4, "pump_m3_h": 2200}, "cooling_bed": {"length_m": 120, "width_m": 12.5, "pitch_mm": 80}, "reheat_furnace": {"length_m": 18}})
    b, eb = chain(MILL, "-B", {"finishing_mill": {"diameter_mm": 32, "speed_m_s": 5.2, "stands": 2, "motor_kW": 900}, "qst_box": {"bore_mm": 62, "active": 8, "banks": 10, "cv": 40, "pump_m3_h": 1800, "aim_C": 610}, "cooling_bed": {"length_m": 84, "width_m": 14, "pitch_mm": 110}, "reheat_furnace": {"length_m": 20}})
    nodes = [N("scrap_yard", capacity=1.2e6), N("gas_dri", capacity=9e5), N("eaf", capacity=1.25e6, heat_t=150), N("ladle_furnace", capacity=1.3e6), N("caster", capacity=1.25e6, strands=8), N("hot_transfer", time_s=300), N("billet_yard"),
             N("oxygen_plant"), N("water_plant", capacity_m3_h=6000)] + a + b
    edges = E(("SCRAP", "EAF", 1), ("DRI", "EAF", 1), ("EAF", "LF", 1), ("LF", "CCM", 1), ("CCM", "HOT", 1), ("CCM", "YARD", 1), ("HOT", "RHF-A", 1), ("YARD", "RHF-B", 1)) + ea + eb
    return {"name": "Two-line complex: 3-strand slit line and heavy bar line", "product": {"target_t_y": 9e5}, "nodes": nodes, "edges": edges}


def presets() -> dict[str, Any]:
    out = {"integrated": _bf(), "mini_if": _if(), "dri_eaf": _eaf(), "reroller": _reroll(), "two_line": _two()}
    for v in out.values():
        v.update(schema_version=1, chemistry={}, factors={})
    return out
