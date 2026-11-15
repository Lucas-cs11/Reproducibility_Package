# Adjustment-search sensitivity experiments

This subpackage contains the frozen results for the adjustment-search sensitivity studies in Supplementary Material Section S7-C. The studies examine authorized timing domains, candidate density, and lexicographic objective ordering. The two 40-instance cohorts and the 53-instance cohort are separate experiments.

## Experimental data

| File | Contents |
|---|---|
| `domain_first_set_results.csv` | First 40-instance recovery-domain study (wide, moderate, narrow). |
| `domain_independent_set_results.csv` | Independent 40-instance study comparing five timing-domain policies. |
| `candidate_density_and_objective_summary.json` | Summary of the 53-instance study across three candidate densities and four objective orderings. |
| `candidate_density_and_objective_results.csv` | Per-instance results and `task_audit` records for the density and objective-ordering comparisons. |
| `r35b_objective_cost_evidence.csv` | Per-instance adjustment-cost and modified-transition-count evidence for the 50 co-successful objective-ordering comparisons. |
| `r35b_objective_cost_evidence.json` | Provenance and validation metadata for the per-instance objective evidence. |
| `objective_cost_effects.json` | Supplementary claim-audit metadata; entries marked `withdrawn_unsupported` are **not** valid reported results. |

## Reproducing the statistics

From the **reproducibility-package root**, after setting up the Python environment described in the root `README.md`, run:

```bash
python3 reproduce/reproduce_sensitivity.py
python3 reproduce/recompute_objective_ordering.py --check
```

These commands recompute or check statistics from the supplied frozen records; they do not rerun the full sensitivity-study campaigns.

## Interpretation notes

- The two 40-instance recovery-domain studies are independent cohorts and must not be pooled as repeated measurements of the same instances.
- In the 53-instance density/objective study, 50 instances were successful under all three candidate densities and all four objective orderings.
- For the 50 co-successful objective-ordering comparisons, **31/50** refers to a change in the *set of modified transitions*, whereas **47/50** refers to a change in the *complete firing-interval assignment*. These are different measures.
- In `candidate_density_and_objective_summary.json`, `modified_set_agreement` compares modified-transition sets; `exact_assignment_agreement` requires identical final firing intervals among jointly successful instances.
- Use the per-instance records and recomputation outputs for supported statistics; do not treat withdrawn historical values as valid findings.
