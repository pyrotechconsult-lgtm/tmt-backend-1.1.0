"""Flat-pass rolling reference: slab force, bite heat balance, JMAK softening.

Units: m, m/s, Pa, deg C, kg, s. Force is returned in N for the full width.
"""
from __future__ import annotations
import csv, itertools, json, logging, math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger("metaltwin")
SCHEMA_VERSION = 1
R_GAS, SB = 8.314462618, 5.670374419e-8
RATE_FLOOR, EXP_CAP = 1e-6, 50.0


def _exp(x: float) -> float:
    return math.exp(max(-EXP_CAP, min(EXP_CAP, x)))


def _finite(**kw):
    for k, v in kw.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{k} must be a finite number")


def _positive(**kw):
    _finite(**kw)
    for k, v in kw.items():
        if v <= 0:
            raise ValueError(f"{k} must be positive")


@dataclass(frozen=True)
class Material:
    """Flow law sigma = K (e0+e)^n (rate/10)^m exp(b (1000-T))."""
    name: str
    K: float = 165e6
    n: float = 0.16
    m: float = 0.095
    b: float = 0.0026
    e0: float = 0.04
    rho: float = 7850.0
    cp: float = 675.0
    k: float = 30.0
    beta: float = 0.90
    T_melt: float = 1480.0
    Q: float = 312e3
    d0_um: float = 120.0

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("name is required")
        _positive(K=self.K, rho=self.rho, cp=self.cp, k=self.k, T_melt=self.T_melt, Q=self.Q, d0_um=self.d0_um, e0=self.e0)
        _finite(n=self.n, m=self.m, b=self.b, beta=self.beta)
        if not 0 <= self.n < 1 or not 0 <= self.m < 1:
            raise ValueError("n and m must lie in [0, 1)")
        if not 0 <= self.beta <= 1:
            raise ValueError("beta must lie in [0, 1]")
        if self.b < 0:
            raise ValueError("b must not be negative")

    def flow_stress(self, strain: float, rate: float, T: float) -> float:
        _finite(strain=strain, rate=rate, T=T)
        if strain < 0 or rate < 0:
            raise ValueError("strain and rate must not be negative")
        if T >= self.T_melt:
            return 0.0
        return (self.K * (self.e0 + strain) ** self.n * (max(rate, RATE_FLOOR) / 10) ** self.m
                * _exp(self.b * (1000 - T)))


@dataclass(frozen=True)
class RollingPass:
    h_in: float
    h_out: float
    width: float
    roll_radius: float
    speed: float
    friction: float = 0.3
    back: float = 0.0
    front: float = 0.0
    roll_temp: float = 80.0
    gap_s: float = 2.0

    def __post_init__(self):
        _positive(h_in=self.h_in, h_out=self.h_out, width=self.width, roll_radius=self.roll_radius, speed=self.speed)
        _finite(friction=self.friction, back=self.back, front=self.front, roll_temp=self.roll_temp, gap_s=self.gap_s)
        if self.h_out >= self.h_in:
            raise ValueError("h_out must be below h_in")
        if not 0 < self.friction <= 1:
            raise ValueError("friction must lie in (0, 1]")
        if self.gap_s < 0 or self.back < 0 or self.front < 0:
            raise ValueError("gap_s and tensions must not be negative")
        if self.h_in - self.h_out > self.friction**2 * self.roll_radius:
            raise ValueError("draft exceeds the bite limit mu^2 R")

    @property
    def draft(self):
        return self.h_in - self.h_out

    @property
    def contact(self):
        return math.sqrt(self.roll_radius * self.draft)

    @property
    def strain(self):
        return 2 / math.sqrt(3) * math.log(self.h_in / self.h_out)

    @property
    def bite_time(self):
        return 2 * self.contact / (self.speed * (1 + self.h_out / self.h_in))

    @property
    def rate(self):
        return self.strain / max(self.bite_time, 1e-9)


@dataclass(frozen=True)
class CoolingSection:
    length: float
    speed: float
    thickness: float
    h: float
    medium_T: float = 28.0

    def __post_init__(self):
        _positive(length=self.length, speed=self.speed, thickness=self.thickness)
        _finite(h=self.h, medium_T=self.medium_T)
        if self.h < 0:
            raise ValueError("h must not be negative")


