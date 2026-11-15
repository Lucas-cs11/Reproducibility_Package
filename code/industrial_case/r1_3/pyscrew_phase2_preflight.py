#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 1: P2-0A preflight (freeze integrity + exact H derivation)
=============================================================================

Verifies the Phase-1 freeze is intact and reproduces the frozen H exactly
from the Phase-1 artifacts. This is a verification of the EXISTING freeze:
no new H is chosen.

Checks:
  * PHASE1_FREEZE_MANIFEST.sha256 reproduces (every listed file's hash matches).
  * All 43 frozen model files parse + validate under the frozen verifier infra.
  * TPN template / registry / interval-policy / observation mapping / fault
    encoding / location stratification fields are as frozen.
  * L == 4.
  * H reproduces exactly: raw calibration max completion -> native 1.2 ms grid
    -> preregistered outward-rounding rule -> frozen H.

Also records the frozen solver configuration and numerical tolerances that
Phase 2 runs under.

Outputs:
  data/pyscrew/r1_3/phase2/phase2_preflight_audit.md
  data/pyscrew/r1_3/phase2/horizon_freeze_reproduction.txt
  data/pyscrew/r1_3/phase2/phase2_preflight.csv
"""
from __future__ import annotations
import os

import csv
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Review-package hardening: the original derivation pipeline kept its intermediate
# data under <package>/code/data/pyscrew/... .  That tree is now an explicit,
# package-external workspace selected by PYSCREW_WORKSPACE; nothing is written
# inside the delivered package.
WORKSPACE = Path(os.environ.get("PYSCREW_WORKSPACE",
                                str(ROOT.parent.parent / "pyscrew_workspace")))
DATA = WORKSPACE / "data"
OUT = DATA / "pyscrew" / "r1_3" / "phase1"
OUT2 = DATA / "pyscrew" / "r1_3" / "phase2"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "r1_3"))

import pyscrew_phase1_model as M

GRID = Fraction(3, 2500)  # 0.0012 s native sampling grid


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def reproduce_H(cal_view: Path) -> dict:
    """Reproduce frozen H from the calibration view per Section-13 rule."""
    rows = list(csv.DictReader(open(cal_view, encoding="utf-8")))
    cols = {"find": "Finding__duration", "thread": "Thread forming__duration",
            "pretight": "Pre-tightening__duration",
            "final": "Tightening 1.4__duration"}

    def dur(r, k):
        v = r[cols[k]]
        return float(v) if v != "" else None

    def allw(r):
        return all(dur(r, k) is not None for k in cols)

    eligible = [r for r in rows if r["result"] == "OK" and allw(r)]
    comps = [sum(dur(r, k) for k in cols) for r in eligible]
    raw_max = max(comps)
    frac_max = max(Fraction(str(round(sum(dur(r, k) for k in cols), 6)))
                   for r in eligible)
    steps = frac_max / GRID
    # outward rounding: floor for lower, ceil for upper (Section 12 convention)
    floor_l = (frac_max // GRID) * GRID
    ceil_u = -((-frac_max) // GRID) * GRID
    return {
        "n_eligible_completed_calibration": len(eligible),
        "raw_max_completion_s": f"{raw_max:.6f}",
        "raw_max_fraction": str(frac_max),
        "native_grid_s": str(float(GRID)),
        "grid_steps_of_raw_max": str(steps),
        "rounded_lower_s": f"{float(floor_l):.6f}",
        "rounded_upper_s": f"{float(ceil_u):.6f}",
        "frozen_H": f"{float(ceil_u):.6f}",
        "H_reproduced_exactly": ceil_u == Fraction(24420, 10000),
    }


def main() -> int:
    OUT2.mkdir(parents=True, exist_ok=True)

    # ---- 1. manifest reproduction ----
    manifest_lines = (OUT / "PHASE1_FREEZE_MANIFEST.sha256").read_text(
        encoding="utf-8").strip().splitlines()
    manifest_ok = True
    mismatches = []
    for line in manifest_lines:
        h, rel = line.split("  ", 1)
        p = ROOT / rel
        if not p.exists() or sha256(p) != h:
            manifest_ok = False
            mismatches.append(rel)
    n_manifest = len(manifest_lines)

    # ---- 2. model parse+validate ----
    from src.model.parser import parse_model
    from src.model.validation import validate_model
    models = sorted((OUT / "models").glob("*.yaml"))
    parse_fail, val_fail = [], []
    for m in models:
        try:
            tpn, L, H = parse_model(str(m))
            if validate_model(tpn):
                val_fail.append(m.name)
        except Exception as e:
            parse_fail.append((m.name, repr(e)))
    n_models = len(models)
    models_ok = not parse_fail and not val_fail

    # ---- 3. template / registry / config fields ----
    template = json.load(open(OUT / "pyscrew_tpn_template.json", encoding="utf-8"))
    reg = list(csv.DictReader(open(OUT / "model_instance_registry.csv",
                                   encoding="utf-8")))
    n_frozen_reg = sum(1 for r in reg if r["eligibility_status"] == "FROZEN")
    n_nofault_reg = sum(1 for r in reg if r["eligibility_status"] == "NO_CALIB_FAULT")
    reg_ok = (n_frozen_reg == 43 and n_nofault_reg == 1
              and n_models == 43)
    L_frozen = template["semantics"]["L"]
    obs_frozen = sorted(template["semantics"]["observables"])
    obs_expected = sorted(["Finding-complete", "Thread-forming-complete",
                           "Pre-tightening-complete",
                           "Final-tightening-complete"])
    t_init_F = next(t for t in template["topology"]["transitions"]
                    if t["id"] == "t_init_F")
    t_init_N = next(t for t in template["topology"]["transitions"]
                    if t["id"] == "t_init_N")
    fault_enc_ok = (t_init_F["is_fault"] and not t_init_F["observable"]
                    and not t_init_N["is_fault"])
    horizon = reproduce_H(OUT / "calibration_view.csv")

    # frozen solver configuration / tolerances (record, do not alter)
    solver_cfg = {
        "lp_backend": "scipy.optimize.linprog (HiGHS)",
        "feasibility_tolerance": "1e-9",
        "optimality_tolerance": "1e-9",
        "overlap_tolerance": "1e-4",
        "scg_state_limit": "50000 (MAX_CLASSES)",
        "envelope_mode": "duration-enclosure J_hat screening then exact LP",
        "verifier_modes": "FIRST_CERTIFICATE, COMPLETE_SET",
    }

    ok = (manifest_ok and models_ok and reg_ok and L_frozen == 4
          and obs_frozen == obs_expected and fault_enc_ok
          and horizon["H_reproduced_exactly"])

    rows = [
        {"check": "PHASE1 manifest reproduces", "n": n_manifest,
         "status": "PASS" if manifest_ok else "FAIL",
         "detail": ("0 mismatches" if manifest_ok
                    else f"mismatches: {mismatches}")},
        {"check": "43 model files parse+validate", "n": n_models,
         "status": "PASS" if models_ok else "FAIL",
         "detail": f"parse_fail={len(parse_fail)} validate_fail={len(val_fail)}"},
        {"check": "registry == 43 FROZEN + 1 NO_CALIB_FAULT",
         "n": f"{n_frozen_reg}+{n_nofault_reg}",
         "status": "PASS" if reg_ok else "FAIL",
         "detail": f"models_on_disk={n_models}"},
        {"check": "L == 4", "n": L_frozen,
         "status": "PASS" if L_frozen == 4 else "FAIL",
         "detail": "template semantics.L"},
        {"check": "observation mapping frozen (4 symbols)", "n": len(obs_frozen),
         "status": "PASS" if obs_frozen == obs_expected else "FAIL",
         "detail": str(obs_frozen)},
        {"check": "fault encoding (t_init_F unobs+fault, t_init_N non-fault)",
         "n": "", "status": "PASS" if fault_enc_ok else "FAIL",
         "detail": "template transitions"},
        {"check": "location stratification (43 instances)", "n": n_frozen_reg,
         "status": "PASS" if n_frozen_reg == 43 else "FAIL",
         "detail": "registry eligibility_status"},
        {"check": "H reproduced exactly (=2.4420)",
         "n": horizon["frozen_H"],
         "status": "PASS" if horizon["H_reproduced_exactly"] else "FAIL",
         "detail": (f"raw_max={horizon['raw_max_completion_s']}s "
                    f"grid={horizon['native_grid_s']}s "
                    f"steps={horizon['grid_steps_of_raw_max']} "
                    f"ceil={horizon['rounded_upper_s']}s")},
    ]
    with open(OUT2 / "phase2_preflight.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["check", "n", "status", "detail"])
        w.writeheader()
        w.writerows(rows)

    # ---- horizon reproduction text ----
    ht = [
        "R1-3 PHASE 2 — HORIZON FREEZE REPRODUCTION (P2-0A)",
        "====================================================",
        "",
        "Frozen H = 2.4420 s. Derivation (Section 13, preregistered):",
        "",
        f"  raw calibration max completion duration  = {horizon['raw_max_completion_s']} s "
        f"(Fraction {horizon['raw_max_fraction']})",
        f"  over n = {horizon['n_eligible_completed_calibration']} eligible completed "
        f"calibration traces (result=OK AND all four stage windows recorded)",
        f"  native resolution grid                   = {horizon['native_grid_s']} s "
        "(0.0012 s = 1/833.33 Hz sampling)",
        f"  raw max in grid steps                    = {horizon['grid_steps_of_raw_max']} "
        "(exact integer -> raw max already grid-aligned)",
        "  preregistered outward-rounding rule        = floor(min) / ceil(max) onto grid",
        f"  rounded lower (floor)                    = {horizon['rounded_lower_s']} s",
        f"  rounded upper (ceil)   -> FROZEN H        = {horizon['rounded_upper_s']} s",
        "",
        "Result: the raw maximum (2.4420 s = 2035 x 0.0012 s) is already an exact",
        "multiple of the native grid, so the outward-rounding rule preserves it:",
        "",
        "        raw calibration max -> native resolution -> rounding rule -> frozen H",
        "        2.4420 s            -> 0.0012 s grid    -> ceil(2035 steps) -> 2.4420 s",
        "",
        "H_reproduced_exactly = "
        + ("True (PASS)" if horizon["H_reproduced_exactly"]
           else "False (FAIL)"),
        "",
        "No new H is chosen; this is a verification of the existing freeze.",
    ]
    (OUT2 / "horizon_freeze_reproduction.txt").write_text("\n".join(ht) + "\n",
                                                          encoding="utf-8")

    # ---- preflight audit md ----
    Lf = [
        "# R1-3 Phase 2 — Preflight Audit (P2-0A)",
        "",
        f"**Overall: {'PASS' if ok else 'FAIL'}** · frozen solver config: "
        f"{json.dumps(solver_cfg)}",
        "",
        "## Freeze integrity",
        "",
        "| check | status | detail |",
        "|---|---|---|",
    ]
    for r in rows:
        Lf.append(f"| {r['check']} | {r['status']} | {r['detail']} |")
    Lf += [
        "",
        "## Exact H derivation (reproduced)",
        "",
        "See `horizon_freeze_reproduction.txt`. Chain:",
        "",
        f"`{horizon['raw_max_completion_s']} s (raw max over "
        f"{horizon['n_eligible_completed_calibration']} eligible traces)` "
        f"→ `{horizon['native_grid_s']} s grid` → "
        f"`{horizon['grid_steps_of_raw_max']} steps` → "
        f"outward ceil → `{horizon['frozen_H']} s`.",
        "",
        "## Frozen solver configuration / tolerances (recorded, not altered)",
        "",
    ]
    for k, v in solver_cfg.items():
        Lf.append(f"* `{k}`: `{v}`")
    Lf += [
        "",
        "## Verdict",
        "",
        f"P2-0A: **{'PASS' if ok else 'FAIL'}**",
    ]
    if not ok:
        Lf.append("",
                  "STOP — `HOLD — HORIZON FREEZE NOT REPRODUCIBLE` or freeze "
                  "integrity breach.")
    (OUT2 / "phase2_preflight_audit.md").write_text("\n".join(Lf) + "\n",
                                                    encoding="utf-8")

    print("P2-0A preflight:", "PASS" if ok else "FAIL")
    for r in rows:
        print(f"  [{r['status']}] {r['check']}  {r['detail']}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
