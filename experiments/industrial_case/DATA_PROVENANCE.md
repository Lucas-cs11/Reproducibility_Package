# PyScrew dataset provenance

## Source

- **Dataset:** West, N., and Deuse, J., *Screw Driving Dataset — s04_variations-in-assembly-conditions-2* (RIF/IPS, TU Dortmund).
- **Versioned DOI:** [10.5281/zenodo.16031381](https://doi.org/10.5281/zenodo.16031381), version 1.2.3.
- **Collection DOI:** [10.5281/zenodo.14729547](https://doi.org/10.5281/zenodo.14729547).
- **Recorded download date:** 2026-08-22.
- **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); attribution details are in `NOTICE.md`.

## Physical system and recording structure

The data come from an automatic screw-driving station (CS351 controller, EV motor-control-unit assembly). The process uses Delta PT 40×12 screws, with a target torque of 1.4 Nm (specified window: 1.2–1.6 Nm). Each operation records torque, angle, and time at approximately 833.33 Hz and follows four ordered stages: Finding, Thread forming, Pre-tightening, and Final tightening.

The source archive contains **5,000 JSON recordings**, one per physical operation: **2,500 workpieces × two screw positions**. There are **25 experimental classes** (one control and 24 manipulated-condition classes), with 200 operations per class. The associated `labels.csv` records operation and workpiece identifiers, class and condition labels, screw position, and the workpiece outcome (`OK`/`NOK`).

The condition label (`scenario_condition`) and observed workpiece outcome (`workpiece_result`) are distinct: an operation under a manipulated condition can finish `OK`, and a nominal-condition operation can finish `NOK`. A completed operation is identified using the final tightening stage's `OK` outcome; each recorded operation has at most one such completion.

## External archive checksums

The following values identify the **original external dataset**, not the contents or integrity of the delivered reproduction package:

| External file | Bytes | SHA-256 | Zenodo MD5 |
|---|---:|---|---|
| `s04_variations-in-assembly-conditions-2.zip` | 61,107,763 | `a85bb4593c8732159cf0e7b5c239594e06d86dcf68e7ee744641ee16cd025a77` | `7f580205863743c2b083cbeebfa61117` |
| Extracted `labels.csv` | 536,941 | `f56685c18f67a1aba464e460e0e74327a881d0f68fbfc779981bd1b4b62d2c2b` | — |

The raw recordings and extracted files are **not included** in this subpackage. The download and archive verification script is `code/industrial_case/fetch_and_verify_pyscrew_raw.sh` (relative to the package root). Keep downloaded data outside the delivered reproduction package.

## Derived assessment

The subpackage provides 43 calibrated labeled TPN models and their formal verdicts, critical-pair certificates, and trace-representation records. The model registry documents 44 candidates, one of which was excluded because a calibration fault was unavailable. Experimental outcomes and their interpretation are summarized in `README.md`.
