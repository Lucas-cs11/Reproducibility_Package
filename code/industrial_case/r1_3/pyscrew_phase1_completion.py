#!/usr/bin/env python3
"""
R1-3 Phase 1 — Step 2: completion-semantics + observation-freeze audit (Sections 5, 6)
=======================================================================================

Locks the physical -> model completion mapping and the frozen observation
bound L = 4.

Physical completion semantics (Phase 0, re-verified here):
  * A record is COMPLETED iff every tightening step reports OK, which for the
    native 4-step program is equivalent to the final-tightening step
    (Tightening 1.4 = 1.4 Nm) reporting OK.
  * Each execution emits at most one completion (first-entry by construction:
    the controller runs the steps once, in order).
  * The observation alphabet (frozen) is the 4 stage-completion labels:
        Sigma_o = {Finding-complete, Thread-forming-complete,
                   Pre-tightening-complete, Final-tightening-complete}
  * A record that aborts emits only the completed-prefix word; the failing
    step emits no completion label. There are exactly four distinct words.

Model completion mapping (frozen):
  * completion_marking = {P_COMPLETE: 1}, reached only by the
    Final-tightening-complete transition.
  * The model completion time = sum of the four stage firing delays
    (Section 4 freeze convention).

Outputs:
  data/pyscrew/r1_3/phase1/completion_mapping_audit.csv
"""
from __future__ import annotations
import os

import csv
import json
import sys
from collections import Counter, defaultdict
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
ABBR = {"Finding": "Fc", "Thread forming": "Tfc",
        "Pre-tightening": "Ptc", "Tightening 1.4": "Ftc"}
ABBR_INV = {v: k for k, v in ABBR.items()}
LABEL = {"Finding": "Finding-complete", "Thread forming": "Thread-forming-complete",
         "Pre-tightening": "Pre-tightening-complete",
         "Tightening 1.4": "Final-tightening-complete"}
FROZEN_ALPHABET = sorted(set(LABEL.values()))

G5_CLASSES = [  # frozen Phase-0 G5-qualifying fault classes (302, 401 excluded)
    "101_deformed-thread", "102_filed-screw-tip", "103_glued-screw-tip",
    "104_coated-screw", "105_worn-out-screw", "201_damaged-contact-surface",
    "202_broken-contact-surface", "203_metal-ring-upper-part",
    "204_rubber-ring-upper-part", "205_different-material",
    "301_plastic-pin-screw-hole", "303_less-glass-fiber", "304_glued-screw-hole",
    "305_gap-between-parts", "402_surface-moisture", "403_plastic-chip",
    "404_increased-temperature", "405_decreased-temperature",
    "501_increased-ang-velocity", "502_decreased-ang-velocity",
    "503_increased-torque", "504_decreased-torque",
]


def word_of(steps) -> tuple:
    """Tuple of completed-stage abbreviations in program order."""
    return tuple(ABBR[s["name"]] for s in steps if s.get("result") == "OK")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    labels = {r["file_name"]: r for r in csv.DictReader(open(RAW / "labels.csv", encoding="utf-8"))}

    per_class = defaultdict(Counter)      # class -> word -> count
    per_class_cond = defaultdict(Counter) # (class, condition) -> word -> count
    step_result = Counter()               # step-name,step-result -> count
    first_entry_violations = []
    completion_def_violations = []
    alphabet_violations = []

    for f in sorted((RAW / "json").glob("*/*.json")):
        lab = labels[f.name]
        cls = lab["class_value"]
        cond = lab["scenario_condition"]
        d = json.load(open(f))
        steps = d["tightening steps"]

        for s in steps:
            step_result[(s["name"], s.get("result"))] += 1

        w = word_of(steps)

        # First-entry check: no step label appears more than once (program runs
        # steps once in order -> at most one completion).
        names = [s["name"] for s in steps]
        if len(names) != len(set(names)):
            first_entry_violations.append(lab["file_name"])

        # Completion-definition check: completed (result=OK) <=> full 4-word
        # AND final step OK <=> full 4-word.
        record_ok = (lab["workpiece_result"] == "OK")
        full_word = (w == ("Fc", "Tfc", "Ptc", "Ftc"))
        final_ok = bool(steps) and steps[-1].get("result") == "OK"
        if record_ok != full_word or final_ok != full_word:
            completion_def_violations.append((lab["file_name"], record_ok, full_word, final_ok))

        # Alphabet check: every completed stage must be one of the four canonical
        # stages (so its label belongs to the frozen alphabet).
        for s in steps:
            if s.get("result") == "OK" and s["name"] not in ABBR:
                alphabet_violations.append((lab["file_name"], s["name"]))

        per_class[cls][w] += 1
        per_class_cond[(cls, cond)][w] += 1

    # ---- aggregate word counts ----
    all_words = Counter()
    for cls in per_class:
        for w, c in per_class[cls].items():
            all_words[w] += c

    # ---- build audit CSV ----
    rows = []
    for cls in sorted(per_class):
        for w in sorted(per_class[cls], key=lambda x: (-len(x), x)):
            c = per_class[cls][w]
            completed = (w == ("Fc", "Tfc", "Ptc", "Ftc"))
            rows.append({
                "class": cls,
                "word": "+".join(LABEL[ABBR_INV[a]] for a in w) if w else "()",
                "word_len": len(w),
                "count": c,
                "is_completed_word": completed,
                "word_is_full_4": len(w) == 4,
            })
    # control-row summary line
    rows.append({
        "class": "ALL",
        "word": "",
        "word_len": "",
        "count": len(labels),
        "is_completed_word": "",
        "word_is_full_4": "",
    })

    with open(OUT / "completion_mapping_audit.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["class", "word", "word_len", "count",
                                           "is_completed_word", "word_is_full_4"])
        w.writeheader()
        w.writerows(rows)

    # ---- summary ----
    n_completed = sum(1 for r in labels.values() if r["workpiece_result"] == "OK")
    n_aborted = len(labels) - n_completed
    print(f"records: {len(labels)}  completed={n_completed}  aborted={n_aborted}")
    print(f"distinct words over all records: {len(all_words)}")
    for w, c in sorted(all_words.items(), key=lambda x: -x[1]):
        print(f"   {w}: {c}")
    print(f"frozen alphabet ({len(FROZEN_ALPHABET)}): {FROZEN_ALPHABET}")
    print(f"frozen L = 4 (longest completed word)")
    print(f"first-entry violations: {len(first_entry_violations)}")
    print(f"completion-definition violations: {len(completion_def_violations)}")
    print(f"alphabet violations: {len(alphabet_violations)}")

    # per-class completed counts vs G5 classes
    g5 = sorted(set(G5_CLASSES) & set(per_class))
    print(f"\nG5 classes present: {len(g5)}")
    for cls in g5:
        c = sum(v for w, v in per_class[cls].items() if w == ("Fc", "Tfc", "Ptc", "Ftc"))
        print(f"   {cls}: completed={c}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
