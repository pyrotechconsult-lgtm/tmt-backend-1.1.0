"""A1-A10 on the isolated flat-pass package."""
import inspect, json, math, random, subprocess, sys, time
from dataclasses import replace
import pytest
import metaltwin as mt
from metaltwin.core import calibrate_text, demo_csv, demo_twin

M = mt.load_material("low_carbon")
P = dict(h_in=.05, h_out=.042, width=.15, roll_radius=.3, speed=1.0, friction=.4)


def test_a1_public_symbols():
    for n in ("Material", "RollingPass", "CoolingSection", "ProcessSequence", "DigitalTwin", "load_material", "MATERIAL_LIBRARY"):
        assert n in mt.__all__ and hasattr(mt, n)
    assert list(inspect.signature(mt.DigitalTwin.sweep).parameters) == ["self", "param_grid"]
    assert list(inspect.signature(mt.DigitalTwin.calibrate).parameters) == ["self", "csv_path"]


@pytest.mark.parametrize("fn", [
    lambda: mt.RollingPass(**{**P, "h_in": 0}), lambda: mt.RollingPass(**{**P, "h_out": -1}), lambda: mt.RollingPass(**{**P, "h_out": .06}), lambda: mt.RollingPass(**{**P, "width": 0}),
    lambda: mt.RollingPass(**{**P, "roll_radius": 0}), lambda: mt.RollingPass(**{**P, "speed": 0}), lambda: mt.RollingPass(**{**P, "friction": 0}), lambda: mt.RollingPass(**{**P, "friction": 1.5}),
    lambda: mt.RollingPass(**{**P, "h_out": .001}), lambda: mt.RollingPass(**P, gap_s=-1), lambda: mt.RollingPass(**P, back=-5), lambda: mt.RollingPass(**{**P, "speed": math.nan}),
    lambda: mt.Material("x", T_melt=0), lambda: mt.Material("x", K=-1), lambda: mt.Material("x", beta=2), lambda: mt.Material("x", n=1.2), lambda: mt.Material(""), lambda: mt.CoolingSection(0, 1, .01, 500),
    lambda: mt.CoolingSection(1, 1, .01, -1), lambda: mt.ProcessSequence((mt.RollingPass(**P), mt.RollingPass(**P))), lambda: mt.DigitalTwin(M, T0=2000), lambda: mt.DigitalTwin(M, grid=-1)])
def test_a2_invalid(fn):
    with pytest.raises(ValueError):
        fn()


def test_a2_unknown_material():
    with pytest.raises(KeyError):
        mt.load_material("unobtainium")


p0 = mt.RollingPass(**P)
CASES = [
    lambda: M.flow_stress(1 - .04, 10, 1000) == pytest.approx(165e6), lambda: M.flow_stress(.2, 10, 1000) < M.flow_stress(.4, 10, 1000), lambda: M.flow_stress(.2, 1, 1000) < M.flow_stress(.2, 50, 1000),
    lambda: M.flow_stress(.2, 10, 1100) < M.flow_stress(.2, 10, 900), lambda: M.flow_stress(.2, 10, M.T_melt) == 0, lambda: M.flow_stress(.2, 10, 1600) == 0, lambda: M.flow_stress(0, 0, 1000) > 0, lambda: M.flow_stress(0, 0, 1000) == M.flow_stress(0, 1e-9, 1000),
    lambda: mt.rolling_force(M, p0, 900)["force_N"] > mt.rolling_force(M, p0, 1100)["force_N"], lambda: mt.rolling_force(M, replace(p0, width=.3), 1000)["force_N"] == pytest.approx(2 * mt.rolling_force(M, p0, 1000)["force_N"]),
    lambda: mt.rolling_force(M, replace(p0, h_out=.040), 1000)["force_N"] > mt.rolling_force(M, p0, 1000)["force_N"], lambda: mt.rolling_force(M, replace(p0, front=2e7), 1000)["force_N"] < mt.rolling_force(M, p0, 1000)["force_N"],
    lambda: mt.rolling_force(M, replace(p0, friction=.5), 1000)["force_N"] > mt.rolling_force(M, p0, 1000)["force_N"], lambda: mt.rolling_force(M, p0, 1500)["force_N"] == 0, lambda: p0.contact == pytest.approx(math.sqrt(.3 * .008)),
    lambda: mt.thermal_update(M, p0, 1000, 2e8) > mt.thermal_update(M, p0, 1000, 1e8), lambda: mt.thermal_update(M, p0, 1000, 0) < 1000, lambda: mt.thermal_update(M, p0, 1000, 0, 0) == 1000, lambda: mt.thermal_update(M, p0, 80, 0) == pytest.approx(80),
    lambda: mt.thermal_update(replace(M, beta=1), p0, 1000, 1e8, 0) - 1000 == pytest.approx(1e8 * p0.strain / (7850 * 675)),
    lambda: mt.microstructure_update(M, 0, 10, 1000, 1, 100)["X"] == 0, lambda: mt.microstructure_update(M, .3, 10, 1000, 0, 100)["X"] == 0, lambda: mt.microstructure_update(M, .3, 10, 1100, 1, 100)["X"] > mt.microstructure_update(M, .3, 10, 900, 1, 100)["X"],
    lambda: mt.microstructure_update(M, .3, 10, 1000, 1e6, 100)["X"] == pytest.approx(1), lambda: mt.microstructure_update(M, .3, 0, 1000, 1, 100)["lnZ"] == pytest.approx(math.log(1e-6) + M.Q / (8.314462618 * 1273.15)),
    lambda: mt.cooling_update(M, mt.CoolingSection(10, 5, .01, 0), 900) == 900, lambda: mt.cooling_update(M, mt.CoolingSection(1e6, 1, .01, 5000), 900) == pytest.approx(28), lambda: mt.cooling_update(M, mt.CoolingSection(10, 5, .01, 2000), 900) < mt.cooling_update(M, mt.CoolingSection(10, 5, .01, 1000), 900),
    lambda: mt.DigitalTwin(M).run() == [], lambda: mt.ProcessSequence().to_dict()["passes"] == []]


