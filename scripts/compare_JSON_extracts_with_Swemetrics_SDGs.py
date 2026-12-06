#!/usr/bin/env python3.11
# -*- coding: utf-8 -*-
# -*- mode: python; python-indent-offset: 4 -*-
"""
compare_JSON_extracts_with_Swemetrics_SDGs.py

Compare the data extracted by the Jupyter notebook with the Swemetrics SDG data.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import re
import sys
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdg_classifier_dual_language as clf


def detect_delimiter(csv_path: Path) -> str:
    """Detect whether the OSDG-CD file is tab- or comma-delimited."""
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
    first_line = sample.splitlines()[0] if sample else ""
    if "\t" in first_line and first_line.count("\t") >= first_line.count(","):
        return "\t"
    return ","

def load_unique_records(path: Path) -> list[dict]:
    """Load concatenated JSON objects or a JSON list and deduplicate by divaID."""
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
    return list(unique.values())


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare the data extracted by the Jupyter notebook with the Swemetrics SDG data."
    )
    parser.add_argument(
        "csv_file",
        nargs="?",
        type=Path,
        default=Path("/tmp/kth_sdg_duck.csv"),
        help="Path to Swemetrics data (default: /tmp/kth_sdg_duck.csv)",
    )

    parser.add_argument(
        "json_file",
        nargs="?",
        type=Path,
        default=Path("/tmp/all-with-SDGs.json"),
        help="Path to Swemetrics data (default: /tmp/all-with-SDGs.json)",
    )

    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print lots of information",
    )

    args = parser.parse_args()

    if not args.csv_file.is_file():
        sys.exit(f"Error: Swemetrics file '{args.csv_file}' not found.")

    delimiter = detect_delimiter(args.csv_file)

    malformed_rows = 0
    number_of_csv_rows=0
    extracted_swemetrics_records=dict()

    with open(args.csv_file, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delimiter)
        for row_idx, row in enumerate(reader, 1):
            if args.verbose:
                print(f"{row_idx=}, {row=}")
            try:
                record_id  = int(str(row["record_id"]).strip())
                target_sdg = int(str(row["sdg_id"]).strip())
                if len(row["score"]) > 0:
                    score = float(row["score"])
                else:
                    # for the native SDGs, there is no score, so set it to zero
                    score = 0
                source = str(row["source"]).strip()
                # note the field name is "classified" and not "classified_at"
                classified_at = str(row["classified"]).strip()
            except (KeyError, ValueError, TypeError):
                print(f"malformed row: {row=}")
                malformed_rows += 1
                continue

            if not (1 <= target_sdg <= 17):
                malformed_rows += 1
                continue

            existing_sdgs=set()
            if extracted_swemetrics_records.get(record_id):
                existing_sdgs=extracted_swemetrics_records[record_id].get('sdgs')

            existing_sdgs.add(target_sdg)
            extracted_swemetrics_records[record_id]={'sdgs': existing_sdgs,
                                                     'score': score,
                                                     'source': source,
                                                     'classified_at': classified_at
                                                     }
            number_of_csv_rows += 1
            if args.verbose:
                print(f"{record_id=}\t{extracted_swemetrics_records[record_id]=}")

    print(f"{malformed_rows=}")
    print(f"{number_of_csv_rows=}")
    if not args.json_file.is_file():
        sys.exit(f"Error: JSON file '{args.json_file}' not found.")

    # Check if the content is valid JSON regardless of file extension
    records = load_unique_records(args.json_file)
    print(f"Loaded {len(records)} unique divaID records.\n")

    extracted_diva_records=dict()
    unique_diva_ids=set()
    for item in records:
        diva_id = item.get("divaID")
        diva_sdgs = item.get("SDGs")
        if args.verbose:
            print(f"{diva_id=}\t{diva_sdgs=}")
        if diva_id.startswith("diva2"):
            prefix, id = diva_id.split(':')
            if args.verbose:
                print(f"{prefix=}, {id=}")
        extracted_diva_records[int(id)] = {int(x) for x in diva_sdgs.split(",") if x.strip()}
        unique_diva_ids.add(int(id))
        if args.verbose:
            print(f"{extracted_diva_records[int(id)]=}")

    number_of_entries_with_matching_sdgs=0
    number_of_entries_with_nonmatching_sdgs=0
    entries_with_nonmatching_sdgs=[]

    number_of_native_entries=0
    native_entries = set()
    number_of_native_entries_with_matching_sdgs = 0

    for record_id, record in extracted_swemetrics_records.items():
        if args.verbose:
            print(f"{record_id=}\t{record}")
        diva_sdgs=extracted_diva_records.get(record_id)
        if record['source'] == 'native':
            number_of_native_entries += 1
            native_entries.add(record_id)
            if args.verbose:
                print(f"{record_id}: {diva_sdgs=} versus {record['sdgs']=}")
        if diva_sdgs:
            if record['sdgs'] == diva_sdgs:
                # matching
                number_of_entries_with_matching_sdgs += 1
                if record['source'] == 'native':
                    number_of_native_entries_with_matching_sdgs += 1
                else:
                    print(f"{record['source']} matching {record_id}:\t{diva_sdgs} versus {record['sdgs']}")
            else:
                number_of_entries_with_nonmatching_sdgs  += 1
                if record['source'] == 'native':
                    print(f"{record['source']} nonmatching {record_id}:\t{diva_sdgs} versus {record['sdgs']}")
                else:
                    print(f"{record['source']} nonmatching {record_id}:\t{diva_sdgs} versus {record['sdgs']}")
                entries_with_nonmatching_sdgs.append(record_id)

    print(f"{len(unique_diva_ids)=}")
    print(f"{number_of_native_entries=}")
    print(f"{len(native_entries)=}")
    print(f"{number_of_entries_with_matching_sdgs=}")
    print(f"{number_of_entries_with_nonmatching_sdgs=}")
    print(f"{entries_with_nonmatching_sdgs=}")
    print(f"{number_of_native_entries_with_matching_sdgs=}")

    print(f"{native_entries.difference(unique_diva_ids)=} ")
    print(f"{unique_diva_ids.difference(native_entries)=} ")

if __name__ == "__main__":
    main()
