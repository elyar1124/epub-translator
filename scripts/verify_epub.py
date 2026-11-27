#!/usr/bin/env python3
"""Verify completeness, XML well-formedness, and footnote integrity of a translated EPUB."""

import argparse
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Verify translated EPUB integrity and XML.")
    parser.add_argument("--work-dir", required=True, help="Working directory with extracted/ and translated/")
    parser.add_argument("--epub", required=True, help="Path to built output .epub")
    args = parser.parse_args()

    work_dir = Path(args.work_dir).expanduser()
    epub_path = Path(args.epub).expanduser()

    manifest = json.loads((work_dir / "extracted/manifest.json").read_text(encoding="utf-8"))
    total_blocks = 0
    translated_blocks = 0
    empty_blocks = 0
    missing_files = []
    zh_chars = 0

    for m in manifest:
        stem = m["stem"]
        total_blocks += m["block_count"]
        tf = work_dir / "translated" / f"{stem}.json"
        if not tf.exists():
            missing_files.append(stem)
            continue
        tdata = json.loads(tf.read_text(encoding="utf-8")).get("translations", {})
        translated_blocks += len(tdata)
        for v in tdata.values():
            if not v or not v.strip():
                empty_blocks += 1
            zh_chars += len(re.findall(r"[\u4e00-\u9fff]", v))

    xml_checked = 0
    xml_errs = []
    stray_placeholders = []

    with zipfile.ZipFile(epub_path, "r") as zf:
        for name in zf.namelist():
            if name.endswith((".xhtml", ".ncx")):
                xml_checked += 1
                raw = zf.read(name).decode("utf-8", errors="replace")
                try:
                    ET.fromstring(raw)
                except Exception as e:
                    xml_errs.append((name, str(e)))
                if "{{FN:" in raw:
                    stray_placeholders.append(name)

    print(f"Files translated: {len(manifest) - len(missing_files)}/{len(manifest)}")
    print(f"Blocks translated: {translated_blocks}/{total_blocks} (empty: {empty_blocks})")
    print(f"Total CJK characters: {zh_chars:,}")
    print(f"EPUB size: {epub_path.stat().st_size / 1024 / 1024:.2f} MB")
    print(f"XHTML/NCX XML check: {xml_checked} checked, {len(xml_errs)} errors")
    print(f"Stray {{{{FN:}}}} placeholders: {len(stray_placeholders)}")

    if missing_files:
        print(f"[FAIL] Missing translated files: {missing_files[:10]}")
    if xml_errs:
        for e in xml_errs[:5]:
            print(f"[FAIL] XML error: {e}")
    if stray_placeholders:
        print(f"[FAIL] Stray placeholders in: {stray_placeholders[:5]}")

    if missing_files or xml_errs or stray_placeholders or empty_blocks or translated_blocks < total_blocks:
        sys.exit(1)
    print("ALL CHECKS PASSED!")


if __name__ == "__main__":
    main()
