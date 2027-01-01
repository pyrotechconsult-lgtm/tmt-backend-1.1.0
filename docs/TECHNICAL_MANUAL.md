# TMT bar mill digital twin: technical manual

Issue 1.1, 1 January 2027. Software version 1.1.0. Replaces issue 1.0, which stays valid for version 1.0.0. Extractmet Private Limited, incubated at IIT Madras Research Park. Plant identity in all examples: Industry-X.

## 1. What this system is

The twin follows steel from ore or purchased billet to accepted, bundled reinforcing bar. It has two calculation layers, one operator desk and one API.

- The **engineering layer** solves your flowsheet. It heats the billet in two dimensions, rolls it through individually calculated grooves, quenches it with phase change, cools it on the bed, cuts it and closes the steel, element and heat ledgers.
- The **reference layer** is the small fixed model from the master specification. It exists to prove that the software reproduces known numbers. It does not depend on your flowsheet.

Three statements govern everything that follows.

1. Every coefficient and equipment value shipped with the software is a demonstration value. Results become plant predictions only after the calibration steps in section 11.
2. The system reads and calculates. It has no endpoint that can write to a plant, and `quality_release` is always false.
3. Where the model has no basis for a number it returns "n/a" and says why. Elongation, bend, rebend, weldability and fatigue are in this group.

### What changed in version 1.1.0

This version brings in the findings of a literature study on quenched and self-tempered bar.

| Change | Why | Effect on the integrated plant |
|---|---|---|
| Spread coefficients corrected | Version 1.0.0 held the oval and round values the wrong way round | Finishing temperature 1,072 to 1,068 °C, mill power 74.0 to 72.7 kWh/t, stand elongation 1.09-1.48 to 1.16-1.44 |
| Second flow-stress law added | Shida and Misaka are both in use and disagree | Misaka raises mill power to 79.1 kWh/t and finishing temperature to 1,090 °C |
| Second scale law added | Laboratory data at three temperatures were found | Furnace scale loss 0.73 % with the furnace law, 0.52 % with the laboratory law |
| Liquid scale warning added | Fayalite melts near 1,177 °C when silicon is about 0.2 % or more | One warning on the default furnace settings |
| Plant correction factors added | Calibration should not require editing code | None until you enter a value |
| Literature check added | Results need something outside the software to stand against | New desk view and three API calls |

The water box law was tested against four published bars and left unchanged. To repeat a version 1.0.0 result, set **Spread coefficients** to "As in version 1.0.0" in **Steel and product**.


## 2. How it is put together

| Part | Technology | Role |
|---|---|---|
| tmt-backend | Python 3.12, FastAPI, NumPy, SciPy | All calculation and validation |
| app/process, radial, ml, control | Plain Python | Reference layer |
| app/engine | Plain Python | Steel data, furnace, passes, bar, transients |
| app/plant | Plain Python | Unit catalogue, flowsheet solver, mill handlers, starter plants |
| metaltwin | Plain Python | Isolated flat-pass package for tests A1 to A10 |
| tmt-frontend | HTML, CSS, JavaScript modules, Three.js 0.188.0 | Operator desk, static files only |

The calculation modules know nothing about HTTP or files. Each request carries its complete plant, so two users cannot affect each other. Identical requests return identical bytes.

## 3. Adapting it to another plant

A plant is a directed graph of units. Nothing in the solver assumes a particular works.

1. Open **Flowsheet** and choose the nearest starter plant.
2. Add, remove or reconnect units. Placing a unit "after" another inserts it in that connection.
3. Select each unit and enter its dimensions, capacity and operating values. Every field has a unit and an allowed range.
4. Enter billet size, steel analysis, output target, model options, emission factor and prices in **Steel and product**.
5. Save the flowsheet as a file. That file is the plant definition and can be reopened anywhere.

| Starter plant | Units | Line | Rate, t/h | Yield, % | Mill power, kWh/t | Mill fuel, GJ/t |
|---|---|---|---|---|---|---|
| Integrated BF-BOF, 75 % hot charge | 26 | 16 mm, 1 strand | 79.5 | 96.5 | 73 | 0.49 |
| Coal DRI and induction furnace, direct rolling | 18 | 12 mm, 1 strand | 41.5 | 96.8 | 113 | 0 |
| Gas DRI and EAF, slit rolling | 19 | 12 mm, 2 strands | 86.3 | 96.6 | 70 | 0.27 |
| Stand-alone re-roller, cold charge | 14 | 12 mm, 1 strand | 35.2 | 96.3 | 88 | 1.30 |
| Two-line complex | 31 | 10 mm x 3 and 32 mm | 86.6 and 118 | 96.5 and 95.6 | 59 | 0.75 |

These are simulated values with demonstration inputs.

The catalogue has 33 unit types. To add a new one, write its entry in `app/plant/catalog.py`. Supply units need only consumption rates. Mill equipment also needs a handler function in `app/plant/mill.py` that takes the billet state and returns it changed, with its losses booked. The desk picks up new units and their input forms without any frontend change.


## 4. Iron, steel and billet supply

