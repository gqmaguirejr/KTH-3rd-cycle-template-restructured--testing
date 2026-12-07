#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
"""
batch_compare_ssif_dual_language_withLiU.py

Extends batch_compare_ssif_dual_language.py to query both the Swepub Classify
API v2 and Linkoping University's (LiU) subject classifier separately for
available English ('eng') and Swedish ('swe') metadata, combine scores across
languages, evaluate each source against DiVA SSIF labels, and compare Swepub
against LiU across single-language and combined modes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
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
    #generate_latex_table,
    latex_escape,
    load_records_from_file,
    map_diva_ssif_labels,
    natural_sort_key,
    query_swepub_classify,
    SSIF_RETIRED_CODES,
)
from batch_compare_ssif_dual_language import (
    combine_pred_scores,
    eval_threshold,
    extract_lang_text,
    parse_suggestions,
)

LIU_CLASSIFIER_URL = "https://ep.liu.se/subject-classifier/getData.aspx"


def build_liu_text(title: str, abstract: str, keywords: str) -> str:
    """Assemble plain text for LiU's subject classifier POST endpoint."""
    cleaned_abs = re.sub(r"<[^>]+>", " ", abstract or "")
    cleaned_abs = re.sub(r"\s+", " ", cleaned_abs).strip()
    parts = [p.strip() for p in (title, keywords, cleaned_abs) if p and p.strip()]
    return "\n\n".join(parts)


def query_liu_classifier(
    text: str,
    issn: str = "",
    timeout: float = 30.0,
) -> dict[str, Any]:
    """POST text to Linkoping University's subject classifier endpoint."""
    query_str = urllib.parse.urlencode({"issn": issn})
    url = f"{LIU_CLASSIFIER_URL}?{query_str}"
    # Endpoint expects URL-encoded text payload in POST body
    body = f"text={urllib.parse.quote(text, safe='')}".encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
            return {"status": "unexpected_json", "subjects": []}
    except urllib.error.HTTPError as e:
        return {"status": f"http_error_{e.code}", "subjects": []}
    except urllib.error.URLError:
        return {"status": "url_error", "subjects": []}
    except json.JSONDecodeError:
        return {"status": "json_decode_error", "subjects": []}


def query_liu_cached(
    title: str,
    abstract: str,
    keywords: str,
    issn: str,
    cache_dir: Path | None,
    delay: float,
) -> dict[str, Any]:
    text = build_liu_text(title, abstract, keywords)
    if not text:
        return {"status": "empty_input", "subjects": []}

    cache_file: Path | None = None
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        key_payload = json.dumps(
            {"url": LIU_CLASSIFIER_URL, "issn": issn, "text": text},
            sort_keys=True,
            ensure_ascii=False,
        )
        digest = hashlib.sha256(key_payload.encode("utf-8")).hexdigest()
        cache_file = cache_dir / f"liu_{digest}.json"
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

    resp = query_liu_classifier(text=text, issn=issn)
    if cache_file is not None and isinstance(resp.get("subjects"), list):
        cache_file.write_text(json.dumps(resp, ensure_ascii=False), encoding="utf-8")
    if delay > 0:
        time.sleep(delay)
    return resp


def query_swepub_cached(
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
            {
                "url": API_URL,
                "title": title,
                "abstract": abstract,
                "keywords": keywords,
                "level": level,
                "classes": classes,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        digest = hashlib.sha256(key_payload.encode("utf-8")).hexdigest()
        cache_file = cache_dir / f"swepub_l{level}_c{classes}_{digest}.json"
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))

    resp = query_swepub_classify(title, abstract, keywords, level=level, classes=classes)
    if cache_file is not None and resp.get("suggestions") is not None:
        cache_file.write_text(json.dumps(resp, ensure_ascii=False), encoding="utf-8")
    if delay > 0:
        time.sleep(delay)
    return resp


def _parse_comma_float(val: Any) -> float:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_liu_suggestions(resp: dict[str, Any], level: int = 5) -> dict[int, float]:
    """Extract {code: max_score} from LiU response at level=5 or projected to level=3."""
    scores: dict[int, float] = {}
    for subj in resp.get("subjects") or []:
        if not isinstance(subj, dict):
            continue
        raw_code = subj.get("code")
        if raw_code is None:
            continue
        digits = re.sub(r"\D", "", str(raw_code))
        if not digits:
            continue
        code_int = int(digits)
        sc = _parse_comma_float(subj.get("score"))
        mapped = codes_at_level([code_int], level) if level in (3, 5) else {code_int}
        for c in mapped:
            if c not in scores or sc > scores[c]:
                scores[c] = sc
    return scores


