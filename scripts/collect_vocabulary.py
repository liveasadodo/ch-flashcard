from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import http.client
import io
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import unicodedata
from pathlib import Path
from typing import Container, Iterable

from meaning_reports import process_reports


SUBTLEX_URL = "https://raw.githubusercontent.com/leonsilicon/subtlex-ch-wf/main/SUBTLEX-CH-WF.json"
HSK_URL = "https://raw.githubusercontent.com/uranbekanarbaev/hsk-3.0-vocabulary-dataset/main/data/hsk-3.0-all.csv"
CEDICT_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"
TATOEBA_URL = "https://tatoeba.org/en/api_v0/search"
MYMEMORY_URL = "https://api.mymemory.translated.net/get"

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
# Built from Weibo conversations by build_sns_frequency.py.
SNS_FREQUENCY_PATH = DATA_DIR / "sns_frequency.csv"
# Words that are frequent but make poor cards, such as personal names and word fragments.
EXCLUDED_WORDS_PATH = DATA_DIR / "excluded_words.txt"
# Words that make good cards although neither HSK nor CC-CEDICT lists them.
EXTRA_WORDS_PATH = DATA_DIR / "extra_words.txt"

DEFAULT_LIMIT = 5000

UNSPECIFIED_LICENSE = "Not specified by the source; review before redistribution"
SOURCES = {
    "SUBTLEX-CH-WF": {"url": SUBTLEX_URL, "domain": "subtitle", "license": UNSPECIFIED_LICENSE},
    "LCCC-base": {
        "url": "https://huggingface.co/datasets/silver/lccc",
        "domain": "social media conversation",
        "license": "MIT",
    },
    "weibo_senti_100k": {
        "url": "https://huggingface.co/datasets/dirtycomputer/weibo_senti_100k",
        "domain": "social media posts",
        "license": UNSPECIFIED_LICENSE,
    },
    "HSK-3.0": {
        "url": HSK_URL,
        "domain": "education",
        "license": "No licence granted for syllabus content; see LICENSE.md in the source repository",
    },
    "CC-CEDICT": {"url": CEDICT_URL, "domain": "dictionary", "license": "CC BY-SA 4.0"},
    "Tatoeba": {"url": TATOEBA_URL, "domain": "examples", "license": "CC BY 2.0 FR"},
    "MyMemory": {"url": MYMEMORY_URL, "domain": "Japanese translation", "license": UNSPECIFIED_LICENSE},
    "Claude": {
        "url": "https://claude.com/claude-code",
        "domain": "Japanese translation and example sentences",
        "license": "Glosses written with reference to CC-CEDICT senses (CC BY-SA 4.0)",
    },
}

FIELDNAMES = [
    "chinese",
    "pinyin",
    "part_of_speech",
    "hsk_level",
    "frequency_count",
    "frequency_per_million",
    "frequency_rank",
    "subtitle_per_million",
    "sns_per_million",
    "conversation_priority",
    "sources",
    "japanese_meaning",
    "examples",
    "example_pinyin",
    "example_japanese",
    "other_meanings",
    "other_meaning_examples",
    "other_meaning_example_pinyin",
    "other_meaning_example_japanese",
]


# Fields that always follow the current sources.
STATISTICS = {
    "frequency_count",
    "frequency_per_million",
    "frequency_rank",
    "subtitle_per_million",
    "sns_per_million",
    "conversation_priority",
    "sources",
}


class CollectionError(Exception):
    """A source could not be downloaded or parsed (exit code 2)."""


class InputError(CollectionError):
    """The configuration or an input file is invalid (exit code 1)."""


def normalize(text: object) -> str:
    return unicodedata.normalize("NFC", str(text).strip())


def contains_chinese(text: str) -> bool:
    return any("\u3400" <= char <= "\u9fff" for char in text)


