# Environment notes

## Interpreter

CPython **3.11.15** is the version recorded in the frozen benchmark and
adjustment environments. It is not pip-installable; obtain it with
`uv venv --python 3.11.15 <path-outside-the-package>`, pyenv, or from python.org.
Create the environment OUTSIDE the delivered package so the package tree stays
unchanged.

The scalability campaign ran under CPython 3.13 in a Linux container; the
horizon experiments ran under CPython 3.13/3.14 with numpy 2.3.4. Those
versions are recorded in the scalability provenance file for exact re-execution
of those campaigns, but all statistical recomputation scripts in `reproduce/`
run on 3.11.15.

## Dependencies

`requirements.lock` pins the versions recorded in the frozen environments:

```
numpy==2.4.6        scipy==1.16.2       pandas==3.0.5
matplotlib==3.11.1  PyYAML==6.0.3       pytest==9.2.0
```

## Tested platforms

* **macOS 14+ (Apple Silicon), CPython 3.11.15** — every recomputation entry
  point and the full representative smoke suite were executed and passed on
  this platform.
* Ubuntu/Linux was the platform of the original campaigns but has not been
  separately tested for this package. The code is pure Python with no
  platform-specific dependency.

## BLAS threading

The adjustment campaign pinned all BLAS/OpenMP thread counts to 1 to avoid
oversubscription. The drivers set these environment variables automatically.
