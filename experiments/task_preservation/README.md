# Post-Adjustment Task-Behavior Evaluation

## 1. Scope

This study evaluates designated reference executions after unconstrained firing-interval adjustment. It uses a frozen stratified sample of 1,942 evaluations from the 16,038 initially Ambiguous evaluations (771 strata; at least 10% sampled per stratum). Three adjustment methods yield 5,826 method-evaluation records.

## 2. Data and Evidence

| File or directory | Contents |
|---|---|
| `evaluation_selection.json` | Frozen sample selection and source identifiers. |
| `records/evaluation_records.jsonl` | Per-method reconstruction identity, re-verification outcome, and designated-behavior predicate result. |
| `results/task_preservation_statistics.csv` | Results for each reported cohort, with explicit denominators. |
| `certificates/` | Two complete verification/predicate examples, including contrasting adjustments of the same model. |

The source identifiers recorded in `evaluation_selection.json` refer to the corresponding delivered files in `experiments/interval_adjustment/`: `adjustment_cpgld_results.csv.gz`, `adjustment_coquand_results.csv.gz`, `adjustment_exhaustive_results.csv.gz`, and `ambiguous_evaluation_parameters.csv.gz`.

## 3. Reported Cohorts

The **primary cohort** contains 3,060 originally successful adjustments with exact adjusted-model reconstruction.

| Measure | Primary cohort |
|---|---:|
| Designated-path preservation | 2,852/3,060 (93.20%) |
| No normal-path degradation (0% tolerance) | 2,310/3,060 (75.49%) |
| Normal-path degradation within 5% | 2,597/3,060 (84.87%) |
| Normal-path degradation within 10% | 2,852/3,060 (93.20%) |

Across **all 3,181 re-verified successes**, designated-path preservation is 2,867/3,181 (90.13%) and no normal-path degradation is 2,324/3,181 (73.06%). This larger cohort additionally includes 120 cross-platform outcome changes and one model with unresolved reconstruction identity; its denominator must not be conflated with the primary cohort.

## 4. Reproduction and Interpretation

Run from the reproducibility-package root with the documented Python environment:

```bash
python3 reproduce/reproduce_task_preservation.py
python3 reproduce/smoke_tests.py
```

The first command recomputes the cohort statistics from delivered records; the second exercises representative certificate models. Neither command reruns the full adjustment campaign.

This is a **post-adjustment assessment**, not a search constrained to preserve task behavior. It tests designated reference executions, not all legal task behavior. Path feasibility is checked with floating-point linear programming; failed checks do not by themselves distinguish mathematical infeasibility from numerical solver failure.
