---
name: epub-translator
description: >-
  Translate full EPUB books into Simplified Chinese (or any target language) directly using the AI agent itself—no external LLM API keys needed. Handles EPUB inspection, lossless XHTML extraction (preserving clickable endnotes, images, pagebreaks, and formatting), glossary creation, resumable parallel chunk translation (supporting Antigravity run_workflow, Claude Code / Codex subagents, or sequential turns), pure-target or bilingual EPUB rebuilding, and strict XML integrity verification. Use when the user asks to translate an EPUB book or ebook.
---

# EPUB Book Translator (Agent-Native, Zero External API)

Translate full-length EPUB books directly with the coding agent (and its parallel subagents/workflows), preserving original covers, images, CSS, clickable endnote links, and EPUB3/EPUB2 navigation.

All helper scripts live in `scripts/` alongside this `SKILL.md`. Run them with `uv run --with beautifulsoup4 --with lxml python <script>` (or any Python 3.10+ environment with `beautifulsoup4` and `lxml`).

---

## Workflow

### Step 1: Inspect the EPUB
Run `scripts/inspect_epub.py` to list all XHTML documents, word counts, leaf block counts, and detect endnotes/bibliography/index sections:

```bash
uv run --with beautifulsoup4 --with lxml python <SKILL_DIR>/scripts/inspect_epub.py --epub "<path/to/book.epub>"
```

Decide the scope (ask the user if unclear, especially for books > 200k words):
- **Output mode**: Pure target language (`monolingual`, default if user asks for "纯中文") or bilingual (`bilingual`, original + translation).
- **Front/back matter**: Usually translate Title/Dedication/Epigraph/Preface/Introduction/Parts/Chapters/Epilogue/Coda/Acknowledgments/Photo captions/TOC; keep Endnotes, Bibliography, and Index in English while preserving all clickable footnote links from the translated body to the English notes.
- **Preview vs full run**: For huge books (> 250k words), consider translating a short preview (Preface / Chapter 1) first to confirm style and glossary before running the full book.

### Step 2: Create Work Directory & Glossary
Create a dedicated working directory (e.g., `<book_slug>_zh/`) and write `<work_dir>/glossary.md` tailored to the book's domain (history, journalism, fiction, philosophy, etc.):
- **Style guidelines**: Tone, punctuation (full-width Chinese punctuation, 《书名号》 for book/newspaper titles), and strict rule to preserve every `{{FN:k}}` footnote placeholder in its corresponding sentence position.
- **Key people, organizations, places, and domain terms** so all parallel chunks use identical translations.

### Step 3: Extract Translatable Blocks
Run `scripts/extract_epub.py`:

```bash
uv run --with beautifulsoup4 --with lxml python <SKILL_DIR>/scripts/extract_epub.py \
  --epub "<path/to/book.epub>" \
  --work-dir "<work_dir>"
```

By default, `extract_epub.py` automatically skips covers, title pages, navigation docs, endnotes, bibliographies, indexes, and publisher promo pages (customizable via `--skip-regex` or `--include-notes`). It writes:
- `<work_dir>/extracted/<stem>.json` (one file per XHTML document)
- `<work_dir>/extracted/manifest.json`

### Step 4: Prepare Chunks & Translate (Resumable)
Prepare balanced chunks (~2,100 words / ≤ 30 blocks per chunk; small files ≤ 500 words bundled together):

```bash
uv run --with beautifulsoup4 --with lxml python <SKILL_DIR>/scripts/chunks.py prepare --work-dir "<work_dir>"
```

This creates `<work_dir>/chunks_todo/<chunk_id>.json`. Each chunk contains an array of `{"key": "<stem>:<block_id>", "tag": "...", "source": "..."}`.

Translate every chunk in `chunks_todo/` into `<work_dir>/chunks_done/<chunk_id>.json` as a JSON object mapping `"<stem>:<block_id>"` → `"<translated text>"`:

- **In Antigravity (`run_workflow` available)**:
  Run `<SKILL_DIR>/scripts/agy_workflow_template.py` via `run_workflow` with:
  ```json
  {
    "epub": "<path/to/book.epub>",
    "work_dir": "<work_dir>",
    "output_epub": "<path/to/output_zh.epub>",
    "book_title": "<Translated Book Title>",
    "mode": "monolingual",
    "batch_size": 8
  }
  ```
  It runs 8 chunks in parallel per wave, caches every completed chunk atomically to `chunks_done/`, retries transient errors or missing keys, and automatically resumes if interrupted (e.g. quota reset).

- **In Claude Code / Codex / other agents (subagents or sequential)**:
  1. Spawn parallel subagents (e.g. 4–8 at a time), giving each subagent `<work_dir>/glossary.md` and one or more `<work_dir>/chunks_todo/<chunk_id>.json` files.
  2. Each subagent writes `<work_dir>/chunks_done/<chunk_id>.json` as `{"<stem>:<id>": "<translated string>", ...}`.
  3. Re-run `chunks.py prepare` anytime to see only remaining unfinished chunks (automatic resume!).
  4. Merge completed chunks into `<work_dir>/translated/<stem>.json`:
     ```bash
     uv run --with beautifulsoup4 --with lxml python <SKILL_DIR>/scripts/chunks.py merge --work-dir "<work_dir>"
     ```

#### Mandatory Rules for Every Translator Prompt
1. Translate EVERY item in the chunk, preserving the exact `key`.
2. Preserve EVERY `{{FN:0}}`, `{{FN:1}}`, ... placeholder at its exact corresponding position in the translated sentence. NEVER drop or rename a placeholder.
3. Keep `<em>...</em>` for italic emphasis; for book/newspaper titles in Chinese, use `《书名号》` instead of `<em>`.
4. Keep purely decorative separators (e.g. `•   •   •`) unchanged.
5. Follow `<work_dir>/glossary.md` strictly for consistent names and terminology.

### Step 5: Build the Translated EPUB
Optionally create `<work_dir>/nav_titles.json` mapping XHTML basenames (e.g. `"ch01.xhtml": "第一章：..."`) so both EPUB3 `nav.xhtml` and EPUB2 `toc.ncx` are cleanly translated.

Then run `scripts/build_epub.py`:

```bash
uv run --with beautifulsoup4 --with lxml python <SKILL_DIR>/scripts/build_epub.py \
  --epub "<path/to/book.epub>" \
  --work-dir "<work_dir>" \
  --output "<path/to/output_zh.epub>" \
  --title "<Translated Book Title>" \
  --lang "zh-Hans" \
  --mode monolingual
```

Use `--mode bilingual` if the user requested side-by-side / paragraph-by-paragraph bilingual output.

### Step 6: Verify Integrity & XML Well-Formedness
Always run `scripts/verify_epub.py` before delivering the final EPUB:

```bash
uv run --with beautifulsoup4 --with lxml python <SKILL_DIR>/scripts/verify_epub.py \
  --work-dir "<work_dir>" \
  --epub "<path/to/output_zh.epub>"
```

Confirm:
- **100% of extracted files and blocks** are translated (0 empty blocks).
- **0 XML errors** across all `.xhtml` and `.ncx` files in the output EPUB.
- **0 stray `{{FN:}}` placeholders** remaining in the built EPUB.
