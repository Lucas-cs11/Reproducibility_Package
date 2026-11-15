# Data availability

The `experiments/` directory contains per-evaluation records, model files, verification certificates, and statistical summaries used to recompute the results reported in the manuscript. For instructions and the distinction between stored-result recomputation, model reconstruction, and algorithm execution, see [`README.md`](README.md).

## External dataset

The sole external dataset is the source recording archive for the physical-data study:

| Item | Details |
|---|---|
| Dataset | *Screw Driving Dataset*, `s04_variations-in-assembly-conditions-2` |
| Authors | West & Deuse |
| Repository | Zenodo |
| Dataset DOI | `10.5281/zenodo.16031381` (version 1.2.3) |
| Collection DOI | `10.5281/zenodo.14729547` |
| Licence | CC BY 4.0 |
| Raw archive | 61,107,763 bytes; full checksum in [`experiments/industrial_case/DATA_PROVENANCE.md`](experiments/industrial_case/DATA_PROVENANCE.md) |
| Fetch script | `code/industrial_case/fetch_and_verify_pyscrew_raw.sh` |

The raw recordings are not included in this package and can be obtained using the fetch script above. The package includes 43 derived TPN models, formal verification results, critical-pair certificates, and trace-coverage records under `experiments/industrial_case/`. Dataset attribution is provided in [`experiments/industrial_case/NOTICE.md`](experiments/industrial_case/NOTICE.md).