Each supply unit has input rates in t/t, electricity, fuel, water and capacity. The solver works backwards from the bar target:

- demand on each unit = sum of what its customers need;
- a material with no connected supplier is purchased;
- iron in slag, dust and scale = iron charged minus iron in product;
- process CO₂ = (carbon charged minus carbon in product) x 44.01/12.011.

By-product iron and carbon are found by difference, so this balance cannot detect a wrong input rate unless the difference turns negative. When it does, the unit raises a warning. Enter measured consumption to make the check meaningful.

The bottleneck is the unit with the highest utilisation. Feasible output is the target divided by that utilisation when it exceeds one.

For the caster the model adds solidification. Liquid core length L = v (D/2K)², with D the billet side and K the solidification constant in mm/√min. A core longer than the support length raises a warning.

## 5. Billet heating

### 5.1 Conduction

The billet section is solved with conservative control volumes: ρ ∂H/∂t = ∇·(k∇T). H is enthalpy in J/kg, including the heat of transformation to austenite. Top, bottom and side faces have separate exposure. The side view factor follows the crossed-strings rule for a slot of depth s and gap g: F = √(1 + (s/g)²) − s/g.

Inward flux is q = ε F σ (T_z⁴ − T_s⁴) + h_g (T_z − T_s), and the surface temperature comes from a flux balance across the last half cell.

Residence time is not an input. It follows from billets inside the furnace divided by the rate at which the connected mills take them.

### 5.2 Oxidation, decarburisation, dissolution

| Phenomenon | Law used | What to calibrate |
|---|---|---|
| Scale growth | x² = ∫2k_p dt, k_p = 6.1x10⁻⁵ f(O₂) exp(−169452/RT) m²/s, or the laboratory law of section 5.3 | Scale correction, from weighed billets |
| Oxidation drive | ΔG° and equilibrium pO₂ for Fe, Mn, Si, Cr, C, Ni | Furnace oxygen reading |
| Decarburised depth | Carbon diffusion in austenite, D = 2.343x10⁻⁵ exp(−148000/RT), less metal recession | Metallographic depth |
| Nb(C,N), VN | Solubility product with diffusion-limited particle shrinkage | Particle size, extraction data |

Scale is booked as metal lost (iron, manganese, silicon) and oxygen gained, separately.

### 5.3 Scale, hearth slag and the 1,177 °C limit

A rolling mill has no refining slag. What collects on the hearth is molten scale, mostly iron oxide with iron silicate (fayalite).

- **Two growth laws.** The furnace law of version 1.0.0 is the default. The laboratory law uses oxygen uptake measured at 1,000, 1,100 and 1,200 °C in 6 % oxygen on steels with 0.18 and 0.32 % carbon (Abuluwefa 2012), exact at those points and interpolated between them.
- **Why the furnace law stays the default.** It gives 0.62 to 0.88 % loss on the starter plants, near the 0.6 to 0.8 % quoted for improved Indian furnaces. The laboratory law gives 0.41 to 0.61 %, because dry test gas has no water vapour or carbon dioxide and laboratory scale does not crack. Neither law is calibrated for your furnace.
- **Liquid fayalite.** Above about 1,177 °C, steel with roughly 0.2 % silicon or more can form a liquid layer under the scale. It speeds oxidation, makes descaling harder and feeds hearth build-up. Phosphorus lowers the melting point. The desk reports the hottest skin and the minutes above the limit. It does not add an acceleration factor, because no value fit for general use was found.

| Heating zone, integrated plant | Hottest skin, °C | Time above 1,177 °C, min | Scale loss, % | Fuel, GJ/t | Discharge mean, °C |
|---|---|---|---|---|---|
| 1,200 °C | 1,190 | 12.3 | 0.73 | 0.471 | 1,137 |
| 1,185 °C | 1,175 | 0 | 0.70 | 0.471 | 1,135 |

In this model a 15 °C lower zone setting leaves the liquid range at almost no cost. Your zone thermocouples will not read skin temperature, so the setting needs a billet trial.

### 5.4 Firing

Combustion is solved by atom balance for six fuels. Flame temperature, flue gas analysis and CO₂ per GJ follow. Wall loss is conduction through refractory and insulation in series with convection and radiation from the shell, iterated to a shell temperature.

Fuel rate is the unknown in the furnace heat balance, so that balance closes by construction. Its value is as a fuel prediction to compare with the meter.


## 6. Rolling

### 6.1 Grooves

Box passes rough the billet. Oval and round passes follow in pairs. A leader and a slit pass precede the last pair when the line is slitting, for two to five strands. The groove set is designed once at nominal conditions, then the actual gap trim changes height, width, area and every later stand.

Spread follows the Shinokura-Takai form: W₁ = W₀ [1 + γ L/(W₀ + 0.5H₀) · A_h/A₀]. The removed area A_h and the projected contact area are integrated from the overlay of the incoming section on the groove, not assumed.

