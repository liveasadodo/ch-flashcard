# Chinese Flashcard Vocabulary Collector

This project contains an early, specification-driven data collector for a
Chinese flashcard application. It downloads two public datasets and produces a
de-duplicated CSV:

- `SUBTLEX-CH-WF` subtitle word frequencies
- New HSK 3.0 vocabulary with pinyin and level metadata

## Usage

```powershell
python scripts/collect_vocabulary.py --limit 5000
```

The output is written to `data/chinese_vocabulary.csv`. Source metadata is
written to `data/sources.json`.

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

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Flashcard app

Open `index.html` directly in a browser. The app is fully static and does not
need a server or network connection. It loads the generated
`app-data.js` file and stores learning ratings in browser `localStorage`.

Audio buttons on the answer side use the browser's speech synthesis, so a
Mandarin (zh-CN) voice must be available on the device or in the browser.

When `data/chinese_vocabulary.csv` changes, regenerate the browser data:

```powershell
python scripts/export_app_data.py
```
