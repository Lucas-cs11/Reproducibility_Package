"""Negative-injection tests for the review package scanner.

Every test builds a MINIMAL synthetic package inside pytest's ``tmp_path``, generates
a matching ``manifest.sha256`` for it, applies exactly one bypass attack, and then runs
the *real* scanner CLI as a subprocess against that synthetic package.  The assertions
are on the real exit code and on the expected finding text, so the tests cover the
scanner's end-to-end behaviour rather than an internal helper.

The suite deliberately mixes expected-PASS controls (clean package, reviewed allowlist
row) with expected-REJECT attacks (byte-code cache, unregistered file, modified file,
in-package output directory, placeholder data, gzip member, symlink, manifest
traversal, stale allowlist row), so it proves the scanner is neither toothless nor
over-broad.  Nothing here writes inside the delivered package: all fixtures live in
``tmp_path`` and every subprocess runs with ``PYTHONDONTWRITEBYTECODE=1`` from inside
the synthetic package.
"""
from __future__ import annotations

import gzip
import hashlib
import os
import subprocess
import sys
from pathlib import Path

ALLOWLIST_REL = "reproduce/scan_allowlist.csv"
MANIFEST_NAME = "manifest.sha256"
PLACEHOLDER = "DRY" + "_OK"          # synthetic placeholder verdict, assembled at runtime
SYNTH_EMAIL = "some" + "one" + "@example" + ".invalid"   # reserved .invalid TLD

CLEAN_FILES = {
    "README.md": "# synthetic package\n\nNo personal data here.\n",
    "code/mod.py": "VALUE = 1\n",
    "code/configs/settings.json": '{"alpha": 1}\n',
    "experiments/table.csv": "a,b\n1,2\n",
    "reproduce/notes.txt": "nothing to report\n",
}


