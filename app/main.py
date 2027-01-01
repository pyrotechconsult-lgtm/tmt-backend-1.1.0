"""FastAPI service. Calculation only: there is no endpoint that can write to a plant."""
from __future__ import annotations
import math, os, time, uuid
from typing import Any
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from metaltwin.core import calibrate_text, load_material
from . import __version__, benchmark, ml, process, quality
from .references import references
from .control import mpc
from .engine import transient
from .plant import flowsheet
from .plant.catalog import catalog
from .plant.presets import presets as plant_presets
from .register import FEATURES
from .schema import (CalibrateRequest, CampaignRequest, CutRequest, DynamicsRequest, FitRequest, MpcRequest, PlantIn, PlantSweepRequest, Recipe, SuperviseRequest, SweepRequest)

MAX_BODY = 1_000_000
app = FastAPI(title="TMT bar mill digital twin", version=__version__, description="Process simulator and supervisory study service. Simulation only; no plant connection.")
origins = [o.strip().rstrip("/") for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip() and o.strip() != "*"]
app.add_middleware(GZipMiddleware, minimum_size=2000)
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"], expose_headers=["X-Request-ID", "X-Process-Time-Ms"])


@app.middleware("http")
async def guard(request: Request, call_next):
    size = request.headers.get("content-length")
    if size and (not size.isdigit() or int(size) > MAX_BODY):
        return JSONResponse({"detail": "Request body is larger than 1 MB"}, status_code=413)
    t = time.perf_counter()
    res = await call_next(request)
    res.headers["X-Request-ID"] = uuid.uuid4().hex[:12]
    res.headers["X-Process-Time-Ms"] = f"{1000 * (time.perf_counter() - t):.1f}"
    res.headers["X-Content-Type-Options"] = "nosniff"
    return res


def clean(x: Any) -> Any:
    """Plain JSON types, six significant digits, non-finite numbers become null."""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, np.ndarray):
        return clean(x.tolist())
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        x = float(x)
        return float(f"{x:.6g}") if math.isfinite(x) else None
    return x


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, ex: RequestValidationError):
    issues = [{"field": ".".join(str(z) for z in e["loc"] if z != "body"), "message": e["msg"]} for e in ex.errors()]
    return JSONResponse({"detail": {"message": "; ".join(f"{i['field']}: {i['message']}" for i in issues[:4]), "issues": [{"node": None, **i} for i in issues]}}, status_code=422)


def run(fn, *a, **k):
    try:
        return JSONResponse(clean(fn(*a, **k)))
    except flowsheet.PlantError as ex:
        raise HTTPException(422, {"message": "The flowsheet needs attention", "issues": ex.issues}) from None
    except (ValueError, KeyError) as ex:
        raise HTTPException(422, {"message": str(ex).strip("'\""), "issues": [{"node": None, "message": str(ex).strip("'\"")}]}) from None


@app.get("/")
def root():
    return {"service": "tmt-backend", "docs": "/docs", "health": "/healthz"}


@app.get("/healthz")
def healthz():
    return {"status": "ready", "version": __version__, "plant_write": False, "simulation_only": True}


# ---- reference contract (section 13 of the specification) -------------------
@app.get("/api/v1/presets")
def presets():
    return process.presets()


@app.post("/api/v1/simulate")
def simulate(r: Recipe):
    return run(lambda: process.public(process.simulate(r)))


@app.post("/api/v1/sweep")
def sweep(q: SweepRequest):
    return run(lambda: {"cases": process.sweep(q.recipe, q.speeds, q.water), "simulation_only": True})


@app.post("/api/v1/mpc")
def run_mpc(q: MpcRequest):
    return run(mpc, q)


@app.post("/api/v1/fit")
def fit(q: FitRequest):
    return run(ml.fit_csv, q.csv_text)


@app.get("/api/v1/fit/template", response_class=PlainTextResponse)
def fit_template():
    return ml.synthetic_csv()


