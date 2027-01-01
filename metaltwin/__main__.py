import argparse, json, statistics, sys, time
from .core import demo_twin

ap = argparse.ArgumentParser(prog="metaltwin")
ap.add_argument("--bench", action="store_true")
ap.add_argument("--limit-ms", type=float, default=200.0)
a = ap.parse_args()
t = demo_twin()
if a.bench:
    t.run()
    s = []
    for _ in range(30):
        q = time.perf_counter(); t.run(); s.append(1000 * (time.perf_counter() - q))
    r = {"case": "warmed ten-pass reference", "median_ms": statistics.median(s), "max_ms": max(s), "limit_ms": a.limit_ms}
    print(json.dumps(r))
    sys.exit(0 if r["median_ms"] < a.limit_ms else 1)
print(t.to_json())
