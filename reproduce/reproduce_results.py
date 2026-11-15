#!/usr/bin/env python3
"""Recompute every headline number of the paper from the delivered frozen data.

Reads only the delivered frozen records under experiments/. Writes
reproduced_results.json and reproduction_report.json to a package-EXTERNAL output root
(default: a sibling directory ../reproduction_output/results; override with
--output-root PATH or $REPRO_OUTPUT_ROOT). Compares against reproduce/expected_results.json,
which transcribes the manuscript and supplement. This is a DATA-STATISTICS reproduction:
it does not re-run the verifier or the adjustment search.

Usage:  python3 reproduce/reproduce_results.py [--quiet] [--output-root PATH]
Exit 0 only if every check matches within the declared tolerance.
"""
from __future__ import annotations

import csv
import gzip
import json
import math
import sys

sys.dont_write_bytecode = True
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "experiments"
# Reproduction outputs NEVER write inside the package (that would break manifest.sha256);
# they default to a sibling directory of the package root, overridable with --output-root.
sys.path.insert(0, str(ROOT / "code"))
import argparse as _ap  # noqa: E402
from output_paths import (resolve_output_root, prepare_output_root,  # noqa: E402
                          add_output_root_argument)
_ap_out = _ap.ArgumentParser(add_help=False)
add_output_root_argument(_ap_out, legacy=("--out-dir",))
_args_out, _ = _ap_out.parse_known_args()
OUT_DIR = prepare_output_root(resolve_output_root(
    _args_out.output_root, default_subdir="reproduction_output", tool="results"))


def open_text(p: Path):
    return gzip.open(p, "rt", newline="") if p.suffix == ".gz" else open(p, newline="")


def rows(rel: str):
    p = DATA / rel
    with open_text(p) as f:
        yield from csv.DictReader(f)