@dataclass(frozen=True)
class ProcessSequence:
    passes: tuple = ()
    cooling: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, "passes", tuple(self.passes))
        object.__setattr__(self, "cooling", tuple(self.cooling))
        if not all(isinstance(p, RollingPass) for p in self.passes):
            raise ValueError("passes must be RollingPass objects")
        if not all(isinstance(c, CoolingSection) for c in self.cooling):
            raise ValueError("cooling must be CoolingSection objects")
        for a, b in zip(self.passes, self.passes[1:]):
            if abs(a.h_out - b.h_in) > 1e-6 * a.h_out:
                raise ValueError("pass continuity broken: h_out must equal the next h_in")

    def to_dict(self):
        return {"schema_version": SCHEMA_VERSION, "kind": "flat_pass",
                "passes": [asdict(p) for p in self.passes], "cooling": [asdict(c) for c in self.cooling]}

    @classmethod
    def from_dict(cls, d: dict[str, Any], *, migrate: bool = False):
        v = d.get("schema_version")
        if v is None:
            if not migrate:
                raise ValueError("versionless fixture: pass migrate=True to read it as a flat-specimen file")
        elif v != SCHEMA_VERSION:
            raise ValueError(f"unknown schema_version {v}")
        if d.get("kind", "flat_pass") != "flat_pass":
            raise ValueError("not a flat-pass fixture; bar recipes are not reinterpreted")
        return cls(tuple(RollingPass(**p) for p in d.get("passes", [])),
                   tuple(CoolingSection(**c) for c in d.get("cooling", [])))


MATERIAL_LIBRARY = {
    "low_carbon": Material("low_carbon"),
    "medium_carbon": Material("medium_carbon", K=178e6, n=0.18, b=0.0028, T_melt=1460),
    "nb_microalloyed": Material("nb_microalloyed", K=192e6, n=0.17, b=0.0031, Q=375e3, T_melt=1475),
}


def load_material(name: str) -> Material:
    try:
        return MATERIAL_LIBRARY[name]
    except KeyError:
        raise KeyError(f"unknown material {name!r}; known: {sorted(MATERIAL_LIBRARY)}") from None


def rolling_force(mat: Material, p: RollingPass, T: float, retained: float = 0.0) -> dict[str, float]:
    s = mat.flow_stress(retained + p.strain / 2, p.rate, T)
    hm = 0.5 * (p.h_in + p.h_out)
    Qp = 1 + p.friction * p.contact / (2 * hm)
    eff = max(0.0, 2 / math.sqrt(3) * s - 0.5 * (p.back + p.front))
    F = eff * Qp * p.contact * p.width
    torque = 2 * F * 0.45 * p.contact
    return {"stress_Pa": s, "force_N": F, "torque_Nm": torque, "power_W": torque * p.speed / p.roll_radius}


def thermal_update(mat: Material, p: RollingPass, T: float, stress: float, h_roll: float = 20000.0) -> float:
    gain = mat.beta * stress * p.strain / (mat.rho * mat.cp)
    hm = 0.5 * (p.h_in + p.h_out)
    loss = (T - p.roll_temp) * (1 - _exp(-2 * h_roll * p.bite_time / (mat.rho * mat.cp * hm)))
    return T + gain - loss


def microstructure_update(mat: Material, strain: float, rate: float, T: float, t: float, d_um: float) -> dict[str, float]:
    """Post-pass static softening with X(t50) = 0.5."""
    if t < 0 or d_um <= 0:
        raise ValueError("t must not be negative and grain size must be positive")
    if strain <= 0:
        return {"X": 0.0, "d_um": d_um, "retained": 0.0, "lnZ": math.log(RATE_FLOOR) + mat.Q / (R_GAS * (T + 273.15))}
    Tk = T + 273.15
    lnZ = math.log(max(rate, RATE_FLOOR)) + mat.Q / (R_GAS * Tk)
    t50 = 2.3e-15 * strain**-2.5 * d_um**2 * _exp(230e3 / (R_GAS * Tk))
    X = 1 - _exp(-math.log(2) * t / max(t50, 1e-12))
    d_rx = min(d_um, max(1.0, 343 * strain**-0.5 * d_um**0.4 * _exp(-45e3 / (R_GAS * Tk))))
    return {"X": X, "d_um": X ** (4 / 3) * d_rx + (1 - X) ** 2 * d_um if 0 < X < 1 else (d_rx if X >= 1 else d_um),
            "retained": strain * (1 - X), "lnZ": lnZ}


def cooling_update(mat: Material, c: CoolingSection, T: float) -> float:
    return c.medium_T + (T - c.medium_T) * _exp(-2 * c.h * (c.length / c.speed) / (mat.rho * mat.cp * c.thickness))


