#!/usr/bin/env python3
"""Prepare balanced translation chunks and merge completed chunks into per-file translations."""

import argparse
import json
import re
from pathlib import Path


def is_file_translated(extracted_dir: Path, translated_dir: Path, stem: str) -> bool:
    ef = extracted_dir / f"{stem}.json"
    tf = translated_dir / f"{stem}.json"
    if not ef.exists() or not tf.exists():
        return False
    edata = json.loads(ef.read_text(encoding="utf-8"))
    tdata = json.loads(tf.read_text(encoding="utf-8"))
    return len(tdata.get("translations", {})) >= edata["block_count"]


def load_done_translations(chunks_done_dir: Path) -> dict[str, str]:
    merged: dict[str, str] = {}
    if not chunks_done_dir.exists():
        return merged
    for cf in sorted(chunks_done_dir.glob("*.json")):
        try:
            data = json.loads(cf.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "translations" in data and isinstance(data["translations"], list):
                for item in data["translations"]:
                    merged[item["key"]] = item["zh"]
            elif isinstance(data, dict):
                merged.update({k: v for k, v in data.items() if isinstance(v, str)})
        except Exception as e:
            print(f"[warn] Skipping malformed chunk {cf.name}: {e}")
    return merged


def prepare(work_dir: Path, max_words: int, max_blocks: int, small_threshold: int):
    extracted_dir = work_dir / "extracted"
    translated_dir = work_dir / "translated"
    todo_dir = work_dir / "chunks_todo"
    done_dir = work_dir / "chunks_done"
    todo_dir.mkdir(parents=True, exist_ok=True)
    done_dir.mkdir(parents=True, exist_ok=True)

    # Clear old todo files so only remaining chunks appear
    for old in todo_dir.glob("*.json"):
        old.unlink()

    manifest = json.loads((extracted_dir / "manifest.json").read_text(encoding="utf-8"))
    done_map = load_done_translations(done_dir)

    chunks = []
    small_bundle = []
    small_words = 0
    bundle_idx = 0

    def flush_small():
        nonlocal small_bundle, small_words, bundle_idx
        if not small_bundle:
            return
        chunks.append(
            {
                "chunk_id": f"bundle_{bundle_idx:02d}",
                "label": f"Small items bundle {bundle_idx + 1}",
                "items": small_bundle,
            }
        )
        small_bundle = []
        small_words = 0
        bundle_idx += 1

    for m in manifest:
        stem = m["stem"]
        if is_file_translated(extracted_dir, translated_dir, stem):
            continue
        edata = json.loads((extracted_dir / f"{stem}.json").read_text(encoding="utf-8"))
        if edata["word_count"] <= small_threshold:
            for b in edata["blocks"]:
                bw = len(re.sub(r"\{\{FN:\d+\}\}|</?em>", "", b["source"]).split())
                if small_bundle and (small_words + bw > max_words or len(small_bundle) >= max_blocks + 5):
                    flush_small()
                small_bundle.append({"key": f"{stem}:{b['id']}", "tag": b["tag"], "source": b["source"]})
                small_words += bw
        else:
            flush_small()
            cur = []
            cur_w = 0
            cidx = 0
            for b in edata["blocks"]:
                bw = len(re.sub(r"\{\{FN:\d+\}\}|</?em>", "", b["source"]).split())
                if cur and (cur_w + bw > max_words or len(cur) >= max_blocks):
                    chunks.append({"chunk_id": f"{stem}__c{cidx:02d}", "label": f"{stem} part {cidx + 1}", "items": cur})
                    cur = []
                    cur_w = 0
                    cidx += 1
                cur.append({"key": f"{stem}:{b['id']}", "tag": b["tag"], "source": b["source"]})
                cur_w += bw
            if cur:
                chunks.append({"chunk_id": f"{stem}__c{cidx:02d}", "label": f"{stem} part {cidx + 1}", "items": cur})
    flush_small()

    pending = 0
    skipped = 0
    for c in chunks:
        expected = {it["key"] for it in c["items"]}
        if expected.issubset(done_map.keys()):
            skipped += 1
            continue
        (todo_dir / f"{c['chunk_id']}.json").write_text(
            json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        pending += 1

    print(f"Chunks prepared: {pending} pending in {todo_dir} ({skipped} already cached in {done_dir})")


def merge(work_dir: Path):
    extracted_dir = work_dir / "extracted"
    translated_dir = work_dir / "translated"
    done_dir = work_dir / "chunks_done"
    translated_dir.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((extracted_dir / "manifest.json").read_text(encoding="utf-8"))
    done_map = load_done_translations(done_dir)

    completed = 0
    incomplete = []
    for m in manifest:
        stem = m["stem"]
        if is_file_translated(extracted_dir, translated_dir, stem):
            completed += 1
            continue
        edata = json.loads((extracted_dir / f"{stem}.json").read_text(encoding="utf-8"))
        fmap = {}
        for b in edata["blocks"]:
            k = f"{stem}:{b['id']}"
            if k in done_map:
                fmap[str(b["id"])] = done_map[k]
        if len(fmap) == edata["block_count"]:
            (translated_dir / f"{stem}.json").write_text(
                json.dumps({"stem": stem, "translations": fmap}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            completed += 1
        else:
            incomplete.append((stem, len(fmap), edata["block_count"]))

    print(f"Merged: {completed}/{len(manifest)} files complete.")
    if incomplete:
        print(f"Incomplete ({len(incomplete)}): {incomplete[:10]}")


def main():
    parser = argparse.ArgumentParser(description="Prepare or merge translation chunks.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prepare")
    p_prep.add_argument("--work-dir", required=True)
    p_prep.add_argument("--max-words", type=int, default=2200)
    p_prep.add_argument("--max-blocks", type=int, default=32)
    p_prep.add_argument("--small-threshold", type=int, default=500)

    p_merge = sub.add_parser("merge")
    p_merge.add_argument("--work-dir", required=True)

    args = parser.parse_args()
    wd = Path(args.work_dir).expanduser()
    if args.cmd == "prepare":
        prepare(wd, args.max_words, args.max_blocks, args.small_threshold)
    elif args.cmd == "merge":
        merge(wd)


if __name__ == "__main__":
    main()
