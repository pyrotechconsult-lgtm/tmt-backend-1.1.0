"""Feature register: what each part rests on and what would move it up a level."""
R, Q, V, X = "reference simulation", "engineering model, demonstration coefficients", "read-only shadow tool, no plant data yet", "not built: site project"


def F(f, basis, level, domain, bad, test, gate):
    return {"feature": f, "basis": basis, "level": level, "domain": domain, "invalid_data": bad, "test": test, "next_gate": gate}


FEATURES = [
    F("Section 12 reference chain", "Closed-form equations of the specification", R, "Fixture recipes", "422 or infeasible with reasons", "test_reference.py", "None: kept as a regression fixture"),
    F("Reference MPC", "81-plan search, 4-parcel horizon", R, "Known disturbance, quasi-steady", "first_move null", "test_reference.py", "Delay and disturbance identification"),
    F("Residual model", "Ridge on seeded synthetic data", R, "Feature box only", "Hybrid advice blocked", "test_reference.py", "Plant heats with independent holdout"),
    F("Billet heating", "2D enthalpy control volumes, radiation and convection", Q, "80-220 mm square or rectangular", "Blocked when geometry does not fit", "test_engineering.py", "Thermocoupled billet trials"),
    F("Firing balance", "Combustion stoichiometry, series wall conduction", Q, "Six fuel compositions", "Blocked when no net heat", "test_engineering.py", "Fuel, air and flue gas meters"),
    F("Scale and decarburisation", "Parabolic oxide growth, carbon diffusion", Q, "850-1300 °C", "Zero below range", "test_engineering.py", "Weighed campaigns, metallography"),
    F("Carbonitride dissolution", "Solubility product, diffusion-limited radius", Q, "Nb or V present", "Hidden when absent", "test_engineering.py", "Extraction or TEM on reheated stock"),
    F("Groove passes", "Overlay geometry, Shinokura-Takai spread with pass-specific coefficients, Shida or Misaka stress", Q, "Box, oval-round, leader, slit; up to 5 strands", "First failing stand named", "test_engineering.py", "Roll drawings, pass samples, stand loads"),
    F("Grain evolution", "Hodgson-Gibbs and Sellars C-Mn forms", Q, "C-Mn and light microalloy", "Bounded", "test_engineering.py", "Torsion or quench-stop trials"),
    F("Quench and self-tempering", "Implicit enthalpy bar with coupled phase change; depth within 0.15 mm on four published bars", Q, "6-50 mm axisymmetric", "Flags no ring, through-hardening, weak recovery", "test_engineering.py", "Inverse conduction from box trials"),
    F("Transformation kinetics", "Li-type diffusional rates, Koistinen-Marburger", Q, "C 0.02-0.6 %, low alloy", "Fractions bounded 0-1", "test_engineering.py", "Dilatometry, CCT after deformation"),
    F("Strength screen", "Gladman and hardness conversions, iso-strain; tensile strength reads 65 to 123 MPa high on published bars", Q, "Ferrite-pearlite core, tempered rim", "Elongation, bend, weldability return unavailable", "test_engineering.py", "Tensile results by heat and size"),
    F("Literature check", "Published ranges with sources, four published bars run blind", Q, "20 and 32 mm bars, two steels", "Marked not compared when a range does not apply", "test_literature.py", "Same comparison with your own bars"),
    F("Cooling bed and cutting", "Notch occupancy, radiation, integer cutting", Q, "Single-layer bed", "Blocked when a bar does not fit", "test_engineering.py", "Bed pyrometers, shear counts"),
    F("Supply chain balance", "Demand-pull iron and carbon balance", Q, "Any acyclic flowsheet, 60 units", "Warns when iron or carbon does not close", "test_plant.py", "Plant material accounts"),
    F("Speed and tension transient", "PI drives, implicit spans, minimum-tension trim", Q, "One billet", "Tension limited", "test_engineering.py", "Drive records and span measurement"),
    F("Supervisory quench control", "Bias filter with two-move search on a hidden plant", Q, "Recovery temperature", "NO_PROPOSAL on lost reading or limits", "test_engineering.py", "Shadow operation"),
    F("Shadow scoring", "Long-format historian CSV against the model", V, "Listed tags", "Row rejected with reason", "test_plant.py", "Site data agreement"),
    F("Quality rule pack", "User-entered limits with source", V, "Measured values only", "On hold", "test_plant.py", "Controlled standard and approver"),
    F("Closed-loop actuation", "None", X, "None", "No endpoint exists", "test_api.py", "Risk assessment, OEM review, site acceptance"),
]
