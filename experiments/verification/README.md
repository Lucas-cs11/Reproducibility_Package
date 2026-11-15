# Bounded Verification Benchmark

This subpackage contains per-evaluation results and timing records for **36,450 bounded task-completion diagnosability evaluations** across **5,589 distinct TPN models**. The recorded verdicts comprise **20,412 Verified** and **16,038 Ambiguous** evaluations.

## Data and evidence

| File | Contents |
|---|---|
| `verification_results.csv.gz` | Evaluation parameters, verdicts, model hashes, state-class counts, LP calls, and runtimes. |
| `verification_timing_proposed.csv.gz` | Per-evaluation timing measurements for the proposed verifier (three repetitions; 60 s cap per run). |
| `verification_timing_reference.csv.gz` | Per-evaluation timing measurements for the independent reference method (one run; 180 s cap). |

The timing records support Figure 3 of the manuscript. Neither method reached its respective time limit in the reported measurements.

## Reproduction

From the **reproducibility-package root**, using the environment described in the root `README.md`:

```bash
# Recompute reported statistics from the supplied records
python3 reproduce/reproduce_results.py --quiet

# Reconstruct the benchmark models and compare their identities
python3 reproduce/reconstruct_models.py --quiet

# Run representative checks of the formal algorithms
python3 reproduce/smoke_tests.py
```

For a full campaign, use `code/drivers/run_fullscale.py` with `code/configs/fullscale_protocol_proposed.yaml` for the **proposed verifier**, or `code/configs/fullscale_protocol_corrected.yaml` for the **history-preserving reference**. These protocols must not be interchanged. The commands above recompute stored results, reconstruct models, and test representative instances; they do **not** rerun all 36,450 evaluations.

## Interpretation

The proposed verifier's reported per-evaluation timing is based on three repetitions, whereas the reference timing is based on a single run; the methods also have different run limits. Timing comparisons should retain these protocol distinctions and use measurements from consistent execution environments. Model hashes identify benchmark models, not the byte-level integrity of the overall reproduction package.
