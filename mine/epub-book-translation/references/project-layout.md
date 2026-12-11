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
│   ├── round-state.md
│   ├── qa-waivers.json
│   ├── cache.v2-migrated.json (temporary during audited migration)
│   ├── chapter-scoped v2 translation/polish batch envelopes
│   └── collision-safe timestamped cache backups
├── review/
│   └── style-samples.md
├── reports/
│   ├── preflight.json
│   ├── cache-migration-v2.json
│   ├── progress.json
│   ├── semantic-audit.md
│   ├── final-qa.json
│   ├── final-qa.md
│   └── epubcheck.json
└── out/
    └── bilingual_epub/original_bilingual.epub
```

Rules:

- Never edit the user's original file in place.
- Treat `source/` as immutable after `manifest.json` records the SHA-256.
- Treat `cache.json` as the authoritative alignment and progress state.
- Keep one persistent translation worker or session and process one chapter at
  a time. Record its ID, the current chapter and phase, and the saved batch
  paths in `round-state.md`. Store the independent audit context ID separately.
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

## Resume after an interruption

Use the same project directory. Run `ainiee_translate.status` against
`work/cache.json` and compare its counts with the saved batch envelopes,
audit records, and `work/round-state.md`. Check each localized result against
its source and editorial snapshot by identity and hash. Resume a completed
translation at polish, and a completed polish at audit. If all batches for a
round are in the cache but the round has no acceptance record, resume at its
spot check before starting the next chapter. Reuse the saved translation
worker or session ID. During polish, reconcile staged drafts with the current
cache and resume after the last consecutive saved index. Review the saved
polish drafts in the independent audit context once the chapter's polish
stage is complete.

1. If the production cache already contains the accepted result for an index,
   leave it alone. An atomic write can succeed before the progress note is
   updated.
2. For ready results with valid v2 envelopes, apply the original envelopes to
   the production cache in reading order. Write an initial translation with
   `batch write` before writing the corresponding audited polish with
   `polish write`. Refresh status after each success.
3. For accepted results stranded in isolated caches, retain those caches as
   evidence and back up the production cache. Verify that the source hashes,
   item IDs, index alignment, editorial snapshot, and audit records agree.
   Read fresh envelopes from the production cache and copy only the verified
   result fields to the corresponding rows. For polish, also check that the
   exact initial translation used by the review is now in production. Limit
   fresh batches to the covered prefix of the next eligible rows for that
   item. Save any later verified rows for after the gap. Leave uncovered or
   conflicting rows pending with the specific reason.
4. If a strict writeback fails because of changed source, coverage, or
   editorial decisions, keep the original artifact. Resolve the mismatch
   and revalidate the affected rows before retrying. Do not bypass hash or
   status checks or replace the production cache with an isolated copy.

If the process must stop while a validated writeback is pending, record the
batch ID, item ID, index range, saved envelope path and exact blocker in
`work/round-state.md`. Keep that operational log separate from editorial
inputs such as `decision-log.md`, whose changes invalidate open envelopes.
