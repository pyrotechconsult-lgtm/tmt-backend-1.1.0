# Verification log

1 January 2027, version 1.1.0. Everything below was run from the two ZIP archives after extraction into an empty folder and a fresh install.

Machine: 2-core cloud virtual machine, Linux-6.18.44-fc-v5796-x86_64-with-glibc2.39. Python 3.12.3, Node.js 22.

| Step | Result |
|---|---|
| `pip install -r requirements-dev.txt` | Completed |
| `python -m pytest -q` | 207 passed, 0 failed |
| `python -m metaltwin --bench` | Ten-pass median 0.06 ms, limit 200 ms |
| `npm ci`, `npm run check` | 0 known vulnerabilities reported, 6 of 6 passed |
| `npm run build`, `node check.mjs` | dist complete, API answered |
| Build with an address that has a path | Refused, as intended |
| Build on Render settings with http address | Refused, as intended |
| `python tests/browser_check.py` | 82 of 82 passed in Chromium |

## Timings, warm

| Case | Runs | Median, ms | Largest, ms |
|---|---|---|---|
| reference, 10 stands | 20 | 1.4 | 1.6 |
| reference, default | 20 | 1.3 | 1.5 |
| reference MPC, 8 parcels | 5 | 52.1 | 54.4 |
| reference sweep, 100 cases | 3 | 71.5 | 77.8 |
| plant solve, integrated | 5 | 938.4 | 1043.5 |
| campaign, 6 billets | 3 | 12.4 | 12.8 |
| speed and tension, one billet | 3 | 422.0 | 600.2 |
| supervisory comparison, 24 billets | 2 | 4307.3 | 4479.6 |

## Checks specific to version 1.1.0

| Check | Result |
|---|---|
| Version 1.0.0 results with its own spread set | Repeated on four starter plants: finishing temperature, recovery, power and yield |
| All five starter plants with the corrected set | Run without stand limits, mass deviation below 0.5 %, ledgers close |
| Laboratory scale law | Returns the six measured constants; oxygen uptake agrees by two routes |
| Misaka law | Matches a hand calculation in kelvin |
| Four published bars, no fitting | Depth error 0.11 mm root mean square, 0.15 mm largest |
| Known misses on those bars | Tensile +65 to +123 MPa, rim hardness about +97 HV, recovery up to +51 °C, one yield -49 MPa |
| Reference list | 29 DOIs confirmed in the Crossref registry on 1 January 2027; one Joint Research Centre DOI could not be checked there |

## Defect of version 1.0.0 corrected here

- Spread coefficients of oval and round passes were the wrong way round against the published pass-by-pass values.

## Not run

- Deployment to GitHub or Render, and anything that depends on their servers.
- Windows PowerShell commands. They were written, not executed.
- Firefox and Safari.
- Comparison with measurements from a client's plant, load testing, penetration testing.
- Comparison with `rolling_twin_compact.pdf`, `table_20261218.csv` or earlier ZIP files, which were not supplied.

## Reproduce

Follow section 2 of `INSTALL.md`, then `pip install playwright`, `playwright install chromium` and `python tests/browser_check.py` in the frontend folder with both services running.
