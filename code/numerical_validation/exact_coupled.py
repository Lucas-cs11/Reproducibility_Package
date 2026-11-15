#!/usr/bin/env python3
"""
Shared exact-rational coupled-polytope construction and exact two-phase
simplex (Bland's rule, Fraction arithmetic only).

Refactored verbatim from the original E8 exact-rational validator of the
internal campaign (that internal artifact is not part of this reviewer package;
the exact-rational decisions it produced are delivered under
`experiments/numerical_validation/`). The delivered exact-rational entry point
(`code/numerical_validation/run_exact_validation.py`) imports these helpers, so
the delivered exact decision uses the same construction.

Exact coupled polytope (Definition S3.6 + common completion duration):

  x_{1,u} = 0                     (initial clock ages)
  d_i >= 0                        (non-negative delays)
  x_{i,t_i} + d_i >= earliest(t_i) (earliest firing)
  x_{i,u} + d_i <= latest(u)      (urgency, finite latest only)
  x_{i+1,u} = x_{i,u} + d_i       (persistent clock)
  x_{i+1,u} = 0                   (new clock)
  sum(d_i) <= H                   (horizon)
  sum(d_i^N) == sum(d_j^F)        (common completion duration)

`exact_lp_feasible` returns True iff the system is feasible, decided purely
with Fractions (no floating-point LP participates in the decision).
"""
from __future__ import annotations

from fractions import Fraction
from typing import List, Optional, Tuple


def build_exact_coupled(tpn, sigma_N, sigma_F, H):
    """Build exact Fraction constraints for the coupled polytope.

    Returns (A_ub, b_ub, A_eq, b_eq, n_total) with Fraction entries,
    mirroring the semantic construction in src/exact_confirmation/lp_solver.py.
    """
    H_frac = Fraction(H)

    def path_constraints(sigma):
        """Return (var_names, A_ub, b_ub, A_eq, b_eq) for one path."""
        n = len(sigma)
        var_names = []
        var_idx = {}

        def add_var(name):
            if name not in var_idx:
                var_idx[name] = len(var_names)
                var_names.append(name)
            return var_idx[name]

        for i in range(n):
            add_var(f"d_{i}")

        markings = []
        E_p_list = []
        E_n_list = []
        marking = dict(tpn.initial_marking)
        markings.append(dict(marking))
        for t_name in sigma:
            E_p = tpn.persistent_enabled(marking, t_name)
            E_n = tpn.newly_enabled(marking, t_name)
            E_p_list.append(E_p)
            E_n_list.append(E_n)
            marking = tpn.fire(marking, t_name)
            markings.append(dict(marking))

        for i in range(n + 1):
            for u in tpn.enabled_set(markings[i]):
                add_var(f"x_{i}_{u}")

        n_vars = len(var_names)
        ub_rows = []  # (coeffs dict, rhs Fraction)
        eq_rows = []

        enabled_0 = tpn.enabled_set(markings[0])
        for u in enabled_0:
            vname = f"x_0_{u}"
            if vname in var_idx:
                eq_rows.append(({vname: Fraction(1)}, Fraction(0)))

        for i in range(n):
            t_name = sigma[i]
            t_obj = tpn.transitions[t_name]
            m_i = markings[i]
            enabled_i = tpn.enabled_set(m_i)
            d_var = f"d_{i}"

            x_var = f"x_{i}_{t_name}"
            if x_var in var_idx:
                # x + d >= earliest  ->  -x - d <= -earliest
                ub_rows.append(
                    ({x_var: Fraction(-1), d_var: Fraction(-1)},
                     Fraction(-t_obj.interval.earliest))
                )

            for u in enabled_i:
                t_u = tpn.transitions[u]
                if not t_u.interval.is_infinite():
                    x_u_var = f"x_{i}_{u}"
                    if x_u_var in var_idx:
                        ub_rows.append(
                            ({x_u_var: Fraction(1), d_var: Fraction(1)},
                             Fraction(t_u.interval.latest))
                        )

            for u in E_p_list[i]:
                x_next = f"x_{i+1}_{u}"
                x_curr = f"x_{i}_{u}"
                if x_next in var_idx and x_curr in var_idx:
                    eq_rows.append(
                        ({x_next: Fraction(1), x_curr: Fraction(-1),
                          d_var: Fraction(-1)}, Fraction(0))
                    )

            for u in E_n_list[i]:
                x_next = f"x_{i+1}_{u}"
                if x_next in var_idx:
                    eq_rows.append(({x_next: Fraction(1)}, Fraction(0)))

        ub_rows.append(({f"d_{i}": Fraction(1) for i in range(n)}, H_frac))

        def to_mat(rows):
            A = [[Fraction(0)] * n_vars for _ in range(len(rows))]
            b = [Fraction(0)] * len(rows)
            for r, (coeffs, rhs) in enumerate(rows):
                for vname, coeff in coeffs.items():
                    A[r][var_idx[vname]] = coeff
                b[r] = rhs
            return A, b

        A_ub, b_ub = to_mat(ub_rows)
        A_eq, b_eq = to_mat(eq_rows)
        return var_names, A_ub, b_ub, A_eq, b_eq

    var_N, A_ub_N, b_ub_N, A_eq_N, b_eq_N = path_constraints(sigma_N)
    var_F, A_ub_F, b_ub_F, A_eq_F, b_eq_F = path_constraints(sigma_F)

    n_N = len(var_N)
    n_F = len(var_F)
    n_total = n_N + n_F

    def embed(A, b, offset):
        """Place a path's constraint rows into global columns [offset, offset+n).
        N-path columns are [0, n_N); F-path columns are [n_N, n_total)."""
        n_cols = len(A[0]) if A else 0
        A_new = [[Fraction(0)] * n_total for _ in range(len(A))]
        for r in range(len(A)):
            A_new[r][offset:offset + n_cols] = A[r]
        return A_new, b

    A_ub_N_e, b_ub_N = embed(A_ub_N, b_ub_N, 0)
    A_ub_F_e, b_ub_F = embed(A_ub_F, b_ub_F, n_N)
    A_eq_N_e, b_eq_N = embed(A_eq_N, b_eq_N, 0)
    A_eq_F_e, b_eq_F = embed(A_eq_F, b_eq_F, n_N)

    A_ub = A_ub_N_e + A_ub_F_e
    b_ub = b_ub_N + b_ub_F

    # Common-duration equality: sum(d_i^N) - sum(d_j^F) == 0
    dur_row = [Fraction(0)] * n_total
    for i in range(len(sigma_N)):
        dur_row[i] = Fraction(1)
    for j in range(len(sigma_F)):
        dur_row[n_N + j] = Fraction(-1)
    A_eq = A_eq_N_e + A_eq_F_e + [dur_row]
    b_eq = b_eq_N + b_eq_F + [Fraction(0)]

    return A_ub, b_ub, A_eq, b_eq, n_total


