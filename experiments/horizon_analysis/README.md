# Completion-horizon experiments

This subpackage contains two distinct completion-horizon studies. Their evaluation sets and analysis procedures differ; their records must not be pooled.

## Experiment scope and data

| Study | Data location | Design and records |
|---|---|---|
| Horizon sensitivity | `sensitivity/` | Five values of $H/H_{\mathrm{base}} \in \{0.5, 0.75, 1, 1.5, 2\}$ across 36,450 evaluations (182,250 records). |
| Ambiguity-onset thresholds | `sensitivity/ambiguity_thresholds.csv.gz` | Numerically located onset thresholds for 16,038 initially Ambiguous evaluations. |
| Complete bounded critical-pair analysis | `complete/` | Five values of $H/H_{\mathrm{base}} \in \{0.8, 1, 1.2, 1.5, 2\}$ across 16,038 models (80,190 records). |

## Reproducing the statistics

From the **reproducibility-package root**, using the environment described in the root `README.md`, run:

```bash
python3 reproduce/reproduce_results.py --quiet
python3 reproduce/smoke_tests.py
```

The first command recomputes reported statistics from the supplied records; the second runs representative algorithm checks, including a horizon case. Neither command reruns the complete horizon-analysis campaigns.

## Interpretation notes

- The sensitivity sweep records **no verdict changes** across its 182,250 evaluations. The numerically located ambiguity-onset thresholds have median $H/H_{\mathrm{base}} = 0.2778$ and maximum below 0.4.
- The complete-analysis study has **77,969 completed Ambiguous** records and **2,221 computation-limited** records. Computation-limited outcomes are not completed Ambiguous verdicts.
- Across the 16,038 models in the complete-analysis study, **15,586** completed all five levels; **452** reached a computation limit at least once.
