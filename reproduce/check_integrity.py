"""Package hygiene, privacy and placeholder-data scanner.

By default, scan the entire supplied package WITHOUT requiring a package-wide
SHA-256 manifest.  The delivered review package deliberately omits that manifest;
therefore a passing default scan does not establish byte-for-byte file identity.
An optional external manifest may be checked explicitly with --manifest PATH.

Usage from the package root:
    python3 reproduce/check_integrity.py                  # default hygiene scan
    python3 reproduce/check_integrity.py --selftest       # adversarial tests
    python3 reproduce/check_integrity.py --manifest PATH  # opt-in hash verification

All directories and files, including hidden and binary files, are inspected for
forbidden structure. Text/gzip records are scanned for placeholders and machine
paths; source files are scanned for privacy.  The optional reviewed allowlist
(reproduce/scan_allowlist.csv) only exempts exact content findings and never
structural hazards. Legitimate frozen results/ directories are limited to their
known experiment locations.  An explicit manifest, when supplied, additionally
checks registered filenames, sizes and hashes and rejects unlisted files.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import ipaddress
import json
import os
import re
import sys
import tempfile
from pathlib import Path, PurePosixPath

# Never write bytecode: this script lives inside the package it protects.
sys.dont_write_bytecode = True

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "manifest.sha256"
ALLOWLIST_REL = "reproduce/scan_allowlist.csv"
MAX_FILE_BYTES = 80 * 1024 * 1024
MAX_GZIP_INFLATE_BYTES = 512 * 1024 * 1024
GZIP_CHUNK = 1 << 20

# --------------------------------------------------------------------------- hygiene rules
CACHE_DIR_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
                   ".ipynb_checkpoints", ".cache", "cache", "caches", ".sass-cache"}
VCS_DIR_NAMES = {".git", ".svn", ".hg", ".bzr", "__MACOSX"}
FORBIDDEN_DIR_NAMES = VCS_DIR_NAMES | {".venv", "venv", "node_modules", ".idea", ".vscode",
                                       ".next", ".tox", ".eggs"}
# Directories that must never exist inside the delivered package: they are runtime
# output locations (all documented entry points write outside the package).
FORBIDDEN_OUTPUT_DIR_NAMES = {"reproduction_output", "adjustment_output", "reproductions",
                              "reproduction_results", "output", "outputs", "out", "logs",
                              "tmp", "temp", "scratch"}
# `results/` cannot be forbidden outright: experiments/*/results/ are legitimate
# frozen-data directories of this package.  They are audited instead: every file
# Frozen results/ directories are allowed at only these locations.  Without an
# explicit manifest, changes to files within them cannot be detected by hashes.
AUDITED_OUTPUT_DIR_NAMES = {"results"}
EXPECTED_RESULTS_DIRS = {"experiments/scalability/results", "experiments/task_preservation/results"}

FORBIDDEN_NAME_PATTERNS = [
    (re.compile(r"^\.DS_Store$"), "macOS Finder metadata"),
    (re.compile(r"^\._"), "macOS AppleDouble file"),
    (re.compile(r"^Thumbs\.db$", re.IGNORECASE), "Windows thumbnail cache"),
    (re.compile(r"\.py[co]$"), "python byte-code"),
    (re.compile(r"\.(pem|key|p12|pfx|kdbx)$"), "credential container"),
    (re.compile(r"\.(zip|tar|tar\.gz|tgz|7z|rar|bz2|xz)$"),
     "nested archive (not allowed in this package)"),
    (re.compile(r"\.ipynb$"), "notebook (not part of the frozen experiment code)"),
    (re.compile(r"\.(tmp|temp|bak|orig|rej|swp|swo)$"), "temporary/editor file"),
    (re.compile(r"^~|^\.#|^#.*#$"), "editor backup/lock file"),
    (re.compile(r"^(?:pilot_full|phase2_audit|writing_readiness_audit|fresh_success|flip_120|"
                r"gate_pass|old_final|latest_fixed|agent_output|R3_2|repair_domain_extended)"
                r"(?:$|[._])"), "internal workflow filename"),
]
# NOTE: a bare `.gz` suffix is a frozen single-file data container used by the
# registered experiment records (17 files), not a nested archive tree; it is allowed
# but its decompressed content is scanned for placeholder data below.
TEXT_SUFFIXES = {".py", ".md", ".txt", ".csv", ".tsv", ".json", ".yaml", ".yml", ".cfg",
                 ".ini", ".toml", ".sh", ".bash", ".zsh", ".bib", ".tex", ".html", ".js",
                 ".mjs", ".env", ".lock", ".r", ".net", ".pnet", ".jsonl", ".ndjson",
                 ".sha256"}
SOURCE_CODE_SUFFIXES = {".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".ts", ".r", ".ipynb"}
DOCUMENTATION_SUFFIXES = {".md", ".rst", ".tex", ".bib"}

# --------------------------------------------------------------------------- privacy rules
# Grammars only -- no literal real-world values are stored in this file.
PRIVACY_RULES = [
        ("phone_cn_mobile",
         re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)"),
         "possible Chinese mobile number"),
        ("phone_intl_generic",
         re.compile(r"(?<![\d/])\+\d{1,3}[-\s]\d{2,4}[-\s]\d{6,10}(?!\d)"),
         "possible international phone number"),
        ("email",
         re.compile(r"[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}"),
         "e-mail address"),
        ("personal_path_macos",
         re.compile(r"/Users/[A-Za-z0-9._-]+"),
         "macOS personal absolute path"),
        ("personal_path_windows",
         re.compile(r"[A-Za-z]:\\+Users\\+[A-Za-z0-9._ -]+"),
         "Windows personal absolute path"),
        ("ci_runner_workspace",
         re.compile(r"/home/runner/work/[A-Za-z0-9._-]+"),
         "CI runner workspace absolute path"),
        ("ci_toolcache_path",
         re.compile(r"/opt/hostedtoolcache/[A-Za-z0-9._/-]+"),
         "CI hosted-toolcache absolute path"),
        ("home_dir_tilde",
         re.compile(r"~[A-Za-z0-9._-]+/(?:Documents|Desktop|Downloads|Library)"),
         "personal home-directory path"),
        ("ssh_private_key",
         re.compile(r"-----BEGIN (?:RSA |DSA |EC |OPENSSH |PGP )?PRIVATE KEY(?: BLOCK)?-----"),
         "private key material"),
        ("ssh_public_key",
         re.compile(r"ssh-(?:rsa|ed25519|dss) [A-Za-z0-9+/=]{40,}"),
         "SSH public key"),
        ("api_key_openai",
         re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
         "possible API key"),
        ("api_key_github",
         re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
         "possible GitHub token"),
        ("api_key_github_fine",
         re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
         "possible GitHub fine-grained token"),
        ("api_key_aws",
         re.compile(r"AKIA[0-9A-Z]{16}"),
         "possible AWS access key"),
        ("api_key_google",
         re.compile(r"AIza[0-9A-Za-z_-]{35}"),
         "possible Google API key"),
        ("api_key_slack",
         re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
         "possible Slack token"),
        ("bearer_token",
         re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
         "bearer token"),
        ("password_assignment",
         re.compile(r"(?i)\b(?:password|passwd|pwd)\b['\"]?\s*[=:]\s*['\"][^'\"]{3,}['\"]"),
         "hard-coded password"),
        ("secret_assignment",
         re.compile(r"(?i)\b(?:secret|api_key|apikey|access_token|private_key)\b\s*[=:]\s*"
                    r"['\"][^'\"]{8,}['\"]"),
         "hard-coded secret"),
        ("credential_env_var",
         re.compile(r"(?i)\b[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY)[A-Z0-9_]*"
                    r"\s*=\s*\S+"),
         "credential-like environment variable"),
]

# Content rules may be silenced by the reviewed allowlist; structural rules may not.
CONTENT_RULES = {name for name, _, _ in PRIVACY_RULES} | {"public_ip", "placeholder_verdict"}
ALLOWLIST_FIELDS = {"file", "rule", "match_substring", "justification"}

# Data-integrity rule: placeholder verdicts must never appear in delivered data.
_PLACEHOLDER_VERDICT = "DRY" + "_OK"
PLACEHOLDER_DATA_PATTERNS = [
    (re.compile(re.escape(_PLACEHOLDER_VERDICT)), "placeholder verdict in delivered data"),
]
PLACEHOLDER_DATA_BYTES = [
    (_PLACEHOLDER_VERDICT.encode(), "placeholder verdict in delivered data (gzip member)"),
]

# Machine-generated tabular experiment records legitimately contain long digit runs and
# address-like tokens as MEASUREMENT VALUES.  Contact-PII rules are therefore scoped to
# human-authored file types; every other privacy rule applies everywhere.
TABULAR_DATA_SUFFIXES = {".csv", ".tsv", ".jsonl", ".ndjson", ".net", ".json", ".gz"}
CONTACT_RULES = {"phone_cn_mobile", "phone_intl_generic", "email"}

IP_PATTERN = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


# --------------------------------------------------------------------------- helpers
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _decode_text(raw: bytes):
    """Return decoded text, or None when the file is not UTF-8 text."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def validate_manifest_rel(rel: str) -> str:
    """Return a problem description for an unsafe manifest path, else ''."""
    if not rel or rel != rel.strip() or rel != rel.strip(" "):
        return "empty or padded path"
    p = Path(rel)
    if p.is_absolute():
        return "absolute path"
    if re.match(r"^[A-Za-z]:", rel) or rel.startswith("\\"):
        return "absolute/drive path"
    if "\\" in rel:
        return "backslash path"
    parts = rel.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return "empty, '.' or '..' segment"
    return ""


