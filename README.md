# epub-translator

An agent-native **Agent Skill** for translating full-length EPUB books directly using your AI coding agent (Antigravity, Claude Code, Codex, etc.) — **no external LLM API keys required**.

## Features

- **Zero External API Cost**: Uses the AI agent itself (plus its parallel subagents / workflow engine) as the translation engine.
- **Lossless EPUB Structure Preservation**: Keeps covers, images, fonts, CSS, OPF spine, pagebreak markers, and clickable endnote links (`<a><sup>` and `<sup><a>` styles).
- **Handles Real-World Publisher Quirks**: Automatically cleans Kobo `koboSpan` wrappers, Google Books anchors, small-caps / drop-cap spans, and nested `blockquote > p` tags.
- **Glossary-Consistent Parallel Translation**: Splits chapters into balanced ~2,100-word chunks, bundles short front/back matter & photo captions, caches every chunk atomically to disk, and supports effortless **resumable runs**.
- **Monolingual or Bilingual Output**: Generates pure target-language EPUBs (`--mode monolingual`) or paragraph-by-paragraph bilingual EPUBs (`--mode bilingual`), with localized OPF metadata, `nav.xhtml`, `toc.ncx`, and CJK typography CSS.
- **Strict Verification**: Validates 100% block coverage, 0 empty blocks, 0 stray `{{FN:}}` footnote placeholders, and 0 XML errors across every `.xhtml` and `.ncx` file.

## Installation

Clone into your canonical agent skills directory and symlink to any agents you use:

```bash
git clone https://github.com/elyar1124/epub-translator.git ~/.agents/skills/epub-translator

# Symlink to your installed agents (keep whichever you use)
ln -sfn ~/.agents/skills/epub-translator ~/.gemini/config/skills/epub-translator   # Antigravity
ln -sfn ~/.agents/skills/epub-translator ~/.claude/skills/epub-translator          # Claude Code
ln -sfn ~/.agents/skills/epub-translator ~/.codex/skills/epub-translator           # Codex
```

### Requirements
- [`uv`](https://docs.astral.sh/uv/) (recommended, auto-manages `beautifulsoup4` & `lxml` on the fly) or Python 3.10+ with `beautifulsoup4` and `lxml`.

## Usage

In Antigravity, Claude Code, or Codex, simply ask:

> "Use the `epub-translator` skill to translate `path/to/book.epub` into Simplified Chinese (pure Chinese / bilingual)."

## Scripts Included

| Script | Purpose |
|---|---|
| `scripts/inspect_epub.py` | Inspect chapters, word counts, leaf block tags, and CSS/OPF/NCX |
| `scripts/extract_epub.py` | Losslessly extract translatable text blocks with `{{FN:k}}` footnote placeholders |
| `scripts/chunks.py` | `prepare` balanced resumable chunks; `merge` completed chunks into chapter JSONs |
| `scripts/build_epub.py` | Rebuild monolingual or bilingual EPUB with localized TOC & CJK typography CSS |
| `scripts/verify_epub.py` | Verify completeness, XML well-formedness, and footnote integrity |
| `scripts/agy_workflow_template.py` | Ready-to-run Antigravity `run_workflow` template (8-way parallel + auto-resume) |

## License

MIT
