#!/usr/bin/env python3
"""Recompute sensitivity and coverage checks from their stored result tables."""
import ast,csv,gzip,hashlib,json,statistics,sys
sys.dont_write_bytecode = True
from collections import Counter
from fractions import Fraction
from pathlib import Path
csv.field_size_limit(sys.maxsize)
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT.parent/'reproduction_output'/'sensitivity'
OUT.mkdir(parents=True,exist_ok=True)

def rows(name):
    with (ROOT/'experiments/adjustment_sensitivity'/name).open() as f:
        yield from csv.DictReader(f)
checks=[]
def check(name,got,expected):
    checks.append({'check':name,'recomputed':got,'expected':expected,'pass':got==expected})
for cohort,file,field,expected in [
 ('first','domain_first_set_results.csv','analysis_status',{'wide':37,'moderate':9,'narrow':9}),
 ('independent','domain_independent_set_results.csv','repair_status',{'wide':40,'wide-no-fast':40,'moderate':8,'narrow':8,'wide-no-delayed':8})]:
    data=list(rows(file)); counts=Counter()
    for r in data:
        if r[field]=='SUCCESS': counts[r['domain_policy']]+=1
    for policy,n in expected.items(): check(f'{cohort}.{policy}.success',counts[policy],n)
    check(f'{cohort}.records',len(data),120 if cohort=='first' else 200)
summary=json.loads((ROOT/'experiments/adjustment_sensitivity/candidate_density_and_objective_summary.json').read_text())
for density,lp in [('base',57),('coarse',32),('fine',97)]:
    check(f'density.{density}.success',summary['R3-5A'][density]['success'],50)
    check(f'density.{density}.median_lp',summary['R3-5A'][density]['counters_median']['verification_lp_calls'],lp)
for objective in ('O0','O1','O2','O3'):
    check(f'objective.{objective}.success',summary['R3-5B'][objective]['success'],50)
check('objective.O2.modified_set_changed',round((1-summary['R3-5B']['O2']['modified_set_agreement'])*50),31)
# Objective-ordering effects: independently recompute the per-instance
# aggregate-change-cost C_I and modified-transition count m_I from the RAW audit
# chain stored in candidate_density_and_objective_results.csv, instead of
# trusting the frozen summary's agreement field.  Algorithm repair() records the
# final repair objective in the terminal audit record 'final' as objective_before;
# the base objective tuple is (|K|, W, C_I, m_I) and O2 is the projection
# (|K|, C_I, W, m_I).  Every C_I / m_I below is re-derived from the adopted
# 'changes' chain (final interval minus original interval), not read from the
# summary.
_RAW=ROOT/'experiments/adjustment_sensitivity/candidate_density_and_objective_results.csv'
check('r35b.raw_source_sha256',hashlib.sha256(_RAW.read_bytes()).hexdigest(),
      'd31c826da60b5075be2e0096a1f26f2a6e261c4af9a0e39559b01653c9256bd4')
def _iv(s):
    a,b=s.strip().strip('[]').split(','); return (Fraction(a.strip()),Fraction(b.strip()))
def _recon(r):
    orig={}; final={}
    for e in ast.literal_eval(r['task_audit'])['entries']:
        if e.get('disposition')!='adopted': continue
        for name,o,n in (e.get('changes') or []):
            if name not in orig: orig[name]=_iv(o)
            final[name]=_iv(n)
    cost=sum((abs(final[n][0]-orig[n][0])+abs(final[n][1]-orig[n][1]) for n in final),Fraction(0))
    return final,cost,len(final)
_all_sensitivity_rows=list(rows('candidate_density_and_objective_results.csv'))
_raw=[r for r in _all_sensitivity_rows
      if r['candidate_density']=='base' and r['objective_variant'] in ('O0','O2')]
_o0={}; _o2={}
for _r in _raw:
    _d=_o0 if _r['objective_variant']=='O0' else _o2
    _prev=_d.get(_r['model_id'])
    if _prev is None or (_prev['execution_status']!='COMPLETED' and _r['execution_status']=='COMPLETED'):
        _d[_r['model_id']]=_r