def quantile(values, p):
    """Linear interpolation, k=(n-1)p -- the rule used for the published Figure 3 statistics."""
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * p
    lo = math.floor(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def load_json(rel: str):
    p = DATA / rel
    if p.suffix == ".gz":
        with gzip.open(p, "rt") as f:
            return json.load(f)
    return json.loads(p.read_text())


def kv_csv(rel: str) -> dict:
    out = {}
    for r in rows(rel):
        k = r.get("quantity") or r.get("key") or ""
        v = r.get("value") or r.get("val") or ""
        out[k.strip()] = v.strip()
    return out


# --------------------------------------------------------------------------- computations
def compute() -> dict:
    out = {}

    # ---- main verification (canonical 36,450 per-evaluation record)
    verdicts = {"VER": 0, "AMB": 0}
    other = 0
    status = {}
    hashes = set()
    lp = []
    for r in rows("verification/verification_results.csv.gz"):
        v = r["verdict"]
        verdicts[v] = verdicts.get(v, 0) + 1
        if v not in ("VER", "AMB"):
            other += 1
        status[r["execution_status"]] = status.get(r["execution_status"], 0) + 1
        hashes.add(r["model_hash"])
        if v == "AMB" and r.get("lp_calls"):
            lp.append(int(r["lp_calls"]))
    out["main.total"] = sum(verdicts.values())
    out["main.ver"] = verdicts.get("VER", 0)
    out["main.amb"] = verdicts.get("AMB", 0)
    out["main.other"] = other
    out["main.distinct_model_hashes"] = len(hashes)
    out["main.completed_rows"] = status.get("COMPLETED", 0)

    # ---- Figure 3 timings
    def fig_side(rel):
        vals, vd, statuses, mismatch = [], {}, {}, 0
        for r in rows(rel):
            vals.append(float(r["runtime_total_median"]))
            vd[r["verdict"]] = vd.get(r["verdict"], 0) + 1
            statuses[r["execution_status"]] = statuses.get(r["execution_status"], 0) + 1
            if r.get("expected_model_hash") != r.get("model_hash"):
                mismatch += 1
        return vals, vd, statuses, mismatch

    pv, pvd, pst, pmis = fig_side("verification/verification_timing_proposed.csv.gz")
    rv, rvd, rst, rmis = fig_side("verification/verification_timing_reference.csv.gz")
    for name, vals in (("proposed", pv), ("reference", rv)):
        out[f"fig3.{name}.n"] = len(vals)
        out[f"fig3.{name}.median_s"] = quantile(vals, 0.5)
        out[f"fig3.{name}.p95_s"] = quantile(vals, 0.95)
        out[f"fig3.{name}.max_s"] = max(vals)
    out["fig3.proposed.verdicts"] = pvd
    out["fig3.reference.verdicts"] = rvd
    out["fig3.proposed.status"] = pst
    out["fig3.reference.status"] = rst
    out["fig3.hash_mismatch_proposed"] = pmis
    out["fig3.hash_mismatch_reference"] = rmis

    prop_v = {r["model_id"]: r["verdict"] for r in rows("verification/verification_timing_proposed.csv.gz")}
    ref_v = {r["model_id"]: r["verdict"] for r in rows("verification/verification_timing_reference.csv.gz")}
    out["fig3.verdict_disagreements"] = sum(1 for k in prop_v if ref_v.get(k) != prop_v[k])

    # ---- LP-call frequency on the 16,038 ambiguous evaluations
    counts = {4: 0, 8: 0, 16: 0, 32: 0}
    n_amb = 0
    for c in lp:
        n_amb += 1
        if c in counts:
            counts[c] += 1
    for k, v in counts.items():
        out[f"lp_freq.{k}"] = v
    out["lp_freq.share_pct"] = round(100.0 * sum(counts.values()) / n_amb, 2) if n_amb else None
    out["lp_freq.amb_evaluations"] = n_amb

    # ---- three-method adjustment
    method_files = {
        "cpgld": "interval_adjustment/adjustment_cpgld_results.csv.gz",
        "coquand": "interval_adjustment/adjustment_coquand_results.csv.gz",
        "exhaustive": "interval_adjustment/adjustment_exhaustive_results.csv.gz",
    }
    for name, rel in method_files.items():
        st = {}
        n = 0
        for r in rows(rel):
            n += 1
            st[r["status"]] = st.get(r["status"], 0) + 1
        out[f"adj.rows.{name}"] = n
        out[f"adj.{name}.statuses"] = st
        for key, col in (("verified_success", "VERIFIED_SUCCESS"),
                         ("timeout", "TIMEOUT"),
                         ("finite_search_failure", "FINITE_SEARCH_FAILURE"),
                         ("no_improving_candidate", "NO_IMPROVING_CANDIDATE")):
            out[f"adj.{name}.{key}"] = st.get(col, 0)
    def status_map(rel):
        return {r["evaluation_id"]: r["status"] for r in rows(rel)}
    cpg = status_map(method_files["cpgld"])
    coq = status_map(method_files["coquand"])
    exh = status_map(method_files["exhaustive"])
    both = [k for k in cpg if cpg[k] == "VERIFIED_SUCCESS" and coq.get(k) == "VERIFIED_SUCCESS"]
    out["adj.common_success"] = len(both)
    out["adj.all_three_success"] = sum(1 for k in both if exh.get(k) == "VERIFIED_SUCCESS")

    # ---- scalability
    rec = list(rows("scalability/results/evaluation_records.csv"))
    out["scale.total"] = len(rec)
    execu = {}
    verd = {}
    exp = {}
    for r in rec:
        execu[r["execution_status"]] = execu.get(r["execution_status"], 0) + 1
        verd[r["verdict"]] = verd.get(r["verdict"], 0) + 1
        exp[r["experiment"]] = exp.get(r["experiment"], 0) + 1
    out["scale.exec_status"] = execu
    out["scale.verdicts"] = verd
    out["scale.completed"] = execu.get("COMPLETED", 0)
    out["scale.timeout"] = execu.get("TIMEOUT_WALL_CLOCK", 0)
    out["scale.ver"] = verd.get("VER", 0)
    out["scale.amb"] = verd.get("AMB", 0)
    out["scale.inc"] = verd.get("INC", 0)
    out["scale.conclusive"] = verd.get("VER", 0) + verd.get("AMB", 0)
    out["scale.sub.A_structural"] = exp.get("A_structural", 0)
    out["scale.sub.B_wip"] = exp.get("B_wip", 0)
    out["scale.sub.C_lsweep"] = exp.get("C_Lsweep", 0)
    out["scale.sub.D_difficult"] = exp.get("D_difficult", 0)
    # structural subset detail from the normalized per-task table (has WIP/stratum/runtime_compute_s)
    nt = list(rows("scalability/results/normalized_tasks.csv"))
    out["scale.nt.rows"] = len(nt)
    a = [r for r in nt if r["experiment"] == "A_structural"]
    out["scale.structural.n"] = len(a)
    out["scale.structural_inc"] = sum(1 for r in a if r["verdict"] == "INC")
    out["scale.structural_timeouts"] = sum(1 for r in a if r["execution_status"] == "TIMEOUT_WALL_CLOCK")
    wip_conc = {}
    for r in nt:
        if r["experiment"] != "B_wip":
            continue
        w = r.get("WIP", "")
        if not w:
            continue
        if r["verdict"] in ("VER", "AMB"):
            wip_conc[w] = wip_conc.get(w, 0) + 1
    out["scale.wip_conclusive"] = wip_conc
    for lvl in ("1", "2", "3"):
        out[f"scale.wip{lvl}_conclusive"] = wip_conc.get(lvl, 0)

    # ---- horizon experiment A (five-level sweep)
    hA = list(rows("horizon_analysis/sensitivity/horizon_sensitivity_records.csv.gz"))
    out["hA.total"] = len(hA)
    per = {}
    for r in hA:
        d = per.setdefault(r["H_ratio"], {"VER": 0, "AMB": 0, "other": 0})
        if r["verdict"] in ("VER", "AMB"):
            d[r["verdict"]] += 1
        else:
            d["other"] += 1
    out["hA.per_level"] = per
    lvls = sorted(per)
    out["hA.per_level_ver"] = {k: per[k]["VER"] for k in lvls}
    out["hA.per_level_amb"] = {k: per[k]["AMB"] for k in lvls}
    models_verdicts = {}
    for r in hA:
        models_verdicts.setdefault(r["model_id"], set()).add(r["verdict"])
    out["hA.verdict_changes"] = sum(1 for v in models_verdicts.values() if len(v) > 1)

    # ---- horizon experiment B (complete analysis, two-batch union)
    hB = list(rows("horizon_analysis/complete/horizon_complete_records.csv.gz"))
    out["hB.total"] = len(hB)
    vd = {}
    per2 = {}
    for r in hB:
        vd[r["verdict"]] = vd.get(r["verdict"], 0) + 1
        d = per2.setdefault(r["H_ratio"], {"completed": 0, "limited": 0})
        if r["execution_status"] == "TIMEOUT":
            d["limited"] += 1
        else:
            d["completed"] += 1
    out["hB.verdicts"] = vd
    out["hB.completed_amb"] = vd.get("AMB", 0)
    out["hB.limited"] = vd.get("INC", 0)
    out["hB.models"] = len({r["model_id"] for r in hB})
    b1 = sum(1 for _ in rows("horizon_analysis/complete/initial_batch_records.csv.gz"))
    out["hB.batch1_records"] = b1
    out["hB.batch2_records"] = len(hB) - b1
    lv2 = sorted(per2)
    out["hB.per_level_completed"] = {k: per2[k]["completed"] for k in lv2}
    out["hB.per_level_limited"] = {k: per2[k]["limited"] for k in lv2}
    # threshold record (refined v2)
    th = list(rows("horizon_analysis/sensitivity/ambiguity_thresholds.csv.gz"))
    ratios = [float(r["H_amb_ratio"]) for r in th if r.get("H_amb_ratio")]
    out["hB.threshold_n"] = len(th)
    for q, key in ((0.0, "min"), (0.25, "p25"), (0.5, "median"), (0.75, "p75"), (1.0, "max")):
        out[f"hB.threshold_{key}"] = quantile(ratios, q)
    part = {}
    for r in th:
        c = r.get("completion_state_below_threshold", "")
        part[c] = part.get(c, 0) + 1
    out["hB.partition"] = part
    out["hB.partition_normal_only"] = part.get("NORMAL_ONLY", 0)
    out["hB.partition_both_classes"] = part.get("BOTH_CLASSES_DISTINGUISHABLE", 0)

    # ---- PyScrew
    reg = list(rows("industrial_case/model_registry.csv"))
    out["pys.registry_instances"] = len(reg)
    out["pys.models"] = sum(1 for r in reg if r.get("eligibility_status") == "FROZEN")
    vc = list(rows("industrial_case/verification_comparison.csv"))
    out["pys.amb"] = sum(1 for r in vc if r.get("proposed_verdict") == "AMB")
    summ = kv_csv("industrial_case/trace_coverage_summary.csv")
    def num(s):
        try:
            return float(str(s).replace("%", "").replace(",", ""))
        except ValueError:
            return None
    out["pys.eligible_traces"] = int(num(summ.get("R1 eligible", 0)) or 0)
    out["pys.represented"] = int(num(summ.get("R1 represented (exact)", 0)) or 0)
    out["pys.unrepresented"] = int(num(summ.get("R1 not-represented (exact)", 0)) or 0)
    out["pys.rate_pct"] = num(summ.get("exact represented rate"))
    out["pys.gate"] = summ.get("gate result")

    # ---- S5 manufacturing case (Version-B)
    bc = load_json("manufacturing_case/verification_before_complete.json")
    out["s5.places"] = bc["counts"]["places"]
    out["s5.transitions"] = bc["counts"]["transitions"]
    out["s5.arcs"] = bc["counts"]["arcs"]
    out["s5.critical_pairs"] = bc["production_complete_set"]["certificates"]
    stats = bc["production_complete_set"]["stats"]
    out["s5.sync_states"] = stats.get("sync_states")
    out["s5.candidate_words"] = stats.get("candidate_words")
    tina = load_json("manufacturing_case/independent_scg_comparison.json") \
        if (DATA / "manufacturing_case/independent_scg_comparison.json").is_file() else None
    if tina:
        out["s5.classes_before"] = tina["before"]["production_scg"]["classes"]
        out["s5.edges_before"] = tina["before"]["production_scg"]["edges"]
        out["s5.classes_after"] = tina["after"]["production_scg"]["classes"]
        out["s5.edges_after"] = tina["after"]["production_scg"]["edges"]

    # ---- numerical validation
    g5 = sum(1 for _ in rows("numerical_validation/exact_borderline_validation.csv.gz"))
    ctl = sum(1 for _ in rows("numerical_validation/control_validation.csv"))
    agree = 0
    for r in rows("numerical_validation/exact_borderline_validation.csv.gz"):
        if str(r.get("agree")) in ("1", "True", "true"):
            agree += 1
    for r in rows("numerical_validation/control_validation.csv"):
        if str(r.get("agree")) in ("1", "True", "true"):
            agree += 1
    out["num.zero_width_pairs"] = g5
    out["num.control_pairs"] = ctl
    out["num.total_redecisions"] = g5 + ctl
    out["num.agree"] = agree

    return out


def main() -> int:
    quiet = "--quiet" in sys.argv
    print(f"output directory: {OUT_DIR}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    expected = json.loads((ROOT / "reproduce/expected_results.json").read_text())
    got = compute()
    (OUT_DIR / "reproduced_results.json").write_text(json.dumps(got, indent=2, sort_keys=True) + "\n")

    results, fails = [], 0
    for chk in expected["checks"]:
        cid = chk["id"]
        exp = chk["expected"]
        val = got.get(cid, "<missing>")
        ctype = chk.get("type", "int" if isinstance(exp, int) else "float")
        if val == "<missing>":
            status = "MISSING"
            detail = "no recomputed value produced"
        elif isinstance(exp, bool) or isinstance(val, bool) or not isinstance(exp, (int, float)) or not isinstance(val, (int, float)):
            status = "PASS" if val == exp else "FAIL"
            detail = f"expected {exp!r}, recomputed {val!r}"
        elif ctype == "int":
            # Integer statistics must match EXACTLY.
            status = "PASS" if int(val) == int(exp) else "FAIL"
            detail = f"expected exactly {exp}, recomputed {val}"
        else:
            # Float: compare against the value as printed in the manuscript; the
            # tolerance is half a unit of the last published decimal place (the
            # rounding bound), with a 1e-9 relative floor for exact-representable values.
            abs_tol = float(chk.get("abs_tolerance", 0.0))
            tol_eff = max(abs_tol, 1e-9 * abs(exp))
            status = "PASS" if abs(float(val) - float(exp)) <= tol_eff else "FAIL"
            detail = (f"published {chk.get('published_as', exp)}, recomputed {val}, "
                      f"tol +-{tol_eff:g}")
        if status != "PASS":
            fails += 1
        results.append({"id": cid, "type": ctype, "expected": exp,
                        "published_as": chk.get("published_as", str(exp)),
                        "recomputed": val, "status": status, "detail": detail,
                        "paper_location": chk.get("paper_location", "")})
        if not quiet:
            print(f"{status:7s} {cid:38s} {detail}")

    extra = {k: v for k, v in got.items() if k not in {c["id"] for c in expected["checks"]}}
    if not quiet:
        print("\n--- additional recomputed facts (no paper expectation attached) ---")
        for k in sorted(extra):
            print(f"        {k} = {extra[k]}")

    print(f"\n{len(results) - fails}/{len(results)} checks PASS, {fails} FAIL")
    (OUT_DIR / "reproduction_report.json").write_text(
        json.dumps({"checks": results, "n_pass": len(results) - fails, "n_fail": fails,
                    "additional": extra}, indent=2, sort_keys=True) + "\n")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
