#!/usr/bin/env python3
"""Generic EPUB rebuilder supporting monolingual (target-only) and bilingual output."""

import argparse
import json
import os
import re
import zipfile
from pathlib import Path
from bs4 import BeautifulSoup, Tag

BLOCK_TAGS = ("h1", "h2", "h3", "h4", "p", "blockquote")

ZH_CSS_EXTRA = """
/* Chinese typography enhancements */
body {
  font-family: "Songti SC", "STSong", "Noto Serif CJK SC", "Source Han Serif SC", "PingFang SC", serif !important;
  line-height: 1.75;
}
p {
  text-align: justify;
}
.dropcaps3line::first-letter,
.char-dropcap-DC::first-letter,
.burlingame-pro-dc::first-letter {
  float: none !important;
  font-size: inherit !important;
  line-height: inherit !important;
  padding: 0 !important;
  margin: 0 !important;
}
.bilingual-zh {
  margin-top: 0.3em;
  margin-bottom: 0.9em;
}
"""


def is_leaf_block(el: Tag) -> bool:
    return el.find(BLOCK_TAGS) is None


def restore_block_html(zh_text: str, block_meta: dict) -> str:
    html = zh_text
    html = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", html)

    missing_fns = []
    for token, raw_fn_html in block_meta.get("footnotes", {}).items():
        if token in html:
            html = html.replace(token, raw_fn_html, 1)
        else:
            missing_fns.append(raw_fn_html)
    if missing_fns:
        html = html + "".join(missing_fns)

    html = html.replace("\n", "<br/>")
    if block_meta.get("wrap_href"):
        html = f'<a href="{block_meta["wrap_href"]}">{html}</a>'
    if block_meta.get("leading_html"):
        html = block_meta["leading_html"] + html
    return html


def apply_translations_to_xhtml(
    raw_xhtml: str,
    extracted: dict,
    translated_map: dict[int, str],
    lang: str,
    mode: str,
) -> str:
    soup = BeautifulSoup(raw_xhtml, "html.parser")
    html_tag = soup.find("html")
    if html_tag:
        html_tag["lang"] = lang
        html_tag["xml:lang"] = lang

    all_block_els = [el for el in soup.find_all(BLOCK_TAGS) if is_leaf_block(el)]
    missing_fn_count = 0

    for block_meta in extracted["blocks"]:
        bid = block_meta["id"]
        if bid not in translated_map:
            continue
        dom_idx = block_meta["dom_index"]
        if dom_idx >= len(all_block_els):
            continue
        el = all_block_els[dom_idx]
        zh_text = translated_map[bid]
        for token in block_meta.get("footnotes", {}):
            if token not in zh_text:
                missing_fn_count += 1

        if mode == "bilingual":
            # Keep original element and insert translated sibling right after it
            zh_only = re.sub(r"\{\{FN:\d+\}\}", "", zh_text)
            zh_only = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", zh_only)
            zh_only = zh_only.replace("\n", "<br/>")
            new_el = soup.new_tag(el.name)
            new_el["class"] = "bilingual-zh"
            frag = BeautifulSoup(zh_only, "html.parser")
            for child in list(frag.contents):
                new_el.append(child)
            el.insert_after(new_el)
        else:
            if el.get("class"):
                el["class"] = [
                    c for c in el["class"] if "dropcap" not in c.lower() and not c.endswith("-dc")
                ]
            new_inner = restore_block_html(zh_text, block_meta)
            el.clear()
            frag = BeautifulSoup(new_inner, "html.parser")
            for child in list(frag.contents):
                el.append(child)

    if missing_fn_count:
        print(f"  [warn] {extracted['stem']}: {missing_fn_count} footnote marker(s) appended at paragraph end")

    return str(soup)


def translate_nav_doc(raw_nav: str, nav_titles: dict[str, str]) -> str:
    soup = BeautifulSoup(raw_nav, "html.parser")
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True).lower() == "contents":
        h1.string = "目录"
    for a in soup.find_all("a"):
        href = a.get("href", "")
        fname = os.path.basename(href.split("#")[0])
        if fname in nav_titles:
            a.string = nav_titles[fname]
    return str(soup)


