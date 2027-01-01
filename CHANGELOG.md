# Changelog

## 1.1.0, 1 January 2027

Based on a literature study of quenched and self-tempered bar. Version 1.0.0 files are unchanged and stay available.

Corrected
- Spread coefficients for oval and round passes were the wrong way round. Now 0.97 round to oval, 0.92 square to oval, 0.83 oval to round. Results move: integrated plant finishing temperature 1,072 to 1,068 °C, mill power 74.0 to 72.7 kWh/t; yield of the two slit and direct-rolling plants changes by up to 0.6 points because the whole-bar count changes.

Added
- `model` options on a plant: spread set, flow-stress law (Shida or Misaka), scale law (furnace or laboratory), and correction factors for spread, flow stress, scale, rim hardness and tensile strength.
- Warnings: liquid fayalite above 1,177 °C with 0.2 % silicon or more, slit speed above supplier figures, fuel too low for a cold charge.
- Second published VN solution temperature.
- Literature check: `POST /plant/benchmark`, `GET /validation`, `GET /references`, and a desk view.

Tested and left unchanged
- Water box heat transfer. Four published bars: hardened depth within 0.15 mm with no fitting.

Known from that test
- Tensile strength reads 65 to 123 MPa high. Rim hardness reads about 97 HV high. Yield of the 32 mm vanadium bar reads 49 MPa low.

Repeat a 1.0.0 result: `"model": {"spread_set": "release_1_0"}`.

## 1.0.0, 1 January 2027

First release.