def parse_manifest(path: Path):
    """Parse manifest.sha256. Return (entries, problems). entries=(digest, size|None, rel)."""
    entries = []
    problems = []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return [], [f"MANIFEST unreadable {path.name}: {e}"]
    seen = set()
    for lineno, rawline in enumerate(text.splitlines(), 1):
        line = rawline.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("  ")
        if len(parts) == 3 and parts[1].isdigit():
            digest, size_s, rel = parts
            size = int(size_s)
        elif len(parts) == 2:
            digest, rel = parts
            size = None
        else:
            problems.append(f"MANIFEST malformed line {lineno}: {line[:100]!r}")
            continue
        if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            problems.append(f"MANIFEST invalid digest line {lineno}: {digest[:40]!r}")
            continue
        rel_problem = validate_manifest_rel(rel)
        if rel_problem:
            problems.append(f"MANIFEST invalid path line {lineno} ({rel_problem}): {rel[:100]!r}")
            continue
        if rel == MANIFEST_NAME:
            problems.append("MANIFEST self-entry: manifest.sha256 may not register itself "
                            "(a manifest cannot contain its own hash)")
            continue
        if rel in seen:
            problems.append(f"MANIFEST duplicate entry: {rel}")
            continue
        seen.add(rel)
        entries.append((digest.lower(), size, rel))
    return entries, problems


