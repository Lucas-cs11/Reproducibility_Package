# Illustrative manufacturing TPN

This subpackage contains the canonical models and verification evidence for the manufacturing example (Version B): **18 places, 16 transitions, 45 arcs**, two initially raw workpieces, one unobservable gripper-slip fault, and bounds **L = 10**, **H = 60 s**.

## Models and evidence

| File | Content |
|---|---|
| `manufacturing_model_before.json` | Model before interval adjustment. |
| `manufacturing_model_after.json` | Adjusted model: `t_StartLoading` changes from `[0,3]` to `[0,2]`, and `t_StartProcessing` from `[0,3]` to `[2,2]`. |
| `verification_before_complete.json` | **Ambiguous** result with 1,749 critical-pair certificates; recorded SCG counts: 194/284. |
| `verification_after_complete.json` | **Verified** result with no critical-pair certificates; recorded SCG counts: 189/262. |
| `ambiguity_witness.json` | Pre-adjustment critical-pair witness, including both schedules with common completion time **48 s**. |
| `independent_scg_comparison.json` | Independent comparison with **TINA 4.0.0**. |
| `adjustment_domain.json` | Authorized firing-interval adjustment domain. |
| `result_freeze.json` | Provenance identifiers for the recorded formal run and its source files. |

## Reproduction

From the **reproducibility-package root**, using the environment described in the root `README.md`, run:

```bash
python3 reproduce/smoke_tests.py
```

The smoke tests include representative execution of the manufacturing case. The delivered before/after model files and certificates can also be inspected directly. This command is not a substitute for independently repeating the original full experimental run.

## Interpretation and source scope

The pre-adjustment **Ambiguous** and post-adjustment **Verified** verdicts refer to the stated bounded task-completion property. The formal-run provenance is recorded in `result_freeze.json`. The delivered state-class builder differs from the source recorded for that run; accordingly, **byte-identical source reproduction is not claimed**. The canonical models, verdict records, witness, and independent comparison are supplied for examination.
