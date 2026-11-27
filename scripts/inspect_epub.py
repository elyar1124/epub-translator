#!/usr/bin/env python3
"""Inspect an EPUB's chapters, word counts, leaf block tags, and CSS/OPF/NCX structure."""

import argparse
import os
import zipfile
from collections import Counter
from bs4 import BeautifulSoup

BLOCK_TAGS = ("h1", "h2", "h3", "h4", "p", "blockquote")


def main():
    parser = argparse.ArgumentParser(description="Inspect an EPUB file structure.")
    parser.add_argument("--epub", required=True, help="Path to source .epub file")
    args = parser.parse_args()

    path = os.path.expanduser(args.epub)
    print(f"EPUB: {path} ({os.path.getsize(path) / 1024 / 1024:.2f} MB)")

    with zipfile.ZipFile(path, "r") as zf:
        meta_files = [n for n in zf.namelist() if n.endswith((".css", ".opf", ".ncx"))]
        print(f"CSS/OPF/NCX: {meta_files}")

        docs = sorted(n for n in zf.namelist() if n.endswith((".xhtml", ".html", ".htm")))
        total_w = 0
        total_b = 0
        tag_counts = Counter()

        for i, n in enumerate(docs):
            raw = zf.read(n).decode("utf-8", errors="replace")
            soup = BeautifulSoup(raw, "html.parser")
            w = len(soup.get_text(" ", strip=True).split())
            leaf_blocks = [
                el
                for el in soup.find_all(BLOCK_TAGS)
                if el.find(BLOCK_TAGS) is None and el.get_text(strip=True)
            ]
            b = len(leaf_blocks)
            h = soup.find(["h1", "h2", "h3", "title"])
            ht = h.get_text(" ", strip=True)[:60] if h else ""
            total_w += w
            total_b += b
            if not any(k in n.lower() for k in ("note", "index", "bib", "nav", "cover", "title")):
                for el in leaf_blocks:
                    tag_counts[el.name] += 1
            print(f"{i:02d} | {n:50s} | words={w:6d} | blocks={b:4d} | {ht}")

        print(f"TOTAL: docs={len(docs)}, words={total_w:,}, blocks={total_b:,}")
        print(f"Main body leaf tags: {dict(tag_counts)}")


if __name__ == "__main__":
    main()
