"""Flowsheet editing, validation and supply-chain balance."""
import copy
import pytest
from app import quality
from app.plant.catalog import UNITS
from app.plant.flowsheet import PlantError, prepare, solve
from app.plant.mill import HANDLERS
from app.plant.presets import presets

P = presets()


def edit(name, fn):
    p = copy.deepcopy(P[name])
    fn(p)
    return p


def test_every_mill_unit_has_a_handler():
    assert {k for k, u in UNITS.items() if u["kind"] == "mill"} == set(HANDLERS)


def test_remove_and_insert_equipment():
    def drop(p):
        p["nodes"] = [n for n in p["nodes"] if n["id"] != "DSC"]
        p["edges"] = [e for e in p["edges"] if "DSC" not in (e["source"], e["target"])] + [{"source": "RHF", "target": "RM", "share": 1}]
    a = solve(edit("reroller", drop))
    assert a["status"] == "ok" and "DSC" not in a["nodes"]
    def add(p):
        p["nodes"].append({"id": "ISC", "type": "interstand_cooling", "params": {}})
        p["edges"] = [e for e in p["edges"] if (e["source"], e["target"]) != ("IM", "FM")] + [{"source": "IM", "target": "ISC", "share": 1}, {"source": "ISC", "target": "FM", "share": 1}]
    b = solve(edit("reroller", add))
    assert b["lines"][0]["finish_C"] < solve(P["reroller"])["lines"][0]["finish_C"]


def test_line_without_water_box_runs():
    def f(p):
        p["nodes"] = [n for n in p["nodes"] if n["id"] != "QST"]
        p["edges"] = [e for e in p["edges"] if "QST" not in (e["source"], e["target"])] + [{"source": "FM", "target": "BED", "share": 1}]
    r = solve(edit("reroller", f))
    l = r["lines"][0]
    assert l["qst"] is None and l["micro"]["average"]["martensite"] < .02


@pytest.mark.parametrize("fn,word", [
    (lambda p: p["edges"].append({"source": "RM", "target": "RHF", "share": 1}), "loop"), (lambda p: p["nodes"].append(dict(p["nodes"][0])), "Duplicate"),
    (lambda p: p["nodes"].append({"id": "Z", "type": "warp_drive", "params": {}}), "Unknown unit"), (lambda p: p["edges"].append({"source": "BUY", "target": "NOPE", "share": 1}), "missing"),
    (lambda p: p["nodes"][-1]["params"].update(stock_t=-5), "outside"), (lambda p: p["nodes"][-1]["params"].update(colour=1), "unknown parameter"),
    (lambda p: p["nodes"].append({"id": "BF", "type": "blast_furnace", "params": {}}) or p["edges"].append({"source": "BF", "target": "RHF", "share": 1}), "cannot take"),
    (lambda p: p["edges"].append({"source": "YARD", "target": "FM", "share": 1}), "one feed")])
def test_bad_flowsheets_name_the_fault(fn, word):
    with pytest.raises(PlantError) as e:
        prepare(edit("reroller", fn))
    assert word.lower() in str(e.value).lower()


def test_infeasible_equipment_blocks_downstream_only():
    r = solve(edit("reroller", lambda p: [n["params"].update(bore_mm=10) for n in p["nodes"] if n["id"] == "QST"]))
    assert r["status"] == "blocked" and "bore" in r["reason"] and r["nodes"]["BED"]["blocked"] and not r["nodes"]["FM"]["blocked"]


@pytest.mark.parametrize("name", list(P))
def test_iron_balance_and_demand(name):
    r = solve(P[name])
    for k, n in r["nodes"].items():
        b = n["balance"]
        if b and b["inputs"]:
            assert b["fe_in_t"] == pytest.approx(b["fe_product_t"] + b["fe_byproduct_t"]) and b["fe_byproduct_t"] >= 0, k
            assert b["c_released_t"] >= -1e-6
    inn = {}
    for e in r["edges"]:
        inn[e["target"]] = inn.get(e["target"], 0) + e["t_y"]
    assert inn["RHF" if "RHF" in r["nodes"] else "IH" if "IH" in r["nodes"] else "RHF-A"] > 0
    assert r["plant"]["cost_per_t"]["total"] == pytest.approx(sum(v for k, v in r["plant"]["cost_per_t"].items() if k != "total"))


def test_overload_finds_bottleneck():
    r = solve(edit("reroller", lambda p: p["product"].update(target_t_y=4e5)))
    assert r["plant"]["bottleneck_utilisation"] > 1 and r["plant"]["feasible_t_y"] < 4e5


def test_hot_charge_saves_fuel():
    hot = solve(edit("dri_eaf", lambda p: None))["plant"]["mill"]["fuel_GJ_t"]
    cold = solve(edit("dri_eaf", lambda p: [n["params"].update(exit_C=600) for n in p["nodes"] if n["id"] == "CCM"]))["plant"]["mill"]["fuel_GJ_t"]
    assert cold > hot * 1.3


def test_cold_direct_rolling_warns():
    r = solve(edit("mini_if", lambda p: [n["params"].update(power_MW=.3) for n in p["nodes"] if n["id"] == "IH"]))
    assert any("short of power" in w["message"] for w in r["warnings"])


def test_shadow_scoring_rejects_bad_rows():
    r = solve(P["reroller"])
    t = quality.shadow_template(r)
    s = quality.score(t, r)
    assert s["used"] == s["rows"] and s["plant_write"] is False
    L = t.strip().split("\n")
    bad = L[1].split(",")
    a, b, c, d = bad.copy(), bad.copy(), bad.copy(), bad.copy()
    a[14], b[15], c[17], d[14] = "nan", "F", "BAD", "abc"
    s = quality.score("\n".join([L[0]] + [",".join(z) for z in (bad, a, b, c, d)]), r)
    assert s["used"] == 1 and len(s["rejected"]) == 4


def test_rules_block_without_evidence():
    q = quality.check_rules([{"property": "YS", "min": 500.0, "max": None, "source": "user"}, {"property": "UTS", "min": None, "max": None, "source": "user"}], {"YS": 520})
    assert q["screen"] == "on hold" and q["quality_release"] is False
    q = quality.check_rules([{"property": "YS", "min": 500.0, "max": None, "source": "user"}], {"YS": 520})
    assert q["screen"].startswith("ready") and q["quality_release"] is False
