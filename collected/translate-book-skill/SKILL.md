---
name: translate-book-skill
description: Produce professionally edited English-Chinese bilingual EPUB editions from English EPUB ebooks with non-destructive project setup, source-first paragraph pairing, locked terminology, resumable translation and polish passes, semantic review, deterministic QA, and EPUB validation. Use when Codex or Claude Code is asked to translate an English ebook into a Chinese or English-Chinese bilingual EPUB, refine an existing bilingual EPUB, create an approval chapter, resume a book translation, or prepare an AI-assisted publication-quality ebook.
---

# Translate Book Skill

Create a local, reproducible publishing project. Treat the model as translator,
editor, and auditor in separate passes; treat scripts as the deterministic
source of truth for parsing, state, export, and mechanical QA.

## Non-negotiable rules

- Preserve the supplied source. Copy it into the project; never overwrite it.
- Keep source and translation aligned one EPUB paragraph at a time.
- Default to English first, Chinese second.
- Lock terminology and style after an approval sample. Do not translate the
  full book until the user accepts that sample unless the user explicitly asks
  for unattended full-book processing.
- Run translation, editorial polish, and semantic audit as distinct passes.
- Do not call an external translation API or upload book content without the
  user's explicit permission. The default translation engine is the active
  coding agent itself (Codex or Claude Code).
- Do not use parallel agents unless the user explicitly requests parallel work.
- Do not claim human-publication quality from automated checks alone. Report
  remaining review items precisely.
- Process and distribute only material the user is authorized to translate.

## Runtime

Set the runtime paths for the active host.

For Codex, set `SKILL_DIR` to the absolute directory containing the `SKILL.md`
that Codex loaded. This example uses the collection in the user skills directory.

```bash
export SKILL_DIR="$HOME/.agents/skills/my-skills/collected/translate-book-skill"
```

The 2026-12-07 collection adaptation points the Codex example at the
`collected/` checkout. If the checkout is elsewhere, use its actual path.

