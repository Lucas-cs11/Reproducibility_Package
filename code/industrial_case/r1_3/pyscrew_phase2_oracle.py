#!/usr/bin/env python3
"""
R1-3 Phase 2 — Step 4: INDEPENDENT exhaustive ground-truth oracle (43/43)
=========================================================================

An exhaustive, bounded, INDEPENDENT oracle for the (L,H)-bounded task-completion
diagnosability question on each frozen instance. It shares the generic LP
solver library (scipy.optimize.linprog / HiGHS) and the TPN *model* class (the
formal object under test) but reuses NONE of the Proposed pipeline:

  does NOT call / reuse:
    * Proposed verify()                                   (src/verifier.py)
    * candidate-word screening                            (synchronizer)
    * conditioned temporal expansion                      (temporal_expansion)
    * duration-enclosure pruning                          (J_hat screening)
    * confirm_ambiguity() / compute_completion_time_interval()  (lp_solver.py)
    * certificate aggregation
    * B-MSCG-LP enumeration / verdict aggregation         (baselines/*)

The oracle builds its own path-feasibility polytopes from the formal TPN
semantics (Definition S3.6) with a FRESH constraint builder, then performs the
protocol's interval-intersection critical-pair test:

  For every word phi (|phi|<=L) that admits at least one normal-complete and
  one faulty-complete firing sequence within H:
      critical pair iff  T_H^N(sigma_N) ∩ T_H^F(sigma_F) ≠ ∅
      i.e. max(tmin_N, tmin_F) <= min(tmax_N, tmax_F) + OVERLAP_TOL
  Instance verdict:  AMB  iff at least one critical pair exists
                     VER  iff no critical pair exists (exhaustive absence)
                     INC/TIMEOUT iff enumeration/LP cannot complete.

Enumeration: exhaustive bounded first-entry enumeration of complete firing
sequences over the model's transition relation (enabled_set/fire/in_completion)
with |word| <= L and a per-instance sequence cap; every complete sequence's
H-feasibility and completion-time interval [tmin,tmax] is computed with the
oracle's own LP.

The oracle reads NO Proposed verdict files; it writes its own outputs.

Outputs:
  data/pyscrew/r1_3/phase2/independent_oracle_results.csv
  data/pyscrew/r1_3/phase2/oracle_witnesses.jsonl
"""
from __future__ import annotations
import os

import csv
import json
import platform
import resource
import sys
import time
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

import numpy as np

# Only the TPN model class is imported from the framework — the formal object.
# No verifier / synchronizer / expansion / lp_solver / baseline imports.
from src.model.parser import parse_model

L_FROZEN = 4
H_FROZEN = 2.4420
FEAS_TOL = 1.0e-9
OPT_TOL = 1.0e-9
OVERLAP_TOL = 1.0e-4
MAX_SEQS = 100_000       # exhaustive-cap; the 43 acyclic models need ~2
MAX_DEPTH = 40           # safety cap on sequence length (models are acyclic)
SOLVER_UNKNOWN = object()


def _peak_memory_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if platform.system() == "Linux":
        return peak / 1024.0
    return peak / (1024.0 * 1024.0)


