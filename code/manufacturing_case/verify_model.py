#!/usr/bin/env python3
"""Verify one canonical manufacturing model with the frozen manufacturing verifier."""
import argparse, json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
from model_io import from_canonical
from src.verifier import verify

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--L", type=int, default=10)
    ap.add_argument("--H", type=float, default=60)
    args = ap.parse_args()
    model = json.loads(args.model.read_text())
    tpn = from_canonical(model)
    result = verify(tpn, args.L, args.H, complete_set=True)
    print(json.dumps({
        "verdict": result["result"],
        "certificates": len(result.get("certificates") or []),
        "enumeration_complete": result.get("enumeration_complete"),
        "scg_classes": result["stats"]["scg_classes"],
        "scg_edges": result["stats"]["scg_edges"],
        "inconclusive_reason": result.get("inconclusive_reason") or "",
    }))
if __name__ == "__main__":
    main()