def compare_two_sources(
    rows: list[dict[str, Any]],
    key_a: str,
    tau_a: float,
    key_b: str,
    tau_b: float,
    only_bilingual: bool = False,
) -> dict[str, float]:
    """Compare predictions from Source A against Source B (treating B as reference)."""
    tp = fp = fn = exact_matches = jaccard_sum = 0.0
    n = 0
    for r in rows:
        if only_bilingual and r["lang_status"] != "both":
            continue
        n += 1
        set_a = {c for c, sc in r[key_a].items() if sc >= tau_a}
        set_b = {c for c, sc in r[key_b].items() if sc >= tau_b}
        inter = len(set_a & set_b)
        union = len(set_a | set_b)
        tp += inter
        fp += len(set_a - set_b)
        fn += len(set_b - set_a)
        if set_a == set_b:
            exact_matches += 1.0
        jaccard_sum += (inter / union) if union else 1.0

    prec = (100.0 * tp / (tp + fp)) if (tp + fp) else 0.0
    rec = (100.0 * tp / (tp + fn)) if (tp + fn) else 0.0
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    return {
        "n": float(n),
        "prec": prec,
        "rec": rec,
        "f1": f1,
        "exact_pct": (100.0 * exact_matches / n) if n else 0.0,
        "jaccard": (jaccard_sum / n) if n else 0.0,
    }

def format_code_list_latex(
    codes: list[int],
    scores: dict[int, float] | None = None,
    score_fmt: str = "{:.2f}",
) -> str:
    if not codes:
        return r"\textit{none}"
    parts: list[str] = []
    for c in codes:
        dag = r"\textsuperscript{\dag}" if c in SSIF_RETIRED_CODES else ""
        if scores is not None and c in scores:
            sc_str = score_fmt.format(scores[c])
            parts.append(rf"\num{{{c}}}{dag} (\num{{{sc_str}}})")
        else:
            parts.append(rf"\num{{{c}}}{dag}")
    return ", ".join(parts)

def _sort_codes_by_score_desc(scores: dict[int, float]) -> list[int]:
    return sorted(scores.keys(), key=lambda c: (-float(scores[c]), c))


