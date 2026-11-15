# Reproducibility package — bounded task-completion diagnosability of Time Petri Nets

This package supplies the experimental models, per-evaluation records, source code,
protocols, verification certificates, and recomputation scripts for the manuscript
*Bounded Task-Completion Diagnosability of Time Petri Nets: Verification and
Firing-Interval Adjustment*.

## 1. Overview

The package supports three distinct activities: **recomputing statistics** from
provided records, **reconstructing models** from recorded parameters, and
**executing algorithms** on selected or full experimental tasks. These activities
do not provide the same level of reproduction.

| Study | Delivered evidence |
|---|---|
| Bounded verification | 36,450 evaluations: 20,412 VER and 16,038 AMB; proposed verifier and history-preserving MSCG–LP reference |
| Interval adjustment | All 16,038 initially AMB evaluations for each method; verified adjustments: CPG-LD 14,830, Coquand-inspired 9,097, one-step discrete search 2,005 |
| Illustrative manufacturing TPN | 18 places, 16 transitions, 45 arcs; models, witnesses, and before/after verification certificates |
| Scalability | 8,280 controlled analyses |
| Completion-horizon studies | 182,250 sensitivity records and 80,190 complete-analysis records, kept as separate studies |
| Physical-data study | 43 PyScrew-derived TPNs, formal verdicts, and trace-coverage adjudications |
| Additional checks | Numerical cross-checks, adjustment sensitivity, and task-behavior assessment (1,942 evaluations / 5,826 method records) |

## 2. Package contents

```text
README.md                  This guide
DATA_AVAILABILITY.md       External data and availability
LICENSES.md                Code and third-party licences
environment/               Python dependency lock and environment specifications
code/                      Verifier, reference, adjustment methods, model generators,
                           drivers, configurations, and tests
experiments/               Per-evaluation records, models, certificates, protocols,
                           and experiment-specific results
reproduce/                 Statistical recomputation, model reconstruction,
                           representative algorithm runs, and package checks
```

Experimental evidence is grouped by study under `experiments/verification/`,
`experiments/interval_adjustment/`, `experiments/manufacturing_case/`,
`experiments/scalability/`, `experiments/horizon_analysis/`,
`experiments/industrial_case/`, `experiments/numerical_validation/`,
`experiments/adjustment_sensitivity/`, and `experiments/task_preservation/`.

## 3. Setup and quick start

Use **CPython 3.11.15** and the pinned dependencies in
`environment/requirements.lock`. The supplied routines have been tested on
macOS 14+ (Apple Silicon); the original large-scale campaigns ran in Linux
containers. Runtime measurements should be compared only within a consistent
execution platform.

From the package root, create an environment **outside** the package and direct
new outputs to a separate directory:

```bash
uv venv --python 3.11.15 ../repro_venv
uv pip install --python ../repro_venv/bin/python -r environment/requirements.lock
uv pip check --python ../repro_venv/bin/python
source ../repro_venv/bin/activate
export PYTHONDONTWRITEBYTECODE=1
export REPRO_OUTPUT_ROOT="$(cd .. && pwd)/reproduction_output"
```

Core checks, in increasing order of computational scope:

```bash
# Check package hygiene and privacy; no package-wide SHA-256 manifest is required
python3 reproduce/check_integrity.py

# Recompute manuscript statistics from supplied evaluation records
python3 reproduce/reproduce_results.py --quiet

# Reconstruct and compare the 36,450 benchmark evaluation models
python3 reproduce/reconstruct_models.py --quiet

# Execute representative instances of the formal algorithms
python3 reproduce/smoke_tests.py
```

Additional checks can be run independently:

```bash
python3 reproduce/reproduce_sensitivity.py
python3 reproduce/reproduce_task_preservation.py
python3 reproduce/recompute_objective_ordering.py --check
python3 -m pytest -q
```

The package has no package-wide SHA-256 manifest, so package-level byte-for-byte
integrity is not asserted. Model-identity comparisons and the independently
pinned PyScrew dataset hash are separate checks.

## 4. Reproducing the results

### Reproduction levels

- **Stored-result recomputation:** The scripts under `reproduce/` read delivered
  per-evaluation records and recompute reported summaries. Integer counts must
  match exactly; floating-point summaries are compared at manuscript precision.
