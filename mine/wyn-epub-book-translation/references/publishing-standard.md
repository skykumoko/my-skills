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

The approval excerpts must demonstrate:

- stable key terminology and names;
- natural Chinese appropriate to the book's audience;
- preserved voice and argument structure;
- English-first presentation and one corresponding translation per source block;
- preserved headings, emphasis, links, and notes where present.

For an EPUB sample, also check language tags and publication metadata, adjacent
source/target blocks, unique document IDs, non-text media, and scoped mechanical
QA before sharing it.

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
- paragraph-by-paragraph alignment in the validated paired export;
- English followed by its corresponding Chinese paragraph in normal prose,
  and complete English lists followed by their corresponding Chinese lists;
- Chinese text sized at 80% of its English counterpart in the reading layout,
  unless the user requests a different size;
- the same list items, numbering, nesting, anchors, and links before and after
  grouping;
- spot checks at the beginning, middle, and end, plus notes and image-heavy
  sections;
- preserved project cache, reports, and source hash for reproducibility.

Automated success does not justify the label “human proofread.” Describe the
result as an AI-assisted edited edition unless a qualified human has completed
and accepted a full review.