_ok=lambda r:r['execution_status']=='COMPLETED' and r['repair_status']=='SUCCESS'
_mk=lambda r:tuple(sorted(ast.literal_eval(r['modified_transitions']))) if r['modified_transitions'] else ()
_cohort=[m for m in _o0 if m in _o2 and _ok(_o0[m]) and _ok(_o2[m])]
_rr0={m:_recon(_o0[m]) for m in _cohort}
_rr2={m:_recon(_o2[m]) for m in _cohort}
check('r35b.cohort_n',len(_cohort),50)
# Two DISTINCT conditions, never conflated:
#   modified_transition_set_changed      -> 31 of 50
#   full_interval_assignment_changed     -> 47 of 50
# An equal modified-transition set does NOT imply an equal full assignment.
# Expected constants below are reference values transcribed from the manuscript /
# independent audit; every 'got' side is recomputed from the frozen raw table
# (SHA-256 pinned above) through the adopted-change-chain reconstruction, and is
# cross-validated against the independent field-based path and the delivered
# per-pair table, so no single computation route can silently define the answer.
_changed=[m for m in _cohort if _mk(_o0[m])!=_mk(_o2[m])]
_assignment_changed=[m for m in _cohort if _rr0[m][0]!=_rr2[m][0]]
# Cross-validation of the two independent computation routes: the modified-set
# condition computed from the recorded modified_transitions field (_mk) must
# agree with the chain-reconstructed assignment keys (_recon) for every pair.
check('r35b.routes_agree_modified_set',
      all((_mk(_o0[m])!=_mk(_o2[m]))==(set(_rr0[m][0])!=set(_rr2[m][0])) for m in _cohort),True)
check('r35b.modified_transition_set_changed',len(_changed),31)
check('r35b.full_interval_assignment_changed',len(_assignment_changed),47)
check('r35b.median_delta_mI_set_changed31',
      statistics.median([_rr2[m][2]-_rr0[m][2] for m in _changed]),-1)
check('r35b.median_delta_CI_all50',
      str(statistics.median([_rr2[m][1]-_rr0[m][1] for m in _cohort])),'9/16')
_dci_ch=[_rr2[m][1]-_rr0[m][1] for m in _changed]
check('r35b.median_delta_CI_set_changed31',str(statistics.median(_dci_ch)),'9/8')
check('r35b.strictly_lower_CI_set_changed31',sum(1 for d in _dci_ch if d<0),7)
check('r35b.all_set_changed_fewer_modified_transitions',
      all((_rr2[m][2]-_rr0[m][2])<0 for m in _changed),True)
# The delivered per-pair table must match this independent recomputation exactly.
# The delivered table itself is regenerated from the frozen raw table by
# reproduce/recompute_objective_ordering.py (an independent implementation of
# the same extraction, verified by its --check mode); agreement across all
# three artifacts (raw table -> delivered CSV -> this script) is required.
_delivered=list(csv.DictReader((ROOT/'experiments/adjustment_sensitivity/r35b_objective_cost_evidence.csv').open()))
check('r35b.delivered_table_rows',len(_delivered),50)
check('r35b.delivered_table_matches_recomputation',
      all(d['model_id']==m
          and int(d['modified_transition_set_changed'])==(m in _changed)
          and int(d['full_interval_assignment_changed'])==(m in _assignment_changed)
          and d['delta_C_I']==str(_rr2[m][1]-_rr0[m][1])
          and int(d['delta_m_I'])==_rr2[m][2]-_rr0[m][2]
          for d,m in zip(_delivered,sorted(_cohort))),True)
# The delivered CSV must also agree with the field-based route, not only with
# the chain-reconstruction route.
check('r35b.delivered_table_agrees_with_field_route',
      all(int(d['modified_transition_set_changed'])==(_mk(_o0[m])!=_mk(_o2[m]))
          for d,m in zip(_delivered,sorted(_cohort))),True)
# Third route for the median/strictly-lower statistics: recompute them from the
# delivered CSV's own per-row delta column and require agreement with the
# chain-recomputed values, so the '9/8' / 7 expectations rest on the data.
_dci_delivered=[Fraction(d['delta_C_I']) for d in _delivered
                if int(d['modified_transition_set_changed'])]
check('r35b.delivered_table_median_agrees',
      str(statistics.median(_dci_delivered)),str(statistics.median(_dci_ch)))
check('r35b.delivered_table_strictly_lower_agrees',
      sum(1 for d in _dci_delivered if d<0),sum(1 for d in _dci_ch if d<0))
_ev=json.loads((ROOT/'experiments/adjustment_sensitivity/r35b_objective_cost_evidence.json').read_text())
_rec=_ev['recomputation']
check('r35b.evidence_json_matches_recomputation',
      [_rec['modified_transition_set_changed'],_rec['median_delta_C_I_set_changed31'],
       _rec['median_delta_C_I_all50'],_rec['n_set_changed31_strictly_lower_C_I'],
       _rec['all_set_changed_fewer_modified_transitions']],
      [len(_changed),str(statistics.median(_dci_ch)),
       str(statistics.median([_rr2[m][1]-_rr0[m][1] for m in _cohort])),
       sum(1 for d in _dci_ch if d<0),True])