# --------------------------------------------------------------------------
# ORACLE PATH-FEASIBILITY POLYTOPE  (fresh, independent constraint builder)
# --------------------------------------------------------------------------
class OraclePolytope:
    """Independent path-feasibility polytope for firing sequence sigma.

    Variables (fresh layout):
        d_i    in [0, inf)        : delay elapsed while in M_{i-1} before firing
        y_{i,u} in [0, inf)       : age of transition u at step i (0-indexed)
    Constraints (formal TPN semantics, Definition S3.6):
        C1  y_{0,u} = 0                         for u in E(M_0)         [init age]
        C2  d_i >= 0                                                     [delay]
        C3  y_{i,t_i} + d_i >= earliest(t_i)                  [earliest firing]
        C4  y_{i,u} + d_i <= latest(u)  for u in E(M_i), finite latest [urgency]
        C5  y_{i+1,u} = y_{i,u} + d_i     for u persistent after t_i  [persist]
        C6  y_{i+1,u} = 0                     for u newly enabled    [new clock]
        C7  sum_i d_i <= H                                           [horizon]
    Completion interval:  t_min = min sum_i d_i ,  t_max = max sum_i d_i
      (both LPs over the SAME polytope; a sequence is H-complete iff feasible).
    """

    def __init__(self, tpn, sigma, H):
        self.tpn = tpn
        self.sigma = tuple(sigma)
        self.H = H
        self.n = len(self.sigma)
        self.vars = []          # list of (kind, idx, trans) with kind in {d,y}
        self._idx = {}

        def add(kind, idx, trans=None):
            key = (kind, idx, trans)
            if key not in self._idx:
                self._idx[key] = len(self.vars)
                self.vars.append(key)
            return self._idx[key]

        self.d = [add("d", i) for i in range(self.n)]
        # y_{i,u}: step i (0..n), transition u
        self.y = {}
        marking = dict(tpn.initial_marking)
        markings = [dict(marking)]
        for i, t_name in enumerate(self.sigma):
            marking = tpn.fire(marking, t_name)
            markings.append(dict(marking))
        for i in range(self.n + 1):
            for u in tpn.enabled_set(markings[i]):
                self.y[(i, u)] = add("y", i, u)
        self.markings = markings

    def _build(self):
        A_ub, b_ub, A_eq, b_eq = [], [], [], []
        n_v = len(self.vars)

        def var(key):
            return self._idx[key]

        # C1: y_{0,u} = 0
        for u in self.tpn.enabled_set(self.markings[0]):
            if (0, u) in self.y:
                row = np.zeros(n_v); row[self.y[(0, u)]] = 1.0
                A_eq.append(row); b_eq.append(0.0)
        for i in range(self.n):
            t_name = self.sigma[i]
            t_obj = self.tpn.transitions[t_name]
            m_i = self.markings[i]
            enabled = self.tpn.enabled_set(m_i)
            d_i = self.d[i]
            # C3: y_{i,t_i} + d_i >= earliest  => -y - d <= -earliest
            if (i, t_name) in self.y:
                row = np.zeros(n_v)
                row[self.y[(i, t_name)]] = -1.0
                row[d_i] = -1.0
                A_ub.append(row); b_ub.append(-float(t_obj.interval.earliest))
            # C4: urgency over all enabled with finite latest
            for u in enabled:
                tu = self.tpn.transitions[u]
                if tu.interval.is_infinite():
                    continue
                row = np.zeros(n_v)
                row[self.y[(i, u)]] = 1.0
                row[d_i] = 1.0
                A_ub.append(row); b_ub.append(float(tu.interval.latest))
            # C5/C6: clocks after firing t_i
            E_p = self.tpn.persistent_enabled(m_i, t_name)
            E_n = self.tpn.newly_enabled(m_i, t_name)
            for u in E_p:
                if (i, u) in self.y and (i + 1, u) in self.y:
                    row = np.zeros(n_v)
                    row[self.y[(i + 1, u)]] = 1.0
                    row[self.y[(i, u)]] = -1.0
                    row[d_i] = -1.0
                    A_eq.append(row); b_eq.append(0.0)
            for u in E_n:
                if (i + 1, u) in self.y:
                    row = np.zeros(n_v)
                    row[self.y[(i + 1, u)]] = 1.0
                    A_eq.append(row); b_eq.append(0.0)
        # C7: sum d_i <= H
        if self.n:
            row = np.zeros(n_v)
            for i in range(self.n):
                row[self.d[i]] = 1.0
            A_ub.append(row); b_ub.append(float(self.H))
        bounds = [(0.0, None)] * n_v
        return (np.array(A_ub) if A_ub else None,
                np.array(b_ub) if b_ub else None,
                np.array(A_eq) if A_eq else None,
                np.array(b_eq) if b_eq else None,
                bounds)

    def _solve(self, maximize):
        from scipy.optimize import linprog
        A_ub, b_ub, A_eq, b_eq, bounds = self._build()
        c = np.zeros(len(self.vars))
        for i in range(self.n):
            c[self.d[i]] = 1.0 if not maximize else -1.0
        res = linprog(
            c, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bounds,
            method="highs",
            options={"presolve": True, "disp": False,
                     "primal_feasibility_tolerance": FEAS_TOL,
                     "dual_feasibility_tolerance": FEAS_TOL,
                     "ipm_optimality_tolerance": OPT_TOL},
        )
        if res.status == 0:      # optimal
            val = res.fun if not maximize else -res.fun
            return val, res.x
        if res.status == 2:      # infeasible
            return None, None
        return SOLVER_UNKNOWN, None

    def completion_interval(self):
        """Return (t_min, t_max) as Fractions, or None if H-infeasible."""
        if self.n == 0:
            return (Fraction(0), Fraction(0))
        tmin, x = self._solve(maximize=False)
        if tmin is None:
            return None                      # infeasible -> not H-complete
        if tmin is SOLVER_UNKNOWN:
            return SOLVER_UNKNOWN
        tmax, x = self._solve(maximize=True)
        if tmax is SOLVER_UNKNOWN:
            return SOLVER_UNKNOWN
        if tmax is None:
            tmax = float(self.H)             # infeasible max -> horizon bound
        t_min = Fraction(tmin).limit_denominator(10 ** 9)
        t_max = Fraction(tmax).limit_denominator(10 ** 9)
        return (t_min, t_max)


