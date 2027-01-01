# Specification coverage

Against "Master development prompt, TMT reinforcing bar mill digital twin", issue 1.0. State of version 1.1.0.

| Section | State | Not included |
|---|---|---|
| 2 Configuration | Built: unit graph, 33 types, several lines, IDs, limits | Shared drives, stand bypass switching, CAD import |
| 3 Tracking and balances | Built: per-billet ledgers, line integral, campaign ledger | Real encoder tracking, reversals |
| 4 Heating | Built: 2D section, scale, decarburisation, firing, hot, cold and direct routes | Skid-mark 3D correction, zone gas flow, charge scheduling optimiser |
| 5 Rolling | Built: box, oval, round, leader, slit; load, torque, speed, tension | Diamond, square, dog-bone; loopers; cobble dynamics; lane imbalance; knife wear |
| 6 Deformation history | Built: heat, grain, retained strain | Strain-induced precipitation |
| 7 Water and structure | Built: hydraulics, enthalpy bar, phases, tempering | r-theta and 3D corrections, pump transients, failed-nozzle maps |
| 8 Bed, cutting, quality | Built: bed, mixed-order cutting, rule pack form, tracking tree | Layered bars, bundle database, standard tables |
| 9 Data and learning | Built: reference ridge, grouped fit, shadow scoring, effectiveness filter | Moving-horizon estimator, boosted trees, calibrated intervals, model registry, drift monitor |
| 10 Control | Built: specified search exactly; comparison on a hidden plant with delay, noise, fouling, dropout | Setup and schedule optimiser, hardware in the loop, actuator lag, time-budget solver |
| 11 Energy and cost | Built | Fixed and variable split, time-varying grid factor |
| 12 Reference fixture | Built, all listed values reproduced | None |
| 13 API | Built | Job service, event store, site sign-in |
| 14 Desk | Built, 19 views, checked at 390, 1440 and 2560 px | Measured overlay on the quench chart |
| 15 Verification | Built: A1 to A10 and TMT tests; four published bars run without fitting | The original baseline files were not supplied, so no comparison with them |
| Added in 1.1.0 | Literature check, model options, reference list | Vanadium precipitation kinetics, liquid-scale acceleration, furnace delays and idling |
| 16 Deployment | Files, guide and CI built | Not deployed; no security or load test |