| Pass | γ in 1.1.0 | γ in 1.0.0 | Basis |
|---|---|---|---|
| Round into oval | 0.97 | 0.83 | Published pass-by-pass value, two secondary sources agree |
| Square or slit section into oval | 0.92 | 0.83 | Same table |
| Oval into round | 0.83 | 0.97 | Published pass-by-pass value, two secondary sources agree |
| Box, leader, slit | 0.55, 0.60, 0.45 | same | Demonstration values, no published pair found |

The 1982 abstract gives one common value of 0.83 for all tested passes. That option is offered too. The original paper could not be opened, so treat the pass-by-pass set as the best available start and correct it with cold samples from a stopped mill.

### 6.2 Load, torque, power

- Flow stress: Shida's equation in temperature, strain, strain rate and carbon, or Misaka's with an alloy factor for Mn, V, Mo and Ni. Misaka needs absolute temperature; one recent paper states °C, which does not fit the equation. On the integrated plant Misaka is 11 to 28 % higher, 16 % on average. Your stand loads decide. Strain rate above 100 per second in the last stands is an extrapolation in both.
- Load: F = k_m Q_p A_projected, with Q_p a function of contact length over mean height.
- Torque: G = 2 F λ L with λ = 0.45, and power = G ω. Ideal work is shown beside it. In slit passes, where knife contact is not resolved, power is set from work and marked as such.
- Forward slip from the neutral angle, working diameter from mean groove depth, speed from constant mass flow.

Limits checked at every stand: motor power, load, bite angle, overfill, underfill. The first stand that cannot roll is named.

### 6.3 Temperature and grain

Each bite adds deformation heat and removes roll-contact heat. Each gap loses heat by radiation and convection on the true perimeter. The radial profile is carried from stand to stand in mass coordinates.

Austenite grain follows static and metadynamic recrystallisation and grain growth in the Hodgson-Gibbs and Sellars forms. Unsoftened strain is carried to the next stand.


## 7. Water quench, self-tempering and structure

The bar is solved as concentric rings with an implicit enthalpy scheme. Water banks and dry gaps are marched separately.

- **Hydraulics.** All banks share one header: Q = K√p and p = p₀[1 − 0.35(Q/Q_r)²]. Flow and pressure cannot be chosen independently.
- **Heat transfer.** h = h_ref · e · (q/220)^0.68 · (p/9)^0.08 · f(T_s), where f is a boiling-regime shape and e is spray effectiveness. h_ref and e are the two numbers to identify from plant temperature histories. Section 12 shows how the default law performs on published bars.
- **Transformation.** Ferrite, pearlite and bainite follow Li-type rate equations on remaining austenite. Martensite follows Koistinen-Marburger on the lowest temperature reached, with local carbon enrichment. Martensite never disappears on reheating.
- **Tempering.** The Hollomon-Jaffe parameter is accumulated along the actual path.

The auto recipe finds the fewest banks that reach the aim recovery at 75 % valve opening or less, then trims the valve. The reserve is what lets supervisory control act.

Three different ring numbers are reported and must not be mixed: area cooled below Ms, martensite formed, and the rim measured by macroetch. The third needs your laboratory.

Strength is a screening estimate. Core strength uses the Gladman form, the rim uses hardness conversion, and the section is combined at equal strain. On four published bars it reads tensile strength 65 to 123 MPa high (section 12).



## 8. Cooling bed, cutting, accounts

Time on the bed is notches x bed length / (speed x strands). Cutting uses whole bars. A separate planner solves mixed order lengths as a bounded whole-number problem with thermal contraction.

The steel ledger per billet is: billet = accepted bar + scale metal + crops + tails + cobbles + rejects + samples + carbon to gas. Each of 14 elements has the same ledger.


| Balance | What its closure shows |
|---|---|
| Steel and element ledgers, per billet | Every removal was booked once. It does not prove the loss rates are right |
| Bar heat, first stand to end of bed | Stored heat matches the sum of boundary heat and work over all steps, including transformation heat |
| In-mill steel in time trends | A line integral agrees with separate in and out counters |
| Furnace heat | Nothing by itself: the fuel rate is solved from it. Compare it with the fuel meter |
| Momentum | Nothing by itself: roll thrust is derived from speed gain |
| Plant iron and carbon | Only that no unit gives out more than it receives, since by-product streams are by difference |

## 9. Time-domain studies

**Time trends** run a sequence of billets with seeded variation between and along billets. The operating point comes from the full model and the temperature sensitivity from one extra full solve. Mass, heat, energy, CO₂ and eight elements are followed at every step.

**Speed and tension** integrates drive speed, torque and tension in every span through threading, steady rolling and tail-out. Tension obeys dσ/dt = (E v/L)(speed mismatch + slip response) with slow minimum-tension trim. Drive constants are demonstration values.

## 10. Supervisory control

The study compares three ways of running the water box against a hidden plant with spray fouling, an inlet temperature step, pyrometer noise and delayed readings. The hidden plant is the phase-change bar model. The controller sees only the readings.

The controller holds a local gain model, estimates a constant offset and the spray effectiveness, and searches two valve moves and one speed trim. If the inlet reading is lost it returns NO_PROPOSAL and holds.

