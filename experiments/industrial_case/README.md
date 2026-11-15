# Physical-data assessment (PyScrew)

This subpackage contains the derived models and evaluation records for the physical-data assessment reported in the manuscript. It supports checking formal verdicts and the coverage of recorded physical executions by calibrated TPN intervals; it does not measure field fault-detection accuracy.

## Delivered files

| File or directory | Contents |
|---|---|
| `models/` | 43 calibrated, frozen labeled TPN models. |
| `model_registry.csv` | 44 candidate models: 43 included and one excluded because a calibration fault was unavailable. |
| `verification_comparison.csv` | Proposed-verifier and independent-reference verdicts for the 43 models. |
| `critical_pair_certificates.jsonl` | Formal critical-pair witnesses for the models. |
| `trace_adjudication.csv` | Per-trace assessment against calibrated firing intervals. |
| `trace_coverage_summary.csv` | Aggregate trace-representation statistics. |
| `DATA_PROVENANCE.md` | Original dataset, recording structure, and external-data checksums. |
| `NOTICE.md` | Third-party attribution and licensing information. |

## Evaluation scope

The 43 models use $L=4$, $H=2.442$ s, and a 1.2 ms time grid. Both verification methods report **Ambiguous for all 43 models**. Of **2,093 eligible completed physical traces**, **1,900 (90.78%)** satisfy the calibrated interval representation criterion; 193 do not. The formal-verdict comparison and physical-trace representation assessment are distinct checks and should not be interpreted as fault-detection accuracy in deployment.

## Reproduction

From the **reproducibility package root**, the following entry points recompute the delivered results and run representative formal cases:

```bash
python3 reproduce/reproduce_results.py --quiet
python3 reproduce/smoke_tests.py
```

These checks use the supplied records and models; they do not automatically reconstruct every model from the original physical recordings. The raw Screw Driving Dataset is **not bundled**. The package provides the acquisition and checksum-verification script at `code/industrial_case/fetch_and_verify_pyscrew_raw.sh`; see `DATA_PROVENANCE.md` for the source version and expected checksums.