def _is_public_ip_literal(match_text: str) -> bool:
    try:
        ip = ipaddress.ip_address(match_text)
    except ValueError:
        return False
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                or ip.is_unspecified or ip.is_reserved)


def _placeholder_applies(rel: str) -> bool:
    """Documented placeholder-data scoping rule (see module docstring)."""
    if rel in (MANIFEST_NAME, ALLOWLIST_REL):
        return False  # integrity registries, not delivered data
    suffix = PurePosixPath(rel).suffix.lower()
    if suffix in SOURCE_CODE_SUFFIXES or suffix in DOCUMENTATION_SUFFIXES:
        return False
    return True


CHECKSUM_REGISTRY_SUFFIXES = {".sha256"}


def scan_text(rel: str, text: str, allow: dict):
    """Return a list of finding strings for one text file."""
    findings = []
    if rel == ALLOWLIST_REL:
        # The reviewed allowlist necessarily contains the exact substrings it
        # silences; it is hash-registered in the manifest instead of content-scanned.
        return findings
    suffix = PurePosixPath(rel).suffix.lower()
    # A SHA-256 checksum registry holds only hex digests and file names; hex digests
    # randomly match the digit-based PII grammars (a valid digest in this very package
    # contains a character run that looks like a phone number), so these registries are
    # validated structurally (manifest registration / format) rather than scanned for
    # personal data.  They are still placeholder-scanned below.
    checksum_registry = suffix in CHECKSUM_REGISTRY_SUFFIXES or rel == MANIFEST_NAME
    if not checksum_registry:
        for name, pat, label in PRIVACY_RULES:
            if name in CONTACT_RULES and suffix in TABULAR_DATA_SUFFIXES:
                continue
            for m in pat.finditer(text):
                sub = m.group(0)
                if sub in allow.get((rel, name), ()):
                    continue
                findings.append(f"PRIVACY {name} {rel}: {label}: {sub[:60]}")
        for m in IP_PATTERN.finditer(text):
            sub = m.group(0)
            if not _is_public_ip_literal(sub):
                continue
            if sub in allow.get((rel, "public_ip"), ()):
                continue
            findings.append(f"PRIVACY public_ip {rel}: public IP address: {sub}")
    if _placeholder_applies(rel):
        for pat, label in PLACEHOLDER_DATA_PATTERNS:
            if pat.search(text):
                findings.append(f"DATA_INTEGRITY placeholder_verdict {rel}: {label}")
                break
    return findings


