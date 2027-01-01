"""Steel data: one enthalpy convention for heating, rolling, quenching and the bed.

Coordinates are cold-equivalent (mass) coordinates at RHO, so thermal expansion is never
counted in both area and density. Hot dimensions are reported separately.
"""
from __future__ import annotations
import math
import numpy as np

RHO = 7850.0
SB = 5.670374419e-8
RGAS = 8.314462618
TREF = 727.0
LAT = 78e3          # J/kg, H_austenite - H_ferrite/pearlite at 727 C
ELEMENTS = ["Fe", "C", "Mn", "Si", "P", "S", "Cr", "Ni", "Mo", "Cu", "V", "Nb", "N", "O"]
ATOMIC = {"Fe": 55.845, "C": 12.011, "Mn": 54.938, "Si": 28.086, "P": 30.974, "S": 32.06, "Cr": 51.996,
          "Ni": 58.693, "Mo": 95.95, "Cu": 63.546, "V": 50.942, "Nb": 92.906, "N": 14.007, "O": 15.999, "H": 1.008}
DEFAULT_CHEM = {"C": 0.20, "Mn": 0.85, "Si": 0.20, "P": 0.030, "S": 0.025, "Cr": 0.08, "Ni": 0.04,
                "Mo": 0.01, "Cu": 0.06, "V": 0.0, "Nb": 0.0, "N": 0.008, "O": 0.004}


def chemistry(c: dict | None) -> dict[str, float]:
    d = {**DEFAULT_CHEM, **(c or {})}
    bad = set(d) - set(DEFAULT_CHEM)
    if bad:
        raise ValueError(f"unknown elements {sorted(bad)}")
    for k, v in d.items():
        if not math.isfinite(v) or v < 0 or v > 3:
            raise ValueError(f"{k} must be 0-3 wt %")
    if not 0.02 <= d["C"] <= 0.6:
        raise ValueError("C must be 0.02-0.6 wt % for this model")
    d = {"Fe": 100 - sum(d.values()), **d}
    return d


# ---- enthalpy ------------------------------------------------------------
def cp_a(T):
    """Ferrite/pearlite/bainite/martensite (EN 1993-1-2 low-temperature branch, held above 600 C)."""
    x = np.minimum(T, 600.0)
    return 425 + 0.773 * x - 1.69e-3 * x**2 + 2.22e-6 * x**3


def h_a(T):
    x = np.minimum(T, 600.0)
    return 425 * x + 0.3865 * x**2 - 1.69e-3 / 3 * x**3 + 0.555e-6 * x**4 + 759.92 * np.maximum(T - 600.0, 0)


def cp_g(T):
    return 560 + 0.075 * T


_HREF = float(h_a(np.array(TREF))) + LAT


def h_g(T):
    return _HREF + 560 * (T - TREF) + 0.0375 * (T**2 - TREF**2)


def enthalpy(T, g):
    """g = austenite mass fraction."""
    return (1 - g) * h_a(T) + g * h_g(T)


def temperature(H, g, T0, n=3):
    T = np.array(T0, float, copy=True)
    for _ in range(n):
        T = T - (enthalpy(T, g) - H) / ((1 - g) * cp_a(T) + g * cp_g(T))
    return T


def k_a(T):
    return np.where(T < 800, 54 - 0.0333 * T, 27.3)


def k_g(T):
    return 14.6 + 0.0127 * T


def conductivity(T, g):
    return (1 - g) * k_a(T) + g * k_g(T)