CSV_FIELDS = ["h_in", "h_out", "width", "roll_radius", "speed", "friction", "back", "front",
              "roll_temp", "T_in", "force_MN", "T_out"]


@dataclass
class DigitalTwin:
    material: Material
    sequence: ProcessSequence = field(default_factory=ProcessSequence)
    T0: float = 1150.0
    grid: float = 0.4
    motor_eff: float = 0.93

    def __post_init__(self):
        _finite(T0=self.T0, grid=self.grid, motor_eff=self.motor_eff)
        if self.T0 >= self.material.T_melt:
            raise ValueError("T0 must be below the melting point")
        if self.grid < 0 or not 0 < self.motor_eff <= 1:
            raise ValueError("grid must be non-negative and motor_eff in (0, 1]")

    def run(self) -> list[dict[str, float]]:
        T, d, e, out = self.T0, self.material.d0_um, 0.0, []
        for i, p in enumerate(self.sequence.passes, 1):
            f = rolling_force(self.material, p, T, e)
            Tx = thermal_update(self.material, p, T, f["stress_Pa"])
            ms = microstructure_update(self.material, e + p.strain, p.rate, Tx, p.gap_s, d)
            rate_kg = self.material.rho * p.h_out * p.width * p.speed
            kwh = f["power_W"] / self.motor_eff / rate_kg / 3600
            hb = 2 * 0.8 * SB * 4 * (Tx + 273.15) ** 3
            Tn = 30 + (Tx - 30) * _exp(-hb / 2.5 * p.gap_s / (self.material.rho * self.material.cp * p.h_out))
            out.append({"pass": i, "T_in": T, "T_out": Tx, "T_next": Tn, "force_MN": f["force_N"] / 1e6,
                        "torque_kNm": f["torque_Nm"] / 1e3, "power_kW": f["power_W"] / 1e3,
                        "energy_kWh_per_tonne": kwh, "co2_kg_per_tonne": kwh * self.grid,
                        "strain": p.strain, "rate": p.rate, "softened": ms["X"], "grain_um": ms["d_um"],
                        "retained": ms["retained"]})
            T, d, e = Tn, ms["d_um"], ms["retained"]
        for j, c in enumerate(self.sequence.cooling, 1):
            Tn = cooling_update(self.material, c, T)
            out.append({"cooling": j, "T_in": T, "T_out": Tn})
            T = Tn
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "material": asdict(self.material),
                "sequence": self.sequence.to_dict(), "T0": self.T0, "grid": self.grid, "history": self.run()}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def sweep(self, param_grid: dict[str, Iterable[float]]) -> list[dict[str, Any]]:
        """Keys: T0, grid, speed_scale, friction, or any Material field."""
        keys, out = list(param_grid), []
        for combo in itertools.product(*(list(param_grid[k]) for k in keys)):
            kw, mat, seq = dict(zip(keys, combo)), self.material, self.sequence
            T0, grid = kw.get("T0", self.T0), kw.get("grid", self.grid)
            ps = seq.passes
            if "speed_scale" in kw:
                ps = tuple(replace(p, speed=p.speed * kw["speed_scale"]) for p in ps)
            if "friction" in kw:
                ps = tuple(replace(p, friction=kw["friction"]) for p in ps)
            mk = {k: v for k, v in kw.items() if k in Material.__dataclass_fields__ and k != "name"}
            bad = set(kw) - set(mk) - {"T0", "grid", "speed_scale", "friction"}
            if bad:
                raise ValueError(f"unknown sweep keys {sorted(bad)}")
            h = [q for q in DigitalTwin(replace(mat, **mk), ProcessSequence(ps, seq.cooling), T0, grid).run() if "pass" in q]
            out.append({**kw, "exit_T": h[-1]["T_out"] if h else T0,
                        "max_force_MN": max((q["force_MN"] for q in h), default=0.0),
                        "energy_kWh_per_tonne": sum(q["energy_kWh_per_tonne"] for q in h)})
        return out

    def calibrate(self, csv_path: str | Path) -> tuple[Material, dict[str, Any]]:
        return calibrate_text(self.material, Path(csv_path).read_text(encoding="utf-8"))


def _r2(y, p):
    m = sum(y) / len(y)
    sst = sum((a - m) ** 2 for a in y)
    return None if sst <= 0 else 1 - sum((a - b) ** 2 for a, b in zip(y, p)) / sst