# The withdrawn objective_cost_effects value (-4.0, all-strictly-lower) is NOT
# supported by these raw records: 7/31 are strictly lower and the raw median is
# +9/8.  These checks are guards: they verify the withdrawn value is marked
# withdrawn and is never returned as a valid statistic.
check('r35b.withdrawn_median_delta_CI_not_supported',statistics.median(_dci_ch)==-4,False)
_oice=json.loads((ROOT/'experiments/adjustment_sensitivity/objective_cost_effects.json').read_text())
check('r35b.cost_effects_status_withdrawn',_oice.get('status'),'withdrawn_unsupported')
check('r35b.cost_effects_no_active_median_delta_CI','median_delta_CI' in _oice,False)
check('r35b.cost_effects_current_values',
      [_oice['current_statistics']['modified_transition_set_changed'],
       _oice['current_statistics']['full_interval_assignment_changed'],
       _oice['current_statistics']['median_delta_C_I_set_changed31']],
      [31,47,'9/8'])
# Verify summary semantics against independent per-instance final-interval chains.
# An identical modified-transition SET does not imply identical interval endpoints.
# The summary's exact_assignment_agreement is over mutually successful models,
# not every attempted/timeout row; completed retry rows take precedence.
def _select_variant(density, variant):
    chosen={}
    for row in _all_sensitivity_rows:
        if row['candidate_density']!=density or row['objective_variant']!=variant:
            continue
        previous=chosen.get(row['model_id'])
        if previous is None or (previous['execution_status']!='COMPLETED' and
                                row['execution_status']=='COMPLETED'):
            chosen[row['model_id']]=row
    return chosen

def _compare_variant(density, variant):
    other=_select_variant(density, variant)
    pairs=[(m,_o0[m],other[m]) for m in _o0 if m in other and
           _ok(_o0[m]) and _ok(other[m])]
    # Reconstruct exact rational interval endpoints, independently of summary.
    same_set=0; same_assignments=0
    for _,a,b in pairs:
        am=_recon(a)[0]; bm=_recon(b)[0]
        same_set+=set(am)==set(bm)
        same_assignments+=am==bm
    return [len(pairs),same_set,same_assignments]

_density_comparisons={k:_compare_variant(k,'O0') for k in ('coarse','fine')}
_objective_comparisons={k:_compare_variant('base',k) for k in ('O1','O2','O3')}
check('r35b.summary_density_exact_assignments_from_raw',
      [(k,_density_comparisons[k][0],
        round(summary['R3-5A'][k]['exact_assignment_agreement']*_density_comparisons[k][0]))
       for k in ('coarse','fine')],
      [(k,v[0],v[2]) for k,v in _density_comparisons.items()])
check('r35b.summary_objective_exact_assignments_from_raw',
      [(k,_objective_comparisons[k][0],
        round(summary['R3-5B'][k]['exact_assignment_agreement']*_objective_comparisons[k][0]))
       for k in ('O1','O2','O3')],
      [(k,v[0],v[2]) for k,v in _objective_comparisons.items()])
check('r35b.summary_modified_sets_from_raw',
      [(section,k,round(summary[section][k]['modified_set_agreement']*v[0]))
       for section, comps in [('R3-5A',_density_comparisons),
                              ('R3-5B',_objective_comparisons)]
       for k,v in comps.items()],
      [(section,k,v[1]) for section, comps in [('R3-5A',_density_comparisons),
                                               ('R3-5B',_objective_comparisons)]
       for k,v in comps.items()])
# Optional README quotations must be compatible with recomputed statistics;
# missing optional quotations are not treated as failures.
import re as _re
_allowed_counts={str(len(_changed)),str(len(_assignment_changed))}
_docs=[(ROOT/'README.md').read_text(),
       (ROOT/'experiments/adjustment_sensitivity/README.md').read_text()]
check('r35b.readme_optional_fractions_consistent',
      all(set(_re.findall(r"(\d+)\s*/\s*50\b",doc))<=_allowed_counts
          for doc in _docs),True)
# Candidate-pair funnel and history coverage.
with (ROOT/'experiments/numerical_validation/candidate_pair_funnel.csv').open() as f:
    funnel=list(csv.DictReader(f))
for field,expected in [('terminal_cartesian_pairs',376257),('enclosure_rejected_pairs',32),
    ('enclosure_overlap_lp_entries',376225),('lp_infeasible_pairs',48528),('lp_feasible_pairs',327697),('lp_solver_unknown_pairs',0)]:
    check(f'funnel.{field}',sum(int(r[field]) for r in funnel),expected)
