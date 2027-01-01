"""Engineering layer: conservation, limits, convergence and trends."""
import math
import numpy as np, pytest
from app.engine import steel as S
from app.engine.bar import Bar
from app.engine.furnace import FUELS, Section, combustion, cool, dissolution, firing, oxide_equilibria, reheat, scale_kp, wall_loss
from app.engine.passes import design, grain_step
from app.engine.transient import campaign, cut_plan, dynamics, supervise
from app.plant.catalog import UNITS
from app.plant.flowsheet import solve
from app.plant.mill import clone, quench_run
from app.plant.presets import presets

C = S.chemistry({})
TAB = S.EqTable(C)
FP = {k: v["default"] for k, v in UNITS["reheat_furnace"]["params"].items()} | {"_o2": 2.0}


@pytest.fixture(scope="module", params=list(presets()))
def res(request):
    return solve(presets()[request.param])


@pytest.fixture(scope="module")
def base():
    return presets()["integrated"]


def test_enthalpy_round_trip_and_latent_heat():
    T = np.linspace(50, 1250, 40)
    assert np.allclose(TAB.t(TAB.h(T)), T, atol=.5)
    assert float(S.h_g(np.array(727.0)) - S.h_a(np.array(727.0))) == pytest.approx(S.LAT)
    assert 740e3 < TAB.h(1150) < 830e3                        # handbook order of magnitude


def test_section_heat_balance_and_insulated_limit():
    s = Section(.15, .15, 30, TAB)
    h0 = s.mean_h()
    r = reheat(s, FP, 60, C)
    assert (s.mean_h() - h0) * S.RHO * .0225 == pytest.approx(r["absorbed_J_m"], rel=1e-9)
    T = np.full((10, 10), 800.0); T[:5] = 1000
    s = Section(.15, .15, T, TAB); H = s.mean_h()
    cool(s, 6000, lambda f, t: np.zeros_like(t))
    assert s.mean_h() == pytest.approx(H) and np.ptp(s.T) < .5


def test_section_against_lumped_cooling():
    s = Section(.1, .1, 1000, TAB)                            # low Biot: compare with ODE on the same enthalpy table
    h = 20.0
    cool(s, 600, lambda f, t: -h * (t - 30))
    H, dt = float(TAB.h(1000)), .5
    for _ in range(1200):
        H -= h * (float(TAB.t(H)) - 30) * .4 / (S.RHO * .01) * dt
    assert s.mean_h() == pytest.approx(H, rel=.01)


def test_section_grid_refinement():
    v = []
    for n in (6, 10, 16):
        s = Section(.15, .15, 30, TAB, n)
        reheat(s, FP, 45, C, history=False)
        v.append(s.stats()["mean"])
    assert abs(v[2] - v[1]) < 6


@pytest.mark.parametrize("fuel", list(FUELS))
def test_combustion_elements_and_flame(fuel):
    c = combustion(fuel, .1, 300, 800)
    assert max(map(abs, c["element_residual_mol"].values())) < 1e-12 and 1200 < c["adiabatic_C"] < 2500
    assert combustion(fuel, .4, 300, 800)["adiabatic_C"] < c["adiabatic_C"]


def test_methane_air_requirement():
    c = combustion("natural_gas", 0, 25, 800)
    assert c["air_ratio_mol"] == pytest.approx((.95 * 2 + .03 * 3.5) / .21) and c["o2_dry_pct"] == 0


def test_firing_closes_and_wall_series():
    f = firing(FP, 9000, 80, 250, 1100)
    assert abs(f["residual_kW"]) < 1e-6
    w = wall_loss(1100, 1)
    assert w["flux_W_m2"] == pytest.approx((w["interface_C"] - w["shell_C"]) * .18 / .15, rel=1e-4)


def test_scale_is_parabolic_and_thermally_activated():
    assert scale_kp(1200, 2) > 5 * scale_kp(1000, 2)
    o = {r["reaction"]: r["oxidises"] for r in oxide_equilibria(1150, .02)}
    assert o["2Fe + O₂ → 2FeO"] and o["Si + O₂ → SiO₂"]


def test_carbide_dissolution_trend():
    c = S.chemistry({"Nb": .03, "V": .05})
    h = lambda T: {"t_min": list(np.linspace(0, 90, 60)), "core": [T] * 60}
    lo, hi = dissolution(c, h(1100)), dissolution(c, h(1250))
    assert hi[0]["dissolved_pct"] > lo[0]["dissolved_pct"] and lo[1]["dissolved_pct"] > 95
    assert lo[1]["solution_temperature_C"] < lo[0]["solution_temperature_C"]


@pytest.mark.parametrize("b,d,m,n", [(150, 16, 1, 18), (150, 12, 2, 18), (165, 8, 4, 18), (130, 32, 1, 12), (150, 10, 3, 18)])
def test_groove_design_hits_area(b, d, m, n):
    k = n // 3
    g = design(float(b), float(b), float(d), k, m, (600.,) * k + (450.,) * k + (330.,) * (n - 2 * k))
    assert len(g) == n and g[-1]["lanes"] == m and g[-1]["kind"] == "round"
    assert all(z["H"] > 0 for z in g)