def calibrate_text(mat: Material, text: str) -> tuple[Material, dict[str, Any]]:
    """Bounded least squares for K (force) then beta (bite-exit temperature). Both are linear."""
    rows = list(csv.DictReader(text.strip().splitlines()))
    if not rows or list(rows[0]) != CSV_FIELDS:
        raise ValueError("header must be exactly " + ",".join(CSV_FIELDS))
    if len(rows) < 3:
        raise ValueError("at least 3 specimens are required")
    data = []
    for i, r in enumerate(rows, 2):
        try:
            v = {k: float(r[k]) for k in CSV_FIELDS}
            p = RollingPass(**{k: v[k] for k in CSV_FIELDS[:9]})
        except (TypeError, ValueError) as ex:
            raise ValueError(f"line {i}: {ex}") from None
        if not all(map(math.isfinite, v.values())):
            raise ValueError(f"line {i}: non-finite value")
        data.append((p, v["T_in"], v["force_MN"], v["T_out"]))
    unit = replace(mat, K=1e6)
    # F = a K - c  (tension offset c is independent of K)
    a, c = [], []
    for p, T, *_ in data:
        f0 = rolling_force(unit, replace(p, back=0, front=0), T)["force_N"] / 1e6
        hm = 0.5 * (p.h_in + p.h_out)
        a.append(f0)
        c.append(0.5 * (p.back + p.front) * (1 + p.friction * p.contact / (2 * hm)) * p.contact * p.width / 1e6)
    F = [d[2] for d in data]
    K = sum(x * (f + q) for x, f, q in zip(a, F, c)) / sum(x * x for x in a)
    K = max(20.0, min(600.0, K))
    m2 = replace(mat, K=K * 1e6)
    g, base = [], []
    for p, T, *_ in data:
        s = rolling_force(m2, p, T)["stress_Pa"]
        g.append(thermal_update(replace(m2, beta=1.0), p, T, s) - thermal_update(replace(m2, beta=0.0), p, T, s))
        base.append(thermal_update(replace(m2, beta=0.0), p, T, s))
    Tq = [d[3] for d in data]
    beta = max(0.5, min(1.0, sum(x * (t - b) for x, t, b in zip(g, Tq, base)) / sum(x * x for x in g)))
    new = replace(m2, beta=beta, name=mat.name + "_fit")
    pf = [x * K - q for x, q in zip(a, c)]
    pt = [b + beta * x for b, x in zip(base, g)]
    st = {"n": len(data), "K_MPa": K, "beta": beta, "r2_force": _r2(F, pf), "r2_T": _r2(Tq, pt),
          "rmse_force_MN": math.sqrt(sum((x - y) ** 2 for x, y in zip(F, pf)) / len(F)),
          "rmse_T_C": math.sqrt(sum((x - y) ** 2 for x, y in zip(Tq, pt)) / len(Tq)), "warnings": []}
    for k in ("r2_force", "r2_T"):
        if st[k] is None or st[k] < 0.7:
            msg = f"{k} is {'undefined' if st[k] is None else format(st[k], '.3f')}, below 0.7"
            st["warnings"].append(msg)
            log.warning(msg)
    return new, st


def demo_twin(n: int = 10) -> DigitalTwin:
    h, ps = 0.060, []
    for i in range(n):
        ps.append(RollingPass(h, h * 0.84, 0.15, 0.30, 1.0 * 1.19**i, 0.4, gap_s=1.5))
        h *= 0.84
    return DigitalTwin(load_material("low_carbon"), ProcessSequence(tuple(ps), (CoolingSection(20, 5, h, 900),)))


def demo_csv(K=180e6, beta=0.94, n=14, noise=0.0, seed=713) -> str:
    import random
    rnd, mat = random.Random(seed), replace(load_material("low_carbon"), K=K, beta=beta)
    out = [",".join(CSV_FIELDS)]
    for i in range(n):
        hi = 0.03 + 0.002 * (i % 7)
        p = RollingPass(hi, hi * (0.72 + 0.02 * (i % 5)), 0.10, 0.25, 0.8 + 0.1 * (i % 6), 0.45)
        T = 950 + 18 * (i % 9)
        f = rolling_force(mat, p, T)
        To = thermal_update(mat, p, T, f["stress_Pa"])
        out.append(",".join(repr(x) for x in (p.h_in, p.h_out, p.width, p.roll_radius, p.speed, p.friction, 0.0, 0.0,
                   p.roll_temp, float(T), f["force_N"] / 1e6 * (1 + rnd.gauss(0, noise)), To + 40 * rnd.gauss(0, noise))))
    return "\n".join(out) + "\n"
