#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 7: PHASE2_FORMAL_RESULTS_FREEZE.sha256
==========================================================

Hashes all formal verification results (Proposed verifier FIRST_CERTIFICATE +
COMPLETE_SET, certificates, oracle, comparison gate, corrected B-MSCG-LP) into
PHASE2_FORMAL_RESULTS_FREEZE.sha256. This MUST run BEFORE any held-out timing
is opened (the firewall).

The manifest covers:
  * proposed_results.csv / proposed_complete_set_results.csv
  * critical_pair_certificates.jsonl
  * independent_oracle_results.csv / oracle_witnesses.jsonl
  * formal_verdict_comparison.csv / certificate_replay_results.csv
  * corrected_mscg_lp_results.csv / corrected_mscg_lp_certificates.jsonl
  * phase2_correctness_gate.md

Also asserts that the input freeze (PHASE2_INPUT_FREEZE_MANIFEST.sha256)
still reproduces and that held-out timing remains sealed
(heldout_structural.csv: heldout_timing_read=False).

Output:
  data/pyscrew/r1_3/phase2/PHASE2_FORMAL_RESULTS_FREEZE.sha256
  data/pyscrew/r1_3/phase2/formal_freeze_audit.md
"""
from __future__ import annotations
import os

import csv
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
PH1 = DATA / "pyscrew" / "r1_3" / "phase1"

FORMAL_FILES = [
    "proposed_results.csv",
    "proposed_complete_set_results.csv",
    "critical_pair_certificates.jsonl",
    "independent_oracle_results.csv",
    "oracle_witnesses.jsonl",
    "formal_verdict_comparison.csv",
    "certificate_replay_results.csv",
    "corrected_mscg_lp_results.csv",
    "corrected_mscg_lp_certificates.jsonl",
    "phase2_correctness_gate.md",
    "phase2_frozen_config.json",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_input_freeze() -> tuple[bool, list[str]]:
    manifest = OUT2 / "PHASE2_INPUT_FREEZE_MANIFEST.sha256"
    if not manifest.exists():
        return False, ["PHASE2_INPUT_FREEZE_MANIFEST missing"]
    bad = []
    for line in manifest.read_text(encoding="utf-8").strip().splitlines():
        h, rel = line.split("  ", 1)
        p = ROOT / rel
        if not p.exists() or sha256(p) != h:
            bad.append(rel)
    return (not bad), bad


def main() -> int:
    missing = [f for f in FORMAL_FILES if not (OUT2 / f).exists()]
    if missing:
        print(f"FATAL: formal result files missing: {missing}")
        return 2

    # held-out still sealed?
    struct = list(csv.DictReader(open(PH1 / "heldout_structural.csv",
                                      encoding="utf-8")))[0]
    sealed = struct["heldout_timing_read"].strip().lower() == "false"
    if not sealed:
        print("FATAL: held-out timing already marked read; formal freeze "
              "cannot precede unseal")
        return 2

    in_ok, in_bad = _verify_input_freeze()
    if not in_ok:
        print(f"FATAL: input freeze broke: {in_bad}")
        return 2

    entries = []
    for f in FORMAL_FILES:
        p = OUT2 / f
        rel = f"data/pyscrew/r1_3/phase2/{f}"
        entries.append((rel, sha256(p)))
    entries.sort()
    txt = "\n".join(f"{h}  {rel}" for rel, h in entries) + "\n"
    (OUT2 / "PHASE2_FORMAL_RESULTS_FREEZE.sha256").write_text(txt,
                                                              encoding="utf-8")

    audit = [
        "# R1-3 Phase 2 — Formal Results Freeze (firewall check)", "",
        "## Input freeze integrity",
        f"**{'PASS' if in_ok else 'FAIL'}** — "
        f"{'0 mismatches' if in_ok else f'mismatches: {in_bad}'}", "",
        "## Held-out firewall",
        f"heldout_timing_read = **{struct['heldout_timing_read']}** (must be "
        f"False BEFORE this freeze); unsealing is a separate later step.", "",
        "## Frozen formal results",
        f"{len(entries)} files hashed into PHASE2_FORMAL_RESULTS_FREEZE.sha256:",
    ]
    for rel, h in entries:
        audit.append(f"* `{rel}`  ({h[:16]}…)")
    (OUT2 / "formal_freeze_audit.md").write_text("\n".join(audit) + "\n",
                                                 encoding="utf-8")
    print(f"formal results freeze: {len(entries)} files hashed")
    print("PHASE2_FORMAL_RESULTS_FREEZE.sha256 written (held-out still sealed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
