"""Section 12 regression table, conservation, MPC and residual model."""
import math, random
import numpy as np, pytest
from pydantic import ValidationError
from app import ml
from app.control import mpc
from app.process import presets, simulate, sweep
from app.radial import ModalBar, quench
from app.schema import MpcRequest, Recipe


@pytest.fixture(scope="module")
def runs():
    return {k: simulate(Recipe(**v)) for k, v in presets().items()}


@pytest.mark.parametrize("route,key,want,tol", [
    ("hot", "input_kg", 2119.50, .005), ("hot", "kg_per_m", 1.57834, 5e-6), ("hot", "rate_t_h", 79.548, 5e-4),
    ("hot", "fuel_GJ_t_good", .4763, 5e-5), ("cold", "fuel_GJ_t_good", 1.3988, 5e-5), ("direct", "fuel_GJ_t_good", 0, 1e-12),
    ("hot", "bars", 109, 0), ("hot", "good_kg", 2064.46, .005), ("hot", "cut_yield_pct", 97.403, 5e-4),
    ("hot", "box_inlet_C", 1005.92, .005), ("hot", "skin_exit_C", 235.18, .005), ("hot", "core_exit_C", 957.91, .005),
    ("hot", "Ms_C", 426.81, .005), ("hot", "ms_depth_mm", 1.093, 5e-4), ("hot", "ms_area_pct", 25.45, .005),
    ("hot", "rebound_C", 604.96, .005), ("hot", "rebound_s", 3.46, .005)])
def test_regression_table(runs, route, key, want, tol):
    assert runs[route]["summary"][key] == pytest.approx(want, abs=tol + 1e-12)


def test_wet_time_and_mpc_values(runs):
    assert runs["hot"]["quench"]["wet_s"] == pytest.approx(.85714, abs=5e-6)
    m = mpc(MpcRequest())
    assert m["trace"][-1]["rebound_C"] == pytest.approx(599.54, abs=.005)
    assert m["trace"][-1]["baseline_rebound_C"] == pytest.approx(628.56, abs=.005)
    assert m["candidates"] == 81 and m["first_move"]["target_parcel"] == 1


def test_first_move_changes_state_and_later_moves_are_recomputed():
    t = mpc(MpcRequest())["trace"]
    assert t[0]["W"] == t[0]["dW"] != 0
    assert t[1]["W"] == t[0]["W"] + t[1]["dW"]
    assert len({(r["dW"], r["dS"]) for r in t}) > 1


@pytest.mark.parametrize("kw,code", [
    (dict(header_limit=150), "header_limit"), (dict(drive_limit=.05), "drive_limit"), (dict(force_limit=.1), "force_limit"),
    (dict(route="cold", receipt_C=30, max_minutes=20), "insufficient_reheat"), (dict(box_m=.5, water=40), "no_surface_crossing"), (dict(friction=.1), "bite")])
def test_blocked_cases_hold_no_move(kw, code):
    r = mpc(MpcRequest(recipe=Recipe(**kw)))
    assert r["status"] == "blocked" and r["first_move"] is None and code in r["violations"]


def test_ml_parity_and_domain():
    a, b = simulate(Recipe()), simulate(Recipe(hybrid=True))
    assert a["summary"]["rebound_observed_C"] == a["summary"]["rebound_C"] == b["summary"]["rebound_C"]
    assert a["quench"] == b["quench"] and b["ml"]["applied_C"] != 0
    bad = simulate(Recipe(hybrid=True, water=600, header_limit=2000))
    assert not bad["ml"]["valid"] and bad["ml"]["applied_C"] == 0 and not bad["feasible"]
    c = ml.reference_model()["coef"]
    assert np.allclose(c, [4, 8, -5, 6, -4], atol=1.6)


def test_mass_and_lanes(runs):
    for r in runs.values():
        assert abs(r["summary"]["mass_residual_kg"]) < 1e-9
        for p, q in zip(r["passes"], r["passes"][1:]):
            assert p["area_out_mm2"] == pytest.approx(q["area_in_mm2"])
            assert p["area_out_mm2"] * p["speed_out_m_s"] == pytest.approx(p["area_in_mm2"] * p["speed_in_m_s"])
    s = simulate(Recipe(strands=2, diameter=12))["summary"]
    assert s["rate_t_h"] == pytest.approx(3.6 * 7850 * 2 * math.pi * .006**2 * 14)


