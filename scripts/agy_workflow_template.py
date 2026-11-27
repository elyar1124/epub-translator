"""Generic Antigravity run_workflow script for resumable parallel EPUB translation.

Pass via run_workflow Args:
  epub:        path to source .epub
  work_dir:    working directory containing extracted/ and glossary.md
  output_epub: path to output .epub
  book_title:  translated book title (optional)
  target_lang: target language name (default: "Simplified Chinese")
  lang_tag:    BCP-47 tag (default: "zh-Hans")
  mode:        "monolingual" (default) or "bilingual"
  batch_size:  parallel chunks per wave (default: 8)
  python_bin:  python executable with beautifulsoup4 + lxml (default: uses `uv run --with beautifulsoup4 --with lxml python`)
"""

import json
import subprocess
from pathlib import Path

SKILL_SCRIPTS = Path(__file__).resolve().parent if "__file__" in globals() else Path.home() / ".agents/skills/epub-translator/scripts"

EPUB_PATH = str(Path(args["epub"]).expanduser())
WORK_DIR = Path(args["work_dir"]).expanduser()
OUTPUT_EPUB = str(Path(args["output_epub"]).expanduser())
BOOK_TITLE = args.get("book_title", "")
TARGET_LANG = args.get("target_lang", "Simplified Chinese")
LANG_TAG = args.get("lang_tag", "zh-Hans")
MODE = args.get("mode", "monolingual")
BATCH_SIZE = int(args.get("batch_size", 8))
PYTHON_BIN = args.get("python_bin")

CHUNKS_TODO_DIR = WORK_DIR / "chunks_todo"
CHUNKS_DONE_DIR = WORK_DIR / "chunks_done"
GLOSSARY_PATH = WORK_DIR / "glossary.md"
GLOSSARY_TEXT = GLOSSARY_PATH.read_text(encoding="utf-8") if GLOSSARY_PATH.exists() else ""

CHUNK_SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "zh": {"type": "string"},
                },
                "required": ["key", "zh"],
            },
        }
    },
    "required": ["translations"],
}


def run_py(script_name: str, extra_args: list[str]):
    script_path = str(SKILL_SCRIPTS / script_name)
    if PYTHON_BIN:
        cmd = [PYTHON_BIN, script_path, *extra_args]
    else:
        cmd = ["uv", "run", "--with", "beautifulsoup4", "--with", "lxml", "python", script_path, *extra_args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout.strip():
        log(proc.stdout.strip())
    if proc.returncode != 0:
        log(f"[ERROR] {script_name} failed: {proc.stderr}")
    return proc


def make_prompt(chunk: dict) -> str:
    return (
        f"Translate {chunk['label']} into {TARGET_LANG}.\n\n"
        "You are a top-tier literary and nonfiction translator. Do NOT call any file or search tools—just translate the JSON blocks below and immediately call `finish` with the result matching the required schema.\n\n"
        "## Strict Rules\n"
        "1. Translate EVERY item in the input array, keeping the exact same `key` string.\n"
        "2. Preserve EVERY footnote placeholder `{{FN:0}}`, `{{FN:1}}`, etc. in the exact corresponding position in the translated sentence. NEVER drop or alter any `{{FN:k}}` token.\n"
        "3. Preserve `<em>...</em>` for italic emphasis; for book/newspaper titles in Chinese, use 《书名号》 instead of `<em>`.\n"
        "4. Keep purely decorative separators unchanged.\n"
        "5. Follow the glossary and style guidelines below strictly:\n\n"
        f"{GLOSSARY_TEXT}\n\n"
        "## Source Blocks (JSON)\n"
        f"```json\n{json.dumps(chunk['items'], ensure_ascii=False, indent=2)}\n```\n"
    )


async def translate_chunk_safe(chunk: dict) -> dict[str, str]:
    cid = chunk["chunk_id"]
    cache_path = CHUNKS_DONE_DIR / f"{cid}.json"
    expected_keys = {it["key"] for it in chunk["items"]}

    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if expected_keys.issubset(cached.keys()):
            return cached

    prompt = make_prompt(chunk)
    last_err = None
    for _ in range(2):
        try:
            res = await agent(
                prompt,
                schema=CHUNK_SCHEMA,
                role=f"Translate {chunk['label']}",
                type_name="research",
                model="inherit",
            )
            tmap = {item["key"]: item["zh"] for item in res.get("translations", [])}
            missing = expected_keys - set(tmap.keys())
            if not missing:
                cache_path.write_text(json.dumps(tmap, ensure_ascii=False, indent=2), encoding="utf-8")
                return tmap
            if len(missing) < len(expected_keys):
                sub = {
                    "chunk_id": f"{cid}_retry",
                    "label": f"{chunk['label']} (missing {len(missing)})",
                    "items": [it for it in chunk["items"] if it["key"] in missing],
                }
                res2 = await agent(
                    make_prompt(sub),
                    schema=CHUNK_SCHEMA,
                    role=f"Retry {chunk['label']}",
                    type_name="research",
                    model="inherit",
                )
                for item in res2.get("translations", []):
                    tmap[item["key"]] = item["zh"]
                if expected_keys.issubset(tmap.keys()):
                    cache_path.write_text(json.dumps(tmap, ensure_ascii=False, indent=2), encoding="utf-8")
                    return tmap
            last_err = f"Missing keys: {sorted(expected_keys - set(tmap.keys()))[:5]}"
        except Exception as e:
            last_err = str(e)

    log(f"[ERROR] Chunk {cid} failed: {last_err}")
    return {}


phase("Prepare Chunks")
CHUNKS_DONE_DIR.mkdir(parents=True, exist_ok=True)
run_py("chunks.py", ["prepare", "--work-dir", str(WORK_DIR)])
todo_files = sorted(CHUNKS_TODO_DIR.glob("*.json"))
chunks = [json.loads(f.read_text(encoding="utf-8")) for f in todo_files]
log(f"Pending chunks to translate: {len(chunks)}")

phase("Parallel Translation")
for i in range(0, len(chunks), BATCH_SIZE):
    batch = chunks[i : i + BATCH_SIZE]
    wave = i // BATCH_SIZE + 1
    total_waves = (len(chunks) + BATCH_SIZE - 1) // BATCH_SIZE
    log(f"Wave {wave}/{total_waves}: {[c['chunk_id'] for c in batch]}")
    await parallel(batch, translate_chunk_safe)
    run_py("chunks.py", ["merge", "--work-dir", str(WORK_DIR)])

phase("Build & Verify EPUB")
run_py("chunks.py", ["merge", "--work-dir", str(WORK_DIR)])
build_args = [
    "--epub", EPUB_PATH,
    "--work-dir", str(WORK_DIR),
    "--output", OUTPUT_EPUB,
    "--lang", LANG_TAG,
    "--mode", MODE,
]
if BOOK_TITLE:
    build_args += ["--title", BOOK_TITLE]
run_py("build_epub.py", build_args)
vproc = run_py("verify_epub.py", ["--work-dir", str(WORK_DIR), "--epub", OUTPUT_EPUB])
print(json.dumps({"verified": vproc.returncode == 0, "output": OUTPUT_EPUB}, ensure_ascii=False))
