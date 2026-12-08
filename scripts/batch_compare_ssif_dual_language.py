#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
"""
batch_compare_ssif_dual_language.py

Extends batch_compare_ssif_and_latex.py to query the Swepub Classify API v2
separately for available English ('eng') and Swedish ('swe') metadata
(titles, abstracts, keywords), combine scores across languages, and evaluate
when combined vs. single-language suggestions improve SSIF matching/edits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from batch_compare_ssif_and_latex import (
    API_URL,
    classify_case_study_tags,
    codes_at_level,
    detect_retired_codes,
    extract_author_ssif_inputs,
    extract_title,
    find_xref_matches,
    format_code_list_latex,
    generate_latex_table,
    latex_escape,
    load_records_from_file,
    map_diva_ssif_labels,
    natural_sort_key,
    query_swepub_classify,
)


def extract_lang_text(rec: dict[str, Any], lang: str) -> tuple[str, str, str]:
    """Extract (title, abstract, keywords) for a specific language ('eng' or 'swe')
    without falling back to another language."""
    title_obj = rec.get("Title")
    title = ""
    if isinstance(title_obj, dict):
        # Support either {"Main title": ..., "Subtitle": ...} or per-language dicts
        if lang in title_obj and isinstance(title_obj[lang], (str, dict)):
            sub = title_obj[lang]
            if isinstance(sub, dict):
                m = (sub.get("Main title") or "").strip()
                s = (sub.get("Subtitle") or "").strip()
                title = f"{m}: {s}" if (m and s) else m
            else:
                title = str(sub).strip()
        elif lang == "eng":
            title = extract_title(rec)
    elif isinstance(title_obj, str) and lang == "eng":
        title = title_obj.strip()

    def _get_field(field: str) -> str:
        val = rec.get(field)
        if isinstance(val, dict):
            raw = val.get(lang)
            return str(raw).strip() if raw else ""
        if field == "abstracts" and isinstance(rec.get(lang), str):
            return str(rec[lang]).strip()
        if isinstance(val, str) and lang == "eng":
            return val.strip()
        return ""

    return title, _get_field("abstracts"), _get_field("keywords")


def query_cached(
    title: str,
    abstract: str,
    keywords: str,
    level: int,
    classes: int,
    cache_dir: Path | None,
    delay: float,
) -> dict[str, Any]:
    if not (title or abstract or keywords):
        return {"status": "empty_input", "suggestions": []}

    cache_file: Path | None = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        key_payload = json.dumps(
            {"url": API_URL, "title": title, "abstract": abstract, "keywords": keywords, "level": level, "classes": classes},
            sort_keys=True,
            ensure_ascii=False,
        )
        digest = hashlib.sha256(key_payload.encode("utf-8")).hexdigest()
        cache_file = cache_dir / f"l{level}_c{classes}_{digest}.json"
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

    resp = query_swepub_classify(title, abstract, keywords, level=level, classes=classes)
    if cache_file is not None and resp.get("suggestions") is not None:
        cache_file.write_text(json.dumps(resp, ensure_ascii=False), encoding="utf-8")
    if delay > 0:
        time.sleep(delay)
    return resp


def parse_suggestions(resp: dict[str, Any]) -> dict[int, float]:
    return {
        int(s["code"]): float(s.get("_score", 0.0))
        for s in (resp.get("suggestions") or [])
        if s.get("code")
    }


def combine_pred_scores(preds_by_lang: dict[str, dict[int, float]], mode: str = "max") -> dict[int, float]:
    all_codes = {code for d in preds_by_lang.values() for code in d}
    combined: dict[int, float] = {}
    for code in all_codes:
        vals = [d[code] for d in preds_by_lang.values() if code in d]
        if not vals:
            continue
        if mode == "max":
            combined[code] = max(vals)
        elif mode == "mean":
            combined[code] = sum(vals) / len(vals)
        elif mode == "sum":
            combined[code] = sum(vals)
    return combined


def eval_threshold(
    rows: list[dict[str, Any]],
    pred_key: str,
    level: int,
    tau: float,
    only_bilingual: bool = False,
) -> dict[str, float]:
    gold_field = f"gold_{level}"
    tp = fp = fn = 0
    n = 0
    for r in rows:
        if only_bilingual and r["lang_status"] != "both":
            continue
        n += 1
        gold = set(r[gold_field])
        preds = {c for c, sc in r[pred_key].items() if sc >= tau}
        tp += len(gold & preds)
        fp += len(preds - gold)
        fn += len(gold - preds)

    prec = (100.0 * tp / (tp + fp)) if (tp + fp) else 0.0
    rec = (100.0 * tp / (tp + fn)) if (tp + fn) else 0.0
    mean_del = fp / n if n else 0.0
    mean_add = fn / n if n else 0.0
    return {
        "n": float(n),
        "prec": prec,
        "rec": rec,
        "del": mean_del,
        "add": mean_add,
        "edits": mean_del + mean_add,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Batch-compare DiVA SSIF assignments against dual-language Swepub Classify API queries."
    )
    parser.add_argument("input_dir", nargs="?", type=Path, default=Path("/tmp/SSIF"))
    parser.add_argument("--classes", type=int, default=5)
    parser.add_argument("--delay", type=float, default=0.15)
    parser.add_argument("--combine-mode", choices=["max", "mean", "sum"], default="max")
    parser.add_argument("--threshold", type=float, default=0.20, help="Primary threshold for table/summary (default: 0.20)")
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache/swepub_dual_lang"))
    parser.add_argument("--tex-out", type=Path, default=Path("ssif_swepub_dual_lang_table.tex"))
    parser.add_argument("--json-out", type=Path, default=Path("ssif_swepub_dual_lang_results.json"))
    args = parser.parse_args()

    json_files = sorted(args.input_dir.glob("*.json"), key=lambda p: natural_sort_key(p.name))
    if not json_files:
        raise SystemExit(f"No .json files found in {args.input_dir}")

    rows: list[dict[str, Any]] = []
    for fpath in json_files:
        for rec in load_records_from_file(fpath):
            diva_id = rec.get("divaID", "<unknown>")
            primary_labels, fallback_swe_labels, source_field = extract_author_ssif_inputs(rec)
            gold_all, unmatched, swe_fallbacks = map_diva_ssif_labels(primary_labels, fallback_swe_labels)
            gold_3 = sorted(codes_at_level(gold_all, 3))
            gold_5 = sorted(codes_at_level(gold_all, 5))

            lang_inputs: dict[str, tuple[str, str, str]] = {}
            for lang in ("eng", "swe"):
                t, a, k = extract_lang_text(rec, lang)
                if t or a or k:
                    lang_inputs[lang] = (t, a, k)

            if "eng" in lang_inputs and "swe" in lang_inputs:
                lang_status = "both"
            elif "eng" in lang_inputs:
                lang_status = "eng_only"
            elif "swe" in lang_inputs:
                lang_status = "swe_only"
            else:
                lang_status = "none"

            p3_by_lang: dict[str, dict[int, float]] = {}
            p5_by_lang: dict[str, dict[int, float]] = {}
            for lang, (t, a, k) in lang_inputs.items():
                r3 = query_cached(t, a, k, level=3, classes=args.classes, cache_dir=args.cache_dir, delay=args.delay)
                r5 = query_cached(t, a, k, level=5, classes=args.classes, cache_dir=args.cache_dir, delay=args.delay)
                p3_by_lang[lang] = parse_suggestions(r3)
                p5_by_lang[lang] = parse_suggestions(r5)

            pred_3_eng = p3_by_lang.get("eng", {})
            pred_3_swe = p3_by_lang.get("swe", {})
            pred_3_comb = combine_pred_scores(p3_by_lang, mode=args.combine_mode)

            pred_5_eng = p5_by_lang.get("eng", {})
            pred_5_swe = p5_by_lang.get("swe", {})
            pred_5_comb = combine_pred_scores(p5_by_lang, mode=args.combine_mode)

            title_display = extract_title(rec) or (lang_inputs.get("swe", ("", "", ""))[0])
            row: dict[str, Any] = {
                "file": fpath.name,
                "divaID": diva_id,
                "title": title_display,
                "lang_status": lang_status,
                "source_field": source_field,
                "hsv_eng": rec.get("hsv_eng") or [],
                "hsv_swe": rec.get("hsv_swe") or [],
                "swe_fallbacks": swe_fallbacks,
                "unmatched_labels": unmatched,
                "retired_author": detect_retired_codes(gold_all),
                "retired_api": detect_retired_codes(set(pred_3_comb) | set(pred_5_comb)),
                "xref_5": find_xref_matches(set(gold_5), set(pred_5_comb)),
                "gold_3": gold_3,
                "gold_5": gold_5,
                "pred_3_eng": pred_3_eng,
                "pred_3_swe": pred_3_swe,
                "pred_3": pred_3_comb,
                "pred_5_eng": pred_5_eng,
                "pred_5_swe": pred_5_swe,
                "pred_5": pred_5_comb,
            }
            row["case_study_tags"] = classify_case_study_tags(row)
            rows.append(row)

    bilingual_count = sum(1 for r in rows if r["lang_status"] == "both")
    print(f"Processed {len(rows)} record(s) ({bilingual_count} with both 'eng' and 'swe' text).")

    for lvl in (3, 5):
        print(f"\n=== Level {lvl} Comparison at threshold tau={args.threshold:.2f} (Bilingual subset, n={bilingual_count}) ===")
        for mode_label, pkey in [("eng_only", f"pred_{lvl}_eng"), ("swe_only", f"pred_{lvl}_swe"), ("combined", f"pred_{lvl}")]:
            m = eval_threshold(rows, pkey, level=lvl, tau=args.threshold, only_bilingual=True)
            print(
                f"  {mode_label:9s} | P={m['prec']:5.1f}% | R={m['rec']:5.1f}% | "
                f"Del={m['del']:.3f} | Add={m['add']:.3f} | Edits={m['edits']:.3f}"
            )

    tex = generate_latex_table(
        rows,
        caption=rf"Comparison of \gls{{DiVA}} \gls{{SSIF}} assignments and dual-language (\texttt{{{latex_escape(args.combine_mode)}}}) Swepub Classify \gls{{API}} suggestions",
        label="tab:ssif_swepub_dual_lang_comparison",
    )
    args.tex_out.write_text(tex + "\n", encoding="utf-8")
    args.json_out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote LaTeX table to {args.tex_out}")
    print(f"Wrote detailed JSON to {args.json_out}")


if __name__ == "__main__":
    main()