def _find_package_root() -> Path:
    """Locate the delivered package root from this test file's location."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "reproduce" / "check_integrity.py").is_file():
            return parent
    raise RuntimeError("cannot locate reproduce/check_integrity.py above this test file")


PACKAGE_ROOT = _find_package_root()
SCANNER = PACKAGE_ROOT / "reproduce" / "check_integrity.py"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_manifest(root: Path) -> None:
    lines = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel == MANIFEST_NAME:
            continue
        lines.append(f"{_sha256_file(path)}  {rel}")
    (root / MANIFEST_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _make_package(tmp_path: Path, files: dict | None = None) -> Path:
    root = tmp_path / "pkg"
    root.mkdir()
    for rel, content in (files or CLEAN_FILES).items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    _write_manifest(root)
    return root


def _run(root: Path, *extra: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(SCANNER), "--root", str(root), *extra],
        capture_output=True, text=True, timeout=300, env=env, cwd=str(root),
    )


def _combined(proc: subprocess.CompletedProcess) -> str:
    return proc.stdout + proc.stderr


# --------------------------------------------------------------------- expected PASS
def test_scanner_selftest_passes():
    proc = _run(PACKAGE_ROOT, "--selftest")
    out = _combined(proc)
    assert proc.returncode == 0, out
    assert "selftest: PASS" in out, out


def test_clean_synthetic_package_passes_full_check(tmp_path):
    root = _make_package(tmp_path)
    proc = _run(root, "--manifest", str(root / MANIFEST_NAME))
    assert proc.returncode == 0, _combined(proc)


def test_clean_synthetic_package_passes_scan_only(tmp_path):
    root = _make_package(tmp_path)
    proc = _run(root, "--scan-only")
    assert proc.returncode == 0, _combined(proc)


def test_default_scan_passes_without_package_manifest(tmp_path):
    root = _make_package(tmp_path)
    (root / MANIFEST_NAME).unlink()
    proc = _run(root)
    assert proc.returncode == 0, _combined(proc)
    assert "manifest: not requested" in proc.stdout


def test_explicit_missing_manifest_fails_closed(tmp_path):
    root = _make_package(tmp_path)
    (root / MANIFEST_NAME).unlink()
    proc = _run(root, "--manifest", str(root / MANIFEST_NAME))
    assert proc.returncode != 0, _combined(proc)
    assert "MANIFEST missing" in _combined(proc)


def test_unapproved_results_directory_fails_without_manifest(tmp_path):
    root = _make_package(tmp_path)
    (root / MANIFEST_NAME).unlink()
    path = root / "experiments" / "new_campaign" / "results" / "run.csv"
    path.parent.mkdir(parents=True)
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    proc = _run(root)
    assert proc.returncode != 0, _combined(proc)
    assert "unexpected_results_dir" in _combined(proc)


def test_reviewed_allowlist_row_suppresses_exact_content(tmp_path):
    files = dict(CLEAN_FILES)
    files["experiments/contact_note.txt"] = f"synthetic review contact: {SYNTH_EMAIL}\n"
    files[ALLOWLIST_REL] = (
        "file,rule,match_substring,justification\n"
        f"experiments/contact_note.txt,email,{SYNTH_EMAIL},synthetic self-test row\n"
    )
    root = _make_package(tmp_path, files)
    proc = _run(root)
    assert proc.returncode == 0, _combined(proc)


# ------------------------------------------------------------------- expected REJECT
def test_injected_bytecode_cache_is_rejected(tmp_path):
    root = _make_package(tmp_path)
    cache = root / "reproduce" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "adversarial.cpython-311.pyc").write_bytes(b"\x00\x01 not real bytecode\n")
    proc = _run(root, "--manifest", str(root / MANIFEST_NAME))
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "cache_dir" in out and ".pyc" in out and "UNLISTED" in out, out


def test_injected_pytest_cache_is_rejected(tmp_path):
    root = _make_package(tmp_path)
    cache = root / ".pytest_cache" / "v" / "cache"
    cache.mkdir(parents=True)
    (cache / "lastfailed").write_text("{}\n", encoding="utf-8")
    proc = _run(root)
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "cache_dir" in out and ".pytest_cache" in out, out


def test_injected_unregistered_text_file_is_rejected(tmp_path):
    root = _make_package(tmp_path)
    (root / "reproduce" / "adversarial_notes.txt").write_text("injected\n", encoding="utf-8")
    proc = _run(root, "--manifest", str(root / MANIFEST_NAME))
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "UNLISTED" in out and "adversarial_notes.txt" in out, out


def test_modified_registered_file_is_rejected(tmp_path):
    root = _make_package(tmp_path)
    (root / "code" / "mod.py").write_text("VALUE = 2  # tampered\n", encoding="utf-8")
    proc = _run(root, "--manifest", str(root / MANIFEST_NAME))
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "HASH code/mod.py" in out, out


def test_in_package_output_dir_is_rejected(tmp_path):
    root = _make_package(tmp_path)
    outdir = root / "experiments" / "run_001" / "results"
    outdir.mkdir(parents=True)
    (outdir / "run.log").write_text("runtime output left inside the package\n", encoding="utf-8")
    proc = _run(root, "--manifest", str(root / MANIFEST_NAME))
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "output_artifact" in out and "run.log" in out, out


def test_placeholder_data_in_several_legitimate_dirs_is_rejected(tmp_path):
    files = dict(CLEAN_FILES)
    files["data/x.csv"] = f"a,b\n1,{PLACEHOLDER}\n"
    files["code/configs/placeholder.yaml"] = f"verdict: {PLACEHOLDER}\n"
    files["experiments/misc/records.json"] = f'{{"verdict": "{PLACEHOLDER}"}}\n'
    files["experiments/misc/records.dat"] = f"{PLACEHOLDER}\n"   # unknown suffix must not bypass
    root = _make_package(tmp_path, files)
    # --scan-only proves detection does not depend on the manifest.
    proc = _run(root, "--scan-only")
    out = _combined(proc)
    assert proc.returncode != 0, out
    for rel in ("data/x.csv", "code/configs/placeholder.yaml",
                "experiments/misc/records.json", "experiments/misc/records.dat"):
        assert f"placeholder_verdict {rel}" in out, out


def test_replaced_model_data_kept_filename_is_rejected_scan_only(tmp_path):
    files = dict(CLEAN_FILES)
    files["experiments/models/model_before.net"] = "P 1\nT 1\n"
    root = _make_package(tmp_path, files)
    (root / "experiments" / "models" / "model_before.net").write_text(
        f"{PLACEHOLDER}\n", encoding="utf-8")
    proc = _run(root, "--scan-only")
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "placeholder_verdict experiments/models/model_before.net" in out, out


def test_placeholder_data_inside_gzip_member_is_rejected(tmp_path):
    files = dict(CLEAN_FILES)
    files["experiments/misc/records.csv.gz"] = gzip.compress(
        f"a,b\n1,{PLACEHOLDER}\n".encode())
    root = _make_package(tmp_path, files)
    proc = _run(root, "--scan-only")
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "placeholder_verdict experiments/misc/records.csv.gz" in out, out


def test_symlink_replacing_registered_file_is_rejected(tmp_path):
    root = _make_package(tmp_path)
    target = root / "code" / "mod.py"
    target.unlink()
    os.symlink(root / "reproduce" / "notes.txt", target)
    proc = _run(root)
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "symlink" in out, out


def test_manifest_absolute_and_dotdot_paths_are_rejected(tmp_path):
    root = _make_package(tmp_path)
    with open(root / MANIFEST_NAME, "a", encoding="utf-8") as f:
        f.write("0" * 64 + "  ../outside.txt\n")
        f.write("1" * 64 + "  /etc/passwd\n")
    proc = _run(root, "--manifest", str(root / MANIFEST_NAME))
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "MANIFEST" in out and "absolute path" in out, out


def test_stale_allowlist_entry_fails_closed(tmp_path):
    files = dict(CLEAN_FILES)
    files[ALLOWLIST_REL] = ("file,rule,match_substring,justification\n"
                            "reproduce/notes.txt,email,absent-substring,reviewed\n")
    root = _make_package(tmp_path, files)
    proc = _run(root)
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "stale_allowlist_entry" in out, out


def test_allowlist_cannot_silence_structural_findings(tmp_path):
    files = dict(CLEAN_FILES)
    files[ALLOWLIST_REL] = ("file,rule,match_substring,justification\n"
                            "code/mod.py,symlink,mod,attempt to silence structure\n")
    root = _make_package(tmp_path, files)
    proc = _run(root)
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "allowlist_invalid_rule" in out, out


# ------------------------------------------------- machine-path leakage (F4 hardening)
def test_machine_paths_in_registered_data_are_rejected(tmp_path):
    """CI-runner and personal machine paths must be detected even inside a
    registered, hash-consistent data file (the manifest is rewritten after the
    injection so only the privacy rules can fire)."""
    # Synthetic markers are assembled at runtime so this test module does not
    # itself contain machine-path literals that the scanner would flag.
    ci_python = "/" + "opt/hostedtoolcache" + "/Python/3.11.18/x64/bin/python"
    ci_workspace = "/" + "home/runner/work" + "/synthetic-repo"
    macos_path = "/" + "Users" + "/synthetic-user/work/x"
    windows_path = "C:" + "\\" + "\\" + "Users" + "\\" + "\\" + "synthetic-user" + "\\" + "\\" + "work" + "\\" + "\\" + "x"
    files = dict(CLEAN_FILES)
    files["experiments/records.jsonl"] = (
        '{"error": "TimeoutExpired: Command \'[\'%s\', \'%s/'
        'experiments/code/run_case.py\']\' timed out"}\n'
        '{"path": "%s"}\n'
        '{"path": "%s"}\n'
    ) % (ci_python, ci_workspace, macos_path, windows_path)
    root = _make_package(tmp_path, files)
    proc = _run(root)
    out = _combined(proc)
    assert proc.returncode != 0, out
    assert "ci_toolcache_path" in out, out
    assert "ci_runner_workspace" in out, out
    assert "personal_path_macos" in out, out
    assert "personal_path_windows" in out, out
