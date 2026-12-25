# Chinese Flashcard Vocabulary Collection

## Purpose

Collect commonly used Simplified Chinese words, idioms, and phrases for a future
Chinese flashcard application.

## Data sources

1. **SUBTLEX-CH-WF**: word frequency from a Chinese subtitle corpus.
2. **New HSK 3.0 vocabulary**: a learning-oriented list containing Chinese text,
   pinyin, part of speech, and HSK level.

The first source strongly favors expressions used in spoken or conversational
media. The second source identifies useful educational vocabulary and provides
pinyin and grammar metadata. Neither source alone is assumed to prove
"conversational use"; source and metadata are always retained.

## Output

The script writes CSV files under `data/`:

- `chinese_vocabulary.csv`: final de-duplicated collection
- `sources.json`: source URLs and collection metadata
- `corrections.json`: meaning corrections taken from reports, created with the first one

The final CSV has these columns:

| Column | Type | Description |
|---|---|---|
| `chinese` | string | Simplified Chinese expression |
| `pinyin` | string | Pinyin when available from HSK |
| `part_of_speech` | string | Comma-separated labels when available |
| `hsk_level` | integer, optional | HSK 3.0 level |
| `frequency_count` | integer, optional | Occurrences in SUBTLEX-CH |
| `frequency_per_million` | float, optional | Occurrences per million words |
| `frequency_rank` | integer, optional | Rank in the SUBTLEX-CH word list |
| `conversation_priority` | integer | 0-100 score for conversational/card priority |
| `sources` | string | Pipe-separated source names |
| `japanese_meaning` | string | Japanese translation of the primary dictionary meaning |
| `examples` | string | One or more Chinese example sentences |
| `example_pinyin` | string | Pinyin for each example, in the same order |
| `example_japanese` | string | Japanese translation of each example |
| `other_meanings` | string | Japanese translations of additional meanings |
| `other_meaning_examples` | string | Example sentences associated with additional meanings |
| `other_meaning_example_pinyin` | string | Pinyin for additional-meaning examples |
| `other_meaning_example_japanese` | string | Japanese translations of additional-meaning examples |

When no additional dictionary meaning exists, `other_meanings` and all
`other_meaning_*` columns are left blank. These columns must not reuse the
primary meaning or its example sentences.

## Collection rules

- Download sources over HTTPS.
- Normalize Unicode with NFC.
- Remove empty entries, whitespace, and rows containing no Chinese characters.
- De-duplicate by exact Chinese text.
- Prefer HSK pinyin and part-of-speech metadata when the text appears in both sources.
- Rank output by conversational priority, then HSK level, then frequency rank.
- Never claim an expression is "most common" when only a rank or source list is known.
- Set a finite timeout and return a clear error if a source is unavailable.
- Use a cache under `data/cache/` so repeat runs do not download unchanged files.
- Preserve source URLs and license fields for future provenance review.
- Rebuilding never deletes existing rows or enriched fields. New rows are added only
  while the file holds fewer than `--limit` rows.
- With `--enrich-only`, `--limit` restricts how many rows are enriched; the remaining
  rows are kept unchanged. Without `--limit`, every row is enriched.

## Meaning reports

- After collecting or enriching, the script reads the reports that the app files as GitHub
  Issues. `--no-reports` skips this step.
- The repository is public, so only issues opened by the repository owner are used.
- A correction typed by the user is used as written. Otherwise the Claude API writes one from
  the dictionary senses, the examples, and the user's note.
- Each correction is recorded in `corrections.json` with its issue number, and every run applies
  the whole file again, so a rebuild keeps the corrections. A newer issue wins over an older one.
- A report is processed once. If GitHub or the Claude API is unavailable, the run prints a
  warning, keeps its other results, and retries the report on the next run.
- The script only reads from GitHub; it does not close or change issues.

## Command-line interface

```text
python scripts/collect_vocabulary.py [--limit 5000] [--output data/chinese_vocabulary.csv]
python scripts/collect_vocabulary.py --limit 5000 --enrich
python scripts/collect_vocabulary.py --enrich-only --output data/chinese_vocabulary.csv
```

Collection defaults to 5000 entries.

Exit codes:

- `0`: collection succeeded
- `1`: configuration or input error
- `2`: network or source download failure

# Flashcard Web App

## Purpose

Provide a browser-based study interface for `data/chinese_vocabulary.csv`.

## Functional requirements

- Load all CSV rows at startup and ignore rows with no `chinese` value.
- Show one vocabulary card at a time.
- Card front: Simplified Chinese vocabulary and Chinese example sentences only.
- Card front must not show pinyin, Japanese meaning, HSK level, or Japanese translations.
- Card back: pinyin, Japanese meaning, part of speech, HSK level, and primary examples.
- Card back primary examples include Chinese text, pinyin, and Japanese translation.
- Every primary example shown on the front must also be shown on the back.
- Card back includes the original vocabulary text and at least its primary example sentence.
- Revealing the answer hides the card front and adjusts the card height to the viewport.
- Front and back cards have the same fixed height.
- Card height uses available viewport height and is expanded without changing front/back alignment.
- Search and HSK controls share the header row on desktop.
- Back-side information uses compact, prioritized layout and must not require page scrolling.
- Back-side content is fitted within the card without an internal scrollbar.
- Back-side sections use the full card width and are stacked vertically.
- Card back provides audio buttons that read the vocabulary and every example sentence
  aloud in Mandarin. The front has no audio, because pronunciation is part of the answer.
- Audio uses the browser's built-in speech synthesis, with no audio files or requests made
  by the app. A non-Mandarin voice is never used; a message is shown when none is available.
- Playback stops when the same button is pressed again or the card changes. Audio buttons
  are hidden when the browser has no speech synthesis.
- If `other_meanings` exists, show additional meanings.
- Each shown meaning has a button to report an error, with an optional correction and note.
  Reports are kept in `localStorage`, can be edited or withdrawn, and survive a progress reset.
- Unsent reports are sent together by opening a prefilled GitHub Issue. The user confirms that
  the issue was created before the app marks them as sent. Reports beyond the address length
  limit stay unsent for the next issue.
- A sent report is dropped once the published meaning differs from the reported one.
- If additional-meaning example fields exist, show them; otherwise omit the section.
- Search Chinese, pinyin, Japanese meaning, or example text.
- Filter by HSK level.
- Support previous, next, shuffle, and reset actions.
- Mark cards as "known"; persist the status in `localStorage`.
- A card marked known is hidden until its review interval expires.
- Review intervals start at 3 days and double after every known rating:
  3, 6, 12, 24, 48, and so on.
- Show card position and learning progress.
- Support keyboard shortcuts: Space to reveal, left/right to navigate, 3 to mark as known.
- Preserve progress, the current card, and the selected HSK filter after a browser reload.
- Marking a card known keeps the study position and shuffled order.
- Text is scaled down when needed so that both faces fit the fixed card height.
- Work with no server-side backend and no build step.
- The app must open directly through `file://` without fetching CSV or other HTTP resources.

## Non-functional requirements

- The app must run from a static HTTP server or directly by opening `index.html`.
- CSV and app assets must use UTF-8.
- Cards must remain readable on desktop and mobile.
- Missing optional fields must render as an omitted section, never as "undefined".
- Unknown CSV values must not execute HTML.