def critical(c: dict) -> dict[str, float]:
    """Empirical critical temperatures, deg C, wt % inputs (Andrews 1965 forms)."""
    ae3 = (910 - 203 * math.sqrt(c["C"]) - 15.2 * c["Ni"] + 44.7 * c["Si"] + 104 * c["V"] + 31.5 * c["Mo"]
           - 30 * c["Mn"] - 11 * c["Cr"] - 20 * c["Cu"] + 700 * c["P"])
    ae1 = 723 - 10.7 * c["Mn"] - 16.9 * c["Ni"] + 29.1 * c["Si"] + 16.9 * c["Cr"]
    bs = 637 - 58 * c["C"] - 35 * c["Mn"] - 15 * c["Ni"] - 34 * c["Cr"] - 41 * c["Mo"]
    ms = 539 - 423 * c["C"] - 30.4 * c["Mn"] - 17.7 * c["Ni"] - 12.1 * c["Cr"] - 7.5 * c["Mo"]
    return {"Ae3": ae3, "Ae1": ae1, "Bs": bs, "Ms": ms, "Mf": ms - 215}


class EqTable:
    """Equilibrium-path enthalpy used on heating (reaustenitisation between Ac1 and Ac3)."""

    def __init__(self, c: dict):
        cr = critical(c)
        p0 = min(0.95, c["C"] / 0.77)
        self.T = np.arange(0.0, 1451.0, 1.0)
        a1, a3 = cr["Ae1"], max(cr["Ae3"], cr["Ae1"] + 25)
        self.g = np.interp(self.T, [a1, a1 + 12, a3], [0.0, p0, 1.0])
        self.H = enthalpy(self.T, self.g)
        self.kt = conductivity(self.T, self.g)
        self.cmin = float(np.min(np.diff(self.H)))

    def h(self, T):
        return np.interp(T, self.T, self.H)

    def t(self, H):
        return np.interp(H, self.H, self.T)

    def k(self, T):
        return np.interp(T, self.T, self.kt)

    def gamma(self, T):
        return np.interp(T, self.T, self.g)


def expansion(T):
    """Linear thermal strain from 20 C: austenite branch above 800 C."""
    T = np.asarray(T, float)
    return np.where(T < 727, 1.2e-5 * (T - 20) + 0.4e-8 * (T**2 - 400), 2e-5 * T - 6.2e-3)


def shida(T_C: float, e: float, rate: float, C: float) -> float:
    """Shida mean deformation resistance, MPa. Fitted range 700-1200 C, e<0.7, rate<100 /s."""
    T = (T_C + 273.15) / 1000
    e = min(max(e, 1e-3), 0.7)
    td = 0.95 * (C + 0.41) / (C + 0.32)
    if T >= td:
        sd = 0.28 * math.exp(5 / T - 0.01 / (C + 0.05))
        m = (-0.019 * C + 0.126) * T + (0.075 * C - 0.050)
    else:
        g = 30 * (C + 0.9) * (T - 0.95 * (C + 0.49) / (C + 0.42)) ** 2 + (C + 0.06) / (C + 0.09)
        sd = 0.28 * g * math.exp(5 / td - 0.01 / (C + 0.05))
        m = (0.081 * C - 0.154) * T + (-0.019 * C + 0.207) + 0.027 / (C + 0.32)
    n = 0.41 - 0.07 * C
    # mean over the strain path of f = 1.3 (e/0.2)^n - 0.3 (e/0.2)
    f = 1.3 / (n + 1) * (e / 0.2) ** n - 0.15 * (e / 0.2)
    return 9.80665 * sd * f * (max(rate, 0.1) / 10) ** m


def misaka(T_C: float, e: float, rate: float, c: dict) -> float:
    """Misaka-Yoshimoto mean resistance with an alloy factor, MPa. Temperature enters in kelvin.

    Fitted for carbon steels near 750-1200 C, e < 0.5, rate 30-200 /s. Alloy factor as quoted by
    Nalawade et al. (2016); the 0.21 power is already a mean over the strain path.
    """
    T, C = T_C + 273.15, c["C"]
    f = 0.916 + 0.18 * c.get("Mn", 0) + 0.389 * c.get("V", 0) + 0.191 * c.get("Mo", 0) + 0.004 * c.get("Ni", 0)
    return 9.80665 * f * math.exp(0.126 - 1.75 * C + 0.594 * C**2 + (2851 + 2968 * C - 1120 * C**2) / T) * max(e, 1e-3) ** 0.21 * max(rate, 0.1) ** 0.13
