"""Output-path policy for the formal reproduction entry points.

Every formal driver in this reviewer package must write its results OUTSIDE the
delivered package directory, because the package is an immutable, manifest-hashed
review artifact.  This module centralises that policy so that every entry point
behaves identically.

Resolution order for the output root
------------------------------------
1. ``--output-root PATH`` (the unified CLI option; a driver may keep a legacy
   alias such as ``--output-dir`` / ``--out-dir`` / ``--out-root``).
2. ``REPRO_OUTPUT_ROOT`` environment variable (package-wide default).
3. an optional driver-specific environment variable (for example
   ``SCALABILITY_OUTPUT_DIR`` for the scalability runner).
4. ``<package-parent>/reproduction_output/<tool>`` -- i.e. a sibling of the
   delivered package, never inside it.

Safety rules
------------
* The path is normalised with :meth:`pathlib.Path.resolve`, so relative paths,
  ``..`` components and symbolic links are all accounted for before the check.
* If the normalised path is the package root, is inside it, or is reached through
  a symlink that points inside it, the driver refuses to run and exits non-zero.
* The output root must be creatable and writable; otherwise the driver exits
  non-zero instead of silently continuing.
* The check is repeated after directory creation, so a path that only resolves
  inside the package after being created through a symlink is also rejected.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# code/output_paths.py -> <package>/code -> <package>
PACKAGE_ROOT: Path = Path(__file__).resolve().parents[1]
_ENV_GLOBAL = "REPRO_OUTPUT_ROOT"


class UnsafeOutputPath(RuntimeError):
    """Raised when an output path would write inside the delivered package."""


def _normalise(raw: str | os.PathLike) -> Path:
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    return p.resolve()


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def check_output_root(path: Path) -> Path:
    """Validate *path* as an output root; raise :class:`UnsafeOutputPath` if unsafe."""
    path = path.resolve()
    if path == PACKAGE_ROOT or _is_within(path, PACKAGE_ROOT):
        raise UnsafeOutputPath(
            "refusing to write inside the delivered package: "
            f"{path} is at or below the package root {PACKAGE_ROOT}. "
            "Pass --output-root /path/outside/the/package or set "
            f"{_ENV_GLOBAL} to a directory outside the package."
        )
    return path


def resolve_output_root(
    explicit: str | os.PathLike | None = None,
    *,
    env_var: str | None = None,
    default_subdir: str = "reproduction_output",
    tool: str = "driver",
) -> Path:
    """Return a validated output root outside the delivered package.

    ``tool`` is the per-driver default directory name used when no explicit path
    or environment variable is supplied.
    """
    raw: str | os.PathLike | None = explicit
    if raw is None or str(raw) == "":
        raw = os.environ.get(_ENV_GLOBAL) or (os.environ.get(env_var) if env_var else None)
    if raw is None or str(raw) == "":
        candidate = PACKAGE_ROOT.parent / default_subdir / tool
    else:
        candidate = _normalise(raw)
    try:
        return check_output_root(candidate)
    except UnsafeOutputPath as exc:
        print(f"EXIT 2: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


def prepare_output_root(path: Path) -> Path:
    """Create *path* if needed, verify it is writable, and re-check the policy."""
    path = Path(path)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"EXIT 2: cannot create output root {path}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    # Re-check after creation: a symlinked component may resolve inside the package.
    try:
        check_output_root(path)
    except UnsafeOutputPath as exc:
        print(f"EXIT 2: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    probe = path / f".write_probe_{os.getpid()}.tmp"
    try:
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        print(f"EXIT 2: output root is not writable: {path}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    return path.resolve()


def add_output_root_argument(parser, *, legacy: tuple[str, ...] = ()) -> None:
    """Add the unified ``--output-root`` option (plus legacy aliases) to a parser."""
    flags = ["--output-root", *legacy]
    parser.add_argument(
        *flags,
        dest="output_root",
        default=None,
        metavar="PATH",
        help=(
            "root directory for run outputs (must be outside the delivered package; "
            f"default: sibling of the package, or ${_ENV_GLOBAL})"
        ),
    )


def fail_safe(message: str) -> "None":
    """Print a policy error to stderr and exit non-zero."""
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(2)
