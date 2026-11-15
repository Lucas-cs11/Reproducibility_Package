#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 5: Proposed-vs-oracle correctness gate (43/43)
==================================================================

Compares the Proposed verifier's COMPLETE_SET verdicts against the independent
exhaustive oracle, instance by instance, and independently REPLAYS every AMB
certificate.

  * Gate requirement (protocol): 43/43 verdict agreement required.
  * Certificate replay: every critical-pair certificate from
    critical_pair_certificates.jsonl (phi, sigma_N, sigma_F, J) is re-checked
    with the ORACLE's own independent path-polytope (OraclePolytope): recompute
    T_H^N(sigma_N) and T_H^F(sigma_F) and verify the interval-intersection
    critical-pair condition and that the reported J lies in the intersection
    within OVERLAP_TOL. The replay uses NO Proposed pipeline code.

Any disagreement -> STOP `HOLD — PROPOSED/ORACLE CORRECTNESS DISAGREEMENT`.
No interval / H / L / tolerance / topology changes are made. No held-out
timing is opened.

Outputs:
  data/pyscrew/r1_3/phase2/formal_verdict_comparison.csv
  data/pyscrew/r1_3/phase2/certificate_replay_results.csv
"""
from __future__ import annotations
import os

import csv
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
OUT2 = DATA / "pyscrew" / "r1_3" / "phase2"
MODELS = DATA / "pyscrew" / "r1_3" / "phase1" / "models"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "r1_3"))

from pyscrew_phase2_oracle import OraclePolytope, OVERLAP_TOL

L_FROZEN = 4
H_FROZEN = 2.4420


def _interval_for(tpn, sigma):
    iv = OraclePolytope(tpn, sigma, H_FROZEN).completion_interval()
    if iv is None:
        return None
    if iv is sys.modules["pyscrew_phase2_oracle"].SOLVER_UNKNOWN:
        return "UNKNOWN"
    return (Fraction(iv[0]), Fraction(iv[1]))


def _parse_frac(s: str) -> Fraction:
    return Fraction(s)


def _overlap_ok(ivN, ivF, J_lo, J_hi) -> bool:
    if ivN is None or ivF is None or ivN == "UNKNOWN" or ivF == "UNKNOWN":
        return False
    lo = max(ivN[0], ivF[0])
    hi = min(ivN[1], ivF[1])
    overlap_exists = hi >= lo - Fraction(OVERLAP_TOL)
    Jlo = _parse_frac(J_lo)
    Jhi = _parse_frac(J_hi)
    j_in_intersection = (Jlo >= lo - Fraction(OVERLAP_TOL)
                         and Jhi <= hi + Fraction(OVERLAP_TOL))
    return overlap_exists and j_in_intersection


def main() -> int:
    proposed = list(csv.DictReader(open(
        OUT2 / "proposed_complete_set_results.csv", encoding="utf-8")))
    oracle = list(csv.DictReader(open(
        OUT2 / "independent_oracle_results.csv", encoding="utf-8")))
    proposed.sort(key=lambda r: r["instance_id"])
    oracle.sort(key=lambda r: r["instance_id"])

    p_map = {r["instance_id"]: r for r in proposed}
    o_map = {r["instance_id"]: r for r in oracle}
    ids = sorted(set(p_map) & set(o_map))
    if len(ids) != 43:
        print(f"FATAL: expected 43 overlap, found {len(ids)}")
        return 2

    # ---- 1. verdict agreement ----
    rows = []
    n_agree = 0
    for iid in ids:
        pv = p_map[iid]["verdict"]
        ov = o_map[iid]["verdict"]
        agree = (pv == ov)
        n_agree += agree
        rows.append({
            "instance_id": iid, "class": p_map[iid]["class"],
            "location": p_map[iid]["location"],
            "proposed_verdict": pv, "oracle_verdict": ov,
            "agree": "YES" if agree else "NO",
        })
    with open(OUT2 / "formal_verdict_comparison.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # ---- 2. AMB certificate replay (independent oracle polytope) ----
    certs = [json.loads(l) for l in open(
        OUT2 / "critical_pair_certificates.jsonl", encoding="utf-8")
        if l.strip()]
    replay = []
    n_replay_ok = 0
    seen = set()
    for c in certs:
        key = (c["instance_id"], tuple(c["phi"]))
        if key in seen:
            continue           # replay each distinct certificate once
        seen.add(key)
        tpn, _, _ = __import__("src.model.parser",
                               fromlist=["parse_model"]).parse_model(
            str(MODELS / (c["instance_id"].replace("pyscrew_", "") + ".yaml")))
        ivN = _interval_for(tpn, tuple(c["sigma_N"]))
        ivF = _interval_for(tpn, tuple(c["sigma_F"]))
        ok = _overlap_ok(ivN, ivF, c["J_lo"], c["J_hi"])
        n_replay_ok += ok
        replay.append({
            "instance_id": c["instance_id"], "class": c["class"],
            "location": c["location"], "certificate_mode": c["certificate_mode"],
            "phi": "|".join(c["phi"]),
            "sigma_N": "|".join(c["sigma_N"]),
            "sigma_F": "|".join(c["sigma_F"]),
            "reported_J": f"{c['J_lo']}..{c['J_hi']}",
            "oracle_T_N": (f"{ivN[0]}..{ivN[1]}" if isinstance(ivN, tuple)
                           else str(ivN)),
            "oracle_T_F": (f"{ivF[0]}..{ivF[1]}" if isinstance(ivF, tuple)
                           else str(ivF)),
            "replay_overlap_ok": "YES" if ok else "NO",
        })
    with open(OUT2 / "certificate_replay_results.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(replay[0].keys()) if replay
                           else ["instance_id"])
        w.writeheader()
        w.writerows(replay)

    # ---- 3. gate verdict ----
    gate_ok = (n_agree == 43 and len(replay) > 0 and n_replay_ok == len(replay))
    with open(OUT2 / "phase2_correctness_gate.md", "w", encoding="utf-8") as fh:
        fh.write("# R1-3 Phase 2 — Proposed-vs-Oracle Correctness Gate (P2-G4)\n\n")
        fh.write(f"- 43/43 verdict agreement: **{n_agree}/43**\n")
        fh.write(f"- AMB certificates replayed (distinct): **{len(replay)}**\n")
        fh.write(f"- replay overlap OK: **{n_replay_ok}/{len(replay)}**\n\n")
        if gate_ok:
            fh.write("**GATE PASS — 43/43 agreement; all AMB certificates "
                     "independently replayed.**\n")
        else:
            fh.write("**STOP — `HOLD — PROPOSED/ORACLE CORRECTNESS "
                     "DISAGREEMENT`** (no parameter/topology change).\n")

    print(f"verdict agreement: {n_agree}/43")
    print(f"certificates replayed: {n_replay_ok}/{len(replay)}")
    print("P2-G4 gate:", "PASS" if gate_ok else "FAIL")
    return 0 if gate_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
