# Firing-interval adjustment experiments

This subpackage contains the results of authorized firing-interval adjustment on the same **16,038 initially Ambiguous evaluations**, using three methods (48,114 method–evaluation cases in total). An adjustment counts as successful only after a fresh, complete bounded re-verification returns **Verified** with an empty critical-pair certificate set.

## Results and data

| Method | Result file | Verified | Timeout | Other outcome |
|---|---|---:|---:|---|
| CPG-LD | `adjustment_cpgld_results.csv.gz` | 14,830 | 1,202 | 6 finite-search failures |
| Coquand-inspired | `adjustment_coquand_results.csv.gz` | 9,097 | 486 | 6,455 no-improving outcomes |
| One-step exhaustive | `adjustment_exhaustive_results.csv.gz` | 2,005 | 2,691 | 11,342 finite-search failures |

- `ambiguous_evaluation_parameters.csv.gz` identifies the shared 16,038-evaluation cohort.
- `adjustment_validation.json` records checks for case coverage, duplicate identifiers, and consistency of `L`, `H`, and initial-model hashes.
- `ambiguous_evaluation_parameters.json` records source-file identifiers. The corresponding delivered records are `experiments/verification/verification_results.csv.gz` and `experiments/interval_adjustment/ambiguous_evaluation_parameters.csv.gz`.

## Reproduction

From the **reproducibility-package root**, with the environment described in the root `README.md`, run:

```bash
python3 reproduce/reproduce_results.py --quiet
python3 code/interval_adjustment/run_full_adjustment.py --dry-run
python3 reproduce/smoke_tests.py
```

These commands respectively recompute reported statistics from the supplied records, enumerate the full adjustment task set without executing it, and run representative algorithm checks. They do **not** rerun all 48,114 adjustment cases.

## Interpretation

All three methods use the same initial evaluation cohort. **Timeout**, **finite-search failure**, and **no-improving outcome** are distinct from a successfully re-verified adjustment; none should be counted as **Verified**.