def _pivot(tableau, cost_row, basis, r, c):
    """Pivot on row r, column c; returns nothing (mutates in place)."""
    row = tableau[r]
    piv = row[c]
    for j in range(len(row)):
        row[j] /= piv
    cf = cost_row[c]
    if cf != 0:
        for j in range(len(cost_row)):
            cost_row[j] -= cf * row[j]
    for i in range(len(tableau)):
        if i != r:
            a = tableau[i][c]
            if a != 0:
                for j in range(len(tableau[i])):
                    tableau[i][j] -= a * row[j]
    basis[r] = c


def exact_lp_feasible(A_ub, b_ub, A_eq, b_eq, n_vars) -> bool:
    """Decide feasibility of {A_ub x <= b_ub, A_eq x == b_eq, x >= 0}
    with exact rational arithmetic.  Returns True iff feasible."""
    m_ub = len(b_ub)
    m_eq = len(b_eq)
    n_rows = m_ub + m_eq
    # columns: original | slack (m_ub) | artificial (n_rows); rhs at end
    n_cols = n_vars + m_ub + n_rows
    last = n_cols

    tableau = [[Fraction(0)] * (n_cols + 1) for _ in range(n_rows)]
    basis = [0] * n_rows

    for r in range(m_ub):
        basis[r] = n_vars + m_ub + r  # artificial
        sign = Fraction(1) if b_ub[r] >= 0 else Fraction(-1)
        for j in range(n_vars):
            tableau[r][j] = sign * A_ub[r][j]
        tableau[r][n_vars + r] = sign  # slack
        tableau[r][n_vars + m_ub + r] = sign  # artificial
        tableau[r][last] = sign * b_ub[r]

    for r in range(m_eq):
        row = m_ub + r
        basis[row] = n_vars + m_ub + row  # artificial
        sign = Fraction(1) if b_eq[r] >= 0 else Fraction(-1)
        for j in range(n_vars):
            tableau[row][j] = sign * A_eq[r][j]
        tableau[row][n_vars + m_ub + row] = sign
        tableau[row][last] = sign * b_eq[r]

    # Phase I objective: minimize sum of artificial variables.
    cost_row = [Fraction(0)] * (n_cols + 1)
    for r in range(n_rows):
        cost_row[n_vars + m_ub + r] = Fraction(1)

    # Bring reduced costs of basis columns to zero.
    for r in range(n_rows):
        bcol = basis[r]
        cf = cost_row[bcol]
        if cf != 0:
            for j in range(n_cols + 1):
                cost_row[j] -= cf * tableau[r][j]

    max_iter = 2 * (n_rows + 2) * n_cols + 1000
    iters = 0
    while iters < max_iter:
        iters += 1
        enter = -1
        for j in range(n_cols):
            if cost_row[j] < 0:
                enter = j
                break
        if enter == -1:
            break
        leave = -1
        best_ratio = None
        for i in range(n_rows):
            a = tableau[i][enter]
            if a > 0:
                ratio = tableau[i][last] / a
                if best_ratio is None or ratio < best_ratio or (
                        ratio == best_ratio and basis[i] < basis[leave]):
                    best_ratio = ratio
                    leave = i
        if leave == -1:
            # Unbounded Phase-I objective (objective is bounded below by 0
            # for nonnegative artificials, so this indicates a degenerate
            # empty problem rather than a valid system).
            return False
        _pivot(tableau, cost_row, basis, leave, enter)

    # Optimal Phase-I value.
    obj = -cost_row[last]
    if obj < 0:
        obj = Fraction(0)
    return obj == 0


