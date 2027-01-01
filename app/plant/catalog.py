"""Unit-operation catalogue. Add an entry here (and a handler for mill equipment) to extend the twin."""
from __future__ import annotations
from typing import Any


def P(label, unit, default, lo, hi, kind="num", options=None, note=""):
    d = {"label": label, "unit": unit, "default": default, "min": lo, "max": hi, "kind": kind}
    if options:
        d["options"] = options
    if note:
        d["note"] = note
    return d


# material: Fe wt frac, C wt frac, LHV GJ/t, demonstration price per t
MATERIALS: dict[str, dict[str, Any]] = {
    "ore_fines": dict(Fe=.62, C=0, price=4200), "pellet_feed": dict(Fe=.645, C=0, price=5200), "lump_ore": dict(Fe=.64, C=0, price=6500),
    "sinter": dict(Fe=.56, C=0, price=7000), "pellet": dict(Fe=.65, C=0, price=9500), "flux": dict(Fe=0, C=.12, price=1400),
    "lime": dict(Fe=0, C=0, price=7500), "coking_coal": dict(Fe=0, C=.76, price=19000), "coke": dict(Fe=0, C=.87, price=32000),
    "pci_coal": dict(Fe=0, C=.78, price=13500), "dri_coal": dict(Fe=0, C=.48, price=7500), "hot_metal": dict(Fe=.945, C=.045, price=34000),
    "dri": dict(Fe=.90, C=.010, price=26000), "scrap": dict(Fe=.98, C=.002, price=35000), "carbon": dict(Fe=0, C=.90, price=30000),
    "electrode": dict(Fe=0, C=.99, price=260000), "ferroalloy": dict(Fe=.18, C=.015, price=95000), "liquid_steel": dict(Fe=.985, C=.0018, price=40000),
    "refined_steel": dict(Fe=.985, C=.0020, price=42000), "billet": dict(Fe=.985, C=.0020, price=44000), "bar": dict(Fe=.985, C=.0020, price=52000),
    "gas_reductant": dict(Fe=0, C=.75, price=42000),
}

CAP = lambda v: P("Capacity", "t/y", v, 1000, 2e7)


def up(label, stage, makes, slots, cap, kwh, fuel=0.0, water=0.0, extra=None, note=""):
    p = {"capacity": CAP(cap), "kWh_t": P("Electricity", "kWh/t", kwh, 0, 1500), "fuel_GJ_t": P("Purchased fuel", "GJ/t", fuel, 0, 30),
         "water_m3_t": P("Water make-up", "m³/t", water, 0, 20), "metal_loss_pct": P("Extra metallic loss", "%", 0, 0, 10)}
    for k, v in slots.items():
        p["in_" + k] = P(k.replace("_", " ").capitalize() + " rate", "t/t", v, 0, 5)
    p.update(extra or {})
    return dict(label=label, stage=stage, kind="process", makes=makes, slots=list(slots), params=p, note=note)


