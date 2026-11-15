# Numerical validation and bounded-history coverage

This subpackage contains numerical cross-checks for bounded critical-pair analysis and records examining candidate-pair filtering and execution-history coverage. Exact-rational checks apply to the selected borderline and control cases, not to every LP decision in the benchmark.

## Data and evidence

| File | Contents |
|---|---|
| `full_population_lp_risk_summary.csv` | LP risk scan across 16,038 initially Ambiguous evaluations: 923,686 coupled pairs (845,646 feasible, 78,040 infeasible, none unknown). |
| `borderline_pairs.csv.gz` | 17,268 zero-width feasible pairs from 251 evaluations. |
| `exact_borderline_validation.csv.gz`, `control_validation.csv` | 17,288 exact-rational re-decisions; all agree with the corresponding floating-point classifications. |
| `candidate_pair_funnel.csv` | 376,257 terminal pairs: 32 excluded by disjoint duration enclosures and 376,225 passed to LP testing. |
| `history_coverage.csv` | Complete-history coverage: 54 of 54 histories retained across 14 tractable models at their recorded bounds. |
| `history_monotonicity.csv` | 336 analyses over 168 $(L,H)$ combinations; 15 Ambiguous-to-Verified changes attributed to $L$ excluding the witness. |

The exact-rational two-phase simplex implementation is in `code/numerical_validation/exact_coupled.py`.

## Reproduction

From the **reproducibility-package root**, with the environment described in the root `README.md`, run:

```bash
python3 reproduce/reproduce_results.py --quiet
python3 reproduce/reproduce_sensitivity.py
python3 code/numerical_validation/run_exact_validation.py --limit 5 --output-root ../reproduction_output/numerical_validation
```

The first two commands recompute reported statistics from the supplied records. The third executes an illustrative, limited exact-rational recheck and writes results outside the package; it does not repeat all 17,288 recorded re-decisions.

## Interpretation

Exact-rational agreement is established for the delivered borderline and control cases, not the full population of LP pairs. Candidate filtering and bounded-history coverage are separate assessments; neither should be interpreted as an exhaustive exact-rational validation of all benchmark decisions.
