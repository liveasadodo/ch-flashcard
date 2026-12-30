# Chinese Flashcard Vocabulary Collection

## Purpose

Collect Simplified Chinese words, idioms, and phrases for a Chinese flashcard
application, giving priority to those used most in conversation and on social media.

## Data sources

1. **SUBTLEX-CH-WF**: word frequency from a Chinese subtitle corpus.
2. **Social media word frequency** (`data/sns_frequency.csv`): counted from Weibo
   conversations (LCCC-base) by `scripts/build_sns_frequency.py`. LCCC-base leaves out every
   conversation that contains a word on its block list, such as 微信 or 点赞. Words that
   are therefore missing are counted from Weibo posts (`weibo_senti_100k`) instead, and
   the `source` column says which corpus was used.
3. **New HSK 3.0 vocabulary**: a learning-oriented list containing Chinese text,
   pinyin, part of speech, and HSK level.

The first source stands for spoken conversation and the second for social media. Together
they decide which words are chosen and in what order. HSK provides pinyin and grammar
metadata and only breaks ties. The corpora predate 2021, so newer slang is missing.
Source and metadata are always retained.

## Output

The script writes CSV files under `data/`:

- `chinese_vocabulary.csv`: final de-duplicated collection
- `sources.json`: source URLs and collection metadata
- `sns_frequency.csv`: social media word frequencies, an input built separately
- `excluded_words.txt`: hand-kept list of frequent words that make poor cards, such as
  personal names, word fragments, and slurs
- `extra_words.txt`: hand-kept list of words that make good cards although neither HSK nor
  CC-CEDICT lists them, such as 很多
- `corrections.json`: meaning corrections taken from reports, created with the first one

The final CSV has these columns:

| Column | Type | Description |
|---|---|---|
| `chinese` | string | Simplified Chinese expression |
| `pinyin` | string | Pinyin from HSK when available, otherwise based on `pypinyin` |
| `part_of_speech` | string | Comma-separated labels when available |
| `hsk_level` | integer, optional | HSK 3.0 level |
| `frequency_count` | integer, optional | Occurrences in the subtitle and social media corpora together |
| `frequency_per_million` | float, optional | Average of `subtitle_per_million` and `sns_per_million`; a missing value counts as 0 |
| `frequency_rank` | integer, optional | Rank by `frequency_per_million` among all candidates |
| `subtitle_per_million` | float, optional | Occurrences per million words in SUBTLEX-CH |
| `sns_per_million` | float, optional | Occurrences per million words on social media |
| `conversation_priority` | integer | 0-100 score from `frequency_rank`: `100 - 20 * log10(rank)`, or 0 without a frequency |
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
- Drop words listed in `excluded_words.txt`, and words found in none of HSK, CC-CEDICT,
  and `extra_words.txt`.
- Never claim an expression is "most common" when only a rank or source list is known.
- Set a finite timeout and return a clear error if a source is unavailable.
- Use a cache under `data/cache/` so repeat runs do not download unchanged files.
- Preserve source URLs and license fields for future provenance review.
- Rebuilding never deletes existing rows or enriched fields. New rows are added only
  while the file holds fewer than `--limit` rows. Frequency fields, priority, and sources
  are refreshed on every run.
- With `--reselect`, the entries are chosen again: existing rows that rank below `--limit`
  are deleted, and the remaining rows keep their enriched fields.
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
python scripts/collect_vocabulary.py --limit 5000 --reselect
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
- Start with only the 50 most frequent words, in order of `frequency_rank`. Each time the known
  count rises by one, add the next most frequent word, shuffle the cards, and continue from the
  first one. Rating a known word again in a review does not raise the count, so it adds nothing.
- The deck is therefore every known word plus the 50 most frequent words not yet known. Words
  already known when this limit was introduced stay in the deck.
- Search and the HSK filter only cover words in the deck.
- Study in either direction: Chinese to Japanese (default) or Japanese to Chinese. A button
  switches between them, and the choice is kept after a browser reload.
- Chinese to Japanese front: Simplified Chinese vocabulary and Chinese example sentences only.
  It must not show pinyin, Japanese meaning, HSK level, or Japanese translations.
- Japanese to Chinese front: Japanese meaning, and each Chinese example with its Japanese
  translation. Every occurrence of the vocabulary in an example is replaced by an underline
  as wide as the word. It must not show the vocabulary, pinyin, or HSK level.
- Japanese to Chinese front also has a text box and a canvas for writing the answer by keyboard
  or by hand. The app neither checks nor saves what is written. It stays while the same card is
  flipped and is cleared when the card changes.
- The card back is the same in both directions.
- Each direction has its own known ratings, review intervals, position, and deck. Reset clears
  only the ratings of the current direction, which returns its deck to 50 words.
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
- Marking a card known keeps the study position and order when it adds no word to the cards.
- Text is scaled down when needed so that both faces fit the fixed card height.
- Work with no server-side backend and no build step.
- The app must open directly through `file://` without fetching CSV or other HTTP resources.

## Non-functional requirements

- The app must run from a static HTTP server or directly by opening `index.html`.
- CSV and app assets must use UTF-8.
- Cards must remain readable on desktop and mobile.
- Missing optional fields must render as an omitted section, never as "undefined".
- Unknown CSV values must not execute HTML.