def translate_ncx(raw_ncx: str, nav_titles: dict[str, str]) -> str:
    soup = BeautifulSoup(raw_ncx, "xml")
    for np in soup.find_all("navPoint"):
        content = np.find("content")
        label = np.find("navLabel")
        if content and label:
            src = content.get("src", "")
            fname = os.path.basename(src.split("#")[0])
            text_el = label.find("text")
            if fname in nav_titles and text_el:
                text_el.string = nav_titles[fname]
    return str(soup)


def main():
    parser = argparse.ArgumentParser(description="Build translated EPUB from translated JSON files.")
    parser.add_argument("--epub", required=True, help="Path to original source .epub")
    parser.add_argument("--work-dir", required=True, help="Working directory with extracted/ and translated/")
    parser.add_argument("--output", required=True, help="Output .epub path")
    parser.add_argument("--title", default=None, help="Translated book title for OPF metadata")
    parser.add_argument("--lang", default="zh-Hans", help="Target BCP-47 language tag (default: zh-Hans)")
    parser.add_argument("--mode", choices=["monolingual", "bilingual"], default="monolingual")
    parser.add_argument("--nav-titles", default=None, help="Optional JSON file mapping xhtml basename -> translated TOC title")
    args = parser.parse_args()

    source_epub = os.path.expanduser(args.epub)
    work_dir = Path(args.work_dir).expanduser()
    extracted_dir = work_dir / "extracted"
    translated_dir = work_dir / "translated"
    output_path = Path(args.output).expanduser()

    nav_titles: dict[str, str] = {}
    nav_file = Path(args.nav_titles).expanduser() if args.nav_titles else (work_dir / "nav_titles.json")
    if nav_file.exists():
        nav_titles = json.loads(nav_file.read_text(encoding="utf-8"))

    by_zip_path: dict[str, tuple[dict, dict[int, str]]] = {}
    for tf in sorted(translated_dir.glob("*.json")):
        ef = extracted_dir / f"{tf.stem}.json"
        if not ef.exists():
            continue
        extracted = json.loads(ef.read_text(encoding="utf-8"))
        tdata = json.loads(tf.read_text(encoding="utf-8"))
        tmap = {int(k): v for k, v in tdata.get("translations", {}).items()}
        if tmap:
            by_zip_path[extracted["zip_path"]] = (extracted, tmap)

    print(f"Loaded {len(by_zip_path)} translated XHTML files (mode={args.mode})")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    css_injected = False
    with zipfile.ZipFile(source_epub, "r") as zin, zipfile.ZipFile(output_path, "w") as zout:
        if "mimetype" in zin.namelist():
            zout.writestr("mimetype", zin.read("mimetype"), compress_type=zipfile.ZIP_STORED)

        for item in zin.infolist():
            name = item.filename
            if name == "mimetype":
                continue
            data = zin.read(name)

            if name in by_zip_path:
                extracted, tmap = by_zip_path[name]
                new_xhtml = apply_translations_to_xhtml(
                    data.decode("utf-8", errors="replace"), extracted, tmap, args.lang, args.mode
                )
                zout.writestr(name, new_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            elif nav_titles and re.search(r"(?i)(^|[_/])nav(doc)?\.xhtml$", name):
                new_nav = translate_nav_doc(data.decode("utf-8", errors="replace"), nav_titles)
                zout.writestr(name, new_nav.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            elif nav_titles and name.endswith(".ncx"):
                new_ncx = translate_ncx(data.decode("utf-8", errors="replace"), nav_titles)
                zout.writestr(name, new_ncx.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            elif name.endswith(".css") and not css_injected and "signup" not in name.lower():
                new_css = data.decode("utf-8", errors="replace") + "\n" + ZH_CSS_EXTRA
                zout.writestr(name, new_css.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
                css_injected = True
            elif name.endswith(".opf"):
                opf = data.decode("utf-8", errors="replace")
                if args.title:
                    opf = re.sub(
                        r"(<dc:title[^>]*>).*?(</dc:title>)",
                        rf"\g<1>{args.title}\g<2>",
                        opf,
                        count=1,
                        flags=re.DOTALL,
                    )
                opf = re.sub(
                    r"(<dc:language[^>]*>).*?(</dc:language>)",
                    rf"\g<1>{args.lang}\g<2>",
                    opf,
                    count=1,
                )
                zout.writestr(name, opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
            else:
                zout.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)

    print(f"Built EPUB successfully: {output_path} ({output_path.stat().st_size / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    main()
