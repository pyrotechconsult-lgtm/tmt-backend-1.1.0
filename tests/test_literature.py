"""Release 1.1.0: corrected coefficients, selectable laws, literature check and published plant cases."""
import copy, math
import numpy as np
import pytest
from fastapi.testclient import TestClient
from app.benchmark import CASES, benchmark, validation
from app.engine import steel as S
from app.engine.furnace import SCALE, lab_weight_kp, reheat, scale_kp
from app.engine.passes import SPREAD_SETS, design, gamma
from app.main import app
from app.plant.flowsheet import PlantError, solve
from app.plant.presets import presets
from app.references import BY_ID, REFS

c = TestClient(app)


def plant(k="integrated", **model):
    p = copy.deepcopy(presets()[k])
    p["model"] = model
    return p


def test_spread_coefficients_by_pass():
    assert gamma("round", "oval") == 0.97 and gamma("oval", "round") == 0.83 and gamma("box", "oval") == 0.92
    assert gamma("round", "oval", "common_083") == gamma("oval", "round", "common_083") == 0.83
    assert gamma("round", "oval", "release_1_0") == 0.83 and gamma("oval", "round", "release_1_0") == 0.97
    assert gamma("oval", "round", factor=1.1) == pytest.approx(0.913)
    assert len(SPREAD_SETS) == 3


# finishing temperature, recovery, kWh/t, yield of release 1.0.0
V10 = {"integrated": (1071.6, 597.7, 74.0, 96.50), "mini_if": (1022.7, 596.3, 114.4, 97.12), "dri_eaf": (1068.0, 598.2, 69.6, 97.22), "reroller": (1034.3, 598.3, 89.9, 96.25)}


@pytest.mark.parametrize("k", V10)
def test_release_1_0_results_can_be_repeated(k):
    r = solve(plant(k, spread_set="release_1_0"))
    ln, m = r["lines"][0], r["plant"]["mill"]
    assert (ln["finish_C"], ln["qst"]["recovery_C"], m["kWh_t"], m["yield_pct"]) == pytest.approx(V10[k], abs=.06)


@pytest.mark.parametrize("k", list(presets()))
def test_corrected_set_keeps_every_starter_plant_runnable(k):
    r = solve(plant(k))
    assert r["status"] == "ok"
    for ln in r["lines"]:
        assert abs(ln["mass_deviation_pct"]) < .5
        assert abs(ln["mass"]["residual_kg"]) < 1e-6 and abs(ln["heat_residual_kJ_kg"]) < .5
        assert not any(p["limits"] for p in ln["passes"])


def test_design_cache_separates_coefficient_sets():
    a = (150., 150., 16., 6, 1, (600.,) * 6 + (450.,) * 6 + (350.,) * 6)
    x, y = design(*a), design(*a, "release_1_0")
    assert max(abs(i["H"] - j["H"]) for i, j in zip(x, y)) > .3


def test_laboratory_scale_law_returns_the_measured_values():
    for C, k in ((.18, (4.2e-8, 2.38e-7, 8.87e-7)), (.32, (5.1e-8, 3.75e-7, 1.12e-6))):
        for T, v in zip((1000, 1100, 1200), k):
            assert float(lab_weight_kp(T, C)) == pytest.approx(v, rel=1e-9)
    t = 3600.0                                       # oxygen uptake over one hour must agree by both routes
    x_cm = 100 * math.sqrt(2 * float(scale_kp(1100, 6, "laboratory_2012", .18)) * t)
    assert x_cm * SCALE["rho"] / 1000 * SCALE["O"] == pytest.approx(math.sqrt(float(lab_weight_kp(1100, .18)) * t), rel=1e-9)
    assert float(lab_weight_kp(1100, .05)) == float(lab_weight_kp(1100, .18))      # held outside the tested carbon range


def test_scale_options_reach_the_furnace_and_the_cache():
    loss = lambda **m: next(k["value"] for k in solve(plant("reroller", **m))["nodes"]["RHF"]["kpi"] if k["key"] == "scale")
    a, b, d = loss(), loss(scale_law="laboratory_2012"), loss(scale_factor=4)
    assert b < a < d and d == pytest.approx(2 * a, rel=.05)                       # thickness follows the square root


