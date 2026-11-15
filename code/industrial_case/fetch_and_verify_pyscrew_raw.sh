#!/usr/bin/env bash
# Fetch and verify the third-party screw-driving dataset used by the physical-data assessment.
#
# Dataset : West, N. & Deuse, J., "Screw Driving Dataset - s04_variations-in-assembly-conditions-2"
# Zenodo  : DOI 10.5281/zenodo.16031381 (version 1.2.3)
# Licence : CC BY 4.0 (attribution required; see experiments/industrial_case/NOTICE.md)
#
# The raw archive is NOT bundled with this package: it is not needed for any number in the paper,
# it contains device identifiers, and a hash-pinned download is a cleaner audit trail.
# The archive is 61,107,763 bytes with SHA-256
#   a85bb4593c8732159cf0e7b5c239594e06d86dcf68e7ee744641ee16cd025a77
# and MD5 (as recorded by the data provider) 7f580205863743c2b083cbeebfa61117.
#
# The download/unpack directory is ALWAYS outside the delivered package.  It defaults to
#   <package-parent>/pyscrew_workspace/data/pyscrew/raw
# (the same workspace used by the frozen derivation pipeline, which reads it through the
#  PYSCREW_WORKSPACE environment variable) and can be overridden with --out DIR or the
#  TII_PYSCREW_RAW_DIR environment variable.
# A destination that resolves inside the package is rejected before anything is written.
#
# Usage:
#   bash code/industrial_case/fetch_and_verify_pyscrew_raw.sh --print-dest   # show destination, no download
#   bash code/industrial_case/fetch_and_verify_pyscrew_raw.sh --out /data/pyscrew/raw
#   bash code/industrial_case/fetch_and_verify_pyscrew_raw.sh                 # default outside destination
#   bash code/industrial_case/fetch_and_verify_pyscrew_raw.sh --verify-only /data/pyscrew/s04.zip
#
# If the Zenodo file URL changes, download the archive manually from the DOI landing page and
# pass it with --verify-only; the hash check is what matters.
set -euo pipefail

EXPECTED_SHA="a85bb4593c8732159cf0e7b5c239594e06d86dcf68e7ee744641ee16cd025a77"
EXPECTED_MD5="7f580205863743c2b083cbeebfa61117"
EXPECTED_BYTES="61107763"
ZENODO_RECORD="16031381"
ARCHIVE_NAME="s04_variations-in-assembly-conditions-2.zip"

# <package>/code/industrial_case/fetch_and_verify_pyscrew_raw.sh -> <package>
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PACKAGE_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
DEFAULT_OUT="$(cd "$PACKAGE_ROOT/.." && pwd)/pyscrew_workspace/data/pyscrew/raw"

usage() { grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 1; }

# Abort if a write destination resolves at or below the delivered package root.
# No directory is created here: the caller creates the destination only after this check.
ensure_outside_package() {
  local outdir="$1" pkg_p pkg_l cand_p cand_l
  pkg_p="$(cd "$PACKAGE_ROOT" && pwd -P)"   # physical path (resolves /tmp -> /private/tmp etc.)
  pkg_l="$(cd "$PACKAGE_ROOT" && pwd)"      # logical path (as typed by the caller)
  case "$outdir" in
    /*) cand_l="$outdir" ;;
    *)  cand_l="$PWD/$outdir" ;;
  esac
  cand_p="$cand_l"
  if [ -d "$cand_l" ]; then
    cand_p="$(cd "$cand_l" && pwd -P)"
  fi
  case "$cand_p" in
    "$pkg_p"|"$pkg_p"/*) ;;
    *) case "$cand_l" in
         "$pkg_l"|"$pkg_l"/*) ;;
         *) return 0 ;;
       esac ;;
  esac
  echo "REFUSING: download destination $cand_l resolves inside the delivered package ($pkg_l)." >&2
  echo "Pass --out DIR outside the package or set TII_PYSCREW_RAW_DIR." >&2
  return 1
}

check() {
  local f="$1"
  local bytes sha md5
  bytes=$(wc -c < "$f" | tr -d ' ')
  sha=$(shasum -a 256 "$f" | cut -d' ' -f1)
  md5=$(md5 -q "$f" 2>/dev/null || md5sum "$f" | cut -d' ' -f1)
  echo "file    : $f"
  echo "bytes   : $bytes (expected $EXPECTED_BYTES)"
  echo "sha256  : $sha"
  echo "md5     : $md5"
  [ "$bytes" = "$EXPECTED_BYTES" ] || { echo "FAIL: size mismatch"; return 1; }
  [ "$sha" = "$EXPECTED_SHA" ] || { echo "FAIL: sha256 mismatch"; return 1; }
  [ "$md5" = "$EXPECTED_MD5" ] || { echo "WARN: md5 mismatch (provider checksum)"; }
  echo "PASS: archive verified"
}

resolve_out_dir() {
  local out="${1:-${TII_PYSCREW_RAW_DIR:-$DEFAULT_OUT}}"
  printf '%s\n' "$out"
}

download_and_verify() {
  local out target url
  out="$(resolve_out_dir "${1:-}")"
  target="$out/$ARCHIVE_NAME"
  ensure_outside_package "$out"
  mkdir -p "$out"
  url="https://zenodo.org/records/${ZENODO_RECORD}/files/${ARCHIVE_NAME}?download=1"
  echo "downloading: $url"
  curl -fL --retry 3 -o "$target" "$url"
  check "$target"
  echo
  echo "Next: unpack and point the pipeline at the unpacked directory."
  echo "  unzip -q \"$target\" -d \"$out/unpacked\""
}

case "${1:-}" in
  --verify-only)
    [ -n "${2:-}" ] || usage
    check "$2"
    ;;
  --print-dest)
    out="$(resolve_out_dir "${2:-}")"
    ensure_outside_package "$out"
    echo "destination outside package: $out"
    ;;
  --out)
    download_and_verify "${2:-}"
    ;;
  "")
    download_and_verify
    ;;
  *)
    usage
    ;;
esac
