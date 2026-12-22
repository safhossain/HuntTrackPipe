"""Does the extraction model pick the pay band that applies to the candidate?

For each application folder given, runs the extraction call (pay and location
fields only, with the configured provider and model: real calls, real cost) on the
stored posting, and compares Comp_Min / Comp_Max / Comp_Currency / Comp_Period with
the tracker row, which is the hand-checked answer key. The baseline is the parser
alone (first band of the Compensation text). The extracted pay bands are compared
with the ones saved in session.json (min/max pairs), and the chosen Comp_Min /
Comp_Max must each match some band (else the app would show its yellow warning). Writes nothing to the tracker or the
sessions; the detail JSON holds posting excerpts, so write it to a scratch directory.

Usage (repo root)::

    npm run py -- -m evals.compensation.run_eval --folders <scratch>/folders.txt --location "Toronto, ON, Canada" --out <scratch>/result.json --call
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from backend.compensation import PARSED_COLUMNS, compensation_values
from backend.config import Settings, settings
from backend.excel.tracker import Tracker
from backend.llm.postprocess import pay_bands, row_values
from backend.pipeline import run_llm
from backend.sessions.models import JevDerived
from backend.sessions.store import SessionStore
from scripts.maint.export_rows import outside_repo

FIELDS = ["location_country", "location_region", "location_city", "compensation"]


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return round(float(a), 2) == round(float(b), 2)
    return a == b


def score(key: dict[str, Any], got: dict[str, Any]) -> list[str]:
    """The columns where ``got`` differs from the answer key."""
    return [c for c in PARSED_COLUMNS if not _same(key.get(c), got.get(c))]


def _pairs(bands: list[dict[str, Any]]) -> list[tuple[float, float]]:
    return sorted((round(float(b["min"]), 2), round(float(b["max"]), 2)) for b in bands if b.get("min") is not None)


def consistent(values: dict[str, Any], bands: list[dict[str, Any]]) -> bool:
    """Comp_Min equals some band's min and Comp_Max some band's max (no bands: nothing to check)."""
    if not bands or values.get("Comp_Min") is None:
        return True
    lows, highs = {lo for lo, _ in _pairs(bands)}, {hi for _, hi in _pairs(bands)}
    return round(float(values["Comp_Min"]), 2) in lows and round(float(values["Comp_Max"]), 2) in highs


def run_one(cfg: Settings, folder: str, posting: str, key: dict[str, Any],
            saved_bands: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    derived = JevDerived(schema_fields=list(FIELDS))
    rec = run_llm(posting, derived, cfg)
    values = row_values(derived, rec.output, posting)
    bands = pay_bands(derived, rec.output, values, posting)
    parser = compensation_values(values.get("Compensation"), values.get("Location_Country"))
    return {
        "bands": bands,
        "bands_match_saved": _pairs(bands) == _pairs(saved_bands or []),
        "consistent": consistent(values, bands),
        "folder": folder,
        "key": key,
        "model_output": {k: rec.output.get(k) for k in ("compensation", "comp_min", "comp_max", "comp_currency", "comp_period")},
        "final": {c: values.get(c) for c in PARSED_COLUMNS},
        "parser_only": {c: parser.get(c) for c in PARSED_COLUMNS},
        "warnings": derived.warnings,
        "wrong_final": score(key, values),
        "wrong_parser": score(key, parser),
        "usage": rec.usage,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--folders", type=Path, required=True, help="text file, one application folder per line")
    ap.add_argument("--location", help="candidate_location for this run (default: the configured one)")
    ap.add_argument("--out", type=outside_repo, help="write the per-folder detail here (outside the repo) as JSON")
    ap.add_argument("--call", action="store_true", help="make the calls; without it, only say how many")
    args = ap.parse_args(argv)

    cfg = settings()
    if args.location is not None:
        cfg = cfg.model_copy(update={"candidate_location": args.location})
    folders = [f.strip() for f in args.folders.read_text(encoding="utf-8").splitlines() if f.strip()]
    rows = {str(r.get("Folder")): r for r in Tracker(cfg.tracker_abs).read_all() if r.get("Folder")}
    store = SessionStore(cfg.applications_abs)
    print(f"model: {cfg.selected_llm.extract_model} ({cfg.llm.extract_provider}); location: {cfg.candidate_location!r}")
    if not args.call:
        print(f"This makes {sum(f in rows for f in folders)} real, paid extraction call(s). Ask the user, then add --call.")
        return 0

    results = []
    for i, folder in enumerate(folders, 1):
        if folder not in rows:
            print(f"[{i}] {folder}: no tracker row, skipped", file=sys.stderr)
            continue
        key = {c: rows[folder].get(c) for c in PARSED_COLUMNS}
        session = store.load(folder)
        saved = [b.model_dump() for b in session.pay_bands]
        r = run_one(cfg, folder, session.posting.text, key, saved)
        results.append(r)
        mark = "ok " if not r["wrong_final"] else "BAD"
        print(f"[{i}] {mark} {folder[:60]}")
        if not r["bands_match_saved"]:
            print(f"      bands {_pairs(r['bands'])} vs saved {_pairs(saved)}")
        if not r["consistent"]:
            print("      Comp_Min / Comp_Max match no extracted band (the app would warn)")
        if r["wrong_final"] or r["warnings"]:
            print(f"      key   {[key[c] for c in PARSED_COLUMNS]}")
            print(f"      got   {[r['final'][c] for c in PARSED_COLUMNS]}  model said {r['model_output']}")
            for w in r["warnings"]:
                print(f"      warn  {w}")

    n = len(results)
    final_ok = sum(not r["wrong_final"] for r in results)
    parser_ok = sum(not r["wrong_parser"] for r in results)
    rejected = sum(any("Pay band from the model not used" in w for w in r["warnings"]) for r in results)
    tokens_in = sum(int(r["usage"].get("input_tokens") or 0) for r in results)
    tokens_out = sum(int(r["usage"].get("output_tokens") or 0) for r in results)
    print(f"\nall four pay columns right: model {final_ok}/{n}, parser alone {parser_ok}/{n}")
    print(f"bands equal to the saved ones: {sum(r['bands_match_saved'] for r in results)}/{n}; "
          f"chosen band consistent with the bands: {sum(r['consistent'] for r in results)}/{n}")
    print(f"model bands rejected by the number check: {rejected}; tokens {tokens_in} in / {tokens_out} out")
    if args.out:
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"detail: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
