#!/usr/bin/env python3
"""Generic lossless EPUB block extractor for agent-native translation."""

import argparse
import json
import os
import re
import zipfile
from pathlib import Path
from bs4 import BeautifulSoup, NavigableString, Tag

BLOCK_TAGS = ("h1", "h2", "h3", "h4", "p", "blockquote")

DEFAULT_SKIP_REGEX = (
    r"(?i)(^|[_/\-])("
    r"cover|cvi|title|tp|title_page|nav|navdoc|"
    r"notes|endnotes|nts|footnote|"
    r"bibliography|bib|"
    r"index\d*|"
    r"next-reads|signup"
    r")([_.\-]|$)"
)


def is_leaf_block(el: Tag) -> bool:
    return el.find(BLOCK_TAGS) is None


def clean_and_serialize_block(el: Tag) -> tuple[str, dict[str, str], str, str | None]:
    el_copy = BeautifulSoup(str(el), "html.parser").find(el.name)
    footnotes: dict[str, str] = {}
    leading_anchors: list[str] = []

    # Preserve pagebreaks and empty endnote-phrase anchors (e.g. Y_d1-EndnotePhraseInTextN)
    for sp in list(el_copy.find_all("span")):
        if (
            sp.get("role") == "doc-pagebreak"
            or sp.get("epub:type") == "pagebreak"
            or (sp.get("id", "").startswith("Y_d1-") and not sp.get_text(strip=True))
        ):
            leading_anchors.append(str(sp))
            sp.decompose()

    # Remove Google Books empty anchors; preserve other empty id anchors
    for a in list(el_copy.find_all("a")):
        aid = a.get("id", "")
        if not a.get("href") and not a.get_text(strip=True):
            if not aid.startswith("GBS."):
                leading_anchors.append(str(a))
            a.decompose()

    # Replace <sup><a href="...note...">N</a></sup> with {{FN:k}}
    fn_idx = 0
    for sup in list(el_copy.find_all("sup")):
        a = sup.find("a")
        if a and a.get("href"):
            token = f"{{{{FN:{fn_idx}}}}}"
            footnotes[token] = str(sup)
            sup.replace_with(NavigableString(token))
            fn_idx += 1

    # Replace <a href="...note..."><sup>N</sup></a> or doc-noteref links with {{FN:k}}
    for a in list(el_copy.find_all("a")):
        href = a.get("href", "")
        if (
            a.find("sup")
            or a.get("role") == "doc-noteref"
            or a.get("epub:type") == "noteref"
            or re.search(r"(?i)(note|nts|footnote).*#", href)
        ):
            token = f"{{{{FN:{fn_idx}}}}}"
            footnotes[token] = str(a)
            a.replace_with(NavigableString(token))
            fn_idx += 1

    # Preserve single wrapping internal link (e.g., TOC items)
    wrap_href = None
    links = [a for a in el_copy.find_all("a") if a.get("href")]
    if len(links) == 1 and links[0].get_text(strip=True) == el_copy.get_text(strip=True):
        wrap_href = links[0].get("href")
        links[0].unwrap()

    # Unwrap decorative spans (koboSpan, SCAP, CO-Phrase, heading_break, etc.)
    for sp in list(el_copy.find_all("span")):
        sp.unwrap()

    # Normalize inline tags: keep <em>/<i>, convert <br> to \n, unwrap others
    for tag in list(el_copy.find_all(True)):
        if tag.name in ("i", "em"):
            tag.name = "em"
            tag.attrs = {}
        elif tag.name == "br":
            tag.replace_with(NavigableString("\n"))
        else:
            tag.unwrap()

    inner = "".join(str(c) for c in el_copy.contents)
    inner = re.sub(r"[ \t\r]+", " ", inner).strip()
    inner = re.sub(r"<em>\s*</em>", "", inner)
    return inner, footnotes, "".join(leading_anchors), wrap_href


def main():
    parser = argparse.ArgumentParser(description="Extract translatable blocks from an EPUB.")
    parser.add_argument("--epub", required=True, help="Path to source .epub")
    parser.add_argument("--work-dir", required=True, help="Working directory for extraction")
    parser.add_argument(
        "--skip-regex",
        default=DEFAULT_SKIP_REGEX,
        help="Regex matched against XHTML basename to skip (e.g. cover, notes, index)",
    )
    parser.add_argument(
        "--include-notes",
        action="store_true",
        help="Do not skip endnotes/notes files",
    )
    args = parser.parse_args()

    epub_path = os.path.expanduser(args.epub)
    out_dir = Path(args.work_dir).expanduser() / "extracted"
    out_dir.mkdir(parents=True, exist_ok=True)

    skip_re = re.compile(args.skip_regex) if args.skip_regex else None
    manifest = []

    with zipfile.ZipFile(epub_path, "r") as zf:
        docs = sorted(n for n in zf.namelist() if n.endswith((".xhtml", ".html", ".htm")))
        for zpath in docs:
            base = os.path.basename(zpath)
            if skip_re and skip_re.search(base):
                if args.include_notes and re.search(r"(?i)(note|nts)", base):
                    pass
                else:
                    continue

            raw = zf.read(zpath).decode("utf-8", errors="replace")
            soup = BeautifulSoup(raw, "html.parser")
            all_els = [el for el in soup.find_all(BLOCK_TAGS) if is_leaf_block(el)]
            blocks = []
            for dom_idx, el in enumerate(all_els):
                if not el.get_text(" ", strip=True):
                    continue
                cleaned, footnotes, leading_html, wrap_href = clean_and_serialize_block(el)
                if not cleaned:
                    continue
                blocks.append(
                    {
                        "id": len(blocks),
                        "dom_index": dom_idx,
                        "tag": el.name,
                        "class": el.get("class", []),
                        "leading_html": leading_html,
                        "wrap_href": wrap_href,
                        "footnotes": footnotes,
                        "source": cleaned,
                    }
                )

            if not blocks:
                continue

            words = sum(
                len(re.sub(r"\{\{FN:\d+\}\}|</?em>", "", b["source"]).split())
                for b in blocks
            )
            stem = Path(base).stem
            payload = {
                "zip_path": zpath,
                "stem": stem,
                "word_count": words,
                "block_count": len(blocks),
                "blocks": blocks,
            }
            (out_dir / f"{stem}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            manifest.append(
                {
                    "stem": stem,
                    "zip_path": zpath,
                    "word_count": words,
                    "block_count": len(blocks),
                }
            )

    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"Extracted {len(manifest)} files, {sum(m['block_count'] for m in manifest):,} blocks, "
        f"{sum(m['word_count'] for m in manifest):,} words into {out_dir}"
    )


if __name__ == "__main__":
    main()