def _scan_gzip(rel: str, path: Path, problems: list) -> None:
    """Scan a gzip member for placeholder data (streaming, bounded)."""
    total = 0
    carry = b""
    try:
        with gzip.open(path, "rb") as fh:
            while True:
                chunk = fh.read(GZIP_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_GZIP_INFLATE_BYTES:
                    problems.append(
                        f"DATA_INTEGRITY gzip_scan_limit {rel}: inflated member exceeds "
                        f"{MAX_GZIP_INFLATE_BYTES} bytes and could not be fully scanned")
                    return
                buf = carry + chunk
                for needle, label in PLACEHOLDER_DATA_BYTES:
                    if needle in buf:
                        problems.append(f"DATA_INTEGRITY placeholder_verdict {rel}: {label}")
                        return
                carry = buf[-32:]
    except (OSError, EOFError, gzip.BadGzipFile) as e:
        problems.append(f"HYGIENE unreadable_gzip {rel}: {e}")


def load_allowlist(root: Path):
    """Load the reviewed allowlist. Return ({ (rel, rule): [substrings] }, problems)."""
    path = root / ALLOWLIST_REL
    if not path.is_file():
        return {}, []
    problems = []
    entries: dict = {}
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return {}, [f"HYGIENE allowlist_unreadable {ALLOWLIST_REL}: {e}"]
    try:
        reader = csv.DictReader(text.splitlines())
        fieldnames = set(reader.fieldnames or [])
        missing = ALLOWLIST_FIELDS - fieldnames
        if missing:
            return {}, [f"HYGIENE allowlist_schema {ALLOWLIST_REL}: missing column(s) "
                        f"{sorted(missing)}"]
        for lineno, row in enumerate(reader, 2):
            where = f"{ALLOWLIST_REL}:{lineno}"
            rel = (row.get("file") or "").strip()
            rule = (row.get("rule") or "").strip()
            sub = row.get("match_substring") or ""
            justification = (row.get("justification") or "").strip()
            if not rel or validate_manifest_rel(rel):
                problems.append(f"HYGIENE allowlist_invalid_row {where}: bad file {rel!r}")
                continue
            if rule not in CONTENT_RULES:
                problems.append(f"HYGIENE allowlist_invalid_rule {where}: {rule!r} cannot "
                                f"silence structural findings")
                continue
            if not sub.strip():
                problems.append(f"HYGIENE allowlist_invalid_row {where}: empty match_substring")
                continue
            if not justification:
                problems.append(f"HYGIENE allowlist_invalid_row {where}: empty justification")
                continue
            target = root / rel
            if not target.is_file():
                problems.append(f"HYGIENE stale_allowlist_entry {where}: file absent: {rel}")
                continue
            try:
                body = target.read_bytes()
            except OSError as e:
                problems.append(f"HYGIENE allowlist_invalid_row {where}: unreadable {rel}: {e}")
                continue
            if sub.encode("utf-8") not in body:
                problems.append(f"HYGIENE stale_allowlist_entry {where}: substring no longer "
                                f"present in {rel}")
                continue
            bucket = entries.setdefault((rel, rule), [])
            if sub in bucket:
                problems.append(f"HYGIENE duplicate_allowlist_entry {where}: {rel}::{rule}")
                continue
            bucket.append(sub)
    except csv.Error as e:
        return {}, [f"HYGIENE allowlist_unreadable {ALLOWLIST_REL}: {e}"]
    return entries, problems


# --------------------------------------------------------------------------- filesystem walk
def _check_dir_name(name: str, rel: str, problems: list) -> bool:
    """Record a structural finding for a directory name. Return True for audited names."""
    if name in CACHE_DIR_NAMES:
        problems.append(f"HYGIENE cache_dir {rel}")
        return False
    if name in FORBIDDEN_DIR_NAMES:
        problems.append(f"HYGIENE forbidden_dir {rel}")
        return False
    if name in FORBIDDEN_OUTPUT_DIR_NAMES:
        problems.append(f"HYGIENE output_dir {rel}")
        return False
    if name in AUDITED_OUTPUT_DIR_NAMES:
        if rel not in EXPECTED_RESULTS_DIRS:
            problems.append(f"HYGIENE unexpected_results_dir {rel}: "
                            "new runtime results must be written outside the package")
        return True
    if name.startswith("."):
        problems.append(f"HYGIENE hidden_dir {rel}")
    return False


def _check_file(path: str, rel: str, name: str, registry, allow: dict, problems: list,
                scan_only: bool = False) -> None:
    came_from_stat = os.stat(path, follow_symlinks=False)
    size = came_from_stat.st_size
    name_flagged = False
    for pat, label in FORBIDDEN_NAME_PATTERNS:
        if pat.search(name):
            problems.append(f"HYGIENE {label} {rel}")
            name_flagged = True
    if name.startswith(".") and not name_flagged:
        problems.append(f"HYGIENE hidden_file {rel}")
    if size > MAX_FILE_BYTES:
        problems.append(f"HYGIENE oversized_file {rel} ({size} B)")
        return  # too large to content-scan; already a finding
    parts = rel.split("/")[:-1]
    audited = [part for part in parts if part in AUDITED_OUTPUT_DIR_NAMES]
    # Only an explicitly selected manifest can detect unregistered files within
    # a legitimate frozen results/ directory; default hygiene scanning cannot.
    if audited and not scan_only and registry is not None and rel not in registry:
        problems.append(f"HYGIENE output_artifact {rel}: unregistered file inside a "
                        f"{audited[-1]}/ directory (runtime output must stay outside the package)")
    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        problems.append(f"HYGIENE unreadable {rel}: {e}")
        return
    text = _decode_text(raw)
    if text is not None:
        problems.extend(scan_text(rel, text, allow))
    elif PurePosixPath(rel).suffix.lower() == ".gz":
        _scan_gzip(rel, Path(path), problems)
    # any other binary file: name/registration rules already applied above


def walk_package(root: Path, registry, allow: dict, problems: list, scan_only: bool = False):
    """Walk every entry. Return the list of regular-file relative paths."""
    files = []

    def walk(abs_dir: Path, rel_prefix: str) -> int:
        count = 0
        try:
            entries = sorted(os.scandir(abs_dir), key=lambda e: e.name)
        except OSError as e:
            problems.append(f"HYGIENE unreadable_dir {rel_prefix or '.'}: {e}")
            return 0
        for entry in entries:
            name = entry.name
            rel = f"{rel_prefix}/{name}" if rel_prefix else name
            if entry.is_symlink():
                problems.append(f"HYGIENE symlink {rel} -> {os.readlink(entry.path)}")
                continue
            if entry.is_dir(follow_symlinks=False):
                _check_dir_name(name, rel, problems)
                count += walk(Path(entry.path), rel)
                continue
            if entry.is_file(follow_symlinks=False):
                count += 1
                files.append(rel)
                _check_file(entry.path, rel, name, registry, allow, problems,
                            scan_only=scan_only)
                continue
            problems.append(f"HYGIENE non_regular_file {rel}")
        if rel_prefix and PurePosixPath(rel_prefix).name in AUDITED_OUTPUT_DIR_NAMES:
            if count == 0:
                problems.append(f"HYGIENE empty_output_dir {rel_prefix}")
        return count

    walk(root, "")
    return files


# --------------------------------------------------------------------------- evaluation
class Report:
    def __init__(self, root, scan_only: bool):
        self.root = str(root)
        self.scan_only = scan_only
        self.files = 0
        self.manifest_entries = 0
        self.problems = []

    @property
    def exit_code(self) -> int:
        return 0 if not self.problems else 1

    def as_dict(self) -> dict:
        return {"root": self.root, "scan_only": self.scan_only, "files": self.files,
                "manifest_entries": self.manifest_entries, "problems": self.problems}


def evaluate(root=None, manifest=None, scan_only: bool = False) -> Report:
    """Run all enabled checks against `root` (default: this package)."""
    root = Path(root or PACKAGE_ROOT).resolve()
    rep = Report(root, scan_only)
    # Manifest mode is opt-in.  Do not auto-discover or require a deleted manifest.
    manifest_path = Path(manifest).resolve() if manifest else None
    entries = []
    registry = None
    if manifest_path is not None and not scan_only:
        if manifest_path.is_file():
            entries, manifest_problems = parse_manifest(manifest_path)
            rep.problems.extend(manifest_problems)
            registry = {rel for _digest, _size, rel in entries}
        else:
            rep.problems.append(f"MANIFEST missing: explicit file {manifest_path} not found")

    allow, allow_problems = load_allowlist(root)
    rep.problems.extend(allow_problems)

    files = walk_package(root, registry, allow, rep.problems, scan_only=scan_only)
    rep.files = len(files)
    rep.manifest_entries = len(entries)

    if manifest_path is not None and not scan_only and registry is not None:
        on_disk = set(files)
        for digest, size, rel in entries:
            f = root / rel
            if f.is_symlink():
                rep.problems.append(f"MISSING {rel}: registered path was replaced by a symlink")
                continue
            if not f.is_file():
                rep.problems.append(f"MISSING {rel}")
                continue
            if size is not None:
                actual_size = f.stat().st_size
                if actual_size != size:
                    rep.problems.append(f"SIZE {rel}: {actual_size} != {size}")
                    continue
            actual = sha256_file(f)
            if actual != digest:
                rep.problems.append(f"HASH {rel}")
        for rel in sorted(on_disk - registry - {MANIFEST_NAME}):
            rep.problems.append(f"UNLISTED {rel}")
        for rel in sorted(registry - on_disk):
            rep.problems.append(f"LISTED_BUT_ABSENT {rel}")
    rep.problems = _dedupe(rep.problems)
    return rep


def _dedupe(items):
    seen = set()
    out = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


# --------------------------------------------------------------------------- self tests
# Every marker below is SYNTHETIC and constructed at runtime (never stored as a literal
# that this scanner's own rules would match in its own source).
_S = {
    "cn_mobile": "1" + "38" + "0" * 8,                  # synthetic CN-shaped number
    "gh_token": "ghp_" + "B" * 36,                      # synthetic token
    "pwd": '"pa" + "ssword": "synthetic-secret-value"', # assembled in the test below
    "macos_path": "/" + "Users" + "/" + "sample" + "user",        # synthetic username
    "email": "some" + "one" + "@example" + ".invalid",   # reserved .invalid TLD
    "ssh_key": "-----BEGIN " + "OPENSSH PRIVATE KEY" + "-----",
    "placeholder": "DRY" + "_OK",                        # synthetic placeholder verdict
    "ci_workspace": "/" + "home/runner/work" + "/" + "synthetic-repo",   # synthetic CI workspace
    "ci_toolcache": "/" + "opt/hostedtoolcache" + "/Python/9.9.9/x64/bin/python",
}
SELFTEST_CASES = [
    ("plain python file", "alpha.py", "x = 1\n", "phone_cn_mobile", _S["cn_mobile"]),
    ("scanner's own source copy", "verify_package_copy.py", "# copy\n", "api_key_github",
     _S["gh_token"]),
    ("json config", "cfg.json", "{}\n", "password_assignment",
     '"pass' + 'word": "synthetic-secret-value"'),
    ("nested directory", "a/b/c/deep.yml", "k: v\n", "personal_path_macos",
     _S["macos_path"]),
    ("readme", "README.md", "# t\n", "email", _S["email"]),
    ("shell script", "run.sh", "#!/bin/sh\n", "ssh_private_key", _S["ssh_key"]),
    ("csv data", "data/x.csv", "a,b\n", "placeholder_verdict", _S["placeholder"]),
    ("ci workspace path in record", "experiments/rec.json", "{}\n", "ci_runner_workspace",
     _S["ci_workspace"]),
    ("ci toolcache path in record", "experiments/rec2.json", "{}\n", "ci_toolcache_path",
     _S["ci_toolcache"]),
]

CLEAN_FILES = {
    "README.md": "# synthetic package\n\nNo personal data here.\n",
    "code/mod.py": "VALUE = 1\n",
    "code/configs/settings.json": '{"alpha": 1}\n',
    "experiments/table.csv": "a,b\n1,2\n",
    "reproduce/notes.txt": "nothing to report\n",
}


def _write_manifest(root: Path) -> None:
    lines = []
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel == MANIFEST_NAME:
            continue
        lines.append(f"{sha256_file(p)}  {rel}")
    (root / MANIFEST_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _make_package(base: Path, files: dict) -> Path:
    root = base / "pkg"
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    _write_manifest(root)
    return root


def _case_clean(base: Path) -> Path:
    return _make_package(base, dict(CLEAN_FILES))


def _case_pyc(base: Path) -> Path:
    root = _make_package(base, dict(CLEAN_FILES))
    cache = root / "reproduce/__pycache__"
    cache.mkdir(parents=True)
    (cache / "adversarial.cpython-311.pyc").write_bytes(b"\x00\x01\x02 not real bytecode\n")
    return root


def _case_unregistered_text(base: Path) -> Path:
    root = _make_package(base, dict(CLEAN_FILES))
    (root / "reproduce/adversarial_notes.txt").write_text("injected\n", encoding="utf-8")
    return root


def _case_modified_registered(base: Path) -> Path:
    root = _make_package(base, dict(CLEAN_FILES))
    (root / "code/mod.py").write_text("VALUE = 2  # tampered\n", encoding="utf-8")
    return root


def _case_output_dir(base: Path) -> Path:
    root = _make_package(base, dict(CLEAN_FILES))
    out = root / "experiments/run_001/results"
    out.mkdir(parents=True)
    (out / "run.log").write_text("runtime output left inside the package\n", encoding="utf-8")
    return root


def _case_pytest_cache(base: Path) -> Path:
    root = _make_package(base, dict(CLEAN_FILES))
    cache = root / ".pytest_cache/v/cache"
    cache.mkdir(parents=True)
    (cache / "lastfailed").write_text("{}\n", encoding="utf-8")
    return root


def _case_placeholder_dirs(base: Path) -> Path:
    files = dict(CLEAN_FILES)
    files["data/x.csv"] = f"a,b\n1,{_S['placeholder']}\n"
    files["code/configs/placeholder.yaml"] = f"verdict: {_S['placeholder']}\n"
    files["experiments/misc/records.json"] = f'{{"verdict": "{_S["placeholder"]}"}}\n'
    files["experiments/misc/records.dat"] = f"{_S['placeholder']}\n"
    return _make_package(base, files)


def _case_placeholder_gzip(base: Path) -> Path:
    files = dict(CLEAN_FILES)
    payload = f"a,b\n1,{_S['placeholder']}\n".encode()
    files["experiments/misc/records.csv.gz"] = gzip.compress(payload)
    return _make_package(base, files)


def _case_replaced_model(base: Path) -> Path:
    files = dict(CLEAN_FILES)
    files["experiments/models/model_before.net"] = "P 1\nT 1\n"
    root = _make_package(base, files)
    # Same filename; hygiene scanning must still detect the placeholder content.
    (root / "experiments/models/model_before.net").write_text(
        f"{_S['placeholder']}\n", encoding="utf-8")
    return root


def _case_symlink(base: Path) -> Path:
    root = _make_package(base, dict(CLEAN_FILES))
    target = root / "code/mod.py"
    target.unlink()
    os.symlink(root / "reproduce/notes.txt", target)
    return root


def _case_stale_allowlist(base: Path) -> Path:
    files = dict(CLEAN_FILES)
    files[ALLOWLIST_REL] = ("file,rule,match_substring,justification\n"
                            "reproduce/notes.txt,email,absent-substring,reviewed\n")
    return _make_package(base, files)


def _case_structural_allowlist(base: Path) -> Path:
    files = dict(CLEAN_FILES)
    files[ALLOWLIST_REL] = ("file,rule,match_substring,justification\n"
                            "code/mod.py,symlink,mod,attempt to silence structure\n")
    return _make_package(base, files)


def _case_valid_allowlist(base: Path) -> Path:
    files = dict(CLEAN_FILES)
    note = f"synthetic review contact: {_S['email']}\n"
    files["experiments/contact_note.txt"] = note
    files[ALLOWLIST_REL] = ("file,rule,match_substring,justification\n"
                            f"experiments/contact_note.txt,email,{_S['email']},"
                            "synthetic self-test row\n")
    return _make_package(base, files)


def _case_unreviewed_contact(base: Path) -> Path:
    files = dict(CLEAN_FILES)
    files["experiments/contact_note.txt"] = f"synthetic review contact: {_S['email']}\n"
    return _make_package(base, files)


def _case_manifest_traversal(base: Path) -> Path:
    root = _make_package(base, dict(CLEAN_FILES))
    with open(root / MANIFEST_NAME, "a", encoding="utf-8") as f:
        f.write("0" * 64 + "  ../outside.txt\n")
        f.write("1" * 64 + "  /etc/passwd\n")
    return root


INJECTION_CASES = [
    ("clean synthetic package", "PASS", _case_clean, False, ()),
    ("clean synthetic package (scan-only)", "PASS", _case_clean, True, ()),
    ("injected unregistered .pyc under __pycache__", "REJECT", _case_pyc, False,
     ("cache_dir", ".pyc", "UNLISTED")),
    ("injected unregistered text file", "REJECT", _case_unregistered_text, False,
     ("UNLISTED", "adversarial_notes.txt")),
    ("modified registered file", "REJECT", _case_modified_registered, False, ("HASH code/mod.py",)),
    ("created in-package output dir with artifact", "REJECT", _case_output_dir, False,
     ("results", "output_artifact")),
    ("created .pytest_cache", "REJECT", _case_pytest_cache, False, ("cache_dir", ".pytest_cache")),
    ("placeholder data in several legitimate dirs", "REJECT", _case_placeholder_dirs, False,
     ("placeholder_verdict", "data/x.csv", "code/configs/placeholder.yaml",
      "experiments/misc/records.json", "experiments/misc/records.dat")),
    ("placeholder data hidden in a gzip member", "REJECT", _case_placeholder_gzip, False,
     ("placeholder_verdict", "records.csv.gz")),
    ("replaced model data keeping the filename (scan-only)", "REJECT", _case_replaced_model,
     True, ("placeholder_verdict", "model_before.net")),
    ("symlink bypass of a registered file", "REJECT", _case_symlink, False, ("symlink",)),
    ("stale allowlist entry fails closed", "REJECT", _case_stale_allowlist, False,
     ("stale_allowlist_entry",)),
    ("allowlist cannot silence structural findings", "REJECT", _case_structural_allowlist,
     False, ("allowlist_invalid_rule",)),
    ("manifest absolute/.. path rejected", "REJECT", _case_manifest_traversal, False,
     ("MANIFEST",)),
    ("unreviewed contact data is rejected", "REJECT", _case_unreviewed_contact, False,
     ("PRIVACY email",)),
    ("reviewed allowlist row permits the exact substring", "PASS", _case_valid_allowlist,
     False, ()),
]


def _legacy_selftest_legacy() -> int:
    """The eight historical detection cases (7 markers + negative control)."""
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="scan_selftest_legacy_"))
    fails = 0
    try:
        for label, name, prefix, rule, marker in SELFTEST_CASES:
            case = tmp / f"case_{rule}"
            case.mkdir(parents=True, exist_ok=True)
            target = case / name
            if label == "scanner's own source copy":
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(Path(__file__), target)
                target.write_text(target.read_text() + f"\n# {marker}\n", encoding="utf-8")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(prefix + f"{marker}\n", encoding="utf-8")
            text = target.read_text(encoding="utf-8", errors="replace")
            rel = target.relative_to(tmp).as_posix()
            findings = scan_text(rel, text, {})
            hit_rules = {f.split(" ", 2)[1] for f in findings}
            ok = rule in hit_rules
            print(f"{'PASS' if ok else 'FAIL'}  selftest[{label}] expected=PASS "
                  f"(rule {rule} detected)")
            if not ok:
                fails += 1
        clean = tmp / "clean.py"
        clean.write_text("import json\nprint(json.dumps({'a': 1}))\n", encoding="utf-8")
        findings = scan_text("clean.py", clean.read_text(encoding="utf-8"), {})
        ok = not findings
        print(f"{'PASS' if ok else 'FAIL'}  selftest[negative control] expected=PASS "
              f"(no findings)" + (f" but got {findings}" if findings else ""))
        if not ok:
            fails += 1
        return fails
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _injection_selftest() -> int:
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="scan_selftest_injection_"))
    fails = 0
    try:
        for label, expect, builder, scan_only, must in INJECTION_CASES:
            base = tmp / ("case_" + re.sub(r"[^a-z0-9]+", "_", label.lower()))
            base.mkdir()
            try:
                root = builder(base)
            except Exception as e:  # noqa: BLE001 - a broken fixture is a failed case
                print(f"FAIL  selftest[{label}] expected={expect} fixture error: {e}")
                fails += 1
                continue
            rep = evaluate(root=root,
                           manifest=(root / MANIFEST_NAME if not scan_only else None),
                           scan_only=scan_only)
            blob = "\n".join(rep.problems)
            if expect == "PASS":
                ok = rep.exit_code == 0
                detail = "" if ok else f" exit={rep.exit_code} problems={rep.problems[:4]}"
            else:
                missing = [m for m in must if m not in blob]
                ok = rep.exit_code != 0 and not missing
                detail = ""
                if rep.exit_code == 0:
                    detail = " exit=0 (attack was NOT detected)"
                elif missing:
                    detail = f" missing expected finding(s)={missing} got={rep.problems[:4]}"
            print(f"{'PASS' if ok else 'FAIL'}  selftest[{label}] expected={expect} "
                  f"exit={rep.exit_code}{detail}")
            if not ok:
                fails += 1
        return fails
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def selftest() -> int:
    """Run the legacy detection cases plus package-level PASS/REJECT injection cases."""
    print(f"-- legacy detection cases ({len(SELFTEST_CASES)}) --")
    legacy_fails = _legacy_selftest_legacy()
    print("-- package-level PASS/REJECT cases --")
    injection_fails = _injection_selftest()
    total = len(SELFTEST_CASES) + 1 + len(INJECTION_CASES)
    fails = legacy_fails + injection_fails
    print(f"selftest: {'PASS' if fails == 0 else 'FAIL'} ({total - fails}/{total} checks: "
          f"{len(SELFTEST_CASES) + 1} legacy detection + {len(INJECTION_CASES)} "
          f"injection/allowlist)")
    return 0 if fails == 0 else 1


