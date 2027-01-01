# Model card: residual correction

| Item | Value |
|---|---|
| Purpose | Shows how a bounded correction to a recovery reading is trained, tested by heat and kept out of the heat balance |
| Algorithm | Ridge, penalty 0.05, no intercept penalty, seed 713 |
| Training data | 300 synthetic points, 240 to fit and 60 held out. No plant data |
| Inputs | Diameter 8-32 mm, speed 5-32 m/s, water 70-450 m³/h per lane, inlet 820-1150 °C |
| Output | Correction in °C, limited to ±20 |
| Outside the box | Correction withheld, hybrid advice blocked |
| Effect | Changes the estimated reading only. Temperatures, ring depth and phases are untouched |
| Default | Off |
| Use on a plant | Not allowed. Needs plant heats, a later holdout, approval and an expiry date |
