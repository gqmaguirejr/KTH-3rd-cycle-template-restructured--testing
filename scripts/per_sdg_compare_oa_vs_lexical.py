#!/usr/bin/env python3.11
"""
per_sdg_compare_oa_vs_lexical.py

Per-SDG comparison across DiVA author labels, OpenAlex (sdg-jev-head-v2),
and the dual-language lexical classifier on matched DiVA records (N=330).

Outputs:
  1. Console summary tables (per-SDG counts, agreement, P/R/F1 vs. authors & OpenAlex).
  2. LaTeX booktabs tables ready for inclusion in the manuscript.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Set, Tuple

# Import the dual-language classifier directly if available in cwd/PYTHONPATH
try:
    import sdg_classifier_dual_language as clf
except ImportError:
    clf = None


SDG_NAMES: Dict[int, str] = {
    1: "No Poverty",
    2: "Zero Hunger",
    3: "Good Health and Well-Being",
    4: "Quality Education",
    5: "Gender Equality",
    6: "Clean Water and Sanitation",
    7: "Affordable and Clean Energy",
    8: "Decent Work and Economic Growth",
    9: "Industry, Innovation and Infrastructure",
    10: "Reduced Inequalities",
    11: "Sustainable Cities and Communities",
    12: "Responsible Consumption and Production",
    13: "Climate Action",
    14: "Life Below Water",
    15: "Life on Land",
    16: "Peace, Justice and Strong Institutions",
    17: "Partnerships for the Goals",
}


def parse_sdg_field(raw: str | List[str] | None) -> Set[int]:
    """Parse DiVA 'SDGs' metadata string (e.g., '9, 11' or 'SDG 9, SDG 11') into a set of ints."""
    if not raw:
        return set()
    if isinstance(raw, list):
        raw = ", ".join(str(x) for x in raw)
    return {int(m) for m in re.findall(r"\b(1[0-7]|[1-9])\b", str(raw))}


def diva_to_oa_suffix(diva_id: str) -> str | None:
    """Convert 'diva2:2060639' -> '2060639' for matching against OpenAlex work_id 'W22060639'."""
    m = re.search(r"diva2:(\d+)", diva_id or "")
    return m.group(1) if m else None


def load_openalex_scores(scores_path: Path, threshold: float = 0.4) -> Dict[str, dict]:
    """
    Load /tmp/scores.jsonl keyed by both full work_id ('W22060639')
    and the 7-digit DiVA numeric suffix ('2060639').
    """
    by_key: Dict[str, dict] = {}
    with scores_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            wid = rec.get("work_id", "")  # e.g., "W22060639"
            raw_scores = {int(k): float(v) for k, v in rec.get("scores", {}).items()}  #
            # Use served list if threshold == 0.4, otherwise threshold raw scores directly
            if abs(threshold - 0.4) < 1e-9 and "sustainable_development_goals" in rec:
                active = {
                    int(item["id"].rsplit("/", 1)[-1])
                    for item in rec.get("sustainable_development_goals", [])  #[cite: 1]
                }
            else:
                active = {g for g, s in raw_scores.items() if s >= threshold}

            entry = {
                "work_id": wid,
                "model_version": rec.get("model_version", ""),  #[cite: 1]
                "scores": raw_scores,
                "active": active,
            }
            by_key[wid] = entry
            if wid.startswith("W2") and len(wid) > 2:
                by_key[wid[2:]] = entry
    return by_key


def run_lexical_parallel(
    records: List[dict],
    classifier_path: Path,
    min_hits: int = 2,
    max_workers: int = 16,
) -> Dict[str, Tuple[Set[int], List[int]]]:
    """
    Invoke `sdg_classifier_dual_language.py --verbose --min-hits N <file>` in parallel
    across unique DiVA records and parse the 17-element Match Vector.
    """
    from concurrent.futures import ThreadPoolExecutor
    import subprocess
    import tempfile

    def classify_one(item: Tuple[str, dict, str]) -> Tuple[str, Set[int], List[int]]:
        diva_id, rec, fpath = item
        with open(fpath, "w", encoding="utf-8") as fh:
            json.dump(rec, fh, ensure_ascii=False)
        cmd = [str(classifier_path), "--verbose", "--min-hits", str(min_hits), fpath]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Classifier failed on {diva_id} (exit {proc.returncode}):\n{proc.stderr or proc.stdout}"
            )
        m = re.search(r"Match Vector \(SDG 1 - 17\):\s*\[([0-9,\s]+)\]", proc.stdout)
        if not m:
            raise RuntimeError(
                f"Could not parse Match Vector for {diva_id}:\n{proc.stdout}"
            )
        vec = [int(x.strip()) for x in m.group(1).split(",")]
        preds = {i + 1 for i, c in enumerate(vec) if c >= min_hits}
        return diva_id, preds, vec

    results: Dict[str, Tuple[Set[int], List[int]]] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tasks = [
            (rec["divaID"], rec, os.path.join(tmpdir, f"rec_{idx:04d}.json"))
            for idx, rec in enumerate(records)
        ]
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for diva_id, preds, vec in pool.map(classify_one, tasks):
                results[diva_id] = (preds, vec)
    return results

def prf(tp: int, fp: int, fn: int) -> Tuple[float, float, float]:
    p = (100.0 * tp / (tp + fp)) if (tp + fp) else 0.0
    r = (100.0 * tp / (tp + fn)) if (tp + fn) else 0.0
    f1 = (2 * p * r / (p + r)) if (p + r) else 0.0
    return p, r, f1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Per-SDG comparison of DiVA Authors, OpenAlex, and Dual-Language Lexical Classifier"
    )
    parser.add_argument(
        "--diva-glob",
        default="/tmp/SDGs/t_*.json",
        help="Glob pattern for DiVA JSON records (default: /tmp/SDGs/t_*.json)",
    )
    parser.add_argument(
        "--scores",
        type=Path,
        default=Path("/tmp/scores.jsonl"),
        help="Path to OpenAlex scores.jsonl (default: /tmp/scores.jsonl)",
    )
    parser.add_argument(
        "--rules",
        type=Path,
        default=Path("STRINGS_rules.json"),
        help="Path to STRINGS_rules.json (default: STRINGS_rules.json)",
    )
    parser.add_argument(
        "--oa-threshold",
        type=float,
        default=0.4,
        help="OpenAlex score threshold (default: 0.4)",  #[cite: 1]
    )
    parser.add_argument(
        "--min-hits",
        type=int,
        default=2,
        help="Minimum lexical hits per SDG (default: 2)",
    )
    parser.add_argument(
        "--latex-out",
        type=Path,
        default=None,
        help="Optional path to write LaTeX booktabs tables",
    )

    parser.add_argument(
        "--classifier",
        type=Path,
        default=Path(__file__).resolve().parent / "sdg_classifier_dual_language.py",
        help="Path to sdg_classifier_dual_language.py",
    ) 

    args = parser.parse_args()

    oa_index = load_openalex_scores(args.scores, threshold=args.oa_threshold)
    cached_rules = None
    if clf is not None and args.rules.exists() and hasattr(clf, "load_rules"):
        cached_rules = clf.load_rules(str(args.rules))

    seen_diva: Dict[str, dict] = {}
    for path_str in sorted(glob.glob(args.diva_glob)):
        if not os.path.isfile(path_str):
            continue
        try:
            with open(path_str, "r", encoding="utf-8") as fh:
                rec = json.load(fh)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        diva_id = rec.get("divaID", "")
        suffix = diva_to_oa_suffix(diva_id)
        if suffix and suffix in oa_index and diva_id not in seen_diva:
            seen_diva[diva_id] = rec

    raw_matched = list(seen_diva.values())
    lex_by_diva = run_lexical_parallel(
        raw_matched, classifier_path=args.classifier, min_hits=args.min_hits
    )

    matched_records: List[dict] = []
    for rec in raw_matched:
        diva_id = rec["divaID"]
        suffix = diva_to_oa_suffix(diva_id)
        oa_entry = oa_index[suffix]
        lex_sdgs, lex_vec = lex_by_diva[diva_id]
        matched_records.append(
            {
                "divaID": diva_id,
                "work_id": oa_entry["work_id"],
                "author": parse_sdg_field(rec.get("SDGs")),
                "oa": oa_entry["active"],
                "oa_scores": oa_entry["scores"],
                "lex": lex_sdgs,
                "lex_vec": lex_vec,
            }
        )

    n_total = len(matched_records)
    print(f"Matched records: {n_total}\n")

    # Per-SDG contingency statistics
    # Compare:
    #   (A) Dual-Language Lexical vs. DiVA Author Labels
    #   (B) OpenAlex (score>=0.4) vs. DiVA Author Labels
    #   (C) Dual-Language Lexical vs. OpenAlex (score>=0.4)
    header = (
        f"{'SDG':>3} | {'Auth':>4} {'OA':>4} {'Lex':>4} | "
        f"{'Lex vs Auth (TP/FP/FN -> P / R / F1)':^35} | "
        f"{'OA vs Auth (TP/FP/FN -> P / R / F1)':^34} | "
        f"{'Lex vs OA (TP/FP/FN -> P / R / F1)':^34}"
    )
    print(header)
    print("-" * len(header))

    tot_la = [0, 0, 0]
    tot_oa = [0, 0, 0]
    tot_lo = [0, 0, 0]

    latex_rows_vs_author: List[str] = []
    latex_rows_vs_oa: List[str] = []

    for g in range(1, 18):
        n_auth = sum(g in r["author"] for r in matched_records)
        n_oa = sum(g in r["oa"] for r in matched_records)
        n_lex = sum(g in r["lex"] for r in matched_records)

        # (A) Lex vs Author
        la_tp = sum((g in r["lex"]) and (g in r["author"]) for r in matched_records)
        la_fp = sum((g in r["lex"]) and (g not in r["author"]) for r in matched_records)
        la_fn = sum((g not in r["lex"]) and (g in r["author"]) for r in matched_records)
        la_p, la_r, la_f1 = prf(la_tp, la_fp, la_fn)
        tot_la[0] += la_tp
        tot_la[1] += la_fp
        tot_la[2] += la_fn

        # (B) OA vs Author
        oa_tp = sum((g in r["oa"]) and (g in r["author"]) for r in matched_records)
        oa_fp = sum((g in r["oa"]) and (g not in r["author"]) for r in matched_records)
        oa_fn = sum((g not in r["oa"]) and (g in r["author"]) for r in matched_records)
        oa_p, oa_r, oa_f1 = prf(oa_tp, oa_fp, oa_fn)
        tot_oa[0] += oa_tp
        tot_oa[1] += oa_fp
        tot_oa[2] += oa_fn

        # (C) Lex vs OA
        lo_tp = sum((g in r["lex"]) and (g in r["oa"]) for r in matched_records)
        lo_fp = sum((g in r["lex"]) and (g not in r["oa"]) for r in matched_records)
        lo_fn = sum((g not in r["lex"]) and (g in r["oa"]) for r in matched_records)
        lo_p, lo_r, lo_f1 = prf(lo_tp, lo_fp, lo_fn)
        tot_lo[0] += lo_tp
        tot_lo[1] += lo_fp
        tot_lo[2] += lo_fn

        print(
            f"{g:>3} | {n_auth:>4} {n_oa:>4} {n_lex:>4} | "
            f"{la_tp:>3}/{la_fp:>3}/{la_fn:>3} -> {la_p:5.1f}/{la_r:5.1f}/{la_f1:5.1f} | "
            f"{oa_tp:>3}/{oa_fp:>3}/{oa_fn:>3} -> {oa_p:5.1f}/{oa_r:5.1f}/{oa_f1:5.1f} | "
            f"{lo_tp:>3}/{lo_fp:>3}/{lo_fn:>3} -> {lo_p:5.1f}/{lo_r:5.1f}/{lo_f1:5.1f}"
        )

        latex_rows_vs_author.append(
            f"  \\gls{{SDG}}~{g} & \\num{{{n_auth}}} & \\num{{{n_oa}}} & \\num{{{n_lex}}} & "
            f"\\qty{{{oa_p:.1f}}}{{\\percent}} & \\qty{{{oa_r:.1f}}}{{\\percent}} & \\qty{{{oa_f1:.1f}}}{{\\percent}} & "
            f"\\qty{{{la_p:.1f}}}{{\\percent}} & \\qty{{{la_r:.1f}}}{{\\percent}} & \\qty{{{la_f1:.1f}}}{{\\percent}} \\\\"
        )

        latex_rows_vs_oa.append(
            f"  \\gls{{SDG}}~{g} & \\num{{{n_oa}}} & \\num{{{n_lex}}} & "
            f"\\num{{{lo_tp}}} & \\num{{{lo_fp}}} & \\num{{{lo_fn}}} & "
            f"\\qty{{{lo_p:.1f}}}{{\\percent}} & \\qty{{{lo_r:.1f}}}{{\\percent}} & \\qty{{{lo_f1:.1f}}}{{\\percent}} \\\\"
        )

    print("-" * len(header))
    la_p, la_r, la_f1 = prf(*tot_la)
    oa_p, oa_r, oa_f1 = prf(*tot_oa)
    lo_p, lo_r, lo_f1 = prf(*tot_lo)
    n_auth_tot = sum(len(r["author"]) for r in matched_records)
    n_oa_tot = sum(len(r["oa"]) for r in matched_records)
    n_lex_tot = sum(len(r["lex"]) for r in matched_records)

    print(
        f"{'ALL':>3} | {n_auth_tot:>4} {n_oa_tot:>4} {n_lex_tot:>4} | "
        f"{tot_la[0]:>3}/{tot_la[1]:>3}/{tot_la[2]:>3} -> {la_p:5.1f}/{la_r:5.1f}/{la_f1:5.1f} | "
        f"{tot_oa[0]:>3}/{tot_oa[1]:>3}/{tot_oa[2]:>3} -> {oa_p:5.1f}/{oa_r:5.1f}/{oa_f1:5.1f} | "
        f"{tot_lo[0]:>3}/{tot_lo[1]:>3}/{tot_lo[2]:>3} -> {lo_p:5.1f}/{lo_r:5.1f}/{lo_f1:5.1f}"
    )

    if args.latex_out:
        latex_text = "\n".join(
            [
                "% Table 1: Per-SDG comparison against DiVA Author Labels",
                "\\begin{table}[htbp]",
                "  \\centering",
                f"  \\caption{{Per-\\gls{{SDG}} comparison of OpenAlex ($\\text{{score}} \\ge {args.oa_threshold}$) and the dual-language lexical classifier ($\\ge \\num{{{args.min_hits}}}$~hits) against author-assigned \\glspl{{SDG}} in \\gls{{DiVA}} ($N = \\num{{{n_total}}}$).}}",
                "  \\label{tab:diva_per_sdg_vs_author}",
                "  \\begin{tabular}{@{}l *{3}{S[table-format=3.0]} *{6}{S[table-format=3.1]}@{}}",
                "    \\toprule",
                "    & \\multicolumn{3}{c}{Assigned Count} & \\multicolumn{3}{c}{OpenAlex vs.\\ Author (\\%)} & \\multicolumn{3}{c}{Lexical vs.\\ Author (\\%)} \\\\",
                "    \\cmidrule(lr){2-4} \\cmidrule(lr){5-7} \\cmidrule(lr){8-10}",
                "    {Goal} & {Auth} & {OA} & {Lex} & {P} & {R} & {$F_1$} & {P} & {R} & {$F_1$} \\\\",
                "    \\midrule",
                *latex_rows_vs_author,
                "    \\midrule",
                f"    Micro Total & {n_auth_tot} & {n_oa_tot} & {n_lex_tot} & "
                f"{oa_p:.1f} & {oa_r:.1f} & {oa_f1:.1f} & "
                f"{la_p:.1f} & {la_r:.1f} & {la_f1:.1f} \\\\",
                "    \\bottomrule",
                "  \\end{tabular}",
                "\\end{table}",
                "",
                "% Table 2: Direct per-SDG agreement (Dual-Language Lexical vs. OpenAlex)",
                "\\begin{table}[htbp]",
                "  \\centering",
                f"  \\caption{{Direct per-\\gls{{SDG}} agreement between the dual-language lexical classifier ($\\ge \\num{{{args.min_hits}}}$~hits) and OpenAlex ($\\text{{score}} \\ge {args.oa_threshold}$) across $N = \\num{{{n_total}}}$ matched \\gls{{DiVA}} records.}}",
                "  \\label{tab:diva_per_sdg_lexical_vs_oa}",
                "  \\begin{tabular}{@{}l *{5}{S[table-format=3.0]} *{3}{S[table-format=3.1]}@{}}",
                "    \\toprule",
                "    & \\multicolumn{2}{c}{Count} & \\multicolumn{3}{c}{Contingency} & \\multicolumn{3}{c}{Lexical vs.\\ OpenAlex (\\%)} \\\\",
                "    \\cmidrule(lr){2-3} \\cmidrule(lr){4-6} \\cmidrule(lr){7-9}",
                "    {Goal} & {OA} & {Lex} & {TP} & {FP} & {FN} & {P} & {R} & {$F_1$} \\\\",
                "    \\midrule",
                *latex_rows_vs_oa,
                "    \\midrule",
                f"    Micro Total & {n_oa_tot} & {n_lex_tot} & "
                f"{tot_lo[0]} & {tot_lo[1]} & {tot_lo[2]} & "
                f"{lo_p:.1f} & {lo_r:.1f} & {lo_f1:.1f} \\\\",
                "    \\bottomrule",
                "  \\end{tabular}",
                "\\end{table}",
            ]
        )
        args.latex_out.write_text(latex_text + "\n", encoding="utf-8")
        print(f"\nWrote LaTeX tables to {args.latex_out}")
        args.latex_out.write_text(latex_text + "\n", encoding="utf-8")
        print(f"\nWrote LaTeX tables to {args.latex_out}")


if __name__ == "__main__":
    main()