# --------------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Integrity, hygiene, privacy and placeholder-data scanner for the "
                    "reviewer reproducibility package.")
    ap.add_argument("--scan-only", action="store_true",
                    help="legacy alias for the default hygiene scan (no manifest required)")
    ap.add_argument("--selftest", action="store_true", help="run the scanner's own tests")
    ap.add_argument("--json", default="", help="also write the findings as JSON to this path")
    ap.add_argument("--root", default="", help="package root (default: this package)")
    ap.add_argument("--manifest", default="", help="explicit SHA-256 manifest path (optional)")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.scan_only and args.manifest:
        ap.error("--scan-only cannot be combined with --manifest")

    rep = evaluate(root=args.root or None, manifest=args.manifest or None,
                   scan_only=args.scan_only)
    if args.manifest:
        print(f"manifest: {rep.manifest_entries} entries checked (explicit opt-in)")
    else:
        print("manifest: not requested; package-wide byte identity not asserted")
    print(f"files scanned: {rep.files}")
    if args.json:
        Path(args.json).write_text(json.dumps(rep.as_dict(), indent=2) + "\n", encoding="utf-8")
    if rep.problems:
        print(f"FAIL: {len(rep.problems)} problem(s)")
        for problem in rep.problems[:200]:
            print("  -", problem)
        if len(rep.problems) > 200:
            print(f"  ... and {len(rep.problems) - 200} more")
        return 1
    print("PASS: package hygiene, privacy and placeholder-data checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
