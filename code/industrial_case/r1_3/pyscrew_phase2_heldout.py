#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 8: held-out validation (R1/R2/R3) — UNSEALED
================================================================

RUN THIS ONLY AFTER PHASE2_FORMAL_RESULTS_FREEZE.sha256 is written. It unseals
the held-out view: for every held-out record it reconstructs the observation
word and the four stage firing delays from the record's OWN raw JSON (the same
Section-4 reconstruction), then applies the pre-registered checks:

  R1  completed traces: full 4-word, every stage delay inside the frozen
      branch interval of its ground-truth (normal -> norm_iv[loc]; faulty
      class c -> fault_iv[(c,loc)]), completion duration <= H = 2.4420.
  R2  aborted traces: every COMPLETED stage's delay inside the frozen branch
      interval of its ground-truth condition (normal -> norm_iv[loc]; faulty ->
      fault_iv[(c,loc)] if the branch exists else norm_iv[loc] for completed
      stages + a documented NO_FROZEN_MODEL note for 303-right).
  R3  data anomaly: completed trace that is not the full 4-word, or has a
      stage delay outside the frozen interval of its ground-truth branch, or
      a missing stage window -> reported as anomaly with record id.

Special handling (registered): 303_less-glass-fiber right has no frozen fault
branch. Held-out 303-right completed-fault traces are UNVERIFIABLE_BY_FROZEN_MODEL,
counted separately, EXCLUDED from the R1 PASS/FAIL denominator. 303-right
traces that complete NORMALLY are checked against norm_iv[right].

NO refitting / NO interval or H widening after violations.

Outputs:
  data/pyscrew/r1_3/phase2/heldout_conformance.csv   (per-record R1/R2/R3)
  data/pyscrew/r1_3/phase2/heldout_violations.csv    (stage-specific violations)
  data/pyscrew/r1_3/phase2/heldout_report.md