Claude Code (Claude renders `${CLAUDE_SKILL_DIR}` to this skill's directory):

```bash
export SKILL_DIR="${CLAUDE_SKILL_DIR}"
```

Then set the shared runtime:

```bash
export PUB_PY="${PUB_PY:-$HOME/.venvs/translate-book-skill/bin/python}"
export PYTHONPATH="$SKILL_DIR/scripts"
```

Install the tested dependency set with
`"$PUB_PY" -m pip install -r "$SKILL_DIR/scripts/requirements.lock"`. Use an
isolated venv. Do not install packages globally.
Override `PUB_PY` only when the standard per-user venv is unavailable.
In PowerShell, set `$env:PUB_PY` to the venv's `Scripts\python.exe` and
invoke it with `& $env:PUB_PY`.

Before the first project, run:

```bash
"$PUB_PY" "$SKILL_DIR/scripts/selftest.py"
```

Parsing stores source-file hashes, DOM paths, mixed-content locators, and inline
source markup. For a pre-v2 cache that contains reviewed work, migrate into a
new file instead of discarding or overwriting it:

```bash
"$PUB_PY" -m ainiee_translate.migrate_cache \
  --legacy-cache "$PROJECT/work/cache.json" \
  --source "$PROJECT/source/book.epub" \
  --out "$PROJECT/work/cache.v2-migrated.json" \
  --report "$PROJECT/reports/cache-migration-v2.json"
```

Continue only when the report says `safe_to_continue: true`; inspect every
unmatched row otherwise. Rename caches only after retaining a backup.

## Required references

- Before initializing a book, read [project-layout.md](references/project-layout.md).
- Before translating or editing, read
  [english-chinese-style.md](references/english-chinese-style.md) and
  [translation-rules-upstream.md](references/translation-rules-upstream.md).
- Before approval or delivery, read
  [publishing-standard.md](references/publishing-standard.md).

## Workflow

### 1. Initialize and audit the source

Create a directory dedicated to one book:

```bash
"$PUB_PY" -m ainiee_translate.publisher_project \
  --source /path/to/book.epub \
  --root /path/to/projects/book-slug
```

This copies the source, records its SHA-256, and writes
`reports/preflight.json`. Stop if the preflight contains any error. Review
warnings before continuing.

Parse the copied EPUB:

```bash
"$PUB_PY" -m ainiee_translate.parse \
  --input "$PROJECT/source/book.epub" \
  --type Epub \
  --out "$PROJECT/work/cache.json"
```

### 2. Build the book brief and locked terminology

Inspect metadata, table of contents, headings, front matter, representative
chapters, notes, captions, and recurring terminology. Create:

```text
work/book-brief.md
work/style-guide.md
work/glossary.locked.json
work/decision-log.md
```

The glossary format is:

```json
{
  "characters": [],
  "terms": [
    {"src": "option value", "dst": "选择价值", "category": "core concept"}
  ],
  "non_translate": []
}
```

For nonfiction, include key concepts, organizations, titles, product names,
technical terms, abbreviations, quoted-work titles, and units. Record competing
translations in `decision-log.md`; put only the approved form in the locked
glossary.

### 3. Select an approval chapter

Select the first substantive content document, skipping cover, navigation, and
copyright pages:

```bash
"$PUB_PY" -m ainiee_translate.sample \
  --cache "$PROJECT/work/cache.json" \
  --out "$PROJECT/review/sample-source.json"
```

If the automatic selection is not a real chapter, choose another complete
chapter by `item_id`. Do not use a fragment unless the book has no chapter
structure.

### 4. Translate the approval chapter

Read the required references, book brief, style guide, and glossary. Create a
strict chapter batch:

```bash
"$PUB_PY" -m ainiee_translate.batch read \
  "$PROJECT/work/cache.json" --item-id ITEM_ID_FROM_SAMPLE \
  --size 60 --max-chars 12000 --context 2 \
  --glossary "$PROJECT/work/glossary.locked.json" \
  --style-guide "$PROJECT/work/style-guide.md" \
  --decision-log "$PROJECT/work/decision-log.md" \
  --out "$PROJECT/review/sample-translation.json"
```

Preserve the envelope and add `translated_text` to every item:

```json
{
  "schema_version": 2,
  "batch_id": "...",
  "batch_digest": "...",
  "mode": "translation",
  "project_id": "...",
  "project_fingerprint": "...",
  "source_manifest": {"book.epub": "..."},
  "editorial_manifest": {
    "glossary": {"path": "...", "sha256": "..."},
    "style_guide": {"path": "...", "sha256": "..."},
    "decision_log": {"path": "...", "sha256": "..."}
  },
  "expected_indices": [101],
  "items": [
    {
      "text_index": 101,
      "source_sha256": "...",
      "source_markup": "An <em>important</em> point.",
      "translated_text": "一个<em>重要</em>观点。"
    }
  ]
}
```

Repeat read/write batches with the same `--item-id` until the complete approval
chapter is translated, then repeat `read-translated`/`polish write` until every
sample row is `POLISHED`.

Write it through the stateful cache API:

```bash
"$PUB_PY" -m ainiee_translate.batch write \
  "$PROJECT/work/cache.json" \
  "$PROJECT/review/sample-translation.json"
```

Perform a separate editorial pass and write polished rows with
`ainiee_translate.polish write`. Then perform a source-versus-target semantic
audit and record findings in `review/sample-editorial-report.md`.

If a PDF-derived EPUB contains documented conversion damage such as a flattened
table, repair only the derived output with `ainiee_translate.epub_patch` and an
exact replacement file in `work/layout-fixes.json`. Never modify `source/`.

Export a partial approval EPUB without implying the whole book is translated:

```bash
"$PUB_PY" -m ainiee_translate.export \
  --cache "$PROJECT/work/cache.json" \
  --output "$PROJECT/review/sample-epub" \
  --input "$PROJECT/source/book.epub" \
  --bilingual-order source_first \
  --allow-partial \
  --no-translated
```

Run scoped QA:

```bash
"$PUB_PY" -m ainiee_translate.publisher_qa \
  --cache "$PROJECT/work/cache.json" \
  --glossary "$PROJECT/work/glossary.locked.json" \
  --scope "$PROJECT/review/sample-source.json" \
  --source-epub "$PROJECT/source/book.epub" \
  --epub "$PROJECT/review/sample-epub/bilingual_epub/book_bilingual.epub" \
  --json-out "$PROJECT/reports/sample-qa.json" \
  --md-out "$PROJECT/reports/sample-qa.md"
```

Give the user the bilingual sample, glossary, and editorial report. Apply their
decisions to the locked glossary and style guide before continuing.

### 5. Translate the full book resumably

Inspect chapter-level progress before resuming:

```bash
"$PUB_PY" -m ainiee_translate.status "$PROJECT/work/cache.json" \
  --out "$PROJECT/reports/progress.json"
```

Read untranslated rows from one chapter at a time, including neighboring
context and a character cap:

```bash
"$PUB_PY" -m ainiee_translate.batch read \
  "$PROJECT/work/cache.json" --size 60 --max-chars 12000 --context 2 \
  --glossary "$PROJECT/work/glossary.locked.json" \
  --style-guide "$PROJECT/work/style-guide.md" \
  --decision-log "$PROJECT/work/decision-log.md" \
  --out "$PROJECT/work/translation-NNN.json"
```

Translate every returned row while preserving the envelope, source hashes,
inline markup, links, placeholders, numbers, quotations, and semantic
relations. Stale, partial, duplicated, cross-project, or empty writebacks must
fail. A glossary, style-guide, or decision-log change also invalidates every
outstanding batch; recreate it before continuing. Write each batch immediately with `batch write`; never accumulate the
whole book only in conversation context.
Update `decision-log.md` and the glossary before applying a new recurring term.

### 6. Run the editorial polish pass

Read translated-but-unpolished rows:

```bash
"$PUB_PY" -m ainiee_translate.batch read-translated \
  "$PROJECT/work/cache.json" --size 50 --max-chars 12000 --context 2 \
  --glossary "$PROJECT/work/glossary.locked.json" \
  --style-guide "$PROJECT/work/style-guide.md" \
  --decision-log "$PROJECT/work/decision-log.md" \
  --out "$PROJECT/work/polish-NNN.json"
```

Preserve the envelope and add `polished_text` to every item. Edit for accurate
Chinese syntax, terminology, voice, paragraph cohesion,
punctuation, and removal of translationese. Do not add explanations or omit
repetition merely to make the prose smoother. Write each batch with:

```bash
"$PUB_PY" -m ainiee_translate.polish write \
  "$PROJECT/work/cache.json" "$PROJECT/work/polish-NNN.json"
```

### 7. Run an independent semantic audit

Re-read source and polished translation without relying on the first-pass
rationale. Check every paragraph for:

- omitted or added propositions;
- reversed causality, comparison, negation, modality, chronology, or agency;
- incorrect names, numbers, units, citations, quotations, and cross-references;
- terminology or register drift;
- broken headings, notes, captions, lists, emphasis, or links.

Record every finding and resolution in `reports/semantic-audit.md`. Mechanical
checks are evidence, not a substitute for this pass.

### 8. Export and validate

Run the upstream checks:

```bash
"$PUB_PY" -m ainiee_translate.verify \
  "$PROJECT/work/cache.json" "$PROJECT/work/glossary.locked.json"
"$PUB_PY" -m ainiee_translate.scan \
  "$PROJECT/work/cache.json" \
  --locked "$PROJECT/work/glossary.locked.json" --mode all --fail-on-findings
```

Export the final English-first bilingual EPUB:

```bash
"$PUB_PY" -m ainiee_translate.export \
  --cache "$PROJECT/work/cache.json" \
  --output "$PROJECT/out" \
  --input "$PROJECT/source/book.epub" \
  --bilingual-order source_first \
  --source-language en --target-language zh-CN
```

Run deterministic QA against the final bilingual file:

```bash
"$PUB_PY" -m ainiee_translate.publisher_qa \
  --cache "$PROJECT/work/cache.json" \
  --glossary "$PROJECT/work/glossary.locked.json" \
  --source-epub "$PROJECT/source/book.epub" \
  --epub "$PROJECT/out/bilingual_epub/book_bilingual.epub" \
  --json-out "$PROJECT/reports/final-qa.json" \
  --md-out "$PROJECT/reports/final-qa.md"
```

Review-level heuristics may be waived only through a checked-in JSON file such
as `work/qa-waivers.json`, with `kind`, optional `text_index` and
`detail_contains`, plus a non-empty `reason`. Pass it with `--waivers`. Error
findings can never be waived. Keep waived findings visible in the QA report.
The scan command accepts the same file; scan waivers identify a review bucket
(`stray_latin`, `merges`, `untranslated_terms`, or a `discover.*` bucket) plus
`token` or `src` and a reason.

Run the isolated EPUBCheck installation:

```bash
"$PUB_PY" -m ainiee_translate.epubcheck \
  "$PROJECT/out/bilingual_epub/book_bilingual.epub" \
  --report "$PROJECT/reports/epubcheck.json"
```

If EPUBCheck is unavailable, final delivery is blocked until the user approves
an installation or explicitly accepts an unvalidated exception.

## Delivery gate

Deliver only when:

- preflight and structural audit contain no errors;
- all source paragraphs are translated and polished;
- deterministic QA has zero `error` findings;
- every `review` finding is resolved or explicitly documented;
- the semantic audit is complete;
- English precedes Chinese throughout the bilingual edition;
- source and output EPUB resource inventories match, and retained non-document
  resources have identical SHA-256 digests;
- inline emphasis, links, and note anchors pass strict markup comparison;
- every source block is immediately paired with its corresponding target block
  in the declared order, with no orphan block;
- bilingual metadata and per-block `lang`/`xml:lang` attributes are present;
- document IDs are unique and target clones do not duplicate images or other
  non-text media;
- navigation, notes, links, images, headings, and metadata are spot-checked in
  at least one EPUB reader;
- the final report states whether EPUBCheck was run and its result.

Return links to the bilingual EPUB, glossary, style guide, semantic audit, and
final QA report. Keep the cache and project directory so later corrections can
resume without retranslating the book.

## Provenance

The parsing, cache, verification, and EPUB export core is derived from
`xuanji86/ainiee-translate-skill` commit
`11f58b050ff4019a5dc8d58e64fbdc181afa004a` and vendored AiNiee components.
The bundled code remains under AGPL-3.0-only; see `LICENSE` and
`scripts/ainiee_translate/_vendor/NOTICE`.
