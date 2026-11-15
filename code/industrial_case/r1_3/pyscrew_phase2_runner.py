#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 3: Proposed verifier, FIRST_CERTIFICATE + COMPLETE_SET (43/43)
=================================================================================

Runs the frozen Proposed verifier (`verify`, src/verifier.py) on all 43 frozen
model instances with exactly L=4 and H=2.4420 (frozen), in BOTH modes:

  * FIRST_CERTIFICATE (complete_set=False): primary operational verdict — the
    first confirmed ambiguity certificate.
  * COMPLETE_SET     (complete_set=True):  enumerate all candidates before
    returning — full ambiguity-set record.

For every instance the script records:
  instance_id, class, location, verdict (VER/AMB/INC/TIMEOUT),
  enumeration_complete, certificate_mode, and the workload counters
  (scg_classes, scg_edges, sync_states, candidate_words,
  candidate_words_processed, temporal_states, trace_records,
  terminal_normal_records, terminal_faulty_records, terminal_pairs,
  enclosure_rejected_pairs, lp_calls, runtime_scg/sync/expansion/lp/total,
  peak_rss_mb).

Persists machine-replayable AMB certificates (phi, sigma_N, sigma_F, J) for
both modes to critical_pair_certificates.jsonl.

Does NOT open held-out timing. Does NOT modify any model/parameter.

Outputs:
  data/pyscrew/r1_3/phase2/proposed_results.csv            (FIRST_CERTIFICATE)
  data/pyscrew/r1_3/phase2/proposed_complete_set_results.csv (COMPLETE_SET)
  data/pyscrew/r1_3/phase2/critical_pair_certificates.jsonl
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
from src.verifier import verify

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


def _run_one(model_path: Path, complete_set: bool) -> dict:
    tpn, L, H = parse_model(str(model_path))
    assert abs(H - H_FROZEN) < 1e-9, f"model H {H} != frozen {H_FROZEN}"
    assert L == L_FROZEN, f"model L {L} != frozen {L_FROZEN}"

    model_id = model_path.read_text(encoding="utf-8").splitlines()[0]
    model_id = model_id.split(":", 1)[1].strip()

    t0 = time.perf_counter()
    out = verify(tpn, L_FROZEN, H_FROZEN, budget=None, complete_set=complete_set)
    wall = time.perf_counter() - t0
    st = out.get("stats", {})

    # parse class / location from model_id pyscrew_{class}__{loc}
    ident = model_id.replace("pyscrew_", "")
    cls, loc = ident.rsplit("__", 1)

    row = {
        "instance_id": model_id,
        "class": cls,
        "location": loc,
        "verdict": out.get("result"),
        "inconclusive_reason": out.get("inconclusive_reason") or "",
        "certificate_mode": out.get("certificate_mode"),
        "enumeration_complete": out.get("enumeration_complete"),
        "n_certificates": len(out.get("certificates", [])),
        "scg_classes": st.get("scg_classes"),
        "scg_edges": st.get("scg_edges"),
        "sync_states": st.get("sync_states"),
        "candidate_words": st.get("candidate_words"),
        "candidate_words_processed": st.get("candidate_words_processed"),
        "temporal_states": st.get("temporal_states"),
        "trace_records": st.get("trace_records"),
        "terminal_normal_records": st.get("terminal_normal_records"),
        "terminal_faulty_records": st.get("terminal_faulty_records"),
        "terminal_pairs": st.get("terminal_pairs"),
        "enclosure_rejected_pairs": st.get("enclosure_rejected_pairs"),
        "lp_calls": st.get("lp_calls"),
        "runtime_scg": st.get("runtime_scg"),
        "runtime_sync": st.get("runtime_sync"),
        "runtime_expansion": st.get("runtime_expansion"),
        "runtime_lp": st.get("runtime_lp"),
        "runtime_total": st.get("runtime_total"),
        "wall_clock_s": round(wall, 6),
        "peak_rss_mb": round(_peak_memory_mb(), 3),
    }

    certs = []
    for c in out.get("certificates", []):
        certs.append({
            "instance_id": model_id,
            "class": cls,
            "location": loc,
            "certificate_mode": out.get("certificate_mode"),
            "phi": list(c.phi),
            "sigma_N": list(c.sigma_N),
            "sigma_F": list(c.sigma_F),
            "J_lo": _frac_str(c.overlap[0]),
            "J_hi": _frac_str(c.overlap[1]),
            "J_lo_float": float(c.overlap[0]),
            "J_hi_float": float(c.overlap[1]),
        })
    return row, certs


def main() -> int:
    OUT2.mkdir(parents=True, exist_ok=True)
    models = sorted(MODELS.glob("*.yaml"))
    if len(models) != 43:
        print(f"FATAL: expected 43 models, found {len(models)}")
        return 2

    fc_rows = []
    cs_rows = []
    cert_lines = []
    for m in models:
        rc, certs_fc = _run_one(m, complete_set=False)
        rc["mode"] = "FIRST_CERTIFICATE"
        fc_rows.append(rc)
        rcs, certs_cs = _run_one(m, complete_set=True)
        rcs["mode"] = "COMPLETE_SET"
        cs_rows.append(rcs)
        for c in certs_fc + certs_cs:
            cert_lines.append(json.dumps(c, ensure_ascii=False))
        print(f"  {rc['instance_id']:48s} FC={rc['verdict']:3s} "
              f"CS={rcs['verdict']:3s} (cands={rcs['candidate_words']}) "
              f"{rcs['runtime_total']:.3f}s")

    fc_rows.sort(key=lambda r: r["instance_id"])
    cs_rows.sort(key=lambda r: r["instance_id"])
    fields = [
        "instance_id", "class", "location", "mode", "verdict",
        "inconclusive_reason", "certificate_mode", "enumeration_complete",
        "n_certificates", "scg_classes", "scg_edges", "sync_states",
        "candidate_words", "candidate_words_processed", "temporal_states",
        "trace_records", "terminal_normal_records", "terminal_faulty_records",
        "terminal_pairs", "enclosure_rejected_pairs", "lp_calls",
        "runtime_scg", "runtime_sync", "runtime_expansion", "runtime_lp",
        "runtime_total", "wall_clock_s", "peak_rss_mb",
    ]
    for name, rows in [("proposed_results.csv", fc_rows),
                       ("proposed_complete_set_results.csv", cs_rows)]:
        with open(OUT2 / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
    with open(OUT2 / "critical_pair_certificates.jsonl", "w",
              encoding="utf-8") as fh:
        fh.write("\n".join(cert_lines) + "\n")

    from collections import Counter
    print("\nFIRST_CERTIFICATE verdicts:", dict(Counter(r["verdict"] for r in fc_rows)))
    print("COMPLETE_SET verdicts:     ", dict(Counter(r["verdict"] for r in cs_rows)))
    print(f"certificates persisted: {len(cert_lines)}")
    print("P2 runner: DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