"""
from __future__ import annotations
import os

import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
# Review-package hardening: the original derivation pipeline kept its intermediate
# data under <package>/code/data/pyscrew/... .  That tree is now an explicit,
# package-external workspace selected by PYSCREW_WORKSPACE; nothing is written
# inside the delivered package.
WORKSPACE = Path(os.environ.get("PYSCREW_WORKSPACE",
                                str(ROOT.parent.parent / "pyscrew_workspace")))
DATA = WORKSPACE / "data"
PH1 = DATA / "pyscrew" / "r1_3" / "phase1"
OUT2 = DATA / "pyscrew" / "r1_3" / "phase2"
RAW = DATA / "pyscrew" / "raw" / "unpacked" / "json"
sys.path.insert(0, str(ROOT / "scripts" / "r1_3"))
import pyscrew_phase1_model as M

H_FROZEN = 2.4420
L_FROZEN = 4
STEP_ORDER = [k for _, k, _ in M.STAGES]          # find, thread, pretight, final
STEP_NAMES = {
    "find": "Finding", "thread": "Thread forming",
    "pretight": "Pre-tightening", "final": "Tightening 1.4",
}
# word symbols in completion order
WORD4 = tuple(l for _, _, l in M.STAGES)
# raw step-name (display) -> stage key (for the P2-0B completed-prefix
# semantics); STEP_NAMES maps stage key -> display name, so invert it
NAME_TO_KEY = {STEP_NAMES[k]: k for k in M.STAGE_KEYS}
TRANS_TO_STAGE = {f"t_{M.STAGE_KEYS[i]}_{cond}": M.STAGE_KEYS[i]
                  for i in range(4) for cond in ("N", "F")}


def load_model_branches(path: Path):
    data = yaml.safe_load(open(path, encoding="utf-8"))
    H = float(data["bounds"]["H"])
    iv = {}
    for t in data["transitions"]:
        key = TRANS_TO_STAGE.get(t["id"])
        if key is not None:
            cond = "N" if t["id"].endswith("_N") else "F"
            iv[(cond, key)] = (float(t["interval"][0]), float(t["interval"][1]))
    return H, iv


def reconstruct_record(raw: dict):
    """Reconstruct per-stage windows + word from a raw JSON record.

    Returns (wins, word, completed) where:
      wins    = {stage_key: (start, end, dur)} for stages with a non-empty
                graph.time window (every step carries a full-length window,
                including the failing step — P2-0B);
      word    = observable-completion tuple of stages that actually COMPLETED
                (raw step result == "OK"); the failing/aborted step emits NO
                completion event even though it carries a window;
      completed = set of stage keys with raw step result "OK".
    """
    wins = {}
    completed = set()
    for s in raw["tightening steps"]:
        name = s["name"]
        key = NAME_TO_KEY.get(name)
        if key is None:
            continue
        tv = (s.get("graph") or {}).get("time values")
        if tv:
            wins[name] = (float(tv[0]), float(tv[-1]),
                          float(tv[-1]) - float(tv[0]))
        if s.get("result") == "OK":
            completed.add(key)
    word = tuple(M.STAGES[STEP_ORDER.index(k)][2]
                 for k in STEP_ORDER if k in completed)
    return wins, word, completed


def main() -> int:
    # ---- guard: formal results freeze must exist first ----
    if not (OUT2 / "PHASE2_FORMAL_RESULTS_FREEZE.sha256").exists():
        print("FATAL: formal results freeze missing; run formal_freeze first "
              "(firewall)")
        return 2
    # record the held-out unseal in PHASE2 (the Phase-1 package stays
    # read-only): the firewall marker lives in phase2, and the frozen
    # phase1/heldout_structural.csv keeps heldout_timing_read=False as the
    # freeze-time record (its original frozen value is never mutated).
    unseal = {
        "event": "HELD_OUT_TIMING_UNSEALED",
        "triggered_after": "PHASE2_FORMAL_RESULTS_FREEZE.sha256",
        "phase1_heldout_timing_read_frozen_value": False,
        "phase1_package_readonly": True,
    }
    (OUT2 / "phase2_heldout_unseal.json").write_text(
        json.dumps(unseal, indent=2) + "\n", encoding="utf-8")

    # ---- load frozen intervals ----
    norm_iv, fault_iv = {}, {}
    for mf in sorted((PH1 / "models").glob("*.yaml")):
        stem = mf.stem
        cls, loc = stem.rsplit("__", 1)
        H, iv = load_model_branches(mf)
        if loc not in norm_iv:
            norm_iv[loc] = {k: iv[("N", k)] for k in M.STAGE_KEYS}
        fault_iv[(cls, loc)] = {k: iv[("F", k)] for k in M.STAGE_KEYS}
    # verify per-model H == frozen H
    for mf in sorted((PH1 / "models").glob("*.yaml")):
        H, _ = load_model_branches(mf)
        assert abs(H - H_FROZEN) < 1e-9

    held = list(csv.DictReader(open(PH1 / "heldout_view.csv", encoding="utf-8")))
    print(f"held-out records: {len(held)}")

    rows = []
    violations = []
    counter = Counter()
    for r in held:
        run_id = r["run_id"]
        fname = r["file_name"]
        cls = r["class"]
        cond = r["condition"]
        loc = r["location"]
        result = r["result"]
        # locate raw JSON
        raw = None
        p = RAW / cls / fname
        if p.exists():
            raw = json.load(open(p, encoding="utf-8"))
        if raw is None:
            counter["RAW_MISSING"] += 1
            rows.append({"run_id": run_id, "file_name": fname, "class": cls,
                         "location": loc, "condition": cond, "result": result,
                         "word": "", "check": "R3", "status": "RAW_MISSING",
                         "detail": "raw JSON not found"})
            continue

        wins, word, completed = reconstruct_record(raw)
        row = {
            "run_id": run_id, "file_name": fname, "class": cls,
            "location": loc, "condition": cond, "result": result,
            "word": "+".join(word) if word else "()",
            "n_completed_stages": len(completed),
            "is_full_word": "1" if word == WORD4 else "0",
            "completion_dur": "",
            "H": f"{H_FROZEN:.6f}",
        }

        if result == "OK":
            # ---- R1 ----
            row["check"] = "R1"
            # completed trace must be full 4-word
            if word != WORD4:
                row["status"] = "ANOMALY_NOT_FULL_WORD"
                counter["R1_not_full_word"] += 1
                rows.append(row)
                violations.append({**row, "violation": "word != 4-word",
                                   "stage": "all", "expected_l": "", "expected_u": "",
                                   "observed_dur": ""})
                continue
            # branch by ground truth
            if cond == "normal":
                branch_iv, branch = norm_iv[loc], "N"
            elif (cls, loc) in fault_iv:
                branch_iv, branch = fault_iv[(cls, loc)], "F"
            else:
                # 303-right faulty completed trace (or non-G5): no frozen branch
                row["branch"] = ""
                row["status"] = "UNVERIFIABLE_BY_FROZEN_MODEL"
                row["detail"] = ("303-right or non-G5 faulty completed trace: "
                                 "no frozen fault branch")
                counter["unverifiable_303right_or_nonG5"] += 1
                rows.append(row)
                continue
            row["branch"] = branch
            ok_all = True
            missing_win = False
            durs = []
            for k in M.STAGE_KEYS:
                name = STEP_NAMES[k]
                if name not in wins:
                    row[f"{k}_dur"] = ""
                    ok_all = False
                    missing_win = True
                    row["status"] = "ANOMALY_MISSING_WINDOW"
                    violations.append({**row, "violation": "missing window",
                                       "stage": k, "expected_l": "",
                                       "expected_u": "", "observed_dur": ""})
                    continue
                d = wins[name][2]
                l, u = branch_iv[k]
                inside = l <= d <= u + 1e-9
                row[f"{k}_dur"] = f"{d:.6f}"
                row[f"{k}_l"] = f"{l:.6f}"
                row[f"{k}_u"] = f"{u:.6f}"
                row[f"{k}_in"] = "1" if inside else "0"
                durs.append(d)
                if not inside:
                    ok_all = False
                    violations.append({**row, "violation": "stage interval",
                                       "stage": k, "expected_l": f"{l:.6f}",
                                       "expected_u": f"{u:.6f}",
                                       "observed_dur": f"{d:.6f}"})
            comp = sum(durs)
            row["completion_dur"] = f"{comp:.6f}"
            comp_ok = comp <= H_FROZEN + 1e-9
            row["completion_le_H"] = "1" if comp_ok else "0"
            if not comp_ok:
                ok_all = False
                violations.append({**row, "violation": "horizon",
                                   "stage": "all", "expected_l": "",
                                   "expected_u": f"{H_FROZEN:.6f}",
                                   "observed_dur": f"{comp:.6f}"})
            if missing_win:
                # data-completeness anomaly: cannot assign a firing delay;
                # kept as ANOMALY_MISSING_WINDOW, excluded from the R1
                # REPRESENTED/NOT_REPRESENTED denominator (phase-1 rule)
                counter["R1_anomaly_missing_window"] += 1
            else:
                row["status"] = "REPRESENTED" if ok_all else "NOT_REPRESENTED"
                counter["R1_represented" if ok_all
                        else "R1_not_represented"] += 1
            rows.append(row)
        else:
            # ---- R2: aborted -> completed-prefix check ----
            row["check"] = "R2"
            # completed stages' delays inside the ground-truth branch interval
            if cond == "normal":
                branch_iv, branch = norm_iv[loc], "N"
                no_frozen_note = ""
            elif (cls, loc) in fault_iv:
                branch_iv, branch = fault_iv[(cls, loc)], "F"
                no_frozen_note = ""
            else:
                # 303-right faulty abort: no frozen branch -> use normal envelope
                # for completed stages + documented NO_FROZEN_MODEL note
                branch_iv, branch = norm_iv[loc], "N"
                no_frozen_note = "NO_FROZEN_MODEL (303-right fault branch)"
            row["branch"] = branch
            row["no_frozen_note"] = no_frozen_note
            # P2-0B: only stages with raw step result OK emit a completion
            # event and appear in the word. The failing step runs full-length
            # (window present) but is NOT in the word and is NOT checked here.
            ok_all = True
            missing_win = False
            for k in STEP_ORDER:
                name = STEP_NAMES[k]
                if k not in completed:
                    # not reached / failing step: no completion event
                    row[f"{k}_dur"] = ""
                    row[f"{k}_l"] = ""
                    row[f"{k}_u"] = ""
                    row[f"{k}_in"] = ""
                    continue
                if name not in wins:
                    # completed stage with a missing window: cannot assign a
                    # firing delay -> data-completeness anomaly (R3), excluded
                    # from the R2 OK/VIOLATION denominator (phase-1 rule)
                    row[f"{k}_dur"] = ""
                    row[f"{k}_l"] = ""
                    row[f"{k}_u"] = ""
                    row[f"{k}_in"] = ""
                    missing_win = True
                    ok_all = False
                    violations.append({**row, "violation": "missing window",
                                       "stage": k, "expected_l": "",
                                       "expected_u": "",
                                       "observed_dur": ""})
                    continue
                d = wins[name][2]
                l, u = branch_iv[k]
                inside = l <= d <= u + 1e-9
                row[f"{k}_dur"] = f"{d:.6f}"
                row[f"{k}_l"] = f"{l:.6f}"
                row[f"{k}_u"] = f"{u:.6f}"
                row[f"{k}_in"] = "1" if inside else "0"
                if not inside:
                    ok_all = False
                    violations.append({**row, "violation": "stage interval",
                                       "stage": k, "expected_l": f"{l:.6f}",
                                       "expected_u": f"{u:.6f}",
                                       "observed_dur": f"{d:.6f}"})
            if missing_win:
                row["status"] = "ANOMALY_MISSING_WINDOW"
                counter["R2_anomaly_missing_window"] += 1
            else:
                # aborts are outside M_fin by design; classify prefix
                # conformance over the COMPLETED stages only
                row["status"] = ("ABORT_PREFIX_OK" if ok_all
                                 else "ABORT_PREFIX_VIOLATION")
                counter["R2_abort_prefix_ok" if ok_all
                       else "R2_abort_prefix_violation"] += 1
            rows.append(row)

    # ---- write CSVs ----
    # widen all rows to a common field set
    all_fields = list(dict.fromkeys(
        k for r in rows for k in r.keys()))
    with open(OUT2 / "heldout_conformance.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=all_fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in all_fields})
    v_fields = ["run_id", "file_name", "class", "location", "condition",
                "result", "word", "check", "violation", "stage",
                "expected_l", "expected_u", "observed_dur"]
    with open(OUT2 / "heldout_violations.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=v_fields)
        w.writeheader()
        for v in violations:
            w.writerow({k: v.get(k, "") for k in v_fields})

    # ---- summary stats ----
    n_ok = sum(1 for r in rows if r.get("result") == "OK")
    n_abort = sum(1 for r in rows if r.get("result") != "OK")
    r1 = [r for r in rows if r.get("check") == "R1"]
    # R1 denominator: eligible completed traces in the 43-model scope
    r1_eligible = [r for r in r1 if r.get("status")
                   in ("REPRESENTED", "NOT_REPRESENTED")]
    n_rep = sum(1 for r in r1_eligible if r["status"] == "REPRESENTED")
    n_unverif = sum(1 for r in r1 if r["status"] == "UNVERIFIABLE_BY_FROZEN_MODEL")
    n_anom_word = sum(1 for r in r1 if r["status"] == "ANOMALY_NOT_FULL_WORD")
    n_missing = sum(1 for r in r1 if r["status"] == "ANOMALY_MISSING_WINDOW")
    pct = (n_rep / len(r1_eligible) * 100) if r1_eligible else float("nan")

    # per (condition, class, location) reporting
    per_cell = Counter()
    for r in rows:
        if r.get("check") == "R1":
            per_cell[(r["condition"], r["class"], r["location"], r["status"])] += 1

    report = [
        "# R1-3 Phase 2 — Held-Out Validation Report (R1/R2/R3)", "",
        f"*Unsealed after PHASE2_FORMAL_RESULTS_FREEZE.sha256; unseal recorded "
        f"in phase2/phase2_heldout_unseal.json (the frozen Phase-1 "
        f"heldout_structural.csv keeps its freeze-time value "
        f"heldout_timing_read=False). No refitting; no interval/H widening "
        f"after violations.*", "",
        f"- held-out records: {len(held)}  (OK completed: {n_ok}, abort/NOK: "
        f"{n_abort})",
        f"- R1 completed traces (43-model scope): {len(r1_eligible)}",
        f"- R1 represented: **{n_rep}/{len(r1_eligible)} ({pct:.2f}%)**",
        f"- R1 not-represented: {len(r1_eligible) - n_rep}",
        f"- R1 unverifiable (303-right / non-G5, no frozen fault branch): "
        f"{n_unverif}",
        f"- R1 anomaly not-full-word: {n_anom_word}   missing window: "
        f"{n_missing}",
        f"- R2 abort-prefix OK: {counter['R2_abort_prefix_ok']}   "
        f"R2 abort-prefix violations: {counter['R2_abort_prefix_violation']}"
        f"   R2 anomaly missing window: {counter['R2_anomaly_missing_window']}",
        f"- stage-specific violations: {len(violations)}",
        f"- raw missing: {counter['RAW_MISSING']}",
        "",
        "## Per-cell R1 counts (condition, class, location, status)", "",
        "| condition | class | location | status | n |",
        "|---|---|---|---|---|",
    ]
    for (cond, cls, loc, status), n in sorted(per_cell.items()):
        report.append(f"| {cond} | {cls} | {loc} | {status} | {n} |")
    report += [
        "",
        "## STOP-condition evaluation",
        "",
        f"Protocol R3 STOP: R1-represented < 100% of R1-eligible (excluding "
        f"registered 303-right coverage gap) fires the STOP condition.",
        f"R1-represented = **{pct:.2f}%** over {len(r1_eligible)} R1-eligible "
        f"completed traces.",
    ]
    if r1_eligible and pct < 100.0:
        report += ["",
                   "**STOP CONDITION FIRED — frozen models must be "
                   "revisited, never silently patched.**"]
    else:
        report += ["",
                   "**No STOP condition fired (R1-represented = 100% of "
                   "R1-eligible).**"]
    report += [
        "",
        "## Registered coverage gap (303-right)",
        "",
        f"303-right has no frozen fault branch (NO_CALIB_FAULT). "
        f"UNVERIFIABLE_BY_FROZEN_MODEL completed-fault traces: {n_unverif}. "
        f"These are reported descriptively, NOT in the 43-model denominator, "
        f"and any normal-envelope comparison for them is "
        f"`DESCRIPTIVE NORMAL-ENVELOPE REFERENCE ONLY` — never "
        f"`FAULTY MODEL CONFORMANCE`.",
        "",
        "## Interpretation",
        "",
        "Held-out data validate external conformance only. They do not "
        "relabel formal VER/AMB; absence of empirical equal-duration pairs "
        "does not disprove formal AMB.",
    ]
    (OUT2 / "heldout_report.md").write_text("\n".join(report) + "\n",
                                            encoding="utf-8")

    print(f"held-out completed: {n_ok}  abort: {n_abort}")
    print(f"R1 represented: {n_rep}/{len(r1_eligible)} ({pct:.2f}%)")
    print(f"unverifiable (303-right/non-G5): {n_unverif}")
    print(f"R2 abort-prefix OK: {counter['R2_abort_prefix_ok']}  "
          f"violations: {counter['R2_abort_prefix_violation']}  "
          f"anomaly missing window: {counter['R2_anomaly_missing_window']}")
    print(f"violations: {len(violations)}")
    print("P2 held-out: DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