| Method, 24 billets | RMS error, °C | Worst, °C | Outside ±15 °C | Mean water, m³/h |
|---|---|---|---|---|
| No action | 22.0 | 28.2 | 16 | 448 |
| Operator rule | 11.2 | 24.9 | 4 | 530 |
| Predictive control | 4.1 | 10.3 | 0 | 581 |

Predictive control bought its accuracy with about 30 % more water than no action and 0.7 % lower mean speed. This is one simulated case. It is not evidence of savings in a plant.


## 11. Calibration order for a real mill

First settle the instruments: weighbridge, billet dimensions, encoder speeds and pyrometer offsets. Then fit one thing at a time and keep later heats aside for testing. Split data by heat, never by random rows, because bars of one heat resemble each other.

The order below ranks by effect on bar quality. Where a fit needs an earlier stage to be right, such as the temperature entering the water box, do that stage first.

| Order | Parameter | Measurement | Where to enter it |
|---|---|---|---|
| 1 | Water box heat transfer by size, flow and water temperature | Pyrometers at box exit and bed entry, flow logs, etched rim | Water quench box: reference heat transfer, spray effectiveness |
| 2 | Strength against recovery temperature, size and steel | Tensile tests tagged with heat and recovery | Model options: rim hardness, tensile |
| 3 | Furnace radiation by zone, skid loss | Billet with thermocouples, skid water | Furnace: emissivity, bottom factor, skid loss |
| 4 | Scale growth, descaling | Billets weighed in and out | Model options: scale law and correction |
| 5 | Forward slip, section area | Motor speeds, hot gauge | Mill blocks: friction, gap trim |
| 6 | Flow stress by stand | Stand load or motor power | Model options: law and correction |
| 7 | Temperature rise in finishing | Pyrometers before and after | Follows from 5 and 6 |
| 8 | Spread | Cold samples from a stopped mill | Model options: set and correction |
| 9 | Recrystallisation, grain growth | Double-hit tests, quenched samples | `engine/passes.py` |
| 10 | Roll wear | Groove profiles against tonnage | Not modelled |

Do not fit spray effectiveness and pyrometer offset from one pyrometer. They give the same signature.

## 12. Literature check

The **Literature check** view sets the solved plant against published ranges. Each row names its source and the type of evidence: plant data, regulation, supplier claim, laboratory, or a typical range for which no primary source was found. Ranges are entered as published and were not widened to make a starter plant pass.


| Starter plant | Inside | Outside | Main reasons for values outside |
|---|---|---|---|
| Integrated, hot charge | 10 | 4 | Share below Ms, largest stand elongation, low furnace fuel, skin above 1,177 °C |
| Induction furnace, direct rolling | 6 | 4 | Share below Ms, water heat transfer, stand elongation, forward slip |
| EAF, two-strand slit | 9 | 4 | Share below Ms, stand elongation, low furnace fuel, skin above 1,177 °C |
| Re-roller, cold charge | 9 | 5 | Share below Ms, martensite, stand elongation, forward slip, skin above 1,177 °C |
| Two-line complex | 17 | 9 | As above, and 3.5 s in water for the 32 mm bar against 1.7 s |

A value inside a range is ordinary, not proven. A value outside can be a real feature of the plant, as with low furnace fuel under hot charging.

### 12.1 Four published bars

Ahmed and others (2021) report speed, water flow, time in water and results for two steels at 20 and 32 mm from an industrial mill. The cases were run with the version 1.0.0 water law, fixed before the paper was found.

| Quantity | Bars | Mean error | Root mean square | Largest |
|---|---|---|---|---|
| Hardened depth, mm | 4 | -0.04 | 0.11 | -0.15 |
| Self-tempering temperature, °C | 4 | +25 | 31 | +51 |
| Tempered martensite, % | 4 | -6.3 | 6.5 | -7.9 |
| Yield strength, MPa | 4 | -11 | 25 | -49 |
| Tensile strength, MPa | 4 | +96 | 98 | +123 |
| Core hardness, HV | 4 | +28 | 31 | +45 |
| Rim hardness, HV | 2 | +97 | 97 | +98 |


- **Depth is good without fitting**, so the water law was left alone. An overall heat transfer near 50 to 56 kW/m²K came out of the flow-based law for these bars.
- **Yield looks better than it is.** Three bars agree within 4 MPa, but the modelled rim is too hard and holds too little martensite. Those errors cancel. They may not cancel on your steel.
- **Tensile strength is high on every bar.** A factor of 0.86 would centre them. Predicting each bar from the other three leaves errors up to 41 MPa. The factor is offered, not applied.
- **The 32 mm vanadium bar is missed by 49 MPa in yield.** Precipitation during self-tempering is represented only by a simple term.
- **A quoted value does not fit its own paper.** Heat transfer of 15 kW/m²K, cited for 16 mm bars, gives less than a third of the depth reported on 20 mm bars.
- Assumed: uniform 1,000 °C entry, 30 µm austenite, 12 bar header, still air after the box. Rim hardness of the B500B bars is left out because the paper gives two different sets.

### 12.2 Where published sources disagree