UNITS: dict[str, dict[str, Any]] = {
    "ore_yard": dict(label="Ore yard", stage="raw", kind="source", makes="ore_fines", slots=[], params={"capacity": CAP(5e6), "kWh_t": P("Electricity", "kWh/t", 2, 0, 50), "fuel_GJ_t": P("Purchased fuel", "GJ/t", 0, 0, 5), "water_m3_t": P("Water make-up", "m³/t", 0.05, 0, 5)}),
    "coal_yard": dict(label="Coking coal yard", stage="raw", kind="source", makes="coking_coal", slots=[], params={"capacity": CAP(3e6), "kWh_t": P("Electricity", "kWh/t", 2, 0, 50), "fuel_GJ_t": P("Purchased fuel", "GJ/t", 0, 0, 5), "water_m3_t": P("Water make-up", "m³/t", 0.02, 0, 5)}),
    "scrap_yard": dict(label="Scrap yard", stage="raw", kind="source", makes="scrap", slots=[], params={"capacity": CAP(1e6), "kWh_t": P("Electricity", "kWh/t", 5, 0, 100), "fuel_GJ_t": P("Purchased fuel", "GJ/t", 0.03, 0, 5), "water_m3_t": P("Water make-up", "m³/t", 0, 0, 5)}),
    "billet_purchase": dict(label="Purchased billets", stage="raw", kind="source", makes="billet", slots=[], params={"capacity": CAP(1e6), "kWh_t": P("Electricity", "kWh/t", 1, 0, 50), "fuel_GJ_t": P("Purchased fuel", "GJ/t", 0, 0, 5), "water_m3_t": P("Water make-up", "m³/t", 0, 0, 5), "billet_C": P("Receipt temperature", "°C", 30, 0, 1200)}),
    "sinter_plant": up("Sinter plant", "iron", "sinter", {"ore_fines": .905, "flux": .13, "coke": .055}, 1.8e6, 42, .08, .2),
    "pellet_plant": up("Pellet plant", "iron", "pellet", {"pellet_feed": 1.012, "flux": .02}, 8e5, 45, .75, .25),
    "coke_ovens": up("Coke ovens", "iron", "coke", {"coking_coal": 1.34}, 8e5, 38, 0, .8),
    "blast_furnace": up("Blast furnace", "iron", "hot_metal", {"sinter": 1.15, "pellet": .32, "lump_ore": .16, "coke": .39, "pci_coal": .14}, 1.1e6, 95, 0, 1.0,
                        {"volume_m3": P("Working volume", "m³", 1350, 150, 6000)}),
    "coal_dri": up("Coal DRI kiln", "iron", "dri", {"lump_ore": 1.45, "dri_coal": .98}, 3.5e5, 85, 0, .9, {"kilns": P("Kilns", "", 2, 1, 20)}),
    "gas_dri": up("Gas DRI shaft", "iron", "dri", {"pellet": 1.42, "gas_reductant": .20}, 8e5, 115, 0, 1.2),
    "bof": up("BOF converter", "steel", "liquid_steel", {"hot_metal": .935, "scrap": .135, "lime": .05}, 1.2e6, 32, 0, .5,
              {"heat_t": P("Heat size", "t", 120, 20, 400), "tap_min": P("Tap to tap", "min", 42, 20, 120)}),
    "eaf": up("Electric arc furnace", "steel", "liquid_steel", {"dri": .56, "scrap": .56, "carbon": .014, "electrode": .0018, "lime": .04}, 8e5, 515, .15, .6,
              {"heat_t": P("Heat size", "t", 90, 10, 350), "tap_min": P("Tap to tap", "min", 55, 30, 180)}),
    "induction_furnace": up("Induction furnace", "steel", "liquid_steel", {"dri": .60, "scrap": .52, "carbon": .002}, 3.5e5, 640, 0, .3,
                            {"heat_t": P("Heat size", "t", 25, 2, 60), "tap_min": P("Tap to tap", "min", 110, 50, 240)}),
    "ladle_furnace": up("Ladle furnace", "steel", "refined_steel", {"liquid_steel": 1.004, "ferroalloy": .013, "lime": .006, "electrode": .0003}, 1.3e6, 42, 0, .1,
                        {"treat_min": P("Treatment", "min", 35, 10, 120)}),
    "caster": up("Billet caster", "steel", "billet", {"refined_steel": 1.022}, 1.2e6, 14, .03, .35,
                 {"strands": P("Strands", "", 6, 1, 10), "cast_speed": P("Casting speed", "m/min", 3.0, .8, 7), "exit_C": P("Billet exit temperature", "°C", 960, 600, 1200),
                  "mould_kf": P("Solidification constant", "mm/√min", 28, 22, 33), "metallurgical_length_m": P("Support plus runout length", "m", 26, 8, 45)},
                 note="Billet size comes from the product settings"),
    "oxygen_plant": dict(label="Oxygen plant", stage="utility", kind="utility", makes="oxygen", slots=[], params={"capacity_kNm3_h": P("Capacity", "kNm³/h", 15, .5, 200), "kWh_kNm3": P("Specific power", "kWh/kNm³", 480, 300, 900)}),
    "power_plant": dict(label="Captive power", stage="utility", kind="utility", makes="power", slots=[], params={"capacity_MW": P("Net capacity", "MW", 30, 0, 800), "co2_kg_kWh": P("Emission factor", "kg CO₂/kWh", .0, 0, 1.5, note="0 when fired with site gases already counted")}),
    "water_plant": dict(label="Water treatment", stage="utility", kind="utility", makes="water", slots=[], params={"capacity_m3_h": P("Circulation", "m³/h", 2500, 50, 60000), "makeup_pct": P("Make-up", "%", 3, 0, 20)}),
    # ---- mill equipment: physics handlers ---------------------------------
    "billet_yard": dict(label="Billet yard", stage="charge", kind="mill", mix=True, params={"hours": P("Holding time", "h", 24, 0, 500), "ambient_C": P("Ambient", "°C", 30, -10, 50), "capacity_t": P("Yard capacity", "t", 20000, 100, 1e6)}),
    "hot_transfer": dict(label="Hot transfer", stage="charge", kind="mill", mix=True, params={"time_s": P("Transfer time", "s", 180, 0, 7200), "cover": P("Insulated cover effect", "0-1", .3, 0, .95), "ambient_C": P("Ambient", "°C", 32, -10, 50)}),
    "reheat_furnace": dict(label="Reheating furnace", stage="heat", kind="mill", mix=True, params={
        "length_m": P("Effective length", "m", 15, 4, 45), "pitch_mm": P("Billet pitch", "mm", 200, 85, 400), "width_m": P("Inside width", "m", 12.6, 2, 20), "height_m": P("Inside height", "m", 2.6, 1, 5),
        "T_preheat": P("Preheat zone", "°C", 980, 600, 1250), "T_heating": P("Heating zone", "°C", 1200, 900, 1350), "T_soak": P("Soak zone", "°C", 1130, 900, 1320),
        "f_preheat": P("Preheat share", "0-1", .35, .1, .6), "f_heating": P("Heating share", "0-1", .38, .1, .6),
        "bottom_factor": P("Bottom heating factor", "0-1", .8, .1, 1), "emissivity": P("Effective emissivity", "0-1", .72, .2, .95),
        "fuel": P("Fuel", "", "natural_gas", 0, 0, "choice", ["natural_gas", "coke_oven_gas", "mixed_gas", "blast_furnace_gas", "producer_gas", "furnace_oil"]),
        "site_gas": P("Fuel carbon already counted upstream", "", 0, 0, 1, "flag"),
        "excess_air_pct": P("Excess air", "%", 10, 0, 80), "air_preheat_C": P("Air preheat", "°C", 400, 25, 700), "offgas_C": P("Flue gas leaving load", "°C", 780, 300, 1200), "skid_loss_kW_m2": P("Skid cooling loss", "kW/m²", 10, 0, 60)}),
    "induction_heater": dict(label="Induction heater", stage="heat", kind="mill", params={"target_C": P("Target mean", "°C", 1080, 800, 1250), "power_MW": P("Installed power", "MW", 6, .2, 60), "efficiency": P("Meter to steel", "0-1", .72, .3, .95), "freq_Hz": P("Frequency", "Hz", 250, 50, 3000)}),
    "descaler": dict(label="Descaler", stage="heat", kind="mill", params={"pressure_bar": P("Water pressure", "bar", 180, 50, 400), "flow_m3_h": P("Flow", "m³/h", 60, 5, 400), "contact_s": P("Jet contact", "s", .15, .01, 2), "removal": P("Scale removal", "0-1", .92, 0, 1)}),
    "roughing_mill": dict(label="Roughing mill", stage="roll", kind="mill", params={"stands": P("Stands", "", 6, 1, 12, "int"), "roll_mm": P("Roll diameter", "mm", 600, 250, 900), "friction": P("Friction", "", .45, .15, .8), "pitch_m": P("Stand spacing", "m", 3.2, 1, 8), "motor_kW": P("Motor per stand", "kW", 500, 50, 5000), "force_MN": P("Stand load limit", "MN", 3.0, .2, 20), "trim_mm": P("Gap trim", "mm", 0, -6, 6)}),
    "intermediate_mill": dict(label="Intermediate mill", stage="roll", kind="mill", params={"stands": P("Stands", "", 6, 1, 12, "int"), "roll_mm": P("Roll diameter", "mm", 450, 200, 700), "friction": P("Friction", "", .38, .15, .8), "pitch_m": P("Stand spacing", "m", 2.8, 1, 8), "motor_kW": P("Motor per stand", "kW", 600, 50, 5000), "force_MN": P("Stand load limit", "MN", 1.6, .1, 15), "trim_mm": P("Gap trim", "mm", 0, -3, 3)}),
    "finishing_mill": dict(label="Finishing mill", stage="roll", kind="mill", params={"stands": P("Stands", "", 6, 2, 14, "int"), "roll_mm": P("Roll diameter", "mm", 350, 140, 500), "friction": P("Friction", "", .34, .12, .8), "pitch_m": P("Stand spacing", "m", 2.5, .6, 8), "motor_kW": P("Motor per stand", "kW", 900, 50, 8000), "force_MN": P("Stand load limit", "MN", 0.9, .05, 10), "trim_mm": P("Gap trim", "mm", 0, -1.5, 1.5),
        "diameter_mm": P("Bar diameter", "mm", 16, 6, 50), "strands": P("Slit strands", "", 1, 1, 5, "int"), "speed_m_s": P("Finishing speed", "m/s", 14, 1, 45), "gap_s": P("Billet gap", "s", 6, 0, 120)}),
    "crop_shear": dict(label="Crop shear", stage="roll", kind="mill", params={"head_mm": P("Head crop", "mm", 250, 0, 2000), "tail_mm": P("Tail crop", "mm", 200, 0, 2000)}),
    "interstand_cooling": dict(label="Interstand cooling", stage="roll", kind="mill", params={"length_m": P("Wet length", "m", 3, .2, 20), "h_W": P("Heat transfer", "W/m²K", 9000, 500, 40000), "water_C": P("Water", "°C", 30, 2, 60), "flow_m3_h": P("Flow", "m³/h", 60, 0, 1000), "equalise_m": P("Equalising length", "m", 12, 0, 60)}),
    "qst_box": dict(label="Water quench box", stage="cool", kind="mill", params={"distance_m": P("Last stand to box", "m", 2.5, .3, 60), "banks": P("Installed banks", "", 10, 1, 20, "int"), "active": P("Active banks, manual recipe", "", 5, 0, 20, "int"), "bank_m": P("Bank wet length", "m", 2.0, .2, 8), "dry_m": P("Dry gap", "m", .25, 0, 3),
        "opening_pct": P("Valve opening, manual recipe", "%", 60, 5, 100), "pump_bar": P("Pump shut-off head", "bar", 14, 2, 40), "pump_m3_h": P("Pump rated flow", "m³/h", 1500, 50, 10000), "cv": P("Bank flow factor", "m³/h/√bar", 26, 2, 200), "bore_mm": P("Cooling pipe bore", "mm", 40, 10, 120), "water_C": P("Water", "°C", 30, 2, 60),
        "h_ref": P("Reference heat transfer", "W/m²K", 27000, 3000, 80000), "effect": P("Spray effectiveness", "0-1.3", 1.0, .2, 1.3),
        "auto": P("Auto recipe to aim", "", 1, 0, 1, "flag"), "aim_C": P("Aim recovery", "°C", 600, 350, 850)}),
    "cooling_bed": dict(label="Cooling bed", stage="cool", kind="mill", params={"length_m": P("Bed length", "m", 84, 6, 160), "width_m": P("Bed width", "m", 11, 2, 30), "pitch_mm": P("Notch pitch", "mm", 90, 30, 200), "h_conv": P("Convection", "W/m²K", 14, 4, 80), "shield": P("Radiation exposure", "0-1", .75, .2, 1), "ambient_C": P("Ambient", "°C", 35, -10, 50)}),
    "cold_shear": dict(label="Cold shear", stage="finish", kind="mill", params={"cut_m": P("Cut length", "m", 12, 1, 30), "kerf_mm": P("Kerf", "mm", 4, 0, 50), "trim_mm": P("End trim per bed length", "mm", 300, 0, 3000), "blade_mm": P("Blade width", "mm", 900, 100, 2000), "strokes_min": P("Strokes", "/min", 12, 1, 60)}),
    "bundling": dict(label="Inspection and bundling", stage="finish", kind="mill", params={"bundle_t": P("Bundle mass", "t", 2, .1, 10), "cobble_pct": P("Cobble loss", "%", .4, 0, 10), "reject_pct": P("Quality reject", "%", .5, 0, 20), "sample_kg": P("Samples per billet", "kg", .4, 0, 50)}),
    "dispatch": dict(label="Dispatch yard", stage="finish", kind="mill", mix=True, params={"stock_t": P("Finished stock", "t", 8000, 0, 1e6)}),
}

