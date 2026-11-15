#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 6: corrected history-preserving B-MSCG-LP (43/43)
=====================================================================

Runs the CORRECTED history-preserving B-MSCG-LP baseline
(`verify_mscg_lp_complete`, src/baselines/mscg_lp_complete.py) on all 43
frozen instances at L=4, H=2.4420, COMPLETE_SET mode.

The comparator is explicitly the corrected lineage (history-preserving
per-path enumeration + per-path completion-interval LP + overlapping-pair
matching). The buggy history-insensitive BFS-dedup version is NOT used as a
comparator.

Outputs:
  data/pyscrew/r1_3/phase2/corrected_mscg_lp_results.csv
  data/pyscrew/r1_3/phase2/corrected_mscg_lp_certificates.jsonl
"""
from __future__ import annotations
import os

import csv
import json
import platform
import resource
import sys
import time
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

from src.model.parser import parse_model
from src.baselines.mscg_lp_complete import verify_mscg_lp_complete

L_FROZEN = 4
H_FROZEN = 2.4420


def _peak_memory_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if platform.system() == "Linux":
        return peak / 1024.0
    return peak / (1024.0 * 1024.0)


def _frac_str(f) -> str:
    try:
        return f"{f.numerator}/{f.denominator}"
    except AttributeError:
        return str(f)


def main() -> int:
    OUT2.mkdir(parents=True, exist_ok=True)
    models = sorted(MODELS.glob("*.yaml"))
    if len(models) != 43:
        print(f"FATAL: expected 43 models, found {len(models)}")
        return 2

    rows = []
    cert_lines = []
    for m in models:
        tpn, L, H = parse_model(str(m))
        model_id = m.read_text(encoding="utf-8").splitlines()[0]
        model_id = model_id.split(":", 1)[1].strip()
        cls, loc = model_id.replace("pyscrew_", "").rsplit("__", 1)
        t0 = time.perf_counter()
        out = verify_mscg_lp_complete(tpn, L_FROZEN, H_FROZEN,
                                      budget=None, complete_set=True)
        wall = time.perf_counter() - t0
        st = out.get("stats", {})
        rows.append({
            "instance_id": model_id, "class": cls, "location": loc,
            "verdict": out.get("result"),
            "inconclusive_reason": out.get("inconclusive_reason") or "",
            "certificate_mode": out.get("certificate_mode"),
            "enumeration_complete": out.get("enumeration_complete"),
            "n_certificates": len(out.get("certificates", [])),
            "scg_classes": st.get("scg_classes"),
            "scg_edges": st.get("scg_edges"),
            "candidate_words": st.get("candidate_words"),
            "candidate_words_processed": st.get("candidate_words_processed"),
            "terminal_normal_records": st.get("terminal_normal_records"),
            "terminal_faulty_records": st.get("terminal_faulty_records"),
            "terminal_pairs": st.get("terminal_pairs"),
            "lp_calls": st.get("lp_calls"),
            "runtime_lp": st.get("runtime_lp"),
            "runtime_total": st.get("runtime_total"),
            "wall_clock_s": round(wall, 6),
            "peak_rss_mb": round(_peak_memory_mb(), 3),
        })
        for c in out.get("certificates", []):
            cert_lines.append(json.dumps({
                "instance_id": model_id, "class": cls, "location": loc,
                "baseline": "mscg_lp_complete",
                "phi": list(c.phi), "sigma_N": list(c.sigma_N),
                "sigma_F": list(c.sigma_F),
                "J_lo": _frac_str(c.overlap[0]), "J_hi": _frac_str(c.overlap[1]),
            }, ensure_ascii=False))
        print(f"  {model_id:48s} mscg_lp_complete={out['result']:3s} "
              f"pairs={st.get('terminal_pairs')} lp={st.get('lp_calls')}")

    rows.sort(key=lambda r: r["instance_id"])
    fields = ["instance_id", "class", "location", "verdict",
              "inconclusive_reason", "certificate_mode", "enumeration_complete",
              "n_certificates", "scg_classes", "scg_edges", "candidate_words",
              "candidate_words_processed", "terminal_normal_records",
              "terminal_faulty_records", "terminal_pairs", "lp_calls",
              "runtime_lp", "runtime_total", "wall_clock_s", "peak_rss_mb"]
    with open(OUT2 / "corrected_mscg_lp_results.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    with open(OUT2 / "corrected_mscg_lp_certificates.jsonl", "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(cert_lines) + "\n")

    from collections import Counter
    print("\nB-MSCG-LP (corrected) verdicts:",
          dict(Counter(r["verdict"] for r in rows)))
    print(f"certificates: {len(cert_lines)}")
    print("P2 mscg: DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