| Topic | Disagreement | What the twin does |
|---|---|---|
| Spread coefficient | One value of 0.83, or 0.83 to 1.06 by pass | Pass set by default, common value selectable |
| Misaka temperature | Kelvin in two papers, °C in one | Kelvin |
| VN solubility | 3.46 − 8330/T and 3.63 − 8700/T, with others | Uses the first, shows both solution temperatures |
| Box heat transfer | 15 kW/m²K for 16 mm, about 50 needed for 20 mm | Flow-based law, calibrate first |
| Scale growth | Furnace losses above laboratory rates | Both laws, one correction |
| Recrystallisation constants | Repeated with sign and rounding differences | Unchanged, original not opened |

### 12.3 Service properties reported for this process

Simon, Economopoulos and Nilles (1984) compared quenched and self-tempered bar at a carbon equivalent of 0.30 with conventional bar at 0.61. Figures are mandrel to bar diameter ratios; lower is better.

| Test | Quenched and self-tempered | Conventional |
|---|---|---|
| Bend, 180° | 0.5 | 3 |
| Rebend after ageing | 3.2 | 6 |
| Bend after butt weld | 4.0 | 15 |
| Bend after cross weld | 7.0 | 20 or more |

The same paper reports one year of production, about 300,000 t, at a mean yield of 480 MPa with a standard deviation below 30 MPa. The twin predicts none of these service properties.

## 13. Evidence so far

| Check | Result |
|---|---|
| Backend tests | 207 of 207 passed |
| Specification regression table | All listed values reproduced within rounding |
| Randomised cases | 1,000 reference recipes and 1,000 flat-pass sequences, no non-finite value |
| Frontend unit tests | 6 of 6 passed |
| Browser checks at 390, 1440 and 2560 px | 82 of 82 passed |
| Quench grid and time-step refinement | Recovery peak within 5 °C of a 36-ring, half-step run |
| Four published bars, no fitting | Depth within 0.15 mm, recovery within 51 °C, yield within 49 MPa, tensile up to 123 MPa high |
| Version 1.0.0 results with its spread set | Repeated on four starter plants |
| Full plant solve, integrated plant | 0.9 s on a 2-core cloud machine |
| Supervisory comparison, 24 billets | 4.3 s on the same machine |

Not done: deployment to Render or GitHub, any comparison with measurements from your plant, load testing, security review. The earlier files `rolling_twin_compact.pdf` and `table_20261218.csv`, and the earlier `tmt-backend.zip` and `tmt-frontend.zip` named in the specification, were not supplied. The A1 to A10 package was therefore written from the task descriptions in the specification.

## 14. Known limits

- Groove shapes are box, oval, round, leader and slit. Diamond, square and dog-bone passes, and imported CAD profiles, are not included.
- The bar is axisymmetric after the first stand. Ribs, off-centre bars and lane imbalance are not resolved.
- Interstand loops and loopers are not modelled.
- Zone temperatures are effective values. Zone-by-zone gas flow is not solved.
- Mixed hot and cold charging uses the average enthalpy. Run the cold case alone to check the worst billet.
- Ferrite grain and hardness forms were fitted on slower cooling than a bar core sees in the water box. The rate passed to them is capped at 30 °C/s.
- Furnace fuel is a steady-state figure. Delays, idling and start-up are left out, so expect a yearly average to be higher.
- User accounts, rate limits and audit storage are not included. Keep confidential plant data off a public deployment.

### Ways the twin can mislead

| Situation | What you would see | Safeguard |
|---|---|---|
| Pyrometer reads scale or steam, not steel | A steady offset that looks like weak spray | Check the pyrometer before fitting spray effectiveness |
| Water unevenly shared between slit strands | Average is right, one strand is not | Etch and test every strand |
| Head and tail ends | Ends cooler or uncooled, outside the steady result | Crop rules and end tests |
| Model fitted on one size | Good fit, poor prediction on other sizes | Hold out whole sizes and heats |
| Worn nozzles or grooves | Slow drift of the corrections | Refit on a schedule and plot the corrections |

## 15. Path to the plant

| Gate | What must be shown | Decision owner |
|---|---|---|
| Offline software | Tests, fixtures, known limits | Done by the developer |
| Historical qualification | Held-out heats within signed limits, by size and route | Process head |
| Read-only shadow | Timing, tracking and no-write evidence; operator review | Process and automation heads |
| Advisory use | Signed operating windows, trials, rollback rehearsal | Mill management |
| Local control project | Risk assessment, OEM review, interlocks, site acceptance | Plant, OEM and automation supplier |

Where the twin sits among plant systems:

| Level | Holds | Role of the twin |
|---|---|---|
| 0 and 1 | Sensors, drives, valves, interlocks | None. Never written to |
| 2 | Furnace, speed and quench set-point models | Compares and proposes, read-only |
| 3 | Production orders, tracking, quality records | Receives identities and results through an approved export |

ISO 23247 gives a vocabulary for manufacturing twins: billet, furnace, stand, water box and bed are the observed elements. IEC 62443 covers zoning and access on the automation network. This package has not been assessed against either.

