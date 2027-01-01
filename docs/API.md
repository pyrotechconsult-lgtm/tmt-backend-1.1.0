# API

Base path `/api/v1`. JSON in and out. Unknown fields, non-finite numbers and out-of-range values return 422 with `detail.message` and `detail.issues`. Valid but infeasible studies return 200 with `status: "blocked"` and a reason. Body limit 1 MB. Full schemas: `/docs`.

| Method and path | Body | Returns |
|---|---|---|
| GET `/healthz` | none | version, `plant_write: false` |
| GET `/presets` | none | hot, cold, direct reference recipes |
| POST `/simulate` | recipe | furnace, passes, quench, summary, warnings, ml, `quality_release: false` |
| POST `/sweep` | recipe, speeds, water (up to 100 cases) | cases with violations |
| POST `/mpc` | recipe, target_C, target_area, shock_C, ticks | status, first_move or null, trace |
| POST `/fit` | csv_text (7-field residual schema) | held-out errors, `applied: false` |
| GET `/fit/template` | none | synthetic CSV |
| POST `/calibrate` | mode, csv_text (flat specimens) | material, stats, `applied: false` |
| GET `/plant/catalog` | none | unit types, parameter ranges, materials |
| GET `/plant/presets` | none | five starter plants |
| POST `/plant/validate` | plant | valid, issues, order |
| POST `/plant/solve` | plant | nodes, edges, lines, plant totals, warnings |
| POST `/plant/benchmark` | plant | published ranges with result and source per row, both flow-stress laws by stand, calibration order |
| GET `/validation` | none | four published bars: reported, modelled, errors |
| GET `/references` | none | reference list with DOI or link and how each was checked |
| POST `/plant/campaign` | plant, billets, seed, noise, stop_s | time ledgers |
| POST `/plant/dynamics` | plant, duration_s, disturbance | speed, torque, tension |
| POST `/plant/supervise` | plant, billets, fouling, inlet_step_C, noise_C, delay, dropout | three control methods compared |
| POST `/plant/sweep` | plant, x, x_values, y, y_values (up to 48 cases) | one row per case |
| POST `/plant/genealogy` | plant | synthetic tracking tree |
| POST `/cut` | parent_m, orders, kerf_mm, head_tail_m, cut_C | whole-number cut plan |
| POST `/shadow/template`, `/shadow/score` | plant; plant and csv_text | synthetic historian rows; errors by tag |
| POST `/quality/check` | rules, measured | state per rule, `quality_release: false` |
| GET `/register` | none | evidence register |

A plant:

```json
{"schema_version": 1, "name": "Industry-X", "chemistry": {"C": 0.2}, "product": {"side_mm": 150}, "factors": {}, "model": {"spread_set": "pass_specific"},
 "nodes": [{"id": "BUY", "type": "billet_purchase", "params": {}}, {"id": "RHF", "type": "reheat_furnace", "params": {}}],
 "edges": [{"source": "BUY", "target": "RHF", "share": 1}]}
```

`model` is optional. Names and limits are in `GET /plant/catalog` under `model`:

| Option | Values | Default |
|---|---|---|
| `spread_set` | `pass_specific`, `common_083`, `release_1_0` | `pass_specific` |
| `spread_factor` | 0.5 to 1.6 | 1 |
| `flow_stress` | `shida`, `misaka` | `shida` |
| `flow_factor` | 0.4 to 2.5 | 1 |
| `scale_law` | `furnace_1_0`, `laboratory_2012` | `furnace_1_0` |
| `scale_factor` | 0.2 to 5 | 1 |
| `rim_hardness_factor` | 0.5 to 1.3 | 1 |
| `uts_factor` | 0.6 to 1.3 | 1 |

`share` is the fraction of the receiving unit's demand met by that connection. Complete examples are in `examples/`.
