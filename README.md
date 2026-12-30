# Chinese Flashcard Vocabulary Collector

This project contains an early, specification-driven data collector for a
Chinese flashcard application. It chooses the words used most in conversation and on
social media, and produces a de-duplicated CSV from these datasets:

- `SUBTLEX-CH-WF` subtitle word frequencies
- Weibo word frequencies, included as `data/sns_frequency.csv`
- New HSK 3.0 vocabulary with pinyin and level metadata

## Usage

```powershell
python scripts/collect_vocabulary.py --limit 5000
```

The output is written to `data/chinese_vocabulary.csv`. Source metadata is
written to `data/sources.json`.

A run keeps every existing entry. Add `--reselect` to choose the entries again, which
deletes those that no longer rank within the limit. List words that should never become
cards in `data/excluded_words.txt`, and useful words that the dictionaries lack in
`data/extra_words.txt`.

To add Japanese meanings and examples, install dependencies and run enrichment:

```powershell
python -m pip install -r requirements.txt
python scripts/collect_vocabulary.py --limit 5000 --enrich
```

To enrich an existing CSV without rebuilding the vocabulary sources:

```powershell
python scripts/collect_vocabulary.py --enrich-only --output data/chinese_vocabulary.csv
```

Enrichment uses CC-CEDICT meanings, MyMemory English-to-Japanese translation,
Tatoeba Chinese-Japanese sentences, and `pypinyin`. Generated fields are
pipe-separated when one entry has multiple examples or meanings.

MyMemory has a small daily quota and translates single words poorly, so all 5,000
current meanings were written by Claude in Claude Code sessions instead and have not been
checked by a native speaker. Claude also wrote the examples of 1,021 entries that had no
suitable Tatoeba sentence. All other examples come from Tatoeba. `data/sources.json` lists the sources.

### Rebuilding the social media frequencies

This is only needed to change the corpora. Download `lccc_base_train.jsonl.gz` from
[LCCC](https://huggingface.co/datasets/silver/lccc) and `weibo_senti_100k.csv` from
[weibo_senti_100k](https://huggingface.co/datasets/dirtycomputer/weibo_senti_100k), then run:

```powershell
python -m pip install jieba
python scripts/build_sns_frequency.py lccc_base_train.jsonl.gz weibo_senti_100k.csv --jobs 8
```

### Correcting reported meanings

In the app, press 報告 next to a meaning, then 報告N件を送信 to file the reports as a
GitHub Issue. The issue is public. The next collection or enrichment run reads the
repository owner's reports, corrects the meanings, and records them in
`data/corrections.json`. Afterwards, regenerate the app data as described below.

Reports without a typed correction are corrected with the Claude API, which is
billed. Set up credentials first; without them, those reports stay pending:

```powershell
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

Pass `--no-reports` to skip this step.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Flashcard app

Open `index.html` directly in a browser. The app is fully static and does not
need a server or network connection. It loads the generated
`app-data.js` file and stores learning ratings in browser `localStorage`.

The app starts with the 50 words used most in conversation and on social media. Each word you
mark as 覚えた for the first time adds the next most frequent word. Search and the HSK filter only
cover the words added so far.

Press 中 → 日 above the card to switch between Chinese → Japanese and Japanese → Chinese.
The Japanese → Chinese question shows the meaning and the examples with the word replaced by
an underline. Its text box and canvas are for practising the answer by typing or by hand; what you
write is not checked or saved. Learning progress is kept separately for each direction.

Audio buttons on the answer side use the browser's speech synthesis, so a
Mandarin (zh-CN) voice must be available on the device or in the browser.

When `data/chinese_vocabulary.csv` changes, regenerate the browser data:

```powershell
python scripts/export_app_data.py
```
