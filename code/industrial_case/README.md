# Physical-data assessment: frozen derivation pipeline

This directory contains the derivation pipeline that produced the 43 frozen TPN
models of the physical-data assessment from the third-party PyScrew screw-driving
dataset (West & Deuse, Zenodo DOI 10.5281/zenodo.16031381, CC BY 4.0). It is shipped
as scientific provenance for the derived models; the reported physical-data
numbers are recomputed directly from the frozen models and adjudication records in
`experiments/industrial_case/` (see `reproduce/reproduce_results.py`).

## Data are not bundled

The raw recordings are third-party data and are not redistributed. Fetch and
verify them with the hash-pinned script; the destination is always outside the
delivered package:

```bash
bash code/industrial_case/fetch_and_verify_pyscrew_raw.sh --print-dest   # show destination
bash code/industrial_case/fetch_and_verify_pyscrew_raw.sh                # download + verify
```

The default workspace is `<package-parent>/pyscrew_workspace`, with the layout
`<workspace>/data/pyscrew/raw/` (download and unpacked data) and
`<workspace>/data/pyscrew/pipeline/` (derivation outputs). Override the workspace with
the `PYSCREW_WORKSPACE` environment variable; the fetch script accepts `--out`.
The scripts refuse to write inside the delivered package.

## Pipeline stages

The derivation is a frozen sequence of stages:

| Stage | Script | Scientific role |
|---|---|---|
| Ingestion / structural audit | `pipeline/pyscrew_phase0.py` | verifies the raw archive against published checksums, reconstructs the observation alphabet, and confirms fault-independence needed for diagnosis |
| Model calibration | `pipeline/pyscrew_phase1_*.py` | derives physical-to-TPN mapping, timing calibration and horizon, builds the 43 model instances |
| Formal verification | `pipeline/pyscrew_phase2_*.py` | runs the frozen verifier on all 43 models, adjudicates traces, and produces certificates |

Each stage writes only to the external workspace and reads only the external
workspace plus this package's frozen source. The delivered frozen results are
`experiments/industrial_case/` (models, verdicts, critical-pair certificates,
trace adjudication, registry, provenance). See
`experiments/industrial_case/DATA_PROVENANCE.md` for the dataset provenance and
`NOTICE.md` for attribution and licensing.