def test_misaka_uses_kelvin_and_sits_near_shida():
    ch = {"C": .2, "Mn": .8}
    m, s = S.misaka(1000, .3, 50, ch), S.shida(1000, .3, 50, .2)
    f = .916 + .18 * .8
    hand = 9.80665 * f * math.exp(.126 - .35 + .594 * .04 + (2851 + 593.6 - 44.8) / 1273.15) * .3**.21 * 50**.13
    assert m == pytest.approx(hand, rel=1e-9) and .8 < m / s < 1.4
    assert S.misaka(900, .3, 50, ch) > m > S.misaka(1100, .3, 50, ch)


def test_flow_stress_options_move_power():
    kw = lambda **m: solve(plant(**m))["plant"]["mill"]["kWh_t"]
    a, b, d = kw(), kw(flow_stress="misaka"), kw(flow_factor=1.2)
    assert b > a and d > a


def test_strength_corrections():
    p = lambda **m: solve(plant(**m))["lines"][0]["props"]
    a, b, d = p(), p(uts_factor=.9), p(rim_hardness_factor=.7)
    assert b["UTS_MPa"] == pytest.approx(.9 * a["UTS_MPa"], rel=1e-9) and b["YS_MPa"] == a["YS_MPa"]
    assert d["YS_MPa"] < a["YS_MPa"]


@pytest.mark.parametrize("m", [{"spread_set": "other"}, {"flow_factor": 9}, {"nothing": 1}, {"uts_factor": "high"}])
def test_bad_model_options_are_refused(m):
    assert c.post("/api/v1/plant/solve", json=plant(**m)).status_code == 422


def test_fayalite_warning_follows_temperature_and_silicon():
    hit = lambda p: any("fayalite" in w["message"] for w in solve(p)["warnings"])
    p = plant("reroller")
    assert hit(p)
    low = copy.deepcopy(p); low["chemistry"] = {"Si": .08}
    assert not hit(low)
    cool = copy.deepcopy(p)
    next(n for n in cool["nodes"] if n["id"] == "RHF")["params"]["T_heating"] = 1160
    assert not hit(cool)


def test_slit_speed_warning():
    p = plant("dri_eaf")
    next(n for n in p["nodes"] if n["id"] == "FM")["params"]["speed_m_s"] = 21
    assert any("slit rolling" in w["message"] for w in solve(p)["warnings"])


@pytest.mark.parametrize("k", list(presets()))
def test_benchmark_rows_are_sourced_and_honest(k):
    b = benchmark(plant(k))
    assert b["inside"] + b["outside"] + b["not_compared"] == len(b["rows"]) and b["quality_release"] is False
    for r in b["rows"]:
        assert r["source"] is None or r["source"] in BY_ID
        if r["source"] is None:
            assert r["basis"].startswith("typical")
        if r["result"] != "not compared":
            ok = (r["low"] is None or r["value"] >= r["low"]) and (r["high"] is None or r["value"] <= r["high"])
            assert (r["result"] == "inside") == ok
    assert b["outside"] > 0                            # demonstration plants are not tuned to pass


def test_published_bars_blind():
    v = validation()
    s = {z["key"]: z for z in v["stats"]}
    assert s["depth"]["rms"] < .15 and abs(s["depth"]["worst"]) < .20
    assert s["Te"]["rms"] < 35 and s["YS"]["rms"] < 30
    assert s["UTS"]["bias"] > 60 and s["rim"]["bias"] > 60        # known misses stay visible
    assert v["uts_factor"]["applied"] is False and max(map(abs, v["uts_factor"]["left_out_errors_MPa"])) < 45
    for z in v["cases"]:
        if z["diameter_mm"] == 20:
            assert z["quoted_h"]["depth"] < z["reported"]["depth"] / 3
    assert len(CASES) == 4


def test_reference_list():
    r = c.get("/api/v1/references").json()
    assert len(r["items"]) == len(REFS) == len({x["id"] for x in REFS}) >= 35
    for x in REFS:
        assert x["how"] in r["how"] and x["url"].startswith("https://") and x["used_for"]
        assert x["doi"] is None or x["doi"].startswith("10.")


def test_literature_endpoints():
    assert c.post("/api/v1/plant/benchmark", json=plant()).status_code == 200
    v = c.get("/api/v1/validation").json()
    assert v["source"]["doi"] == "10.3390/met11020246" and len(v["cases"]) == 4
    assert c.get("/healthz").json()["version"] == "1.1.0"