# --------------------------------------------------------------------------
# ORACLE ENUMERATION  (exhaustive bounded first-entry complete sequences)
# --------------------------------------------------------------------------
def enumerate_complete_sequences(tpn, L):
    """Enumerate all first-entry complete firing sequences with |word|<=L.

    Returns (sequences, truncated). Each sequence is a dict with keys
    sigma, word, has_fault, len.
    """
    seqs = []
    truncated = False
    stack = [([], dict(tpn.initial_marking), (), False)]
    while stack:
        sigma, marking, word, has_fault = stack.pop()
        if len(seqs) >= MAX_SEQS:
            truncated = True
            break
        if tpn.in_completion(marking):
            seqs.append({"sigma": tuple(sigma), "word": tuple(word),
                         "has_fault": has_fault, "len": len(sigma)})
            continue
        if len(sigma) >= MAX_DEPTH:
            truncated = True
            continue
        for t_name in tpn.enabled_set(marking):
            t_obj = tpn.transitions[t_name]
            new_word = word
            if t_obj.is_observable:
                if len(word) >= L:
                    continue          # word would exceed L: out of bounded lang
                new_word = word + (t_obj.label,)
            new_sigma = sigma + [t_name]
            new_fault = has_fault or t_obj.is_fault
            stack.append((new_sigma, tpn.fire(marking, t_name), new_word,
                          new_fault))
    return seqs, truncated


def intervals_for_sequences(tpn, seqs, H):
    """Compute (interval, status) for each complete sequence independently."""
    results = []
    for s in seqs:
        polytope = OraclePolytope(tpn, s["sigma"], H)
        iv = polytope.completion_interval()
        if iv is None:
            status = "NOT_H_COMPLETE"     # completion beyond horizon
        elif iv is SOLVER_UNKNOWN:
            status = "SOLVER_UNKNOWN"
        else:
            status = "H_COMPLETE"
        results.append({**s, "interval": iv, "status": status})
    return results