@pytest.mark.parametrize("i", range(len(CASES)))
def test_a3_known_values_and_trends(i):
    assert CASES[i]()


def test_a3_jmak_half():
    Tk = 1273.15
    t50 = 2.3e-15 * .3**-2.5 * 100**2 * math.exp(230e3 / (8.314462618 * Tk))
    assert mt.microstructure_update(M, .3, 10, 1000, t50, 100)["X"] == pytest.approx(.5)


def test_a4_thousand_random_sequences():
    rnd = random.Random(713)
    for _ in range(1000):
        h, ps = rnd.uniform(.02, .2), []
        for _ in range(rnd.randint(0, 8)):
            R, mu = rnd.uniform(.1, .6), rnd.uniform(.15, .6)
            d = min(.35 * h, .95 * mu * mu * R) * rnd.uniform(.1, 1)
            ps.append(mt.RollingPass(h, h - d, rnd.uniform(.05, .5), R, 10 ** rnd.uniform(-4, 1.5), mu, gap_s=10 ** rnd.uniform(-3, 3)))
            h -= d
        for row in mt.DigitalTwin(M, mt.ProcessSequence(ps), T0=rnd.uniform(20, 1470)).run():
            assert all(math.isfinite(v) for v in row.values())


def test_a5_schema():
    s = demo_twin().sequence
    d = json.loads(json.dumps(s.to_dict()))
    assert mt.ProcessSequence.from_dict(d) == s
    old = {k: v for k, v in d.items() if k not in ("schema_version", "kind")}
    with pytest.raises(ValueError):
        mt.ProcessSequence.from_dict(old)
    assert mt.ProcessSequence.from_dict(old, migrate=True) == s
    for bad in ({**d, "schema_version": 9}, {**d, "kind": "bar"}):
        with pytest.raises(ValueError):
            mt.ProcessSequence.from_dict(bad)


def test_a6_energy():
    t = demo_twin()
    for p, r in zip(t.sequence.passes, t.run()):
        want = r["power_kW"] / .93 / (7850 * p.h_out * p.width * p.speed * 3.6)
        assert r["energy_kWh_per_tonne"] == pytest.approx(want, rel=.01) and r["co2_kg_per_tonne"] == pytest.approx(.4 * want, rel=.01)


def test_a7_sweep():
    t = demo_twin()
    assert len(t.sweep({"T0": [1050, 1100, 1150], "speed_scale": [.9, 1, 1.1]})) == 9
    s = time.perf_counter()
    assert len(t.sweep({"T0": range(1000, 1200, 20), "friction": [.38 + .01 * i for i in range(10)]})) == 100
    assert time.perf_counter() - s < 5
    with pytest.raises(ValueError):
        t.sweep({"nonsense": [1]})


def test_a8_calibration(tmp_path, caplog):
    f = tmp_path / "s.csv"
    f.write_text(demo_csv(K=185e6, beta=.95))
    m, s = mt.DigitalTwin(M).calibrate(f)
    assert m is not M and m.K > M.K and m.beta > M.beta and s["K_MPa"] == pytest.approx(185, rel=1e-6) and not s["warnings"]
    _, s2 = calibrate_text(M, demo_csv(noise=1.5))
    assert s2["warnings"] and "below 0.7" in caplog.text


def test_a9_determinism():
    assert demo_twin().to_json() == demo_twin().to_json()


def test_a10_bench():
    r = subprocess.run([sys.executable, "-m", "metaltwin", "--bench"], capture_output=True, text=True)
    assert r.returncode == 0 and json.loads(r.stdout)["median_ms"] < 200
