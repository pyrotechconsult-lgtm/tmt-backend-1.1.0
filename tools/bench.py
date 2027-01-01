"""Warm timings of the main calculations. --check fails the build on gross regressions."""
import json, pathlib, platform, statistics, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from app.control import mpc
from app.engine.transient import campaign, dynamics, supervise
from app.plant.flowsheet import solve
from app.plant import mill
from app.plant.presets import presets
from app.process import simulate, sweep
from app.schema import MpcRequest, Recipe

P = presets()["integrated"]
def cold():
    mill._RH.clear()
    solve(P, use_cache=False)
CASES = {"reference, 10 stands": (lambda: simulate(Recipe(stands=10, diameter=25)), 20, 200), "reference, default": (lambda: simulate(Recipe()), 20, 200), "reference MPC, 8 parcels": (lambda: mpc(MpcRequest()), 5, 2000),
         "reference sweep, 100 cases": (lambda: sweep(Recipe(), [10 + .5 * i for i in range(10)], [180 + 8 * i for i in range(10)]), 3, 5000), "plant solve, integrated": (cold, 5, 15000), "campaign, 6 billets": (lambda: campaign(P), 3, 15000),
         "speed and tension, one billet": (lambda: dynamics(P), 3, 20000), "supervisory comparison, 24 billets": (lambda: supervise(P), 2, 60000)}
out, bad = [], 0
for k, (f, n, lim) in CASES.items():
    f(); t = []
    for _ in range(n):
        q = time.perf_counter(); f(); t.append(1000 * (time.perf_counter() - q))
    r = {"case": k, "runs": n, "median_ms": round(statistics.median(t), 2), "max_ms": round(max(t), 2), "ci_limit_ms": lim}
    bad += r["median_ms"] > lim
    out.append(r)
print(json.dumps({"machine": platform.platform(), "python": platform.python_version(), "cases": out}, indent=1))
sys.exit(bool(bad and "--check" in sys.argv))