def exact_phase1_residual(A_ub, b_ub, A_eq, b_eq, n_vars) -> Optional[Fraction]:
    """Return the exact Phase-I optimal objective (the minimal infeasibility
    residual) as a Fraction, or None if the simplex fails.  Residual 0 means
    feasible; positive residual is the exact separation gap."""
    m_ub = len(b_ub)
    m_eq = len(b_eq)
    n_rows = m_ub + m_eq
    n_cols = n_vars + m_ub + n_rows
    last = n_cols

    tableau = [[Fraction(0)] * (n_cols + 1) for _ in range(n_rows)]
    basis = [0] * n_rows

    for r in range(m_ub):
        basis[r] = n_vars + m_ub + r
        sign = Fraction(1) if b_ub[r] >= 0 else Fraction(-1)
        for j in range(n_vars):
            tableau[r][j] = sign * A_ub[r][j]
        tableau[r][n_vars + r] = sign
        tableau[r][n_vars + m_ub + r] = sign
        tableau[r][last] = sign * b_ub[r]

    for r in range(m_eq):
        row = m_ub + r
        basis[row] = n_vars + m_ub + row
        sign = Fraction(1) if b_eq[r] >= 0 else Fraction(-1)
        for j in range(n_vars):
            tableau[row][j] = sign * A_eq[r][j]
        tableau[row][n_vars + m_ub + row] = sign
        tableau[row][last] = sign * b_eq[r]

    cost_row = [Fraction(0)] * (n_cols + 1)
    for r in range(n_rows):
        cost_row[n_vars + m_ub + r] = Fraction(1)
    for r in range(n_rows):
        bcol = basis[r]
        cf = cost_row[bcol]
        if cf != 0:
            for j in range(n_cols + 1):
                cost_row[j] -= cf * tableau[r][j]

    max_iter = 2 * (n_rows + 2) * n_cols + 1000
    iters = 0
    while iters < max_iter:
        iters += 1
        enter = -1
        for j in range(n_cols):
            if cost_row[j] < 0:
                enter = j
                break
        if enter == -1:
            break
        leave = -1
        best_ratio = None
        for i in range(n_rows):
            a = tableau[i][enter]
            if a > 0:
                ratio = tableau[i][last] / a
                if best_ratio is None or ratio < best_ratio or (
                        ratio == best_ratio and basis[i] < basis[leave]):
                    best_ratio = ratio
                    leave = i
        if leave == -1:
            return None
        _pivot(tableau, cost_row, basis, leave, enter)

    obj = -cost_row[last]
    if obj < 0:
        obj = Fraction(0)
    return obj
