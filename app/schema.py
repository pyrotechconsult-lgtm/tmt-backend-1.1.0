"""Typed request contracts. Every field is finite, bounded and unit-declared."""
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class Recipe(Strict):
    """Reference-simulation recipe (section 12 regression model)."""
    schema_version: Literal[1] = 1
    route: Literal["hot", "cold", "direct"] = "hot"
    side: float = Field(150, ge=80, le=250, description="billet side, mm")
    length: float = Field(12, ge=1, le=18, description="billet length, m")
    receipt_C: float = Field(780, ge=0, le=1300)
    transfer_s: float = Field(90, ge=0, le=3600)
    aim_C: float = Field(1130, ge=900, le=1280)
    max_minutes: float = Field(110, gt=0, le=400)
    efficiency: float = Field(0.55, gt=0.05, le=0.95)
    diameter: float = Field(16, ge=6, le=50, description="nominal bar, mm")
    stands: int = Field(18, ge=6, le=30)
    strands: int = Field(1, ge=1, le=5)
    speed: float = Field(14, gt=0.5, le=45, description="finishing speed, m/s")
    friction: float = Field(0.35, gt=0.05, le=0.8)
    force_limit: float = Field(5, gt=0, le=50, description="MN per stand")
    drive_limit: float = Field(2.5, gt=0, le=50, description="MW shaft per stand")
    carbon: float = Field(0.20, ge=0.02, le=0.6)
    manganese: float = Field(0.85, ge=0, le=2)
    chromium: float = Field(0.08, ge=0, le=2)
    nickel: float = Field(0.04, ge=0, le=2)
    moly: float = Field(0.01, ge=0, le=1)
    water: float = Field(220, gt=0, le=1000, description="m3/h per lane")
    water_C: float = Field(28, ge=2, le=60)
    box_m: float = Field(12, gt=0, le=60, description="wet length, m")
    pressure_bar: float = Field(9, gt=0, le=40)
    header_limit: float = Field(1100, gt=0, le=10000)
    bed_s: float = Field(420, gt=0, le=3600)
    scale_pct: float = Field(1, ge=0, le=6)
    crop_pct: float = Field(1.5, ge=0, le=15)
    cut_m: float = Field(12, gt=0.5, le=30)
    grid: float = Field(0.4, ge=0, le=2, description="kg CO2/kWh")
    fuel_kg_GJ: float = Field(56, ge=0, le=150)
    hybrid: bool = False


class SweepRequest(Strict):
    recipe: Recipe = Recipe()
    speeds: list[float] = Field(min_length=1, max_length=100)
    water: list[float] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _size(self):
        if len(self.speeds) * len(self.water) > 100:
            raise ValueError("speeds x water exceeds 100 cases")
        return self


class MpcRequest(Strict):
    recipe: Recipe = Recipe()
    target_C: float = Field(595, ge=300, le=900)
    target_area: float = Field(25, ge=0, le=90, description="% area below Ms")
    shock_C: float = Field(40, ge=-150, le=150)
    ticks: int = Field(8, ge=1, le=20)


class FitRequest(Strict):
    csv_text: str = Field(min_length=10, max_length=400_000)


class CalibrateRequest(Strict):
    mode: Literal["flat_specimen"] = "flat_specimen"
    csv_text: str = Field(min_length=10, max_length=400_000)


class NodeIn(Strict):
    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_\-]+$")
    type: str = Field(min_length=1, max_length=40)
    label: str | None = Field(None, max_length=60)
    params: dict[str, float | int | str | bool] = Field(default_factory=dict)


class EdgeIn(Strict):
    source: str = Field(max_length=40)
    target: str = Field(max_length=40)
    share: float = Field(1.0, gt=0, le=1)


class PlantIn(Strict):
    """A plant is a directed graph of unit operations plus product and steel data."""
    schema_version: Literal[1] = 1
    name: str = Field("Industry-X bar mill", max_length=80)
    chemistry: dict[str, float] = Field(default_factory=dict)
    product: dict[str, float | int | str] = Field(default_factory=dict)
    factors: dict[str, float] = Field(default_factory=dict)
    model: dict[str, float | int | str] = Field(default_factory=dict, description="Spread set, flow-stress law, scale law and plant correction factors")
    nodes: list[NodeIn] = Field(min_length=2, max_length=60)
    edges: list[EdgeIn] = Field(min_length=1, max_length=120)


class CampaignRequest(Strict):
    plant: PlantIn
    billets: int = Field(6, ge=1, le=30)
    seed: int = Field(713, ge=0, le=10_000_000)
    noise: float = Field(1.0, ge=0, le=3)
    stop_s: float = Field(0, ge=0, le=3600, description="mill stop inserted mid-campaign")


class SuperviseRequest(Strict):
    plant: PlantIn
    billets: int = Field(24, ge=4, le=60)
    target_C: float | None = Field(None, ge=300, le=900)
    fouling: float = Field(0.12, ge=0, le=0.5, description="hidden loss of spray effectiveness")
    inlet_step_C: float = Field(25, ge=-80, le=80)
    noise_C: float = Field(4, ge=0, le=30)
    delay: int = Field(1, ge=0, le=5, description="billets between action and reading")
    dropout: bool = False
    seed: int = Field(713, ge=0, le=10_000_000)


class PlantSweepRequest(Strict):
    plant: PlantIn
    x: str = Field(max_length=82, description="node_id.param or product.param")
    x_values: list[float] = Field(min_length=2, max_length=12)
    y: str | None = Field(None, max_length=82)
    y_values: list[float] = Field(default_factory=list, max_length=8)


class CutRequest(Strict):
    parent_m: float = Field(ge=5, le=4000)
    orders: list[dict[str, float]] = Field(min_length=1, max_length=8)
    kerf_mm: float = Field(5, ge=0, le=50)
    head_tail_m: float = Field(1.0, ge=0, le=20)
    cut_C: float = Field(200, ge=0, le=700)


class DynamicsRequest(Strict):
    plant: PlantIn
    duration_s: float = Field(0, ge=0, le=900, description="0 covers one full billet")
    gap_s: float = Field(5, ge=0, le=60)
    disturbance: Literal["none", "cold_skid", "roll_slip", "speed_step", "gap_step"] = "cold_skid"


def blocked(reason: str, **kw: Any) -> dict[str, Any]:
    return {"status": "blocked", "reason": reason, **kw}
