#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
"""
compare_openalex_vs_lexical_on_diva.py

Compares OpenAlex-SDGs (sdg-jev-head-v2), the dual-language lexical classifier,
and native author-assigned DiVA SDGs across the 330 DiVA records.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
import re
import numpy as np

import sdg_classifier_dual_language as lex_mod

import types


def load_diva_records(path: Path) -> dict[str, dict]:
    raw = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    idx, n = 0, len(raw)
    records = []
    while idx < n:
        while idx < n and raw[idx].isspace():
            idx += 1
        if idx >= n:
            break
        obj, idx = decoder.raw_decode(raw, idx)
        if isinstance(obj, list):
            records.extend(obj)
        elif isinstance(obj, dict):
            records.append(obj)

    unique = {}
    for rec in records:
        did = rec.get("divaID")
        if did and did not in unique:
            unique[did] = rec
    return unique


def extract_text(rec: dict) -> str:
    """Combines titles, abstracts (eng + swe), and keywords (eng + swe) for classification."""
    parts: list[str] = []

    for key in ("Title", "Alternative title"):
        t_obj = rec.get(key, {})
        if isinstance(t_obj, dict):
            main_t = (t_obj.get("Main title") or "").strip()
            sub_t = (t_obj.get("Subtitle") or "").strip()
            if main_t:
                parts.append(main_t)
            if sub_t:
                parts.append(sub_t)
        elif isinstance(t_obj, str) and t_obj.strip():
            parts.append(t_obj.strip())

    abs_obj = rec.get("abstracts", {})
    if isinstance(abs_obj, dict):
        for lang in ("eng", "swe"):
            if abs_obj.get(lang):
                parts.append(abs_obj[lang].strip())
    else:
        for lang in ("eng", "swe"):
            if rec.get(lang):
                parts.append(rec[lang].strip())

    kw_obj = rec.get("keywords", {})
    if isinstance(kw_obj, dict):
        for lang in ("eng", "swe"):
            if kw_obj.get(lang):
                parts.append(kw_obj[lang].strip())
    elif isinstance(kw_obj, str) and kw_obj.strip():
        parts.append(kw_obj.strip())

    return "\n\n".join(parts)


class LexicalScorer:
    """Wraps sdg_classifier_dual_language.build_dual_language_term_index + scan_text_for_sdgs."""

    def __init__(self) -> None:
        if not hasattr(lex_mod, "args"):
            lex_mod.args = types.SimpleNamespace(verbose=False)
        self.term_index = lex_mod.build_dual_language_term_index()
        self.scan_fn = lex_mod.scan_text_for_sdgs
        self.sig = inspect.signature(self.scan_fn)


    def predict(self, rec: dict, top_k: int = 3, min_hits: int = 2) -> list[int]:
        text = extract_text(rec)
        if hasattr(lex_mod, "clean_text_artifacts"):
            text = lex_mod.clean_text_artifacts(text)

        kwargs = {}
        params = self.sig.parameters
        if "term_index" in params:
            kwargs["term_index"] = self.term_index
        elif "index" in params:
            kwargs["index"] = self.term_index
        if "top_k" in params:
            kwargs["top_k"] = top_k
        if "min_hits" in params:
            kwargs["min_hits"] = min_hits

        if "text" in params:
            res = self.scan_fn(text=text, **kwargs)
        elif len(params) >= 2 and "term_index" not in kwargs and "index" not in kwargs:
            res = self.scan_fn(text, self.term_index, **kwargs)
        else:
            res = self.scan_fn(text, **kwargs)

        # Normalize return structure
        if isinstance(res, tuple):
            # e.g., (counts_counter, matched_terms_dict) or (ranked_list, ...)
            first = res[0]
            if isinstance(first, dict):
                ranked = [
                    sdg
                    for sdg, cnt in sorted(first.items(), key=lambda kv: (-kv[1], int(kv[0])))
                    if cnt >= min_hits
                ]
                return [int(s) for s in ranked[:top_k]]
            items = first
        elif isinstance(res, dict):
            if "top_sdgs" in res or "predictions" in res or "sdgs" in res:
                items = res.get("top_sdgs") or res.get("predictions") or res.get("sdgs") or []
            else:
                # Mapping {sdg: hit_count}
                ranked = [
                    sdg
                    for sdg, cnt in sorted(res.items(), key=lambda kv: (-kv[1], int(kv[0])))
                    if cnt >= min_hits
                ]
                return [int(s) for s in ranked[:top_k]]
        else:
            items = res

        ranked_out: list[int] = []
        for item in items:
            if isinstance(item, dict):
                val = item.get("sdg") or item.get("goal") or item.get("id")
                hits = item.get("hits", item.get("count", min_hits))
                if val is not None and hits >= min_hits:
                    ranked_out.append(int(val))
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                if item[1] >= min_hits:
                    ranked_out.append(int(item[0]))
            elif isinstance(item, int):
                ranked_out.append(item)
        return ranked_out[:top_k]


def parse_author_sdgs(rec: dict) -> set[int]:
    sdgs: set[int] = set()
    raw_sdg = rec.get("SDGs") or rec.get("SDG") or rec.get("sdgs") or rec.get("sdg") or []
    if isinstance(raw_sdg, str):
        items = re.split(r"[,;\s]+", raw_sdg.strip())
    elif isinstance(raw_sdg, int):
        items = [str(raw_sdg)]
    elif isinstance(raw_sdg, list):
        items = raw_sdg
    else:
        items = []

    for item in items:
        text = item.get("id", "") if isinstance(item, dict) else str(item)
        for m in re.finditer(r"(?:sdg[/\s_-]*|^)(\d{1,2})\b", text, re.IGNORECASE):
            val = int(m.group(1))
            if 1 <= val <= 17:
                sdgs.add(val)
    return sdgs

def load_openalex_scores(path: Path) -> dict[str, dict]:
    by_suffix = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            digits = row["work_id"].lstrip("W")
            suffix = digits[1:] if digits.startswith("2") and len(digits) > 6 else digits
            by_suffix[suffix] = row
    return by_suffix


def eval_pair(name: str, gold_sets: list[set[int]], pred_sets: list[set[int]], top1_preds: list[int | None]) -> None:
    active = [(g, p, t1) for g, p, t1 in zip(gold_sets, pred_sets, top1_preds) if g]
    n = len(active)
    if n == 0:
        print(f"\n=== {name}: No active ground-truth records ===")
        return

    top1_ok = sum(1 for g, _, t1 in active if t1 in g)
    overlap = sum(1 for g, p, _ in active if g & p)
    full_rec = sum(1 for g, p, _ in active if g.issubset(p))
    exact = sum(1 for g, p, _ in active if g == p)
    abstain = sum(1 for _, p, _ in active if not p)
    jacc = float(np.mean([len(g & p) / len(g | p) for g, p, _ in active]))

    tp = sum(len(g & p) for g, p, _ in active)
    fp = sum(len(p - g) for g, p, _ in active)
    fn = sum(len(g - p) for g, p, _ in active)
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0

    print(f"\n=== {name} (N_active={n}) ===")
    print(f"  Top-1 in Ref Set : {top1_ok:3d}/{n} ({100*top1_ok/n:5.1f}%)")
    print(f"  Any Overlap      : {overlap:3d}/{n} ({100*overlap/n:5.1f}%)")
    print(f"  Full Recall      : {full_rec:3d}/{n} ({100*full_rec/n:5.1f}%)")
    print(f"  Exact Set Match  : {exact:3d}/{n} ({100*exact/n:5.1f}%)")
    print(f"  Abstention       : {abstain:3d}/{n} ({100*abstain/n:5.1f}%)")
    print(f"  Mean Jaccard     : {jacc:.4f}")
    print(f"  Micro P / R / F1 : {100*prec:5.1f}% / {100*rec:5.1f}% / {100*f1:5.1f}%")


def main() -> None:
    global args
    diva = load_diva_records(Path("/tmp/all-with-SDGs.json"))
    oa = load_openalex_scores(Path("/tmp/scores.jsonl"))
    scorer = LexicalScorer()

    author_sets, oa_sets, oa_top3_sets, lex_sets = [], [], [], []
    oa_top1, lex_top1 = [], []

    for did, rec in diva.items():
        suffix = did.split(":", 1)[-1]
        if suffix not in oa:
            continue
        oa_row = oa[suffix]
        scores_map = {int(k): float(v) for k, v in oa_row["scores"].items()}
        ranked_oa = sorted(scores_map.items(), key=lambda kv: (-kv[1], kv[0]))

        a_set = parse_author_sdgs(rec)
        o_set = {g for g, s in ranked_oa if s >= 0.4}
        o_top3 = {g for g, s in ranked_oa[:3] if s >= 0.4}

        l_ranked = scorer.predict(rec, top_k=3, min_hits=2)
        l_set = set(l_ranked)

        author_sets.append(a_set)
        oa_sets.append(o_set)
        oa_top3_sets.append(o_top3)
        lex_sets.append(l_set)
        oa_top1.append(ranked_oa[0][0] if ranked_oa[0][1] >= 0.4 else None)
        lex_top1.append(l_ranked[0] if l_ranked else None)

    print(f"Matched records: {len(author_sets)}")
    eval_pair("OpenAlex (score>=0.4) vs. DiVA Author Labels", author_sets, oa_sets, oa_top1)
    eval_pair("Dual-Language Lexical vs. DiVA Author Labels", author_sets, lex_sets, lex_top1)
    eval_pair("Dual-Language Lexical vs. OpenAlex (score>=0.4)", oa_sets, lex_sets, lex_top1)
    eval_pair("Dual-Language Lexical vs. OpenAlex (Top-3 >=0.4)", oa_top3_sets, lex_sets, lex_top1)


if __name__ == "__main__":
    main()