@app.post("/api/v1/calibrate")
def calibrate(q: CalibrateRequest):
    def go():
        m, s = calibrate_text(load_material("low_carbon"), q.csv_text)
        return {"material": m.__dict__ if hasattr(m, "__dict__") else {}, "stats": s, "applied": False}
    return run(go)


# ---- configurable plant ------------------------------------------------------
@app.get("/api/v1/plant/catalog")
def plant_catalog():
    return run(catalog)


@app.get("/api/v1/plant/presets")
def plants():
    return run(plant_presets)


@app.post("/api/v1/plant/validate")
def plant_validate(p: PlantIn):
    try:
        g = flowsheet.prepare(p.model_dump())
    except flowsheet.PlantError as ex:
        return {"valid": False, "issues": ex.issues}
    return {"valid": True, "issues": [], "order": g.order, "lines": [ln.id for ln in g.lines]}


@app.post("/api/v1/plant/solve")
def plant_solve(p: PlantIn):
    return run(lambda: flowsheet.public(flowsheet.solve(p.model_dump())))


@app.post("/api/v1/plant/benchmark")
def plant_benchmark(p: PlantIn):
    """Compare a solved plant with published ranges. Read-only."""
    return run(lambda: benchmark.benchmark(p.model_dump()))


@app.get("/api/v1/validation")
def model_validation():
    """Quench model against four published industrial bars, no fitting."""
    return run(benchmark.validation)


@app.get("/api/v1/references")
def reference_list():
    return run(references)


@app.post("/api/v1/plant/campaign")
def plant_campaign(q: CampaignRequest):
    return run(transient.campaign, q.plant.model_dump(), q.billets, q.seed, q.noise, q.stop_s)


@app.post("/api/v1/plant/dynamics")
def plant_dynamics(q: DynamicsRequest):
    return run(transient.dynamics, q.plant.model_dump(), q.duration_s, q.gap_s, q.disturbance)


@app.post("/api/v1/plant/supervise")
def plant_supervise(q: SuperviseRequest):
    return run(transient.supervise, q.plant.model_dump(), q.billets, q.target_C, q.fouling, q.inlet_step_C, q.noise_C, q.delay, q.dropout, q.seed)


@app.post("/api/v1/plant/sweep")
def plant_sweep(q: PlantSweepRequest):
    return run(transient.plant_sweep, q.plant.model_dump(), q.x, q.x_values, q.y, q.y_values)


@app.post("/api/v1/plant/genealogy")
def plant_genealogy(p: PlantIn):
    return run(lambda: quality.genealogy(flowsheet.solve(p.model_dump())))


@app.post("/api/v1/cut")
def cut(q: CutRequest):
    return run(transient.cut_plan, q.parent_m, q.orders, q.kerf_mm, q.head_tail_m, q.cut_C)


class ShadowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plant: PlantIn
    csv_text: str = Field(min_length=10, max_length=900_000)


class RuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    property: str = Field(max_length=40)
    unit: str = Field("", max_length=20)
    min: float | None = None
    max: float | None = None
    clause: str = Field("", max_length=60)
    source: str = Field("", max_length=120)


class QualityIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    rules: list[RuleIn] = Field(max_length=60)
    measured: dict[str, float] = Field(default_factory=dict)


@app.post("/api/v1/shadow/template", response_class=PlainTextResponse)
def shadow_template(p: PlantIn):
    try:
        return quality.shadow_template(flowsheet.solve(p.model_dump()))
    except ValueError as ex:
        raise HTTPException(422, {"message": str(ex)}) from None


@app.post("/api/v1/shadow/score")
def shadow_score(q: ShadowIn):
    return run(lambda: quality.score(q.csv_text, flowsheet.solve(q.plant.model_dump())))


@app.post("/api/v1/quality/check")
def quality_check(q: QualityIn):
    return run(quality.check_rules, [r.model_dump() for r in q.rules], q.measured)


@app.get("/api/v1/register")
def register():
    return {"features": FEATURES, "levels": ["reference simulation", "engineering model", "read-only shadow", "site integration"]}
