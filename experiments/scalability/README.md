# Computational Scalability

This subpackage contains the frozen protocols, task grid, and results for 8,280 bounded analyses across four studies: structural (600), work-in-process (WIP, 1,080), observable-word (5,400), and demanding instances (1,200).

Of the 8,280 analyses, 5,406 completed (1,975 Verified, 2,782 Ambiguous, and 649 Inconclusive); 2,874 were censored by the wall-clock limit. Censored runs are not counted as completed verdicts.

## Data and evidence

| File or directory | Contents |
|---|---|
| `results/evaluation_records.csv` | Per-analysis outcomes, censoring status, model and structure identities, and recorded source commit. |
| `results/normalized_tasks.csv` | Normalized task records for grouping and analysis. |
| `results/experiment_protocol.json` | Frozen experimental protocol. |
| `protocol/pre_registered_protocol.json` | Pre-registered machine-readable protocol; a YAML counterpart is provided alongside it. |
| `protocol/formal_tasks/` | 120 frozen task shards covering all 8,280 analyses, with expected model and structure hashes. |
| `results/scalability_provenance.json` | Recorded protocol, source, environment, random-seed, task-grid, and model-identity provenance. |

## Reproduction

From the **reproducibility-package root**, using the environment specified in the root `README.md`:

```bash
# Recompute reported statistics from the supplied results
python3 reproduce/reproduce_results.py --quiet

# Check representative scalability tasks and model reconstruction
python3 reproduce/smoke_tests.py

# Execute one of the 120 frozen task shards
python3 code/scalability/runner/run_shard.py 000 --output-root ../reproduction_output/scalability
```

The F01–F12 model generators and the shard runner are in `code/scalability/`. Running one shard does not reproduce the full 8,280-analysis campaign.

## Interpretation

Completed verdicts and wall-clock-censored analyses are reported separately. Model and structure hashes identify experimental models; they are not a package-wide SHA-256 integrity check. The delivered scalability source is a validated reconstruction rather than a byte-identical copy of the originally recorded source and container environment. Protocol version identifiers are retained in the data for provenance and are not execution paths.