def test_design_rejects_impossible():
    with pytest.raises(ValueError):
        design(150., 150., 8., 2, 1, (600.,) * 6)


def test_grain_half_softening():
    g = grain_step(60, 0, .1, 5, 1000, 1.0)
    h = grain_step(60, 0, .1, 5, 1000, g["t50_s"])
    assert h["X"] == pytest.approx(.5) and h["retained"] == pytest.approx(.05)
    assert grain_step(60, 0, .3, 10, 1000, 1e9)["X"] == pytest.approx(1)


def test_ledgers_close_for_every_plant(res):
    assert res["status"] == "ok" and res["quality_release"] is False
    for l in res["lines"]:
        assert abs(l["mass"]["residual_kg"]) < 1e-6 and abs(l["heat_residual_kJ_kg"]) < 1e-6 and abs(l["momentum"]["residual_N"]) < 1e-6
        for e in l["elements"]:
            assert abs(e["residual_kg"]) < 1e-9
        mf = [p["area_out_mm2"] * p["speed_out_m_s"] * p["lanes"] for p in l["passes"]]
        assert max(mf) / min(mf) - 1 < 1e-9


def test_pass_mechanics_consistent(res):
    for l in res["lines"]:
        for p in l["passes"]:
            assert p["torque_kNm"] * p["rpm"] * math.pi / 30 == pytest.approx(p["power_kW"])
            assert p["ideal_power_kW"] < p["power_kW"] and p["area_out_mm2"] < p["area_in_mm2"]
            assert 20 < p["stress_MPa"] < 600 and 0 < p["grain_um"] < 400


def test_phases_bounded_and_core_not_hardened(res):
    for l in res["lines"]:
        m = l["micro"]
        X = np.array([m[k] for k in ("ferrite", "pearlite", "bainite", "martensite", "austenite")])
        assert X.min() >= 0 and np.allclose(X.sum(0), 1, atol=1e-6)
        assert m["martensite"][-1] > .8 and m["martensite"][0] < .05 and l["micro"]["HV"][-1] > l["micro"]["HV"][0]
        assert l["qst"]["core_exit_C"] > l["qst"]["skin_exit_C"] and l["qst"]["recovery_rise_C"] > 30
        assert l["props"]["elongation"] is None


def test_bar_energy_equals_boundary_flux():
    b = Bar(math.pi * .008**2, np.full(24, 1000.0), C)
    H0, q = b.heat(), 0.0
    for i in range(400):
        q += b.step(.005, 25000 if i < 160 else 60, 30)[0]
        b.transform(.005)
    assert H0 - b.heat() == pytest.approx(q, rel=1e-12) and b.X.sum() > 0


def test_quench_refinement(base):
    ln = solve(base)["_ctx"].g.lines[0]
    b, p, v, l, a, o = ln.qst_entry
    x = [quench_run(clone(b, n), p, v, l, a, o, ln.d, coarse=c).peak for n, c in ((12, 2.5), (18, 1), (36, .5))]
    assert abs(x[1] - x[2]) < abs(x[0] - x[2]) + 1e-9 and abs(x[1] - x[2]) < 5
    cold = quench_run(clone(b, 12), p, v, l, a, min(100, o * 1.3), ln.d, coarse=2.5).peak
    assert cold < x[0]


def test_campaign_ledger(base):
    c = campaign(base, 4)
    assert c["summary"]["max_closure_pct"] < .01
    assert c["elements_kg"]["Fe"]["bar"][-1] < c["elements_kg"]["Fe"]["in"][-1]
    assert campaign(base, 4) == c


def test_dynamics(base):
    a, b = dynamics(base, disturbance="none"), dynamics(base, disturbance="roll_slip")
    assert b["summary"]["max_tension_MPa"] > a["summary"]["max_tension_MPa"] and 0 < a["summary"]["impact_drop_pct"] < 10


def test_supervision_beats_no_action_and_withholds(base):
    s = supervise(base, 18)
    r = s["runs"]
    assert r["mpc"]["rms_C"] < r["operator_rule"]["rms_C"] < r["no_action"]["rms_C"]
    d = supervise(base, 18, dropout=True)["runs"]["mpc"]
    assert d["withheld"] > 0 and any(z["status"] == "NO_PROPOSAL" for z in d["rows"])


def test_cut_plan_is_optimal_on_small_case():
    r = cut_plan(50, [{"length_m": 12}, {"length_m": 9}, {"length_m": 7}], 0, 0, 20)
    best = max(12 * a + 9 * b + 7 * c for a in range(5) for b in range(6) for c in range(8) if 12 * a + 9 * b + 7 * c <= 50)
    assert r["good_cold_m"] == best
    assert cut_plan(10, [{"length_m": 12}], 5, 1, 200)["status"] == "blocked"