def main() -> int:
    OUT2.mkdir(parents=True, exist_ok=True)
    models = sorted(MODELS.glob("*.yaml"))
    if len(models) != 43:
        print(f"FATAL: expected 43 models, found {len(models)}")
        return 2

    rows = []
    witnesses = []
    for m in models:
        tpn, L, H = parse_model(str(m))
        model_id = m.read_text(encoding="utf-8").splitlines()[0]
        model_id = model_id.split(":", 1)[1].strip()
        cls, loc = model_id.replace("pyscrew_", "").rsplit("__", 1)
        assert abs(H - H_FROZEN) < 1e-9 and L == L_FROZEN

        t0 = time.perf_counter()
        seqs, truncated = enumerate_complete_sequences(tpn, L_FROZEN)
        analyzed = intervals_for_sequences(tpn, seqs, H_FROZEN)
        n_hcomplete = sum(1 for r in analyzed if r["status"] == "H_COMPLETE")
        n_unknown = sum(1 for r in analyzed if r["status"] == "SOLVER_UNKNOWN")

        # group H-complete sequences by word, then by fault status
        by_word = {}
        for r in analyzed:
            if r["status"] != "H_COMPLETE":
                continue
            by_word.setdefault(r["word"], {"N": [], "F": []})
            key = "F" if r["has_fault"] else "N"
            by_word[r["word"]][key].append(r)

        # critical-pair test: interval intersection
        amb_words = []
        ver_words_all = 0
        for word, groups in by_word.items():
            ver_words_all += 1
            if groups["N"] and groups["F"]:
                for rN in groups["N"]:
                    for rF in groups["F"]:
                        (tminN, tmaxN) = rN["interval"]
                        (tminF, tmaxF) = rF["interval"]
                        lo = max(tminN, tminF)
                        hi = min(tmaxN, tmaxF)
                        if hi >= lo - Fraction(OVERLAP_TOL):
                            amb_words.append({
                                "word": list(word),
                                "sigma_N": list(rN["sigma"]),
                                "sigma_F": list(rF["sigma"]),
                                "T_N": (str(tminN), str(tmaxN)),
                                "T_F": (str(tminF), str(tmaxF)),
                                "J": (str(max(tminN, tminF)),
                                      str(min(tmaxN, tmaxF))),
                                "T_N_float": (float(tminN), float(tmaxN)),
                                "T_F_float": (float(tminF), float(tmaxF)),
                            })

        if n_unknown > 0:
            verdict = "INC"
            inconclusive = "SOLVER_UNKNOWN"
        elif truncated:
            verdict = "TIMEOUT"
            inconclusive = "ENUMERATION_TRUNCATED"
        elif amb_words:
            verdict = "AMB"
            inconclusive = ""
        else:
            verdict = "VER"
            inconclusive = ""

        rows.append({
            "instance_id": model_id, "class": cls, "location": loc,
            "verdict": verdict, "inconclusive_reason": inconclusive,
            "n_sequences_enumerated": len(seqs),
            "n_complete": len(analyzed),
            "n_H_complete": n_hcomplete,
            "n_solver_unknown": n_unknown,
            "enumeration_truncated": truncated,
            "n_words_with_complete": ver_words_all,
            "n_amb_words": len(amb_words),
            "amb_words": ";".join(str(w["word"]) for w in amb_words),
            "runtime_s": round(time.perf_counter() - t0, 6),
            "peak_rss_mb": round(_peak_memory_mb(), 3),
        })
        for w in amb_words:
            witnesses.append({"instance_id": model_id, **w})
        print(f"  {model_id:48s} oracle={verdict:3s} seqs={len(seqs):4d} "
              f"H-complete={n_hcomplete:3d} amb_words={len(amb_words)}")

    rows.sort(key=lambda r: r["instance_id"])
    fields = ["instance_id", "class", "location", "verdict",
              "inconclusive_reason", "n_sequences_enumerated", "n_complete",
              "n_H_complete", "n_solver_unknown", "enumeration_truncated",
              "n_words_with_complete", "n_amb_words", "amb_words",
              "runtime_s", "peak_rss_mb"]
    with open(OUT2 / "independent_oracle_results.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    with open(OUT2 / "oracle_witnesses.jsonl", "w", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(w, ensure_ascii=False) for w in witnesses)
                 + "\n")

    from collections import Counter
    print("\nORACLE verdicts:", dict(Counter(r["verdict"] for r in rows)))
    print(f"oracle witnesses (critical pairs): {len(witnesses)}")
    print("P2 oracle: DONE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
