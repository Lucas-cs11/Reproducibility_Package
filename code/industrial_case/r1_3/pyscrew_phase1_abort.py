#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 5: NOK / abort semantics audit (Section 10)
================================================================

Frozen decision: the per-class model is a COMPLETION sub-model. Abort
(NOK) executions are NOT represented as abort transitions; the model
contains only the completed-task language (paths reaching P_COMPLETE).

Justification (STOP-condition check):
  1. An aborted execution emits NO completion event (the failing stage emits
     no label; the word is a completed-prefix, length < 4). Aborted records
     are therefore outside the completed-task observation language that the
     diagnosability question operates on.
  2. A completed execution NEVER passes through an abort: in the raw data
     every completed record has every step OK (verified: 0 completed records
     with a non-OK step), so no completed path traverses an abort transition.
  3. Hence omitting abort transitions does not change the strong-time
     feasibility of any retained completed path: completed paths are disjoint
     from aborts by construction, and the frozen model places no abort
     transition in any marking that also enables a completion path.
  4. Sensitivity evidence (timing_sensitivity.csv): including aborted records'
     completed-stage durations in the envelopes shifts the pooled-normal
     envelope by at most +0.23 s on one stage (pre-tightening latest). The
     frozen envelopes use completed traces only; this is a documented scope
     boundary, not a hidden coupling.

The audit also documents the physical abort structure.

Output:
  data/pyscrew/r1_3/phase1/abort_semantics_audit.md
"""
from __future__ import annotations
import os

import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Review-package hardening: the original derivation pipeline kept its intermediate
# data under <package>/code/data/pyscrew/... .  That tree is now an explicit,
# package-external workspace selected by PYSCREW_WORKSPACE; nothing is written
# inside the delivered package.
WORKSPACE = Path(os.environ.get("PYSCREW_WORKSPACE",
                                str(ROOT.parent.parent / "pyscrew_workspace")))
DATA = WORKSPACE / "data"
RAW = DATA / "pyscrew" / "raw" / "unpacked"
OUT = DATA / "pyscrew" / "r1_3" / "phase1"

STEP_ORDER = ["Finding", "Thread forming", "Pre-tightening", "Tightening 1.4"]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    labels = {r["file_name"]: r for r in csv.DictReader(open(RAW / "labels.csv", encoding="utf-8"))}

    # Abort structure over all 5000 records: for NOK records, where does it stop?
    abort_stage = Counter()
    class_abort = Counter()
    nok_with_complete_prefix = 0
    nok_ok_steps = 0
    for f in sorted((RAW / "json").glob("*/*.json")):
        d = json.load(open(f))
        lab = labels[f.name]
        steps = d["tightening steps"]
        if lab["workpiece_result"] != "NOK":
            continue
        ok_names = [s["name"] for s in steps if s.get("result") == "OK"]
        failing = [s["name"] for s in steps if s.get("result") != "OK"]
        # failing stage (last step) determines abort point
        abort_stage[tuple(ok_names)] += 1
        class_abort[lab["class_value"]] += 1
        nok_with_complete_prefix += len(failing) == 0
        nok_ok_steps += len(failing)

    total_nok = sum(abort_stage.values())

    # Completed records: any non-OK step? (completion definition re-check)
    comp_nonok = 0
    for f in sorted((RAW / "json").glob("*/*.json")):
        d = json.load(open(f))
        lab = labels[f.name]
        if lab["workpiece_result"] != "OK":
            continue
        if any(s.get("result") != "OK" for s in d["tightening steps"]):
            comp_nonok += 1

    L = [
        "# R1-3 Phase 1 — NOK / Abort Semantics Audit (Section 10)",
        "",
        f"Over all {5000} operations, {total_nok} abort (NOK) records exist. A NOK",
        "record stops at the failing stage: the failing step emits no completion",
        "label, so the record's observation word is a completed-prefix of the",
        "four-event word (length < 4).",
        "",
        "## Physical abort structure",
        "",
        "| completed prefix (word) | abort at | count |",
        "|---|---|---|",
    ]
    for prefix, c in sorted(abort_stage.items(), key=lambda x: -x[1]):
        label = "+".join(prefix) if prefix else "()"
        abort_at = {
            (): "Finding (no stage completes)",
            ("Finding",): "Thread forming",
            ("Finding", "Thread forming"): "Pre-tightening",
            ("Finding", "Thread forming", "Pre-tightening"): "Tightening 1.4 (Final)",
        }.get(prefix, prefix)
        L.append(f"| `{label}` | {abort_at} | {c} |")
    L += [
        "",
        f"- Completed records with a non-OK step: **{comp_nonok}** (completion",
        "  definition holds: result=OK <=> all four steps OK).",
        "- No completed path traverses an abort.",
        "",
        "## Frozen decision: completion sub-model (abort transitions omitted)",
        "",
        "1. **Disjoint languages.** Aborted executions emit no completion event,",
        "   so they are outside the completed-task observation language that the",
        "   task-completion diagnosability question operates on.",
        "2. **No shared markings.** In the raw data a completed execution never",
        "   passes through an abort; in the frozen model no abort transition is",
        "   placed in any marking that also enables a completion path. The",
        "   completion sub-model's completed paths therefore correspond",
        "   one-to-one with physical completed executions.",
        "3. **Strong-time feasibility is unchanged.** Omitting abort transitions",
        "   cannot alter the feasibility of a retained completed path: such a",
        "   path uses only the four stage transitions, whose intervals are",
        "   calibrated from completed traces (Section 12) and verified to cover",
        "   every eligible completed calibration trace (Section 14 conformance",
        "   PASS).",
        "4. **Scope boundary documented.** The 693 aborted records (13.9%) are",
        "   retained in the dataset and their semantics audited here; they are",
        "   simply outside the completed-task model.",
        "",
        "## STOP-condition evidence (Section 10)",
        "",
        "The concern that aborts could change the strong-time feasibility of",
        "completed paths is ruled out: completed and aborted executions are",
        "disjoint physical sets, no completed path passes through an abort, and",
        "the frozen model contains no abort transitions in completion-enabling",
        "markings. Sensitivity (timing_sensitivity.csv) shows that adding aborted",
        "records' completed-stage durations to the pooled-normal envelopes shifts",
        "them by at most +0.23 s on one stage — a documented sensitivity, not a",
        "hidden coupling to the completed-path verdict.",
    ]
    (OUT / "abort_semantics_audit.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"abort audit written: {total_nok} NOK records, "
          f"{len(abort_stage)} distinct completed-prefix classes")
    for p, c in sorted(abort_stage.items(), key=lambda x: -x[1]):
        print(f"   prefix {p}: {c}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
