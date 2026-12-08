#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
# -*- mode: python; python-indent-offset: 4 -*-
"""
compare_dual_language_classifier_to_AlmaSDG.py

Evaluates sdg_classifier_dual_language.py against an Alma SDG spreadsheet/CSV
(default: /tmp/alma_sdg.csv) containing multi-label boolean SDG assignments.

Columns expected in /tmp/alma_sdg.csv:
  - handle: persistent handle/identifier of the publication
  - title: publication title
  - abstract: publication abstract
  - keywords: publication keywords
  - sdg 01 .. sdg 17: boolean flags indicating assigned SDGs (e.g., True/False, 1/0, Yes/No)
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections import defaultdict
import csv
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import sys
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdg_classifier_dual_language as clf

# Worker-local compiled state
_WORKER_SCANNER: "CombinedDualLanguageScanner | None" = None

TRUTHY_STRINGS = {"true", "t", "1", "yes", "y", "x", "on", "sant", "ja"}
FALSY_STRINGS = {"", "false", "f", "0", "no", "n", "off", "none", "null", "na", "n/a", "nan", "falskt", "nej"}


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def parse_bool_flag(val: object) -> bool:
    """Interprets boolean values in columns 'sdg 01' .. 'sdg 17'."""
    if isinstance(val, bool):
        return val
    if val is None:
        return False
    s = str(val).strip().lower()
    if s in TRUTHY_STRINGS:
        return True
    if s in FALSY_STRINGS:
        return False
    try:
        return float(s) != 0.0
    except ValueError:
        return False


class CombinedDualLanguageScanner:
    """
    O(N) multi-pattern trie scanner for Track 1 (acronyms), Track 2 (phrases),
    AND literal STRINGS terms, with lazy short-circuit evaluation for wildcard
    STRINGS clauses.
    """

    def __init__(self) -> None:
        clf.args = argparse.Namespace(verbose=False)

        # Build Track 1 Trie (case-sensitive acronyms -> list of (sdg_num, acr))
        self.acr_trie: dict = {}
        for sdg_num, acrs in clf.ACRONYMS_SDG_TERMS.items():
            for acr in set(acrs):
                node = self.acr_trie
                for ch in acr:
                    node = node.setdefault(ch, {})
                node.setdefault("$", []).append((sdg_num, acr))

        # Build Track 2 Trie (case-insensitive standard phrases) + custom regexes
        sdg_terms = clf.build_dual_language_term_index()
        self.phrase_trie: dict = {}
        self.custom_patterns: dict[int, list[tuple[str, re.Pattern[str]]]] = {
            i: [] for i in range(1, 18)
        }

        for sdg_num, terms in sdg_terms.items():
            for phrase in terms:
                if len(phrase) < 3:
                    continue
                if (sdg_num, phrase) in clf.CUSTOM_TERM_REGEX:
                    self.custom_patterns[sdg_num].append(
                        (phrase, re.compile(clf.CUSTOM_TERM_REGEX[(sdg_num, phrase)]))
                    )
                else:
                    p_low = phrase.lower()
                    is_prefix = (" " not in p_low and len(p_low) >= 6)
                    node = self.phrase_trie
                    for ch in p_low:
                        node = node.setdefault(ch, {})
                    node.setdefault("$", []).append((sdg_num, phrase, is_prefix))

        # Track 3: Deduplicate STRINGS OR-clauses & index pure literals into a Trie
        unique_clause_patterns: dict[str, int] = {}
        self.clause_is_pure_literal: list[bool] = []
        self.clause_fallback_regex: list[re.Pattern[str] | None] = []
        self.strings_literal_trie: dict = {}
        self.strings_rule_ids: dict[int, list[tuple[str, tuple[int, ...]]]] = {}

        for sdg_num, rules in clf.COMPILED_STRINGS_RULES.items():
            rule_entries = []
            for r in rules:
                c_ids = []
                for cpat in r["clauses"]:
                    pat_key = cpat.pattern
                    cid = unique_clause_patterns.get(pat_key)
                    if cid is None:
                        cid = len(self.clause_is_pure_literal)
                        unique_clause_patterns[pat_key] = cid

                        # Try decomposing simple word-bounded literal alternations: \b(?:foo|bar)\b or \bfoo\b
                        m_group = re.fullmatch(r"\\b\(\?:([^()]+)\)\\b", pat_key)
                        raw_alts = m_group.group(1).split("|") if m_group else [pat_key]
                        literals = []
                        all_lit = True
                        for alt in raw_alts:
                            m_lit = re.fullmatch(r"(?:\\b)?([a-z0-9 \-]+)(?:\\b)?", alt.lower())
                            if m_lit:
                                literals.append(m_lit.group(1))
                            else:
                                all_lit = False
                                break

                        if all_lit and literals:
                            self.clause_is_pure_literal.append(True)
                            self.clause_fallback_regex.append(None)
                            for lit in literals:
                                node = self.strings_literal_trie
                                for ch in lit:
                                    node = node.setdefault(ch, {})
                                node.setdefault("$", []).append(cid)
                        else:
                            self.clause_is_pure_literal.append(False)
                            self.clause_fallback_regex.append(cpat)

                    c_ids.append(cid)
                # Order clauses so pure-literal (O(1) lookup) clauses are checked first
                c_ids.sort(key=lambda idx: 0 if self.clause_is_pure_literal[idx] else 1)
                rule_entries.append((r["raw"], tuple(c_ids)))
            self.strings_rule_ids[sdg_num] = rule_entries

    @staticmethod
    def _scan_acr_trie(trie: dict, text: str) -> dict[int, Counter[str]]:
        out: dict[int, Counter[str]] = defaultdict(Counter)
        n = len(text)
        for i in range(n):
            if i > 0 and _is_word_char(text[i - 1]):
                continue
            node = trie
            j = i
            while j < n and text[j] in node:
                node = node[text[j]]
                j += 1
                if "$" in node and (j == n or not _is_word_char(text[j])):
                    for sdg_num, acr in node["$"]:
                        out[sdg_num][acr] += 1
        return out

    @staticmethod
    def _scan_phrase_trie(trie: dict, lower_text: str) -> dict[int, Counter[str]]:
        out: dict[int, Counter[str]] = defaultdict(Counter)
        n = len(lower_text)
        for i in range(n):
            if i > 0 and _is_word_char(lower_text[i - 1]):
                continue
            node = trie
            j = i
            while j < n and lower_text[j] in node:
                node = node[lower_text[j]]
                j += 1
                if "$" in node:
                    end_ok = (j == n or not _is_word_char(lower_text[j]))
                    for sdg_num, phrase, is_prefix in node["$"]:
                        if is_prefix or end_ok:
                            out[sdg_num][phrase] += 1
        return out

    @staticmethod
    def _scan_strings_lit_trie(trie: dict, lower_text: str, matched_cids: set[int]) -> None:
        n = len(lower_text)
        for i in range(n):
            if i > 0 and _is_word_char(lower_text[i - 1]):
                continue
            node = trie
            j = i
            while j < n and lower_text[j] in node:
                node = node[lower_text[j]]
                j += 1
                if "$" in node and (j == n or not _is_word_char(lower_text[j])):
                    matched_cids.update(node["$"])

    def scan(
        self, raw_text: str
    ) -> tuple[dict[int, int], dict[int, list[tuple[str, int]]], set[int]]:
        text = clf.clean_text_artifacts(raw_text)
        text = unicodedata.normalize("NFC", text)
        text = clf.replace_ligature(text)

        counts: dict[int, int] = {i: 0 for i in range(1, 18)}
        matched_phrases: dict[int, list[tuple[str, int]]] = {i: [] for i in range(1, 18)}

        # Track 1: O(N) Acronym Trie
        acr_hits = self._scan_acr_trie(self.acr_trie, text)
        for sdg_num, c in acr_hits.items():
            counts[sdg_num] += sum(c.values())
            matched_phrases[sdg_num].extend(c.most_common(10))

        # Track 2: O(N) Phrase Trie + Custom Regexes
        lower_text = f" {text.lower()} "
        phrase_hits = self._scan_phrase_trie(self.phrase_trie, lower_text)
        for sdg_num in range(1, 18):
            c = phrase_hits[sdg_num]
            for phrase, cpat in self.custom_patterns[sdg_num]:
                m = len(cpat.findall(lower_text))
                if m > 0:
                    c[phrase] += m
            if c:
                counts[sdg_num] += sum(c.values())
                matched_phrases[sdg_num].extend(c.most_common(10))

        # Track 3: Single-pass literal STRINGS Trie + lazy short-circuit wildcard regexes
        matched_cids: set[int] = set()
        if self.strings_literal_trie:
            self._scan_strings_lit_trie(self.strings_literal_trie, lower_text, matched_cids)

        regex_cache: dict[int, bool] = {}

        def _clause_ok(cid: int) -> bool:
            if self.clause_is_pure_literal[cid]:
                return cid in matched_cids
            res = regex_cache.get(cid)
            if res is None:
                cpat = self.clause_fallback_regex[cid]
                res = bool(cpat.search(lower_text)) if cpat is not None else False
                regex_cache[cid] = res
            return res

        for sdg_num, rule_entries in self.strings_rule_ids.items():
            hits = 0
            rule_matches: list[tuple[str, int]] = []
            for raw_rule, c_ids in rule_entries:
                if all(_clause_ok(cid) for cid in c_ids):
                    hits += 1
                    rule_matches.append((raw_rule, 1))
            if hits > 0:
                counts[sdg_num] += hits
                matched_phrases[sdg_num].extend(rule_matches)

        # Track 4: Explicit author declarations
        explicit_mentions = clf.extract_explicit_sdg_mentions(text)

        return counts, matched_phrases, explicit_mentions


def _init_worker() -> None:
    global _WORKER_SCANNER
    _WORKER_SCANNER = CombinedDualLanguageScanner()


def _process_batch(
    batch: list[tuple[str, str, set[int]]],
    top_k: int,
    min_hits: int,
    collect_csv_rows: bool,
) -> tuple[dict, list[list]]:
    assert _WORKER_SCANNER is not None

    total_rows = 0
    rows_with_assigned = 0
    rows_without_assigned = 0

    # Row-level multi-label comparison metrics (evaluated on rows with >= 1 assigned SDG)
    exact_set_match = 0
    any_overlap_match = 0
    all_assigned_recovered = 0
    top1_in_assigned = 0
    abstain_on_assigned = 0
    zero_evidence_assigned_rows = 0
    jaccard_sum = 0.0
    micro_tp = 0
    micro_fp = 0
    micro_fn = 0

    # Per-SDG contingency counts across all processed rows
    sdg_assigned_support: Counter[int] = Counter()
    sdg_predicted_support: Counter[int] = Counter()
    sdg_tp: Counter[int] = Counter()
    sdg_fp: Counter[int] = Counter()
    sdg_fn: Counter[int] = Counter()
    sdg_top1_tp: Counter[int] = Counter()
    sdg_any_hit_on_assigned: Counter[int] = Counter()
    sdg_zero_hit_on_assigned: Counter[int] = Counter()

    csv_rows: list[list] = []

    for handle, combined_text, assigned_sdgs in batch:
        total_rows += 1
        counts, matched_phrases, explicit_mentions = _WORKER_SCANNER.scan(combined_text)
        ranked = sorted(counts.items(), key=lambda x: x[1], reverse=True)

        inferred_topk = [g for g, c in ranked if c >= min_hits][:top_k]
        if explicit_mentions:
            for g in sorted(explicit_mentions):
                if g not in inferred_topk:
                    inferred_topk.append(g)

        predicted_set = set(inferred_topk)
        top1_sdg = ranked[0][0] if ranked[0][1] >= min_hits else None

        if top1_sdg is not None and top1_sdg in assigned_sdgs:
            sdg_top1_tp[top1_sdg] += 1

        for g in range(1, 18):
            is_assigned = g in assigned_sdgs
            is_predicted = g in predicted_set

            if is_assigned:
                sdg_assigned_support[g] += 1
                if counts[g] > 0:
                    sdg_any_hit_on_assigned[g] += 1
                else:
                    sdg_zero_hit_on_assigned[g] += 1

            if is_predicted:
                sdg_predicted_support[g] += 1

            if is_assigned and is_predicted:
                sdg_tp[g] += 1
            elif is_predicted and not is_assigned:
                sdg_fp[g] += 1
            elif is_assigned and not is_predicted:
                sdg_fn[g] += 1

        if assigned_sdgs:
            rows_with_assigned += 1
            tp = len(assigned_sdgs & predicted_set)
            fp = len(predicted_set - assigned_sdgs)
            fn = len(assigned_sdgs - predicted_set)
            union_sz = len(assigned_sdgs | predicted_set)

            micro_tp += tp
            micro_fp += fp
            micro_fn += fn
            jaccard_sum += (tp / union_sz) if union_sz else 1.0

            if predicted_set == assigned_sdgs:
                exact_set_match += 1
            if tp > 0:
                any_overlap_match += 1
            if assigned_sdgs.issubset(predicted_set):
                all_assigned_recovered += 1
            if top1_sdg is not None and top1_sdg in assigned_sdgs:
                top1_in_assigned += 1
            if not predicted_set:
                abstain_on_assigned += 1
            if any(counts[g] == 0 for g in assigned_sdgs):
                zero_evidence_assigned_rows += 1
        else:
            rows_without_assigned += 1

        if collect_csv_rows:
            match_vec = [counts[g] for g in range(1, 18)]
            focus_goals = sorted(assigned_sdgs | predicted_set)
            term_summaries = []
            for g in focus_goals:
                terms_str = ", ".join(f"{p}:{c}" for p, c in matched_phrases[g][:3])
                if terms_str:
                    term_summaries.append(f"SDG {g}[{terms_str}]")

            tp_list = sorted(assigned_sdgs & predicted_set)
            fp_list = sorted(predicted_set - assigned_sdgs)
            fn_list = sorted(assigned_sdgs - predicted_set)

            csv_rows.append([
                handle,
                ",".join(str(g) for g in sorted(assigned_sdgs)),
                top1_sdg or "",
                ",".join(str(g) for g in inferred_topk),
                ",".join(str(g) for g in sorted(explicit_mentions)),
                ",".join(str(g) for g in tp_list),
                ",".join(str(g) for g in fp_list),
                ",".join(str(g) for g in fn_list),
                json.dumps(match_vec),
                "; ".join(term_summaries),
            ])

    stats = {
        "total_rows": total_rows,
        "rows_with_assigned": rows_with_assigned,
        "rows_without_assigned": rows_without_assigned,
        "exact_set_match": exact_set_match,
        "any_overlap_match": any_overlap_match,
        "all_assigned_recovered": all_assigned_recovered,
        "top1_in_assigned": top1_in_assigned,
        "abstain_on_assigned": abstain_on_assigned,
        "zero_evidence_assigned_rows": zero_evidence_assigned_rows,
        "jaccard_sum": jaccard_sum,
        "micro_tp": micro_tp,
        "micro_fp": micro_fp,
        "micro_fn": micro_fn,
        "sdg_assigned_support": sdg_assigned_support,
        "sdg_predicted_support": sdg_predicted_support,
        "sdg_tp": sdg_tp,
        "sdg_fp": sdg_fp,
        "sdg_fn": sdg_fn,
        "sdg_top1_tp": sdg_top1_tp,
        "sdg_any_hit_on_assigned": sdg_any_hit_on_assigned,
        "sdg_zero_hit_on_assigned": sdg_zero_hit_on_assigned,
    }
    return stats, csv_rows


def detect_delimiter(csv_path: Path) -> str:
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
    first_line = sample.splitlines()[0] if sample else ""
    if "\t" in first_line and first_line.count("\t") >= first_line.count(","):
        return "\t"
    return ","


def resolve_sdg_columns(fieldnames: list[str] | None) -> dict[int, str]:
    """Maps SDG numbers 1..17 to actual header names ('sdg 01' .. 'sdg 17', case-insensitive)."""
    if not fieldnames:
        return {}
    norm_map = {col.strip().lower(): col for col in fieldnames}
    col_for_sdg: dict[int, str] = {}
    for g in range(1, 18):
        candidates = [f"sdg {g:02d}", f"sdg {g}", f"sdg_{g:02d}", f"sdg_{g}", f"sdg{g:02d}", f"sdg{g}"]
        for cand in candidates:
            if cand in norm_map:
                col_for_sdg[g] = norm_map[cand]
                break
    return col_for_sdg


def iter_batches(
    csv_path: Path,
    delimiter: str,
    limit: int,
    batch_size: int = 500,
):
    batch: list[tuple[str, str, set[int]]] = []
    empty_text_rows = 0

    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        sdg_cols = resolve_sdg_columns(reader.fieldnames)
        if len(sdg_cols) < 17:
            missing = [f"sdg {g:02d}" for g in range(1, 18) if g not in sdg_cols]
            sys.exit(f"Error: Missing expected SDG boolean columns in '{csv_path}': {missing}")

        norm_headers = {col.strip().lower(): col for col in (reader.fieldnames or [])}
        handle_col = norm_headers.get("handle", "handle")
        title_col = norm_headers.get("title", "title")
        abstract_col = norm_headers.get("abstract", "abstract")
        keywords_col = norm_headers.get("keywords", "keywords")

        for row_idx, row in enumerate(reader, 1):
            if limit and row_idx > limit:
                break

            handle = (row.get(handle_col) or "").strip()
            title = (row.get(title_col) or "").strip()
            abstract = (row.get(abstract_col) or "").strip()
            keywords = (row.get(keywords_col) or "").strip()

            text_parts = [p for p in (title, keywords, abstract) if p]
            combined_text = ". ".join(text_parts)
            if not combined_text:
                empty_text_rows += 1

            assigned_sdgs = {
                g for g, col_name in sdg_cols.items() if parse_bool_flag(row.get(col_name))
            }

            batch.append((handle, combined_text, assigned_sdgs))
            if len(batch) >= batch_size:
                yield batch, empty_text_rows
                batch = []

    if batch or empty_text_rows:
        yield batch, empty_text_rows


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fast parallel comparison of sdg_classifier_dual_language.py against Alma SDG boolean assignments."
    )
    parser.add_argument(
        "csv_file",
        nargs="?",
        type=Path,
        default=Path("/tmp/alma_sdg.csv"),
        help="Path to Alma SDG CSV/TSV file (default: /tmp/alma_sdg.csv)",
    )
    parser.add_argument("--top-k", type=int, default=3, help="Maximum candidate SDGs inferred per row (default: 3)")
    parser.add_argument("--min-hits", type=int, default=2, help="Minimum keyword hits to infer an SDG (default: 2)")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of rows processed (0 = all)")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    parser.add_argument("--output-csv", type=Path, default=None, help="Optional per-row diagnostic CSV output path")
    parser.add_argument("--json", action="store_true", help="Output summary statistics as JSON")
    args = parser.parse_args()

    if not args.csv_file.is_file():
        sys.exit(f"Error: Alma SDG file '{args.csv_file}' not found.")

    t0 = time.perf_counter()
    delimiter = detect_delimiter(args.csv_file)

    csv_writer = None
    out_fh = None
    if args.output_csv:
        out_fh = open(args.output_csv, "w", encoding="utf-8", newline="")
        csv_writer = csv.writer(out_fh)
        csv_writer.writerow([
            "handle",
            "alma_assigned_sdgs",
            "classifier_top1",
            "classifier_topk",
            "explicit_mentions",
            "true_positives",
            "false_positives",
            "false_negatives",
            "match_vector",
            "matched_terms_summary",
        ])

    totals = Counter()
    jaccard_sum = 0.0
    sdg_assigned_support: Counter[int] = Counter()
    sdg_predicted_support: Counter[int] = Counter()
    sdg_tp: Counter[int] = Counter()
    sdg_fp: Counter[int] = Counter()
    sdg_fn: Counter[int] = Counter()
    sdg_top1_tp: Counter[int] = Counter()
    sdg_any_hit_on_assigned: Counter[int] = Counter()
    sdg_zero_hit_on_assigned: Counter[int] = Counter()
    empty_text_rows = 0

    def task_gen():
        nonlocal empty_text_rows
        for batch, empty_cnt in iter_batches(
            args.csv_file, delimiter, args.limit, batch_size=500
        ):
            empty_text_rows = empty_cnt
            if batch:
                yield (batch, args.top_k, args.min_hits, csv_writer is not None)

    processed = 0
    next_report = 5000

    with mp.Pool(processes=args.workers, initializer=_init_worker) as pool:
        for stats, csv_rows in pool.starmap(_process_batch, task_gen(), chunksize=1):
            for k in (
                "total_rows",
                "rows_with_assigned",
                "rows_without_assigned",
                "exact_set_match",
                "any_overlap_match",
                "all_assigned_recovered",
                "top1_in_assigned",
                "abstain_on_assigned",
                "zero_evidence_assigned_rows",
                "micro_tp",
                "micro_fp",
                "micro_fn",
            ):
                totals[k] += stats[k]
            jaccard_sum += stats["jaccard_sum"]
            sdg_assigned_support.update(stats["sdg_assigned_support"])
            sdg_predicted_support.update(stats["sdg_predicted_support"])
            sdg_tp.update(stats["sdg_tp"])
            sdg_fp.update(stats["sdg_fp"])
            sdg_fn.update(stats["sdg_fn"])
            sdg_top1_tp.update(stats["sdg_top1_tp"])
            sdg_any_hit_on_assigned.update(stats["sdg_any_hit_on_assigned"])
            sdg_zero_hit_on_assigned.update(stats["sdg_zero_hit_on_assigned"])

            if csv_writer and csv_rows:
                csv_writer.writerows(csv_rows)

            processed = totals["total_rows"]
            if not args.json and processed >= next_report:
                print(
                    f"[progress] {processed} rows processed in {time.perf_counter() - t0:.1f}s...",
                    file=sys.stderr,
                    flush=True,
                )
                next_report += 5000

    if out_fh:
        out_fh.close()

    elapsed = time.perf_counter() - t0
    total_rows = totals["total_rows"]
    with_assigned = totals["rows_with_assigned"]
    without_assigned = totals["rows_without_assigned"]

    micro_tp = totals["micro_tp"]
    micro_fp = totals["micro_fp"]
    micro_fn = totals["micro_fn"]
    micro_prec = (micro_tp / (micro_tp + micro_fp)) if (micro_tp + micro_fp) else 0.0
    micro_rec = (micro_tp / (micro_tp + micro_fn)) if (micro_tp + micro_fn) else 0.0
    micro_f1 = (2 * micro_prec * micro_rec / (micro_prec + micro_rec)) if (micro_prec + micro_rec) else 0.0

    per_sdg_rows = []
    macro_f1_vals = []
    for g in range(1, 18):
        sup = sdg_assigned_support[g]
        pred_sup = sdg_predicted_support[g]
        tp = sdg_tp[g]
        fp = sdg_fp[g]
        fn = sdg_fn[g]
        rec = (tp / sup) if sup else 0.0
        prec = (tp / (tp + fp)) if (tp + fp) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        if sup > 0:
            macro_f1_vals.append(f1)
        per_sdg_rows.append({
            "sdg": g,
            "alma_assigned_n": sup,
            "classifier_pred_n": pred_sup,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "top1_tp": sdg_top1_tp[g],
            "recall": round(rec, 4),
            "precision": round(prec, 4),
            "f1": round(f1, 4),
            "any_hit_ge1_on_assigned": sdg_any_hit_on_assigned[g],
            "zero_hit_on_assigned": sdg_zero_hit_on_assigned[g],
        })

    macro_f1 = (sum(macro_f1_vals) / len(macro_f1_vals)) if macro_f1_vals else 0.0

    summary = {
        "csv_file": str(args.csv_file),
        "elapsed_seconds": round(elapsed, 2),
        "workers": args.workers,
        "parameters": {
            "top_k": args.top_k,
            "min_hits": args.min_hits,
        },
        "counts": {
            "total_rows": total_rows,
            "rows_with_assigned_sdgs": with_assigned,
            "rows_without_assigned_sdgs": without_assigned,
            "empty_text_rows": empty_text_rows,
        },
        "multi_label_metrics_on_assigned_rows": {
            "exact_set_match_rate": round(totals["exact_set_match"] / with_assigned, 4) if with_assigned else 0.0,
            "any_overlap_rate": round(totals["any_overlap_match"] / with_assigned, 4) if with_assigned else 0.0,
            "all_assigned_recovered_rate": round(totals["all_assigned_recovered"] / with_assigned, 4) if with_assigned else 0.0,
            "top1_in_assigned_rate": round(totals["top1_in_assigned"] / with_assigned, 4) if with_assigned else 0.0,
            "abstention_rate": round(totals["abstain_on_assigned"] / with_assigned, 4) if with_assigned else 0.0,
            "rows_with_zero_hit_assigned_sdg": totals["zero_evidence_assigned_rows"],
            "mean_jaccard_similarity": round(jaccard_sum / with_assigned, 4) if with_assigned else 0.0,
            "micro_precision": round(micro_prec, 4),
            "micro_recall": round(micro_rec, 4),
            "micro_f1": round(micro_f1, 4),
            "macro_f1_active_sdgs": round(macro_f1, 4),
        },
        "per_sdg": per_sdg_rows,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
        return

    print("=" * 88)
    print("==> Dual-Language Classifier vs. Alma SDG Assignments (/tmp/alma_sdg.csv)")
    print(f"Dataset          : {args.csv_file}")
    print(f"Parameters       : top_k={args.top_k}, min_hits={args.min_hits}, workers={args.workers}")
    print(f"Elapsed Time     : {elapsed:.2f}s")
    print("-" * 88)
    print(f"Total Publications Processed            : {total_rows}")
    print(f"Publications with >=1 Assigned SDG      : {with_assigned}")
    print(f"Publications with 0 Assigned SDGs       : {without_assigned}")
    if empty_text_rows:
        print(f"Publications with Empty Text Fields     : {empty_text_rows}")
    print("-" * 88)

    if with_assigned > 0:
        print("1. Multi-Label Agreement Summary (Publications with >=1 Assigned SDG):")
        print(f"   * Top-1 Prediction in Assigned Set   : {totals['top1_in_assigned']:6d} / {with_assigned} ({100.0 * totals['top1_in_assigned'] / with_assigned:5.1f}%)")
        print(f"   * Any Overlap (>=1 SDG Shared)       : {totals['any_overlap_match']:6d} / {with_assigned} ({100.0 * totals['any_overlap_match'] / with_assigned:5.1f}%)")
        print(f"   * Full Recall (All Assigned Found)   : {totals['all_assigned_recovered']:6d} / {with_assigned} ({100.0 * totals['all_assigned_recovered'] / with_assigned:5.1f}%)")
        print(f"   * Exact Set Match (Pred == Assigned) : {totals['exact_set_match']:6d} / {with_assigned} ({100.0 * totals['exact_set_match'] / with_assigned:5.1f}%)")
        print(f"   * Classifier Abstention (0 goals>=2) : {totals['abstain_on_assigned']:6d} / {with_assigned} ({100.0 * totals['abstain_on_assigned'] / with_assigned:5.1f}%)")
        print(f"   * Rows w/ >=1 Zero-Hit Assigned SDG  : {totals['zero_evidence_assigned_rows']:6d} / {with_assigned} ({100.0 * totals['zero_evidence_assigned_rows'] / with_assigned:5.1f}%)")
        print(f"   * Mean Jaccard Similarity            : {jaccard_sum / with_assigned:.4f}")
        print(f"   * Micro Precision / Recall / F1      : {100.0 * micro_prec:5.1f}% / {100.0 * micro_rec:5.1f}% / {100.0 * micro_f1:5.1f}%")
        print(f"   * Macro F1 (across active SDGs)      : {100.0 * macro_f1:5.1f}%")
        print()

    print("2. Per-SDG Multi-Label Breakdown:")
    print(f"{'SDG':>4} | {'Alma N':>6} | {'Pred N':>6} | {'TP':>5} | {'FP':>5} | {'FN':>5} | {'Prec':>6} | {'Rec':>6} | {'F1':>6} | {'0-Hit':>5}")
    print("-" * 88)
    for r in per_sdg_rows:
        print(
            f"{r['sdg']:>4d} | "
            f"{r['alma_assigned_n']:>6d} | "
            f"{r['classifier_pred_n']:>6d} | "
            f"{r['tp']:>5d} | "
            f"{r['fp']:>5d} | "
            f"{r['fn']:>5d} | "
            f"{100.0 * r['precision']:>5.1f}% | "
            f"{100.0 * r['recall']:>5.1f}% | "
            f"{100.0 * r['f1']:>5.1f}% | "
            f"{r['zero_hit_on_assigned']:>5d}"
        )
    print("-" * 88)
    if args.output_csv:
        print(f"Detailed per-publication CSV written to: {args.output_csv}")
    print("=" * 88)


if __name__ == "__main__":
    main()