def download(url: str, cache_path: Path, timeout: int = 30) -> bytes:
    if cache_path.exists():
        return cache_path.read_bytes()

    request = urllib.request.Request(url, headers={"User-Agent": "ch-flashcard-collector/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except (OSError, http.client.HTTPException) as exc:
        raise CollectionError(f"Unable to download {url}: {exc}") from exc

    if not payload:
        raise CollectionError(f"Downloaded empty response from {url}")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(payload)
    return payload


def parse_subtlex(payload: bytes) -> list[dict]:
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CollectionError(f"Invalid SUBTLEX JSON: {exc}") from exc

    rows = document.get("data")
    if not isinstance(rows, list):
        raise CollectionError("SUBTLEX JSON does not contain a data array")

    parsed = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        word = normalize(row.get("Word", ""))
        if not word or not contains_chinese(word):
            continue
        try:
            count = int(row.get("WCount", 0))
            per_million = float(row.get("W/million", 0))
        except (TypeError, ValueError):
            continue
        parsed.append({"chinese": word, "count": count, "per_million": per_million})
    return parsed


def read_sns_frequency(path: Path = SNS_FREQUENCY_PATH) -> list[dict]:
    if not path.is_file():
        raise InputError(f"Social media frequency table not found: {path}")
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [
            {
                "chinese": row["chinese"],
                "count": int(row["count"]),
                "per_million": float(row["per_million"]),
                "source": row["source"],
            }
            for row in csv.DictReader(handle)
        ]


def read_word_list(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    lines = path.read_text(encoding="utf-8").splitlines()
    return {word for line in lines for word in line.split("#")[0].split()}


def parse_hsk(payload: bytes) -> dict[str, dict]:
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CollectionError(f"Invalid HSK CSV encoding: {exc}") from exc

    entries: dict[str, dict] = {}
    reader = csv.DictReader(text.splitlines())
    required = {"hanzi", "pinyin", "part_of_speech", "level"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        raise CollectionError("HSK CSV is missing required columns")

    for row in reader:
        chinese = normalize(row.get("hanzi", ""))
        if not chinese or not contains_chinese(chinese):
            continue
        level = int(row["level"]) if str(row.get("level", "")).isdigit() else None
        entries[chinese] = {
            "chinese": chinese,
            "pinyin": normalize(row.get("pinyin", "")),
            "part_of_speech": normalize(row.get("part_of_speech", "")).replace("、", ","),
            "hsk_level": level,
        }
    return entries


def conversation_priority(frequency_rank: int | None) -> int:
    """Score 100 for the most frequent word, falling evenly each time the rank multiplies."""
    if frequency_rank is None:
        return 0
    return max(0, round(100 - 20 * math.log10(frequency_rank)))


def merge_entries(
    subtlex: Iterable[dict],
    sns: Iterable[dict],
    hsk: dict[str, dict],
    dictionary: Container[str] | None = None,
    excluded: Container[str] = frozenset(),
) -> list[dict]:
    """Rank words by their average frequency in subtitles and in social media conversations.

    With a dictionary, words found neither there nor in HSK are dropped: word segmentation
    also yields names and fragments.
    """
    merged: dict[str, dict] = {}
    for field, rows in (("sns_per_million", sns), ("subtitle_per_million", subtlex)):
        for row in rows:
            entry = merged.setdefault(row["chinese"], {
                "chinese": row["chinese"], "frequency_count": 0, "sources": [],
            })
            entry["frequency_count"] += row["count"]
            entry[field] = row["per_million"]
            entry["sources"].append(row.get("source", "SUBTLEX-CH-WF"))

    for chinese, hsk_row in hsk.items():
        entry = merged.setdefault(chinese, {"chinese": chinese, "sources": []})
        entry.update(hsk_row)
        entry["sources"].append("HSK-3.0")

    entries = [
        entry for chinese, entry in merged.items()
        if chinese not in excluded and (dictionary is None or chinese in hsk or chinese in dictionary)
    ]
    for entry in entries:
        entry["sources"] = "|".join(sorted(entry["sources"]))
        for field in FIELDNAMES[:FIELDNAMES.index("sources")]:
            entry.setdefault(field, "")
        if entry["frequency_count"] != "":
            total = (entry["subtitle_per_million"] or 0) + (entry["sns_per_million"] or 0)
            entry["frequency_per_million"] = round(total / 2, 2)

    ranked = [entry for entry in entries if entry["frequency_count"] != ""]
    ranked.sort(key=lambda entry: (-entry["frequency_per_million"], entry["chinese"]))
    for rank, entry in enumerate(ranked, start=1):
        entry["frequency_rank"] = rank
    for entry in entries:
        entry["conversation_priority"] = conversation_priority(entry["frequency_rank"] or None)
    return sorted(entries, key=ranking_key)


def ranking_key(row: dict) -> tuple[int, int, int, str]:
    def number(field: str, default: int) -> int:
        value = row.get(field)
        return default if value in ("", None) else int(value)

    return (
        -number("conversation_priority", 0),
        number("hsk_level", 100),
        number("frequency_rank", 10**9),
        row["chinese"],
    )


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Replace the file only once it is complete, so an interrupted run keeps the old data.
    temporary_path = path.with_name(f"{path.name}.tmp")
    with temporary_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in FIELDNAMES})
    temporary_path.replace(path)


def update_metadata(path: Path, checksums: dict[str, str | None], row_count: int) -> None:
    """Record the given sources, keeping entries for sources used by earlier runs."""
    try:
        recorded = json.loads(path.read_text(encoding="utf-8")).get("sources", [])
    except (FileNotFoundError, json.JSONDecodeError):
        recorded = []
    sources = {source["name"]: source for source in recorded}
    for name, checksum in checksums.items():
        sources[name] = {"name": name, **SOURCES[name]}
        if checksum:
            sources[name]["sha256"] = checksum
    path.write_text(
        json.dumps({"sources": list(sources.values()), "row_count": row_count}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def read_existing_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return [dict(row) for row in reader]


def merge_existing_rows(
    existing: list[dict], collected: list[dict], limit: int | None = None
) -> list[dict]:
    """Update existing rows and add new rows while fewer than limit are present.

    Source statistics are refreshed; any other field is only filled in when it is blank.
    """
    merged = [dict(row) for row in existing]
    existing_by_text = {
        normalize(row.get("chinese", "")): row
        for row in merged
        if normalize(row.get("chinese", ""))
    }

    for new_row in collected:
        chinese = normalize(new_row.get("chinese", ""))
        if chinese in existing_by_text:
            old_row = existing_by_text[chinese]
            for field, value in new_row.items():
                if field in STATISTICS or (not normalize(old_row.get(field, "")) and normalize(value)):
                    old_row[field] = value
        elif limit is None or len(merged) < limit:
            existing_by_text[chinese] = dict(new_row)
            merged.append(dict(new_row))
    return merged


def get_pinyin(text: str) -> str:
    try:
        from pypinyin import Style, pinyin
        return " ".join(part[0] for part in pinyin(text, style=Style.TONE))
    except ImportError:
        return ""


def parse_cedict(payload: bytes) -> dict[str, list[dict[str, str]]]:
    try:
        text = gzip.decompress(payload).decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CollectionError(f"Invalid CEDICT payload: {exc}") from exc

    entries: dict[str, list[dict[str, str]]] = {}
    pattern = re.compile(r"^(\S+)\s+(\S+)\s+\[([^\]]+)\]\s*/(.+)/$")
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        match = pattern.match(line)
        if not match:
            continue
        traditional, simplified, _cedict_pinyin, definitions = match.groups()
        senses = [normalize(item) for item in definitions.split("/") if normalize(item)]
        entry = {"simplified": simplified, "traditional": traditional, "senses": "|".join(senses)}
        entries.setdefault(simplified, []).append(entry)
    return entries


def translate_to_japanese(text: str, timeout: int = 20) -> str:
    if not text:
        return ""
    params = urllib.parse.urlencode({"q": text, "langpair": "en|ja"})
    request = urllib.request.Request(
        f"{MYMEMORY_URL}?{params}",
        headers={"User-Agent": "ch-flashcard-collector/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            document = json.loads(response.read().decode("utf-8"))
        translated = document.get("responseData", {}).get("translatedText", "")
        # The service reports an exhausted quota in place of the translation.
        if translated.upper().startswith("MYMEMORY WARNING"):
            return ""
        return normalize(translated)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError):
        return ""


def fetch_tatoeba_examples(chinese: str, limit: int = 3, timeout: int = 20) -> list[dict[str, str]]:
    params = urllib.parse.urlencode({
        "from": "cmn",
        "to": "jpn",
        "query": chinese,
        "limit": limit,
    })
    request = urllib.request.Request(
        f"{TATOEBA_URL}?{params}",
        headers={"User-Agent": "ch-flashcard-collector/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            document = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError):
        return []

    examples = []
    for result in document.get("results", []):
        sentence = normalize(result.get("text", ""))
        if not sentence or chinese not in sentence:
            continue
        translations = result.get("translations", [])
        japanese = ""
        for group in translations:
            if isinstance(group, list):
                for translation in group:
                    if isinstance(translation, dict) and translation.get("lang") == "jpn":
                        japanese = normalize(translation.get("text", ""))
                        break
            if japanese:
                break
        if sentence and japanese:
            examples.append({
                "chinese": sentence,
                "pinyin": get_pinyin(sentence),
                "japanese": japanese,
            })
        if len(examples) >= limit:
            break
    return examples


def join_field(rows: list[dict[str, str]], field: str) -> str:
    return " | ".join(normalize(row.get(field, "")) for row in rows if normalize(row.get(field, "")))


def enrich_row(row: dict, cedict: dict[str, list[dict[str, str]]]) -> dict:
    chinese = normalize(row.get("chinese", ""))
    entries = cedict.get(chinese, [])

    senses = []
    for entry in entries:
        senses.extend(sense for sense in entry["senses"].split("|") if sense)
    unique_senses = list(dict.fromkeys(senses))
    primary_sense = unique_senses[0] if unique_senses else ""
    other_senses = unique_senses[1:3]

    if not normalize(row.get("japanese_meaning", "")):
        row["japanese_meaning"] = translate_to_japanese(primary_sense)
    primary_meaning = normalize(row["japanese_meaning"])
    # Distinct English senses can share one translation; never repeat the primary meaning.
    other_meanings = [
        translated
        for translated in dict.fromkeys(translate_to_japanese(sense) for sense in other_senses)
        if translated and translated != primary_meaning
    ]

    examples = fetch_tatoeba_examples(chinese, limit=3)
    if not normalize(row.get("examples", "")):
        row["examples"] = join_field(examples, "chinese")
    if not normalize(row.get("example_pinyin", "")):
        row["example_pinyin"] = join_field(examples, "pinyin")
    if not normalize(row.get("example_japanese", "")):
        row["example_japanese"] = join_field(examples, "japanese")

    if other_senses:
        if not normalize(row.get("other_meanings", "")):
            row["other_meanings"] = " | ".join(other_meanings)
        for field in (
            "other_meaning_examples",
            "other_meaning_example_pinyin",
            "other_meaning_example_japanese",
        ):
            if field not in row:
                row[field] = ""
    else:
        for field in (
            "other_meanings",
            "other_meaning_examples",
            "other_meaning_example_pinyin",
            "other_meaning_example_japanese",
        ):
            if field not in row:
                row[field] = ""
    time.sleep(0.05)
    return row


def enrich_csv(input_path: Path, output_path: Path, limit: int | None = None) -> int:
    if limit is not None and limit < 1:
        raise InputError("--limit must be at least 1")
    if not input_path.is_file():
        raise InputError(f"Input CSV not found: {input_path}")
    rows = read_existing_rows(input_path)
    if not rows or "chinese" not in rows[0]:
        raise InputError(f"Input CSV has no vocabulary rows: {input_path}")

    cedict_payload = download(CEDICT_URL, input_path.parent / "cache" / "cedict.txt.gz")
    cedict = parse_cedict(cedict_payload)

    target_fields = ("japanese_meaning", "examples", "example_pinyin", "example_japanese")
    target_rows = rows[:limit]
    enriched_count = 0
    for index, row in enumerate(target_rows, start=1):
        if any(not normalize(row.get(field) or "") for field in target_fields):
            enrich_row(row, cedict)
            enriched_count += 1
        if index % 25 == 0:
            write_csv(output_path, rows)
            print(f"Enriched {index}/{len(target_rows)} entries", file=sys.stderr)

    # Rows beyond the limit are left unenriched but must stay in the file.
    write_csv(output_path, rows)
    update_metadata(
        output_path.parent / "sources.json",
        {"CC-CEDICT": sha256(cedict_payload), "Tatoeba": None, "MyMemory": None},
        len(rows),
    )
    return enriched_count


def collect(limit: int, output: Path, reselect: bool = False) -> int:
    if limit < 1:
        raise InputError("--limit must be at least 1")

    cache_dir = output.parent / "cache"
    subtlex_payload = download(SUBTLEX_URL, cache_dir / "subtlex-ch-wf.json")
    hsk_payload = download(HSK_URL, cache_dir / "hsk-3.0-all.csv")

    cedict_payload = download(CEDICT_URL, cache_dir / "cedict.txt.gz")

    collected = merge_entries(
        parse_subtlex(subtlex_payload),
        read_sns_frequency(),
        parse_hsk(hsk_payload),
        parse_cedict(cedict_payload).keys() | read_word_list(EXTRA_WORDS_PATH),
        read_word_list(EXCLUDED_WORDS_PATH),
    )
    existing = read_existing_rows(output)
    if reselect:
        selected = {row["chinese"] for row in collected[:limit]}
        existing = [row for row in existing if row["chinese"] in selected]
    rows = merge_existing_rows(existing, collected, limit)
    rows.sort(key=ranking_key)
    write_csv(output, rows)
    update_metadata(
        output.parent / "sources.json",
        {
            "SUBTLEX-CH-WF": sha256(subtlex_payload),
            # Both are counted once by build_sns_frequency.py, not downloaded here.
            "LCCC-base": None,
            "weibo_senti_100k": None,
            "HSK-3.0": sha256(hsk_payload),
            "CC-CEDICT": sha256(cedict_payload),
        },
        len(rows),
    )
    return len(rows)


def apply_reports(output: Path) -> None:
    """Correct meanings reported from the app; pending reports are retried on the next run."""
    def load_senses() -> dict[str, list[dict[str, str]]]:
        try:
            return parse_cedict(download(CEDICT_URL, output.parent / "cache" / "cedict.txt.gz"))
        except CollectionError as exc:
            print(f"Warning: correcting without dictionary senses: {exc}", file=sys.stderr)
            return {}

    rows = read_existing_rows(output)
    changed, pending = process_reports(rows, output.parent / "corrections.json", load_senses)
    if changed:
        write_csv(output, rows)
    print(f"Applied reported corrections to {changed} entries; {pending} reports pending")


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # argparse exits with 2 by default, which the spec reserves for source failures.
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = ArgumentParser(description="Collect Chinese flashcard vocabulary")
    parser.add_argument("--limit", type=int, help=f"Number of entries (default: {DEFAULT_LIMIT})")
    parser.add_argument("--output", type=Path, default=Path("data/chinese_vocabulary.csv"))
    parser.add_argument(
        "--reselect",
        action="store_true",
        help="Choose the entries again: delete existing rows that rank below --limit",
    )
    parser.add_argument("--enrich", action="store_true", help="Add Japanese meanings and Chinese/Japanese examples")
    parser.add_argument(
        "--enrich-only",
        action="store_true",
        help="Enrich an existing --output CSV without downloading or rebuilding vocabulary sources",
    )
    parser.add_argument(
        "--no-reports", action="store_true", help="Do not fetch or apply meaning reports from GitHub Issues"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # A redirected Windows console cannot encode every Chinese character.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    try:
        if args.enrich_only:
            count = enrich_csv(args.output, args.output, limit=args.limit)
            print(f"Enriched {count} entries in {args.output}")
            if not args.no_reports:
                apply_reports(args.output)
            return 0
        count = collect(DEFAULT_LIMIT if args.limit is None else args.limit, args.output, args.reselect)
        if args.enrich:
            enriched = enrich_csv(args.output, args.output)
            print(f"Enriched {enriched} entries")
        if not args.no_reports:
            apply_reports(args.output)
    except (InputError, OSError, ValueError, csv.Error) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 1
    except CollectionError as exc:
        print(f"Collection error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {count} entries to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
