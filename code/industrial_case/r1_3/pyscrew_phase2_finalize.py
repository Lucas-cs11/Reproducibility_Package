#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 11: PHASE2_FINAL_MANIFEST.sha256 + reproduction commands
============================================================================

Writes the final Phase-2 package manifest hashing every Phase-2 artifact
(preflight, abort audit, lock, proposed results, oracle, comparison gate,
corrected B-MSCG-LP, formal freeze, held-out validation, tables, gates, final
report) plus the input freeze and the frozen Phase-1 package, and prints the
reproduction command chain.

Outputs:
  data/pyscrew/r1_3/phase2/PHASE2_FINAL_MANIFEST.sha256
  data/pyscrew/r1_3/phase2/reproduction_commands.txt
"""
from __future__ import annotations
import os

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Review-package hardening: the original derivation pipeline kept its intermediate
# data under <package>/code/data/pyscrew/... .  That tree is now an explicit,
# package-external workspace selected by PYSCREW_WORKSPACE; nothing is written
# inside the delivered package.
WORKSPACE = Path(os.environ.get("PYSCREW_WORKSPACE",
                                str(ROOT.parent.parent / "pyscrew_workspace")))
DATA = WORKSPACE / "data"
OUT2 = DATA / "pyscrew" / "r1_3" / "phase2"
SCRIPTS = ROOT / "scripts" / "r1_3"

# Phase-2 artifacts (excluding the final manifest itself)
EXCLUDE = {"PHASE2_FINAL_MANIFEST.sha256"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    # write the reproduction commands FIRST so the manifest hashes the
    # final (post-update) content, not a stale copy from a previous run
    repro = [
        "# R1-3 Phase 2 — reproduction commands (exact order)",
        "",
        "1.  python3 scripts/r1_3/pyscrew_phase2_preflight.py       # P2-0A: freeze integrity + exact H reproduction",
        "2.  python3 scripts/r1_3/pyscrew_phase2_abort_independence.py  # P2-0B: abort-omission Case A/B",
        "3.  python3 scripts/r1_3/pyscrew_phase2_lock.py             # lock Phase-1 read-only + input freeze",
        "4.  python3 scripts/r1_3/pyscrew_phase2_runner.py           # Proposed verifier FC + COMPLETE_SET",
        "5.  python3 scripts/r1_3/pyscrew_phase2_oracle.py           # independent exhaustive oracle",
        "6.  python3 scripts/r1_3/pyscrew_phase2_compare.py          # proposed-vs-oracle gate + cert replay",
        "7.  python3 scripts/r1_3/pyscrew_phase2_mscg.py             # corrected B-MSCG-LP (history-preserving)",
        "8.  python3 scripts/r1_3/pyscrew_phase2_formal_freeze.py    # formal results freeze BEFORE unseal",
        "9.  python3 scripts/r1_3/pyscrew_phase2_heldout.py          # unseals held-out timing (R1/R2/R3)",
        "10. python3 scripts/r1_3/pyscrew_phase2_aggregate.py        # tables A-E + gates P2-G0..G9 + report",
        "11. python3 scripts/r1_3/pyscrew_phase2_finalize.py         # final manifest + reproduction commands",
        "",
        "STOP after step 11: no manuscript / Supplement / Reviewer-response",
        "edits, no publication figures, no interval/repair/(L,H) sensitivity.",
    ]
    (OUT2 / "reproduction_commands.txt").write_text("\n".join(repro) + "\n",
                                                    encoding="utf-8")

    entries = []
    for p in sorted(OUT2.rglob("*")):
        if p.is_file() and p.name not in EXCLUDE:
            entries.append((str(p.relative_to(ROOT)), sha256(p)))
    # also pin the frozen Phase-1 package + phase-2 scripts
    for p in sorted((ROOT / "data/pyscrew/r1_3/phase1").rglob("*")):
        if p.is_file() and p.name != "PHASE1_FREEZE_MANIFEST.sha256":
            entries.append((str(p.relative_to(ROOT)), sha256(p)))
    for p in sorted(SCRIPTS.glob("pyscrew_phase2_*.py")):
        entries.append((str(p.relative_to(ROOT)), sha256(p)))
    entries.sort()
    txt = "\n".join(f"{h}  {rel}" for rel, h in entries) + "\n"
    (OUT2 / "PHASE2_FINAL_MANIFEST.sha256").write_text(txt, encoding="utf-8")
    print(f"PHASE2_FINAL_MANIFEST.sha256: {len(entries)} entries")
    print("reproduction commands written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
