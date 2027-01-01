"""Residual learning: reference ridge and heat-grouped chronological CSV fit."""
from __future__ import annotations
import csv, io, math
from functools import lru_cache
from typing import Any
import numpy as np

BOX = np.array([[8, 32], [5, 32], [70, 450], [820, 1150]], float)
NAMES = ["diameter_mm", "speed_m_s", "water_m3_h", "finish_C"]
CAP = 20.0


def _ridge(X, y, lam):
    A = np.column_stack((np.ones(len(X)), X))
    P = np.eye(A.shape[1]) * lam
    P[0, 0] = 0
    return np.linalg.solve(A.T @ A + P, A.T @ y)


@lru_cache(maxsize=1)
def reference_model() -> dict[str, Any]:
    rng = np.random.default_rng(713)
    X = rng.uniform(size=(300, 4))
    y = 4 + X @ np.array([8.0, -5.0, 6.0, -4.0]) + rng.normal(0, 2, 300)
    w = _ridge(X[:240], y[:240], 0.05)
    e = y[240:] - np.column_stack((np.ones(60), X[240:])) @ w
    return {"coef": w.tolist(), "train": 240, "holdout": 60, "seed": 713, "penalty": 0.05,
            "holdout_mae_C": float(np.abs(e).mean()), "holdout_rmse_C": float(np.sqrt((e**2).mean())),
            "data": "synthetic", "cap_C": CAP}


def reference_correction(d, v, q, T, on: bool) -> dict[str, Any]:
    m = reference_model()
    x = (np.array([d, v, q, T], float) - BOX[:, 0]) / (BOX[:, 1] - BOX[:, 0])
    ok = bool(np.all((x >= 0) & (x <= 1)))
    raw = float(m["coef"][0] + x @ np.array(m["coef"][1:]))
    c = max(-CAP, min(CAP, raw))
    return {"enabled": on, "valid": ok, "correction_C": c if ok else None,
            "applied_C": c if (on and ok) else 0.0,
            "scope": "observation only; the heat balance and phase fields are unchanged", **m}


FIELDS = ["heat_id", "diameter_mm", "speed_m_s", "water_m3_h", "finish_C", "model_peak_C", "observed_peak_C"]


def fit_csv(text: str) -> dict[str, Any]:
    rd = csv.reader(io.StringIO(text.strip()))
    head = [h.strip() for h in next(rd)]
    if head != FIELDS:
        raise ValueError("header must be exactly " + ",".join(FIELDS))
    heats, rows = [], []
    for ln, row in enumerate(rd, 2):
        if not row:
            continue
        if len(row) != 7:
            raise ValueError(f"line {ln}: expected 7 fields")
        try:
            vals = [float(z) for z in row[1:]]
        except ValueError:
            raise ValueError(f"line {ln}: non-numeric value") from None
        if not all(map(math.isfinite, vals)):
            raise ValueError(f"line {ln}: non-finite value")
        heats.append(row[0].strip())
        rows.append(vals)
    if not 20 <= len(rows) <= 5000:
        raise ValueError("between 20 and 5000 rows are required")
    order, seen = [], set()
    for h in heats:
        if not h:
            raise ValueError("blank heat_id")
        if not order or order[-1] != h:
            if h in seen:
                raise ValueError(f"heat {h} is not contiguous")
            order.append(h)
            seen.add(h)
    if len(order) < 5:
        raise ValueError("at least 5 heats are required")
    D = np.array(rows)
    X = (D[:, :4] - BOX[:, 0]) / (BOX[:, 1] - BOX[:, 0])
    inside = np.all((X >= 0) & (X <= 1), axis=1)
    cut = max(1, min(len(order) - 1, int(math.floor(0.8 * len(order)))))
    train_h = set(order[:cut])
    tr = np.array([h in train_h for h in heats])
    y = D[:, 5] - D[:, 4]
    a, b = tr & inside, ~tr & inside
    if a.sum() < 8 or b.sum() < 2:
        raise ValueError("too few in-range rows in the training or holdout heats")
    if np.linalg.matrix_rank(np.column_stack((np.ones(a.sum()), X[a]))) < 5:
        raise ValueError("training features are rank deficient; vary diameter, speed, water and temperature")
    w = _ridge(X[a], y[a], 0.05)
    p = np.clip(np.column_stack((np.ones(b.sum()), X[b])) @ w, -CAP, CAP)
    e0, e1 = y[b], y[b] - p
    obs = D[b, 5]
    sst = float(((obs - obs.mean()) ** 2).sum())
    def stat(e):
        return {"mae_C": float(np.abs(e).mean()), "bias_C": float(e.mean()),
                "rmse_C": float(np.sqrt((e**2).mean())), "worst_C": float(np.abs(e).max()),
                "r2": None if sst <= 0 else float(1 - (e**2).sum() / sst)}
    hb = np.array(heats)[b]
    worst = max(((h, float(np.abs(e1[hb == h]).mean())) for h in dict.fromkeys(hb)), key=lambda z: z[1])
    return {"status": "ok", "applied": False, "promotion": "never from this endpoint",
            "features": NAMES, "coefficients": w.tolist(), "train_rows": int(a.sum()),
            "holdout_rows": int(b.sum()), "excluded_rows": int((~inside).sum()),
            "train_heats": cut, "holdout_heats": len(order) - cut,
            "physics_only": stat(e0), "hybrid": stat(e1),
            "worst_heat": {"heat_id": str(worst[0]), "mae_C": worst[1]},
            "holdout": {"heat_id": hb.tolist(), "observed_C": obs.tolist(),
                        "physics_C": D[b, 4].tolist(), "hybrid_C": (D[b, 4] + p).tolist()}}


def synthetic_csv(heats=30, rows=4, seed=713) -> str:
    rng = np.random.default_rng(seed)
    out = [",".join(FIELDS)]
    for i in range(heats):
        d = rng.choice([10, 12, 16, 20, 25])
        off = rng.normal(0, 2.0)
        for _ in range(rows):
            v, q, T = rng.uniform(8, 26), rng.uniform(120, 400), rng.uniform(900, 1080)
            x = (np.array([d, v, q, T]) - BOX[:, 0]) / (BOX[:, 1] - BOX[:, 0])
            m = 600 + 60 * x[3] - 70 * x[2] + 40 * x[1]
            o = m + 4 + x @ np.array([8, -5, 6, -4]) + off + rng.normal(0, 2)
            out.append(f"SYN{i+1:03d},{d},{v:.2f},{q:.1f},{T:.1f},{m:.2f},{o:.2f}")
    return "\n".join(out) + "\n"