def test_power_is_torque_times_speed(runs):
    for p in runs["hot"]["passes"]:
        assert 2 * p["torque_per_roll_kNm"] * p["rpm"] * math.pi / 30 == pytest.approx(p["power_kW"])


def test_zero_good_mass_is_unavailable():
    s = simulate(Recipe(length=1, side=80, diameter=50, cut_m=30))["summary"]
    assert s["good_kg"] == 0 and s["fuel_GJ_t_good"] is None


def test_insulated_cylinder_and_modal_energy():
    b = ModalBar(.008)
    T = np.linspace(900, 500, 36)
    out = b.propagate(T, 20, 0, [1000.0])[0]
    assert np.allclose(out, b.mean(T), atol=1e-6)
    t = np.linspace(0, .5, 4001)
    f = b.propagate(np.full(36, 1000.0), 28, 28500, t)
    flux = b.boundary(28500) * (f[:, -1] - 28)
    assert b.heat(f[0]) - b.heat(f[-1]) == pytest.approx(np.trapezoid(flux, t), rel=2e-3)


def test_lumped_capacitance_limit():
    b = ModalBar(.001, k=33)
    T = b.propagate(np.full(36, 800.0), 20, 50, [5.0])[0]
    assert b.mean(T) == pytest.approx(20 + 780 * math.exp(-2 * 50 * 5 / (7850 * 675 * .001)), rel=2e-3)


def test_radial_grid_convergence():
    v = [quench(16, 14, 1005.92, 220, 28, 12, 420, 426.8, n=n, detail=False)["rebound_C"] for n in (36, 72, 144)]
    assert abs(v[2] - v[1]) < abs(v[1] - v[0]) + 1e-6 and abs(v[2] - v[0]) < 3


def test_maximum_principle_and_water_trend():
    c = quench(16, 14, 1000, 220, 28, 12, 420, 426.8)["curve"]
    assert max(map(max, (c["skin_C"], c["core_C"], c["mean_C"]))) <= 1000 + 1e-6 and min(c["skin_C"]) >= 28
    s = [quench(16, 14, 1000, q, 28, 12, 420, 426.8, detail=False)["skin_exit_C"] for q in (150, 220, 300)]
    assert s[0] > s[1] > s[2]


def test_sweep_matches_single_runs():
    z = sweep(Recipe(), [12, 14], [200, 220])
    assert len(z) == 4 and z[3]["rebound_C"] == simulate(Recipe())["summary"]["rebound_C"]


def test_bad_recipes_rejected():
    for kw in (dict(side=0), dict(speed=float("nan")), dict(strands=0), dict(route="strip"), dict(schema_version=2), dict(friction=-1), dict(extra=1), dict(carbon=3), dict(cut_m=-1), dict(water=float("inf"))):
        with pytest.raises(ValidationError):
            Recipe(**kw)


def test_thousand_random_recipes():
    rnd = random.Random(713)
    for _ in range(1000):
        r = Recipe(route=rnd.choice(["hot", "cold", "direct"]), side=rnd.uniform(100, 200), receipt_C=rnd.uniform(20, 1200), diameter=rnd.uniform(8, 40), stands=rnd.randint(8, 24), strands=rnd.randint(1, 4),
                   speed=rnd.uniform(3, 30), water=rnd.uniform(40, 500), box_m=rnd.uniform(2, 20), friction=rnd.uniform(.2, .6), hybrid=rnd.random() < .5)
        s = simulate(r, detail=False)["summary"]
        assert all(v is None or math.isfinite(v) for v in s.values())


def test_fit_separates_heats():
    t = ml.synthetic_csv()
    f = ml.fit_csv(t)
    assert f["applied"] is False and f["train_heats"] == 24 and f["holdout_heats"] == 6 and f["hybrid"]["mae_C"] < f["physics_only"]["mae_C"]
    L = t.strip().split("\n")
    with pytest.raises(ValueError, match="contiguous"):
        ml.fit_csv("\n".join(L + [L[1]]))
    with pytest.raises(ValueError, match="header"):
        ml.fit_csv("a,b\n1,2")
