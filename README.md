# tmt-backend

Calculation service for the TMT bar mill digital twin. Python 3.12, FastAPI, NumPy, SciPy. Simulation only: there is no endpoint that can write to a plant.

## Run

```
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q                # 207 tests
python -m metaltwin --bench
python -m uvicorn app.main:app --port 8000
```

API pages: http://localhost:8000/docs. Deployment to Render: `docs/INSTALL.md`.

## Layout

| Path | Content |
|---|---|
| `app/main.py`, `app/schema.py` | HTTP layer and typed contracts |
| `app/process.py`, `radial.py`, `ml.py`, `control.py` | Fixed reference model and its regression values |
| `app/engine/` | Steel data, furnace, groove passes, bar with phase change, time-domain studies |
| `app/plant/catalog.py` | Unit types, parameters, materials, prices. Extend here |
| `app/plant/mill.py` | Physics handler for each mill unit |
| `app/plant/flowsheet.py` | Validation, execution, plant balances |
| `app/plant/presets.py` | Five starter plants |
| `app/benchmark.py`, `app/references.py` | Published ranges, four published bars, calibration order, reference list |
| `app/quality.py`, `app/register.py` | Shadow scoring, rule packs, tracking, evidence register |
| `metaltwin/` | Isolated flat-pass package (A1 to A10) |
| `docs/` | Technical manual, API, data dictionary, plant input register, gaps, verification |

Model options (spread set, flow-stress law, scale law, plant corrections) travel in the `model` object of a plant. Changes by version: `CHANGELOG.md`.

## Configuration

`ALLOWED_ORIGINS`: comma-separated desk addresses. `*` is ignored.

## Add a unit type

1. Add an entry to `UNITS` in `app/plant/catalog.py`.
2. For supply units, that is all: give its material, input rates and energy.
3. For mill equipment, write `handler(ctx, node, state)` in `app/plant/mill.py`, register it in `HANDLERS`, and book every loss with `remove()`.
4. Add it to a test flowsheet. `tests/test_plant.py` fails if a mill unit has no handler.