def generate_dual_source_latex_table(rows: list[dict[str, Any]], caption: str, label: str) -> str:
    sorted_rows = sorted(rows, key=lambda r: natural_sort_key(r["file"]))
    lines: list[str] = [
        r"\begingroup",
        r"\sisetup{group-minimum-digits=0}",
        r"\begin{landscape}",
        r"  \scriptsize",
        r"  \begin{longtable}{@{}l l L{1.8cm} L{3.6cm} L{3.6cm} L{1.8cm} L{4.2cm} L{4.2cm}@{}}",
        rf"    \caption{{{caption}}}",
        rf"    \label{{{label}}} \\",
        r"    \toprule",
        r"    \textbf{File} & \textbf{DiVA ID} & \textbf{DiVA L3} & \textbf{Swepub L3} & \textbf{LiU L3} & \textbf{DiVA L5} & \textbf{Swepub L5} & \textbf{LiU L5} \\",
        r"    \midrule",
        r"    \endfirsthead",
        r"",
        r"    \multicolumn{8}{@{}l}{\tablename\ \thetable{} -- \textit{Continued from previous page}} \\",
        r"    \toprule",
        r"    \textbf{File} & \textbf{DiVA ID} & \textbf{DiVA L3} & \textbf{Swepub L3} & \textbf{LiU L3} & \textbf{DiVA L5} & \textbf{Swepub L5} & \textbf{LiU L5} \\",
        r"    \midrule",
        r"    \endhead",
        r"",
        r"    \midrule",
        r"    \multicolumn{8}{r@{}}{\textit{Continued on next page}} \\",
        r"    \endfoot",
        r"",
        r"    \bottomrule",
        r"    \endlastfoot",
    ]
    for r in sorted_rows:
        fname = latex_escape(r["file"])
        did = latex_escape(r["divaID"])
        d3 = format_code_list_latex(r["gold_3"])
        sw3_codes = _sort_codes_by_score_desc(r["pred_3"])
        liu3_codes = _sort_codes_by_score_desc(r["liu_3_comb"])
        sw3 = format_code_list_latex(sw3_codes, r["pred_3"])
        liu3 = format_code_list_latex(liu3_codes, r["liu_3_comb"], "{:.3f}")
        d5 = format_code_list_latex(r["gold_5"])
        sw5_codes = _sort_codes_by_score_desc(r["pred_5"])
        liu5_codes = _sort_codes_by_score_desc(r["liu_5_comb"])
        sw5 = format_code_list_latex(sw5_codes, r["pred_5"])
        liu5 = format_code_list_latex(liu5_codes, r["liu_5_comb"], "{:.4f}")
        lines.append(
            f"    \\fname{{{fname}}} & \\texttt{{{did}}} & {d3} & {sw3} & {liu3} & {d5} & {sw5} & {liu5} \\\\"
        )
    lines.extend(
        [
            r"  \end{longtable}",
            r"\end{landscape}",
            r"\endgroup",
        ]
    )
    return "\n".join(lines)

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Batch-compare DiVA SSIFs against dual-language Swepub Classify and LiU subject classifiers."
    )
    parser.add_argument("input_dir", nargs="?", type=Path, default=Path("/tmp/SSIF"))
    parser.add_argument("--classes", type=int, default=5, help="Max Swepub suggestions per query (default: 5)")
    parser.add_argument("--delay", type=float, default=0.15, help="Delay in seconds between API calls (default: 0.15)")
    parser.add_argument("--combine-mode", choices=["max", "mean", "sum"], default="max")
    parser.add_argument("--threshold", type=float, default=None, help="Shared threshold override if set")
    parser.add_argument("--swepub-threshold", type=float, default=0.20, help="Swepub score threshold (default: 0.20)")
    parser.add_argument("--liu-threshold", type=float, default=0.005, help="LiU score threshold (default: 0.005)")
    parser.add_argument("--liu-issn", type=str, default="", help="Optional ISSN query parameter for LiU classifier")
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache/swepub_liu_dual_lang"))
    parser.add_argument("--tex-out", type=Path, default=Path("ssif_swepub_liu_dual_lang_table.tex"))
    parser.add_argument("--json-out", type=Path, default=Path("ssif_swepub_liu_dual_lang_results.json"))
    args = parser.parse_args()

    tau_swepub = args.threshold if args.threshold is not None else args.swepub_threshold
    tau_liu = args.threshold if args.threshold is not None else args.liu_threshold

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

            sw_p3_by_lang: dict[str, dict[int, float]] = {}
            sw_p5_by_lang: dict[str, dict[int, float]] = {}
            liu_p3_by_lang: dict[str, dict[int, float]] = {}
            liu_p5_by_lang: dict[str, dict[int, float]] = {}

            for lang, (t, a, k) in lang_inputs.items():
                r3 = query_swepub_cached(t, a, k, level=3, classes=args.classes, cache_dir=args.cache_dir, delay=args.delay)
                r5 = query_swepub_cached(t, a, k, level=5, classes=args.classes, cache_dir=args.cache_dir, delay=args.delay)
                sw_p3_by_lang[lang] = parse_suggestions(r3)
                sw_p5_by_lang[lang] = parse_suggestions(r5)

                r_liu = query_liu_cached(t, a, k, issn=args.liu_issn, cache_dir=args.cache_dir, delay=args.delay)
                liu_p3_by_lang[lang] = parse_liu_suggestions(r_liu, level=3)
                liu_p5_by_lang[lang] = parse_liu_suggestions(r_liu, level=5)

            pred_3_eng = sw_p3_by_lang.get("eng", {})
            pred_3_swe = sw_p3_by_lang.get("swe", {})
            pred_3_comb = combine_pred_scores(sw_p3_by_lang, mode=args.combine_mode)

            pred_5_eng = sw_p5_by_lang.get("eng", {})
            pred_5_swe = sw_p5_by_lang.get("swe", {})
            pred_5_comb = combine_pred_scores(sw_p5_by_lang, mode=args.combine_mode)

            liu_3_eng = liu_p3_by_lang.get("eng", {})
            liu_3_swe = liu_p3_by_lang.get("swe", {})
            liu_3_comb = combine_pred_scores(liu_p3_by_lang, mode=args.combine_mode)

            liu_5_eng = liu_p5_by_lang.get("eng", {})
            liu_5_swe = liu_p5_by_lang.get("swe", {})
            liu_5_comb = combine_pred_scores(liu_p5_by_lang, mode=args.combine_mode)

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
                "retired_api": detect_retired_codes(set(pred_3_comb) | set(pred_5_comb) | set(liu_5_comb)),
                "xref_5": find_xref_matches(set(gold_5), set(pred_5_comb)),
                "gold_3": gold_3,
                "gold_5": gold_5,
                "pred_3_eng": pred_3_eng,
                "pred_3_swe": pred_3_swe,
                "pred_3": pred_3_comb,
                "pred_5_eng": pred_5_eng,
                "pred_5_swe": pred_5_swe,
                "pred_5": pred_5_comb,
                "liu_3_eng": liu_3_eng,
                "liu_3_swe": liu_3_swe,
                "liu_3_comb": liu_3_comb,
                "liu_5_eng": liu_5_eng,
                "liu_5_swe": liu_5_swe,
                "liu_5_comb": liu_5_comb,
            }
            row["case_study_tags"] = classify_case_study_tags(row)
            rows.append(row)

    bilingual_count = sum(1 for r in rows if r["lang_status"] == "both")
    print(f"Processed {len(rows)} record(s) ({bilingual_count} with both 'eng' and 'swe' text).")

    for lvl in (3, 5):
        print(f"\n=== Swepub Level {lvl} vs. DiVA at tau={tau_swepub:.2f} (Bilingual subset, n={bilingual_count}) ===")
        for mode_label, pkey in [("eng_only", f"pred_{lvl}_eng"), ("swe_only", f"pred_{lvl}_swe"), ("combined", f"pred_{lvl}")]:
            m = eval_threshold(rows, pkey, level=lvl, tau=tau_swepub, only_bilingual=True)
            print(
                f"  {mode_label:9s} | P={m['prec']:5.1f}% | R={m['rec']:5.1f}% | "
                f"Del={m['del']:.3f} | Add={m['add']:.3f} | Edits={m['edits']:.3f}"
            )

        print(f"\n=== LiU Level {lvl} vs. DiVA at tau={tau_liu:.4f} (Bilingual subset, n={bilingual_count}) ===")
        for mode_label, pkey in [("eng_only", f"liu_{lvl}_eng"), ("swe_only", f"liu_{lvl}_swe"), ("combined", f"liu_{lvl}_comb")]:
            m = eval_threshold(rows, pkey, level=lvl, tau=tau_liu, only_bilingual=True)
            print(
                f"  {mode_label:9s} | P={m['prec']:5.1f}% | R={m['rec']:5.1f}% | "
                f"Del={m['del']:.3f} | Add={m['add']:.3f} | Edits={m['edits']:.3f}"
            )

        print(f"\n=== Swepub vs. LiU Agreement at Level {lvl} (Bilingual subset, n={bilingual_count}) ===")
        for mode_label, sw_key, liu_key in [
            ("eng_only", f"pred_{lvl}_eng", f"liu_{lvl}_eng"),
            ("swe_only", f"pred_{lvl}_swe", f"liu_{lvl}_swe"),
            ("combined", f"pred_{lvl}", f"liu_{lvl}_comb"),
        ]:
            cmp = compare_two_sources(rows, sw_key, tau_swepub, liu_key, tau_liu, only_bilingual=True)
            print(
                f"  {mode_label:9s} | P={cmp['prec']:5.1f}% | R={cmp['rec']:5.1f}% | "
                f"F1={cmp['f1']:5.1f}% | Exact={cmp['exact_pct']:5.1f}% | Jaccard={cmp['jaccard']:.3f}"
            )

    tex = generate_dual_source_latex_table(
        rows,
        caption=rf"Comparison of \gls{{DiVA}} \gls{{SSIF}} assignments with dual-language (\texttt{{{latex_escape(args.combine_mode)}}}) Swepub Classify and \gls{{LiU}} subject classifier suggestions",
        label="tab:ssif_swepub_liu_dual_lang_comparison",
    )
    args.tex_out.write_text(tex + "\n", encoding="utf-8")
    args.json_out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote LaTeX table to {args.tex_out}")
    print(f"Wrote detailed JSON to {args.json_out}")


if __name__ == "__main__":
    main()
