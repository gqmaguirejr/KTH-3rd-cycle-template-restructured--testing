#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
"""
sweep_ssif_thresholds.py

Sweep tau through a range - when looking at the output from batch_compare_ssif_dual_language.py
"""
import json
import numpy as np

with open("ssif_swepub_dual_lang_results-t0.28.json", "r", encoding="utf-8") as f:
    records = json.load(f)

bilingual = [r for r in records if r.get("lang_status") == "both"]
n = len(bilingual)
print(f"Loaded {n} bilingual records.\n")

def evaluate(level, mode, tau, skip_empty_gold=True):
    gold_key = f"gold_{level}"
    pred_key = {
        "eng_only": f"pred_{level}_eng",
        "swe_only": f"pred_{level}_swe",
        "combined": f"pred_{level}",
    }[mode]

    subset = (
        [r for r in bilingual if r.get(gold_key)]
        if skip_empty_gold
        else bilingual
    )
    m = len(subset)
    if m == 0:
        return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0

    tp = fp = fn = 0
    for r in subset:
        gold = set(str(c) for c in r.get(gold_key, []))
        preds = {str(k) for k, v in r.get(pred_key, {}).items() if v >= tau}
        tp += len(gold & preds)
        fp += len(preds - gold)
        fn += len(gold - preds)

    p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    r_val = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * p * r_val / (p + r_val) if (p + r_val) > 0 else 0.0
    del_per = fp / m
    add_per = fn / m
    edits = del_per + add_per
    return p, r_val, f1, del_per, add_per, edits, m


taus = np.round(np.arange(0.15, 0.46, 0.02), 2)

for level in [3, 5]:
    m_count = evaluate(level, "eng_only", taus[0])[6]
    print(f"================ LEVEL {level} SWEEP (n={m_count}) ================")
    header = f"{'tau':>5} | {'eng F1':>7} {'eng Ed':>7} | {'swe F1':>7} {'swe Ed':>7} | {'comb P':>7} {'comb R':>7} {'comb F1':>8} {'comb Del':>8} {'comb Add':>8} {'comb Ed':>8}"
    print(header)
    print("-" * len(header))

    best = {m: {"max_f1": (0, 0), "min_ed": (999, 0)} for m in ["eng_only", "swe_only", "combined"]}

    for tau in taus:
        res = {m: evaluate(level, m, tau) for m in ["eng_only", "swe_only", "combined"]}
        for m in best:
            f1, ed = res[m][2], res[m][5]
            if f1 > best[m]["max_f1"][0]:
                best[m]["max_f1"] = (f1, tau)
            if ed < best[m]["min_ed"][0]:
                best[m]["min_ed"] = (ed, tau)

        ep, er, ef1, edel, eadd, eed, _ = res["eng_only"]
        sp, sr, sf1, sdel, sadd, sed, _ = res["swe_only"]
        cp, cr, cf1, cdel, cadd, ced, _ = res["combined"]
        print(f"{tau:5.2f} | {ef1*100:6.1f}% {eed:7.3f} | {sf1*100:6.1f}% {sed:7.3f} | {cp*100:6.1f}% {cr*100:6.1f}% {cf1*100:7.1f}% {cdel:8.3f} {cadd:8.3f} {ced:8.3f}")


    print("\nOptimal Operating Points:")
    for m, stats in best.items():
        print(f"  {m:8s} -> Max F1: {stats['max_f1'][0]*100:5.1f}% at tau={stats['max_f1'][1]:.2f} | Min Edits: {stats['min_ed'][0]:.3f} at tau={stats['min_ed'][1]:.2f}")
    print()