Nothing in this package can actuate equipment. Closed-loop control is a separate site project inside the plant's own automation network.

## 16. References

**read**: the document was opened and the quoted values seen in it. **record**: title, authors and DOI confirmed in the Crossref registry, values reached through another source. **study**: taken from the literature study, document not opened again. Check any value against the original, with units and range, before using it in a qualified version.

1. Simon P., Economopoulos M., Nilles P. Tempcore, an economical process for the production of high quality rebars. MPT Metallurgical Plant and Technology 3/84, 80-93, 1984. [link](https://www.old.crmgroup.be/sites/default/files/downloads/2018-10/tc-economical_process.pdf), no DOI found. Checked: read. Used for: yield against self-tempering temperature, control levers, yield scatter, bend comparison.
2. Ahmed E., Ibrahim S., Galal M., Elnekhaily S., Allam T. Microstructure and mechanical properties of V-alloyed rebars subjected to Tempcore process. Metals 11(2), 246, 2021. [doi:10.3390/met11020246](https://doi.org/10.3390/met11020246). Checked: read. Used for: four industrial cases used to test the quench model; quoted heat transfer of 15 and 40 kW/m²K.
3. Park C., Yi H., Kim Y., Han S., Lee T., Moon Y. Tempcore process simulator to analyze microstructural evolution of quenched and tempered rebar. Applied Sciences 9(14), 2938, 2019. [doi:10.3390/app9142938](https://doi.org/10.3390/app9142938). Checked: record. Used for: model structure for quench and self-tempering.
4. Park C., Bae S., Cho J., Lee H., Kim Y., Moon Y. Corrugated cooling unit for accelerated cooling of rebar subjected to Tempcore process. Applied Thermal Engineering 167, 114699, 2020. [doi:10.1016/j.applthermaleng.2019.114699](https://doi.org/10.1016/j.applthermaleng.2019.114699). Checked: record. Used for: cooler geometry raises heat transfer.
5. Sankar I., Mallikarjuna Rao K., Gopala Krishna A. Prediction of heat transfer coefficient of steel bars subjected to Tempcore process using nonlinear modeling. Int. J. Advanced Manufacturing Technology 47, 1159-1166, 2010. [doi:10.1007/s00170-009-2240-3](https://doi.org/10.1007/s00170-009-2240-3). Checked: record. Used for: variables that control box heat transfer.
6. Akbarpour M., Mashhuriazar A., Daryani M. Experimental and numerical investigation on the effect of the Tempcore process parameters on microstructural evolution and mechanical properties of dual-phase steel reinforcing rebars. Metals and Materials International 27, 4074-4083, 2021. [doi:10.1007/s12540-020-00840-4](https://doi.org/10.1007/s12540-020-00840-4). Checked: record. Used for: influence of water pressure and time.
7. Khalifa H., Megahed G., Hamouda R., Taha M. Experimental investigation and simulation of structure and tensile properties of Tempcore treated rebar. J. Materials Processing Technology 230, 244-253, 2016. [doi:10.1016/j.jmatprotec.2015.11.023](https://doi.org/10.1016/j.jmatprotec.2015.11.023). Checked: record. Used for: B500B parameter windows.
8. Choi W., Won S., Kim G., Kang N. Artificial neural network modelling of the effect of vanadium addition on the tensile properties and microstructure of high-strength Tempcore rebars. Materials 15(11), 3781, 2022. [doi:10.3390/ma15113781](https://doi.org/10.3390/ma15113781). Checked: record. Used for: vanadium effect, learning on plant data.
9. Murta R., de Moura E., Barreto G. Mechanical properties prediction in rebar using kernel-based regression models. Ironmaking & Steelmaking 49(10), 1011-1020, 2022. [doi:10.1080/03019233.2022.2075691](https://doi.org/10.1080/03019233.2022.2075691). Checked: record. Used for: learning on plant data.
10. Tsegaw A., Fente T., Paramasivam V. Optimizing process parameters using RSM to increase the strength and ductility of B500BWR TMT rebar. Journal of Engineering 2025, 7671282, 2025. [doi:10.1155/je/7671282](https://doi.org/10.1155/je/7671282). Checked: record. Used for: trial design for the water box.
11. Karroum M., Abbas M., Ramadan A., Gepreel M. Effect of normal ageing in bundle on the mechanical properties of Tempcore treated reinforcing steel rebar. Manufacturing Technology 24(5), 779-790, 2024. [doi:10.21062/mft.2024.088](https://doi.org/10.21062/mft.2024.088). Checked: record. Used for: ageing between bundling and test.
12. Shinokura T., Takai K. A new method for calculating spread in rod rolling. J. Applied Metalworking 2(2), 94-99, 1982. [doi:10.1007/BF02834206](https://doi.org/10.1007/BF02834206). Checked: record. Used for: spread equation; one common coefficient of 0.83 in the abstract.
13. Shinokura T., Takai K. Spread characteristics and its mathematical models in rod rolling. Tetsu-to-Hagane 67(15), 2477-2482, 1981. [doi:10.2355/tetsutohagane1955.67.15_2477](https://doi.org/10.2355/tetsutohagane1955.67.15_2477). Checked: record. Used for: spread by pass type.
14. Anonymous pass-design lecture. Roll pass design in continuous bar mills. Slide set quoting Shinokura and Takai. [link](https://www.slideshare.net/slideshow/roll-pass-design-in-continuous-bar-mills-48289480/48289480), no DOI found. Checked: read. Used for: pass-by-pass spread coefficients (secondary source).
15. Rashad M., Magdi A., Ahmed M., Metwalli S. Optimal design of round-oval-round roll pass for the steel bar rolling process. J. Engineering and Applied Science 71, 224, 2024. [doi:10.1186/s44147-024-00567-8](https://doi.org/10.1186/s44147-024-00567-8). Checked: record. Used for: validity range of flow-stress laws in round-oval-round passes.
16. Nalawade R., Marje V., Balachandran G., Balasubramanian V. Effect of pass schedule and groove design on the metal deformation of 38MnVS6 in the initial passes of hot rolling. Sadhana 41(1), 111-124, 2016. [doi:10.1007/s12046-015-0457-4](https://doi.org/10.1007/s12046-015-0457-4). Checked: read. Used for: misaka flow stress with alloy factor, temperature in kelvin.
17. Kirihata A., Siciliano F., Maccagno T., Jonas J. Mathematical modelling of mean flow stress during the hot strip rolling of multiply-alloyed medium carbon steels. ISIJ International 38(2), 187-195, 1998. [doi:10.2355/isijinternational.38.187](https://doi.org/10.2355/isijinternational.38.187). Checked: record. Used for: misaka equation written with absolute temperature.
18. Khan, Ataya, Elgammal, Essa. Reduced slit rolling power in rebar steel production. Materials 16(5), 2104, 2023. [doi:10.3390/ma16052104](https://doi.org/10.3390/ma16052104). Checked: record. Used for: slit pass power; states the Misaka temperature in °C, which does not fit the equation.
19. Hodgson P., Gibbs R. A mathematical model to predict the mechanical properties of hot rolled C-Mn and microalloyed steels. ISIJ International 32(12), 1329-1338, 1992. [doi:10.2355/isijinternational.32.1329](https://doi.org/10.2355/isijinternational.32.1329). Checked: record. Used for: recrystallisation and grain size. Abstract seen; constants not checked in the original.
20. Orend J., Hagemann F., Klose F., Maas B., Palkowski H. A new unified approach for modeling recrystallization during hot rolling of steel. Materials Science and Engineering A 647, 191-200, 2015. [doi:10.1016/j.msea.2015.08.085](https://doi.org/10.1016/j.msea.2015.08.085). Checked: record. Used for: form of the recrystallisation equations.
21. Shkatov V., Mazur I. Modeling the dynamic recrystallization and flow curves using the kinetics of static recrystallization. Materials 12(18), 3024, 2019. [doi:10.3390/ma12183024](https://doi.org/10.3390/ma12183024). Checked: record. Used for: recrystallised grain size form.
22. Kawulok P., Opela P., Schindler I., Kawulok R., Rusz S., Sauer M., Konecna K. Hot deformation behavior of non-alloyed carbon steels. Materials 15(2), 595, 2022. [doi:10.3390/ma15020595](https://doi.org/10.3390/ma15020595). Checked: record. Used for: activation energy against carbon.
23. Koistinen D., Marburger R. A general equation prescribing the extent of the austenite-martensite transformation in pure iron-carbon alloys and plain carbon steels. Acta Metallurgica 7, 59-60, 1959. [doi:10.1016/0001-6160(59)90170-1](https://doi.org/10.1016/0001-6160(59)90170-1). Checked: record. Used for: martensite fraction.
24. Wong. Modelling the stability and transformation kinetics of retained austenite in steels. Materials Science and Technology 38(11), 676-688, 2022. [doi:10.1080/02670836.2022.2063539](https://doi.org/10.1080/02670836.2022.2063539). Checked: record. Used for: review that restates the martensite equation.
25. Li M., Niebuhr D., Meekisho L., Atteridge D. A computational model for the prediction of steel hardenability. Metallurgical and Materials Transactions B 29, 661-672, 1998. [doi:10.1007/s11663-998-0101-3](https://doi.org/10.1007/s11663-998-0101-3). Checked: record. Used for: diffusional transformation rates.
26. Abuluwefa H. T. Kinetics of high temperature oxidation of high carbon steels in multi-component gases approximating industrial steel reheat furnace atmospheres. Proc. International MultiConference of Engineers and Computer Scientists (IMECS 2012), 1664-1668, 2012. [link](https://www.iaeng.org/publication/IMECS2012/IMECS2012_pp1664-1668.pdf), no DOI found. Checked: read. Used for: measured scale growth constants at 1000, 1100 and 1200 °C.
27. Abuluwefa H., Guthrie R., Ajersch F. Oxidation of low carbon steel in multicomponent gases: Part I. Reaction mechanisms during isothermal oxidation. Metallurgical and Materials Transactions A 28, 1633-1641, 1997. [doi:10.1007/s11661-997-0255-7](https://doi.org/10.1007/s11661-997-0255-7). Checked: record. Used for: free oxygen, water vapour and carbon dioxide in scaling.
28. Abuluwefa H., Guthrie R., Ajersch F. Oxidation of low carbon steel in multicomponent gases: Part II. Reaction mechanisms during reheating. Metallurgical and Materials Transactions A 28, 1643-1651, 1997. [doi:10.1007/s11661-997-0256-6](https://doi.org/10.1007/s11661-997-0256-6). Checked: record. Used for: scaling in a walking-beam furnace.
29. Sheasby J., Boggs W., Turkdogan E. Scale growth on steels at 1200 °C: rationale of rate and morphology. Metal Science 18(3), 127-136, 1984. [doi:10.1179/msc.1984.18.3.127](https://doi.org/10.1179/msc.1984.18.3.127). Checked: record. Used for: scale growth rate.
30. Melfo W., Bolt H., Rijnders M., Staalman D., Castro C., Crowther D., Jana B. Experimental study on primary scale formation and descalability on steels containing Ni and Ni+Si. ISIJ International 53(5), 866-873, 2013. [doi:10.2355/isijinternational.53.866](https://doi.org/10.2355/isijinternational.53.866). Checked: record. Used for: fayalite eutectic near 1177 °C.
31. Yuan Q., Xu G., Zhou M., He B., Hu H. The effect of P on the microstructure and melting temperature of Fe2SiO4 in silicon-containing steels investigated by in situ observation. Metals 7(2), 37, 2017. [doi:10.3390/met7020037](https://doi.org/10.3390/met7020037). Checked: record. Used for: phosphorus lowers the fayalite melting point.
32. de Paula Camargo Pisano, Mohrbacher, Barrirero, Britz, Mücklich. A review of microalloy solubility with consideration of steel processing in austenite and ferrite. Alloys 5(4), 34, 2026. [doi:10.3390/alloys5040034](https://doi.org/10.3390/alloys5040034). Checked: record. Used for: spread of published VN and Nb(C,N) solubility products.
33. European Commission. Commission Implementing Decision (EU) 2022/2110: BAT conclusions for the ferrous metals processing industry. Official Journal L 284, 69-133, 2022. [link](https://eur-lex.europa.eu/eli/dec_impl/2022/2110/oj), no DOI found. Checked: read. Used for: rolling energy of 100-500 MJ/t for bars and rods (read in the official PDF). The heating range comes from the study.
34. Joint Research Centre. Best available techniques reference document for the ferrous metals processing industry. European Commission, 2022. [doi:10.2760/196475](https://doi.org/10.2760/196475). Checked: study. Used for: background to the Decision. DOI as quoted in the study; not a Crossref record.
35. Japan Iron and Steel Federation. Technologies customized list for India, EAF route, version 5.2. JISF, 2025. [link](https://www.jisf.or.jp/en/activity/climate/Technologies/documents/TCL_India_EAF_v.5.2_2025_SupportedbyJISF.pdf), no DOI found. Checked: read. Used for: induction heater for direct rolling: +40 kWh/t and -1.45 GJ/t.
36. UNDP / GEF. Energy efficiency improvements in the Indian steel re-rolling sector: mid-term review. UNDP Evaluation Resource Centre, 2007. [link](https://erc.undp.org/evaluation/documents/download/1344), no DOI found. Checked: study. Used for: scale loss in Indian re-rolling furnaces.
37. Danieli. Bar and section mills, product pages. Supplier claim. [link](https://www.danieli.com/en/products/processes-technologies/product-lines/bar-and-section-mills_26_2.htm), no DOI found. Checked: study. Used for: slit and high-speed finishing speeds.
38. Danieli authors. Bar mill technology abstract PR-362-212. AIST. [link](https://imisdev.aist.org/AISTPapers/Abstracts_Only_PDF/PR-362-212.pdf), no DOI found. Checked: study. Used for: 18-20 m/s on two strands, 13-15 m/s on three or four.
39. ISO/TC 184/SC 4. ISO 23247 Digital twin framework for manufacturing, Parts 1-4. ISO, 2021. [link](https://cdn.standards.iteh.ai/samples/78743/024341895c784ad18c5f6361d5ae074e/ISO-23247-2-2021.pdf), no DOI found. Checked: study. Used for: vocabulary and reference architecture.
40. Bureau of Indian Standards. IS 1786:2008 High strength deformed steel bars and wires for concrete reinforcement, product manual. BIS, 2008. [link](https://www.bis.gov.in/wp-content/uploads/IS-1786-Product-Manual.pdf), no DOI found. Checked: study. Used for: status only. No limit from the standard is built into the software.

Also used, from general knowledge and not opened: Andrews (1965) transformation temperatures, JISI 203; Shida (1969) resistance to deformation, JSTP; Hollomon and Jaffe (1945) tempering parameter; Gladman strength relations; EN 1993-1-2 thermal properties. Obtain the controlled, current edition of IS 1786 with its amendments. No limit from it is built into the software.