- **Model reconstruction:** `reproduce/reconstruct_models.py` regenerates the
  36,450 benchmark evaluation models and compares recorded model identities,
  structural information, and analysis bounds. Scalability model checks are
  included in the representative test workflow.
- **Algorithm execution:** The formal drivers run the delivered verifier,
  reference verifier, adjustment methods, or selected experimental cases.
  Recomputing stored statistics does **not** constitute re-execution of a full
  experimental campaign.

### Main execution entry points

| Purpose | Entry point or command |
|---|---|
| Proposed verifier (36,450-task protocol) | `python3 code/drivers/run_fullscale.py --protocol code/configs/fullscale_protocol_proposed.yaml` |
| History-preserving MSCG–LP reference (36,450-task protocol) | `python3 code/drivers/run_fullscale.py --protocol code/configs/fullscale_protocol_corrected.yaml` |
| Three interval-adjustment methods (48,114 method-cases) | `python3 code/interval_adjustment/run_full_adjustment.py` |
| Enumerate adjustment tasks without running | `python3 code/interval_adjustment/run_full_adjustment.py --dry-run` |
| Scalability shard | `python3 code/scalability/runner/run_shard.py 000 --output-root ../reproduction_output/scalability` |
| Selected exact-rational recheck | `python3 code/numerical_validation/run_exact_validation.py --limit 5 --output-root ../reproduction_output/numerical_validation` |
| Representative manufacturing, horizon, industrial, and certificate tests | `python3 reproduce/smoke_tests.py` |

**Keep the verifier protocols distinct.** The `fullscale_protocol_corrected.yaml`
protocol runs the history-preserving **reference**, not the proposed verifier;
the proposed method uses `fullscale_protocol_proposed.yaml`.

For study-specific protocols, frozen task grids, and per-instance evidence, see
the corresponding `experiments/` directory. Formal drivers write generated
outputs outside the supplied package; the CLI output root can also be set with
`--output-root` where supported.

## 5. Reproduction scope and limitations

- **Full campaigns:** The quick checks do not rerun all 36,450 verifications,
  48,114 adjustment method-cases, 8,280 scalability analyses, or 80,190
  complete-horizon analyses. Full reruns require substantially more compute.
- **Scalability source:** The supplied task grid and model/structure identities
  can be reconstructed, but the scalability driver source is a validated
  reconstruction with two renamed entry points; the original container image
  is not reproduced bitwise.
- **Adjustment outputs:** Per-evaluation rows record adjusted model identities;
  complete interval assignments may require deterministic per-case
  reconstruction rather than direct lookup in the result table.
- **Task behavior:** Post-adjustment checks concern designated reference
  executions, not preservation of every legal task behavior. The primary
  3,060-case analysis requires matching adjusted-model identities; other
  reverified records are reported separately. Path checks use floating-point LP.
- **Objective ordering:** Over 50 jointly successful instances, modified-
  transition **sets** differ in 31 cases, whereas complete firing-interval
  **assignments** differ in 47 cases. These measures are not interchangeable.
- **Numerical decisions:** The reference implementation uses
  `OVERLAP_TOL = 1e-4`. Independent exact-rational checks cover selected
  decisions, not every floating-point feasibility test.
- **Physical data:** Original PyScrew recordings are obtained separately;
  the package contains 43 derived models and trace adjudications. The reported
  1,900/2,093 (90.78%) trace representation rate is not field fault-detection
  accuracy. Source-data attribution and retrieval are described in
  `DATA_AVAILABILITY.md`.
- **Evidence scope:** Certain sensitivity studies are supplied as frozen
  cohorts with statistical recomputation scripts. The package does not include
  manuscript figure-generation scripts.

## 6. Data and licences

The only external research dataset is the West–Deuse Screw Driving Dataset
(Zenodo DOI `10.5281/zenodo.16031381`, v1.2.3, CC BY 4.0). Raw recordings
are not bundled; the download script at
`code/industrial_case/fetch_and_verify_pyscrew_raw.sh` checks source archive
size and SHA-256. See [DATA_AVAILABILITY.md](DATA_AVAILABILITY.md) for data
location and retrieval, and [LICENSES.md](LICENSES.md) for the review-use terms
of the authors' code and third-party licences.
