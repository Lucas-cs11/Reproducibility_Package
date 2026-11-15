# Third-party data notice

## Dataset and attribution

**Dataset:** West, N., and Deuse, J., *Screw Driving Dataset — s04_variations-in-assembly-conditions-2*, Zenodo, version 1.2.3, DOI: [10.5281/zenodo.16031381](https://doi.org/10.5281/zenodo.16031381). Collection DOI: [10.5281/zenodo.14729547](https://doi.org/10.5281/zenodo.14729547).

**Contact/copyright notice:** Nikolai West, RIF Institute for Integrated Production, TU Dortmund.

**Related publication:** N. West and J. Deuse, “A Comparative Study of Machine Learning Approaches for Anomaly Detection in Industrial Screw Driving Data,” *HICSS*, 2024, DOI: [10.24251/HICSS.2024.126](https://doi.org/10.24251/HICSS.2024.126).

**Licence:** [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/). The licence permits sharing and adaptation, including commercial use, subject to its attribution and change-indication requirements.

## Use and distribution in this package

The original recordings (5,000 JSON operation files; approximately 61 MB compressed) are **not redistributed**. The package contains derived artifacts: 43 calibrated labeled TPN models, formal verification results and certificates, and physical-trace representation assessments.

**Changes:** The authors derive TPN abstractions and associated verification and trace-assessment results from the original recordings. These derivative analyses do not alter the original dataset or its licence terms.

When using the original data, attribute West and Deuse and identify the dataset and licence above. When citing results or derived artifacts produced by this package, also reference the accompanying manuscript as appropriate.

See `DATA_PROVENANCE.md` for the source record and data checksums. The package-root script `code/industrial_case/fetch_and_verify_pyscrew_raw.sh` is provided for acquiring and verifying the external archive.
