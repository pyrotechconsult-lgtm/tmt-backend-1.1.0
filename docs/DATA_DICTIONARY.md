# Data dictionary

## Historian rows, long format

| Field | Meaning |
|---|---|
| site, line | Plant and line code |
| heat_id, billet_id, parent_id, parcel_id | Identity of the metal the reading belongs to |
| strand, stand, zone, position_m | Where it was measured |
| event_utc, available_utc | When it happened, and when it could first be used. Available must not be earlier than event |
| sequence | Running number |
| tag, value, unit | One of the tags below, a finite number, the exact unit |
| source, quality, uncertainty, calibration_id | Instrument, GOOD or other, standard uncertainty, calibration record |
| mode, recipe_version, roll_campaign, nozzle_campaign | Operating context |

Tags scored today: `discharge_C`, `finish_C`, `box_inlet_C`, `recovery_C` (unit C); `water_m3_h` (m3/h); `force_MN` (MN), `motor_kW` (kW), `speed_m_s` (m/s), these three by stand.

Rows are rejected for: unreadable value or time, non-finite value, unknown tag, unit mismatch, bad quality flag, available before event, timestamp reversal, a value frozen for more than five readings, or no matching stand.

## Laboratory samples: `examples/samples.csv`

sample_id, heat_id, billet_id, strand, cut_id, bundle_id, longitudinal_position, radial_position_mm, lab_id, measured_utc, released_utc, method, standard_ref, property, value, unit.

## Residual exercise: `examples/tmt_residual.csv`

heat_id, diameter_mm, speed_m_s, water_m3_h, finish_C (temperature entering the water-box model), model_peak_C, observed_peak_C. Heats oldest first, rows of one heat together.

## Units

Internal: SI with cold-equivalent lengths at 7850 kg/m³. Displayed: mm, mm², m, m/s, s, kg, t/h, MN, kN·m, kW, kWh/t, °C, bar gauge, m³/h, kg CO₂/t. Alloy content in mass percent. Fuel on lower heating value, gas volumes at 0 °C and 1 atm.