PRODUCT = {
    "side_mm": P("Billet side", "mm", 150, 80, 220), "height_mm": P("Billet height", "mm", 150, 80, 220), "length_m": P("Billet length", "m", 12, 2, 16),
    "target_t_y": P("Target bar output", "t/y", 5e5, 1000, 1e7), "hours_y": P("Scheduled hours", "h/y", 7200, 500, 8760), "availability_pct": P("Mill availability", "%", 88, 20, 100),
    "aux_kWh_t": P("Mill auxiliaries", "kWh/t", 14, 0, 200), "drive_eff": P("Motor, drive and gear efficiency", "0-1", .88, .4, .99),
    "standard": P("Order label", "", "Fe 500D demonstration label", 0, 0, "text"),
}
FACTORS = {
    "grid_kg_kWh": P("Grid emission factor", "kg CO₂/kWh", .71, 0, 2), "price_power": P("Electricity price", "₹/kWh", 7.5, 0, 50),
    "price_fuel": P("Fuel price", "₹/GJ", 1100, 0, 10000), "price_water": P("Make-up water", "₹/m³", 45, 0, 1000), "price_rolls": P("Rolls, guides, consumables", "₹/t", 320, 0, 5000),
    "price_labour": P("Labour and overhead", "₹/t", 750, 0, 20000), "price_scrap": P("Return scrap credit", "₹/t", 32000, 0, 100000), "price_billet": P("Billet transfer value", "₹/t", 44000, 0, 200000),
}
MODEL = {
    "spread_set": P("Spread coefficients", "", "pass_specific", 0, 0, "choice", ["pass_specific", "common_083", "release_1_0"], note="pass_specific: round to oval 0.97, square to oval 0.92, oval to round 0.83. common_083: 0.83 for both. release_1_0: the set used in version 1.0.0"),
    "spread_factor": P("Spread correction from pass samples", "", 1.0, .5, 1.6),
    "flow_stress": P("Flow-stress law", "", "shida", 0, 0, "choice", ["shida", "misaka"], note="misaka takes absolute temperature and includes Mn, V, Mo and Ni"),
    "flow_factor": P("Flow-stress correction from stand loads", "", 1.0, .4, 2.5),
    "scale_law": P("Scale growth law", "", "furnace_1_0", 0, 0, "choice", ["furnace_1_0", "laboratory_2012"], note="laboratory_2012: isothermal tests at 6 % oxygen in nitrogen, 1000 to 1200 °C"),
    "scale_factor": P("Scale correction from weighed billets", "", 1.0, .2, 5),
    "rim_hardness_factor": P("Rim hardness correction", "", 1.0, .5, 1.3),
    "uts_factor": P("Tensile strength correction", "", 1.0, .6, 1.3),
}
MODEL["spread_set"]["names"] = {"pass_specific": "By pass type, 0.97 / 0.92 / 0.83", "common_083": "One value, 0.83", "release_1_0": "As in version 1.0.0"}
MODEL["flow_stress"]["names"] = {"shida": "Shida", "misaka": "Misaka with alloy factor"}
MODEL["scale_law"]["names"] = {"furnace_1_0": "Furnace gas, as in version 1.0.0", "laboratory_2012": "Laboratory, 6 % oxygen"}
STAGES = ["raw", "iron", "steel", "charge", "heat", "roll", "cool", "finish", "utility"]


