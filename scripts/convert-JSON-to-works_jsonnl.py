#!/usr/bin/env python3.11
import json
from pathlib import Path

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

def pack_work(record_id: str, data: dict) -> dict:
    # 1. Primary and alternative titles
    titles = []
    for key in ("Title", "Alternative title"):
        t_obj = data.get(key, {})
        if isinstance(t_obj, dict):
            main_t = (t_obj.get("Main title") or "").strip()
            sub_t = (t_obj.get("Subtitle") or "").strip()
            if main_t and sub_t:
                titles.append(f"{main_t}: {sub_t}")
            elif main_t:
                titles.append(main_t)
        elif isinstance(t_obj, str) and t_obj.strip():
            titles.append(t_obj.strip())
    title_str = " / ".join(titles)

    # 2. Abstracts (eng + swe)
    parts = []
    abs_obj = data.get("abstracts", {})
    if isinstance(abs_obj, dict):
        for lang in ("eng", "swe"):
            if abs_obj.get(lang):
                parts.append(abs_obj[lang].strip())
    else:
        for lang in ("eng", "swe"):
            if data.get(lang):
                parts.append(data[lang].strip())

    # 3. Keywords appended into the abstract text
    kw_list = []
    kw_obj = data.get("keywords", {})
    if isinstance(kw_obj, dict):
        for lang in ("eng", "swe"):
            if kw_obj.get(lang):
                kw_list.append(kw_obj[lang].strip())
    elif isinstance(kw_obj, str) and kw_obj.strip():
        kw_list.append(kw_obj.strip())

    if kw_list:
        parts.append("Keywords: " + "; ".join(kw_list))

    return {
        "id": record_id,
        "title": title_str,
        "abstract": "\n\n".join(parts),
    }


# Example: convert a single JSON file or a combined JSON dict
input_path = Path("/tmp/all-with-SDGs.json")
#raw = json.loads(input_path.read_text(encoding="utf-8"))
records = load_unique_records(input_path)
print(f"Loaded {len(records)} unique divaID records.\n")

with open("works.jsonl", "w", encoding="utf-8") as out:
    if "Title" in raw or "abstracts" in raw:
        out.write(json.dumps(pack_work(input_path.stem, raw), ensure_ascii=False) + "\n")
    else:
        for doc_id, doc_data in raw.items():
            out.write(json.dumps(pack_work(doc_id, doc_data), ensure_ascii=False) + "\n")
