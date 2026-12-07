# AI-assisted bilingual EPUB acceptance standard

## Required passes

1. **Source analysis:** identify genre, audience, argument structure, voice,
   terminology, names, citations, notes, and formatting hazards.
2. **Translation:** produce a complete paragraph-aligned Chinese translation.
3. **Editorial polish:** improve Chinese while preserving every proposition.
4. **Independent semantic audit:** compare source and polished target without
   trusting the earlier reasoning.
5. **Mechanical and EPUB QA:** run deterministic checks and EPUB validation.

Do not collapse these passes into one prompt.

## Severity model

- **Error:** omission, addition, wrong fact, reversed logic, broken placeholder,
  missing locked term, untranslated segment, corrupt EPUB, or inaccessible
  navigation. Delivery is blocked.
- **Review:** suspicious length, number-format difference, possible residual
  English, ambiguous terminology, style inconsistency, or reader-specific
  rendering concern. Resolve or document it.
- **Editorial note:** optional improvement or factual concern that does not
  make the translation wrong.

## Sample acceptance

An approval chapter must demonstrate:

- stable key terminology and names;
- natural Chinese appropriate to the book's audience;
- preserved voice and argument structure;
- source-first bilingual typography;
- correct headings, emphasis, links, notes, images, and paragraph alignment;
- valid source/target language tags and bilingual publication metadata;
- one adjacent source/target pair in the declared order for every bilingual
  segment, with no orphan source or target;
- unique document IDs and no duplicated non-text media in target clones;
- zero mechanical errors in the scoped QA report.

Apply the user's sample decisions globally through the glossary, style guide,
and decision log before translating later chapters.

## Final acceptance

The final edition must have:

- 100% non-empty translation coverage for intended content;
- no unresolved `error` findings;
- all recurring terminology locked and checked;
- no known semantic omissions, additions, reversals, or attribution errors;
- a valid ZIP/EPUB package with working table of contents and reading order;
- an EPUBCheck pass and a clean source-versus-output resource comparison,
  including byte-identical retained images, fonts, stylesheets, and media;
- English followed immediately by its corresponding Chinese paragraph;
- spot checks at the beginning, middle, and end, plus notes and image-heavy
  sections;
- preserved project cache, reports, and source hash for reproducibility.

Automated success does not justify the label “human proofread.” Describe the
result as an AI-assisted edited edition unless a qualified human has completed
and accepted a full review.
