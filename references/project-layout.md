# Project layout

Use one immutable-source project per book:

```text
book-slug/
├── manifest.json
├── source/
│   └── original.epub
├── work/
│   ├── cache.json
│   ├── glossary.locked.json
│   ├── book-brief.md
│   ├── style-guide.md
│   ├── decision-log.md
│   ├── qa-waivers.json
│   ├── cache.v2-migrated.json (temporary during audited migration)
│   ├── chapter-scoped v2 translation/polish batch envelopes
│   └── collision-safe timestamped cache backups
├── review/
│   ├── sample-source.json
│   ├── sample-translation.json
│   ├── sample-editorial-report.md
│   └── sample-epub/
├── reports/
│   ├── preflight.json
│   ├── cache-migration-v2.json
│   ├── progress.json
│   ├── sample-qa.json
│   ├── semantic-audit.md
│   ├── final-qa.json
│   ├── final-qa.md
│   └── epubcheck.json
└── out/
    ├── original_translated.epub
    └── bilingual_epub/original_bilingual.epub
```

Rules:

- Never edit the user's original file in place.
- Treat `source/` as immutable after `manifest.json` records the SHA-256.
- Treat `cache.json` as the authoritative alignment and progress state.
- Write translations only with strict v2 `batch write`; write polished text
  only with `polish write`. Each writeback must match the project fingerprint,
  project ID, source manifest, editorial-file manifest, batch ID, exact index
  list, and per-row source hash.
- Never overwrite a legacy cache during migration. Keep the old cache, generate
  a new cache and mapping report, and require zero unmatched reviewed rows.
- A QA waiver applies only to a `review` finding and must contain a reason;
  it cannot suppress an `error`.
- Cache writes are atomic and process-locked. Preserve both initial translation
  and polished text in the cache for editorial traceability.
- Keep reports append-only where practical. If a decision changes, state what
  changed and why in `decision-log.md`.
- Do not place API keys, access tokens, or copyrighted source text in a public
  repository.