with (ROOT/'experiments/numerical_validation/history_coverage.csv').open() as f:
    history=list(csv.DictReader(f))
operating=[r for r in history if r['is_operating_point']=='1']
check('history.operating_models',len({r['model_id'] for r in operating}),14)
check('history.reference_histories',sum(int(r['N_ref']) for r in operating),54)
check('history.retained_histories',sum(int(r['N_ret']) for r in operating),54)
check('history.invariants',sum(r['invariant_holds']=='True' for r in history),len(history))

# Full-population LP risk scan and numerical borderline coverage.
with (ROOT/'experiments/numerical_validation/full_population_lp_risk_summary.csv').open() as f:
    risk=list(csv.DictReader(f))
for field,expected in [('lp_entries',923686),('lp_feasible',845646),('lp_infeasible',78040),('lp_unknown',0)]:
    check(f'risk.{field}',sum(int(r[field]) for r in risk),expected)
with gzip.open(ROOT/'experiments/numerical_validation/borderline_pairs.csv.gz','rt') as f:
    borderline=list(csv.DictReader(f))
check('borderline.zero_width_pairs',sum(float(r['overlap_width'])==0 for r in borderline),17268)
check('borderline.evaluations',len({r['model_id'] for r in borderline}),251)
check('borderline.min_sequence_length',min(min(int(r['len_sigma_N']),int(r['len_sigma_F'])) for r in borderline),15)
check('borderline.max_sequence_length',max(max(int(r['len_sigma_N']),int(r['len_sigma_F'])) for r in borderline),17)
# Bounded-history monotonicity ledger.
with (ROOT/'experiments/numerical_validation/history_monotonicity.csv').open() as f:
    monotonic=list(csv.DictReader(f))
check('monotonic.analyses',len(monotonic),336)
check('monotonic.distinct_LH',len({(r['model_id'],r['L_prime'],r['H_prime']) for r in monotonic}),168)
check('monotonic.amb_to_ver',sum(r['grid_kind']=='L@fixedH' and r['frozen_verdict']=='AMB' and r['verdict']=='VER' for r in monotonic),15)
check('monotonic.no_inconclusive',sum(r['verdict'] not in ('VER','AMB') for r in monotonic),0)
# Structure and realised observability.
with (ROOT/'experiments/verification/structure_analysis/model_structure_catalog.csv').open() as f:
    structure=list(csv.DictReader(f))
check('structure.rows',len(structure),36450)
check('structure.distinct_unlabelled_timed',len({r['fp_struct_nolabel'] for r in structure}),468)
check('structure.distinct_complete_models',len({r['fp_full'] for r in structure}),13530)
check('structure.min_arcs',min(int(r['n_arcs']) for r in structure),54)
check('structure.max_arcs',max(int(r['n_arcs']) for r in structure),251)
live_p=[]; live_t=[]; dead_p=[]; dead_t=[]
for r in structure:
    jk=int(r['n_parts'])*int(r['ops_per_part']); j=int(r['n_parts'])
    f=round((int(r['n_transitions'])-5*jk-j-1)/4)
    m=round((int(r['n_places'])-2-4*jk-2*f-2*j)/3)
    dp=jk+f+m; dt=2*(jk+f)
    live_p.append(int(r['n_places'])-dp); live_t.append(int(r['n_transitions'])-dt)
    dead_p.append(dp/int(r['n_places'])); dead_t.append(dt/int(r['n_transitions']))
check('structure.live_places_min',min(live_p),15); check('structure.live_places_max',max(live_p),46)
check('structure.live_transitions_min',min(live_t),10); check('structure.live_transitions_max',max(live_t),43)
check('structure.dead_place_fraction_min',round(min(dead_p),4),0.2391)
check('structure.dead_place_fraction_max',round(max(dead_p),4),0.3077)
check('structure.dead_transition_fraction_min',round(min(dead_t),4),0.3684)
check('structure.dead_transition_fraction_max',round(max(dead_t),4),0.4286)


traversed=set()
for name in ('03_sample_reachability.csv','04_concurrency_family_sweep.csv'):
    with (ROOT/'experiments/verification/structure_analysis'/name).open() as f:
        traversed.update(r['model_id'] for r in csv.DictReader(f))
check('structure.traversed_models',len(traversed),4185)

report={'PASS':all(c['pass'] for c in checks),'checks':checks}
(OUT/'sensitivity_checks.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'PASS':report['PASS'],'checks':len(checks),'failures':[c for c in checks if not c['pass']]},indent=2))
sys.exit(0 if report['PASS'] else 1)
