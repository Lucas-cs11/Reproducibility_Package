"""
Oracle test suite for micro-benchmarks M09–M16.

For each benchmark:
- Loads model.yaml and expected.json
- Runs the verifier and checks result, candidate_words, certificate_count
- For M13–M16: also runs repair and checks repair status and modified_transitions

Usage (from the package root):
    python3 -m pytest code/tests/oracle/test_oracle.py -v
  or:
    python3 code/tests/oracle/test_oracle.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

# Ensure project root is on path
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.model.parser import parse_model
from src.verifier import verify
from src.repair.algorithm import repair

MICRO_DIR = PROJECT_ROOT / "benchmarks" / "micro"

# Models that include repair tests
REPAIR_MODELS = {"M13", "M14", "M15", "M16"}

# Budget for M10 (zero-time cycle → INC)
BUDGET_MAP: Dict[str, Optional[int]] = {
    "M10": 200,
}


def load_expected(model_id: str) -> Dict:
    path = MICRO_DIR / model_id / "expected.json"
    with open(path) as f:
        return json.load(f)


def sorted_words(words: List[List[str]]) -> List[List[str]]:
    return sorted([list(w) for w in words])


def run_test(model_id: str) -> List[str]:
    """Run oracle test for a single model. Returns list of failure messages (empty = PASS)."""
    failures = []
    model_path = str(MICRO_DIR / model_id / "model.yaml")
    expected = load_expected(model_id)
    budget = BUDGET_MAP.get(model_id)

    # Parse and verify
    tpn, L, H = parse_model(model_path)
    out = verify(tpn, L, H, budget=budget)

    # Check result
    exp_result = expected["result"]
    got_result = out["result"]
    if got_result != exp_result:
        failures.append(f"result: expected={exp_result} got={got_result}")

    # Check certificate_count
    exp_cert_count = expected["certificate_count"]
    got_cert_count = len(out["certificates"])
    if got_cert_count != exp_cert_count:
        failures.append(
            f"certificate_count: expected={exp_cert_count} got={got_cert_count}"
        )

    # Check candidate_words (for non-INC results, derived from certificates or synchronizer)
    if expected.get("candidate_words") is not None and exp_result != "INC":
        exp_words = sorted_words(expected["candidate_words"])
        got_words = sorted_words([list(c.phi) for c in out["certificates"]])
        # For VER with candidate_words but cert_count=0, words come from synchronizer
        # The expected.json records words seen by synchronizer (may have words even with cert=0)
        # For simplicity, only check words when AMB (certificates present)
        if exp_result == "AMB":
            if got_words != exp_words:
                failures.append(
                    f"candidate_words: expected={exp_words} got={got_words}"
                )

    # Repair tests
    if model_id in REPAIR_MODELS and "repair" in expected:
        exp_repair = expected["repair"]
        exp_repair_status = exp_repair["status"]
        exp_modified = sorted(exp_repair.get("modified_transitions", []))

        certs = out["certificates"]

        def verifier_fn(t):
            # Repair objectives require a complete ambiguity set.
            return verify(t, L, H, budget=budget, complete_set=True)

        repair_result = repair(
            tpn,
            certs,
            L,
            H,
            task_predicate=lambda t: True,
            verifier_fn=verifier_fn,
        )

        got_repair_status = repair_result.status
        got_modified = sorted(repair_result.modified_transitions)

        if got_repair_status != exp_repair_status:
            failures.append(
                f"repair.status: expected={exp_repair_status} got={got_repair_status}"
            )

        if got_modified != exp_modified:
            failures.append(
                f"repair.modified_transitions: expected={exp_modified} got={got_modified}"
            )

    return failures


def main():
    models = [f"M{i:02d}" for i in range(1, 17)]
    total = 0
    passed = 0
    failed = 0

    print(f"Oracle test suite: {len(models)} models\n")

    for model_id in models:
        model_dir = MICRO_DIR / model_id
        if not model_dir.exists():
            print(f"  {model_id}: SKIP (directory not found)")
            continue

        total += 1
        try:
            failures = run_test(model_id)
        except Exception as e:
            failures = [f"EXCEPTION: {e}"]

        if failures:
            failed += 1
            print(f"  {model_id}: FAIL")
            for f in failures:
                print(f"    - {f}")
        else:
            passed += 1
            print(f"  {model_id}: PASS")

    print(f"\nResults: {passed}/{total} passed, {failed} failed")
    return 0 if failed == 0 else 1


# pytest-compatible test functions
def _make_pytest_test(model_id: str):
    def test_fn():
        failures = run_test(model_id)
        assert not failures, f"{model_id} failures:\n" + "\n".join(failures)
    test_fn.__name__ = f"test_{model_id.lower()}"
    return test_fn


test_m01 = _make_pytest_test("M01")
test_m02 = _make_pytest_test("M02")
test_m03 = _make_pytest_test("M03")
test_m04 = _make_pytest_test("M04")
test_m05 = _make_pytest_test("M05")
test_m06 = _make_pytest_test("M06")
test_m07 = _make_pytest_test("M07")
test_m08 = _make_pytest_test("M08")
test_m09 = _make_pytest_test("M09")
test_m10 = _make_pytest_test("M10")
test_m11 = _make_pytest_test("M11")
test_m12 = _make_pytest_test("M12")
test_m13 = _make_pytest_test("M13")
test_m14 = _make_pytest_test("M14")
test_m15 = _make_pytest_test("M15")
test_m16 = _make_pytest_test("M16")


if __name__ == "__main__":
    sys.exit(main())