def catalog() -> dict[str, Any]:
    return {"units": {k: {**v, "physics": v["kind"] == "mill"} for k, v in UNITS.items()}, "product": PRODUCT, "factors": FACTORS, "model": MODEL,
            "materials": MATERIALS, "stages": STAGES,
            "notice": "Defaults are demonstration values for a generic mill, not equipment data for any plant."}


def params(spec: dict, given: dict, where: str) -> dict[str, Any]:
    """Merge defaults, reject unknown names and out-of-range values."""
    out = {k: v["default"] for k, v in spec.items()}
    for k, v in (given or {}).items():
        if k not in spec:
            raise ValueError(f"{where}: unknown parameter '{k}'")
        s = spec[k]
        if s["kind"] == "choice":
            if v not in s["options"]:
                raise ValueError(f"{where}.{k}: choose one of {', '.join(s['options'])}")
        elif s["kind"] == "text":
            v = str(v)[:80]
        else:
            if isinstance(v, str):
                raise ValueError(f"{where}.{k}: a number is required")
            v = float(v)
            if not s["min"] <= v <= s["max"]:
                raise ValueError(f"{where}.{k}: {v:g} is outside {s['min']:g}-{s['max']:g} {s['unit']}".rstrip())
            if s["kind"] in ("int", "flag"):
                v = int(round(v))
        out[k] = v
    return out
