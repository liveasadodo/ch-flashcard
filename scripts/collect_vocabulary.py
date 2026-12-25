from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import http.client
import io
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import unicodedata
from pathlib import Path
from typing import Iterable

from meaning_reports import process_reports


SUBTLEX_URL = "https://raw.githubusercontent.com/leonsilicon/subtlex-ch-wf/main/SUBTLEX-CH-WF.json"
HSK_URL = "https://raw.githubusercontent.com/uranbekanarbaev/hsk-3.0-vocabulary-dataset/main/data/hsk-3.0-all.csv"
CEDICT_URL = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"
TATOEBA_URL = "https://tatoeba.org/en/api_v0/search"
MYMEMORY_URL = "https://api.mymemory.translated.net/get"

DEFAULT_LIMIT = 5000

UNSPECIFIED_LICENSE = "Not specified by the source; review before redistribution"
SOURCES = {
    "SUBTLEX-CH-WF": {"url": SUBTLEX_URL, "domain": "subtitle", "license": UNSPECIFIED_LICENSE},
    "HSK-3.0": {
        "url": HSK_URL,
        "domain": "education",
        "license": "No licence granted for syllabus content; see LICENSE.md in the source repository",
    },
    "CC-CEDICT": {"url": CEDICT_URL, "domain": "dictionary", "license": "CC BY-SA 4.0"},
    "Tatoeba": {"url": TATOEBA_URL, "domain": "examples", "license": "CC BY 2.0 FR"},
    "MyMemory": {"url": MYMEMORY_URL, "domain": "Japanese translation", "license": UNSPECIFIED_LICENSE},
}

FIELDNAMES = [
    "chinese",
    "pinyin",
    "part_of_speech",
    "hsk_level",
    "frequency_count",
    "frequency_per_million",
    "frequency_rank",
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
    for rank, row in enumerate(rows, start=1):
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
        parsed.append({
            "chinese": word,
            "frequency_count": count,
            "frequency_per_million": per_million,
            "frequency_rank": rank,
        })
    return parsed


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


def conversation_priority(hsk_level: int | None, frequency_rank: int | None) -> int:
    score = 35
    if hsk_level is not None:
        score += max(0, 20 - hsk_level * 2)
    if frequency_rank is not None:
        if frequency_rank <= 100:
            score += 45
        elif frequency_rank <= 500:
            score += 35
        elif frequency_rank <= 2000:
            score += 25
        elif frequency_rank <= 10000:
            score += 15
    if hsk_level is not None and frequency_rank is not None:
        score += 5
    return min(100, score)


def merge_entries(subtlex: Iterable[dict], hsk: dict[str, dict]) -> list[dict]:
    merged: dict[str, dict] = {}

    for row in subtlex:
        chinese = row["chinese"]
        merged[chinese] = dict(row)
        merged[chinese]["sources"] = "SUBTLEX-CH-WF"

    for chinese, hsk_row in hsk.items():
        if chinese in merged:
            merged[chinese].update(hsk_row)
            merged[chinese]["sources"] = "HSK-3.0|SUBTLEX-CH-WF"
        else:
            merged[chinese] = dict(hsk_row)
            merged[chinese]["sources"] = "HSK-3.0"

    for row in merged.values():
        row.setdefault("pinyin", "")
        row.setdefault("part_of_speech", "")
        row.setdefault("hsk_level", "")
        row.setdefault("frequency_count", "")
        row.setdefault("frequency_per_million", "")
        row.setdefault("frequency_rank", "")
        rank = row["frequency_rank"] if row["frequency_rank"] != "" else None
        level = row["hsk_level"] if row["hsk_level"] != "" else None
        row["conversation_priority"] = conversation_priority(level, rank)

    return sorted(merged.values(), key=ranking_key)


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
    """Fill blanks in existing rows and add new rows while fewer than limit are present."""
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
                if not normalize(old_row.get(field, "")) and normalize(value):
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


def collect(limit: int, output: Path) -> int:
    if limit < 1:
        raise InputError("--limit must be at least 1")

    cache_dir = output.parent / "cache"
    subtlex_payload = download(SUBTLEX_URL, cache_dir / "subtlex-ch-wf.json")
    hsk_payload = download(HSK_URL, cache_dir / "hsk-3.0-all.csv")

    collected = merge_entries(parse_subtlex(subtlex_payload), parse_hsk(hsk_payload))
    rows = merge_existing_rows(read_existing_rows(output), collected, limit)
    rows.sort(key=ranking_key)
    write_csv(output, rows)
    update_metadata(
        output.parent / "sources.json",
        {"SUBTLEX-CH-WF": sha256(subtlex_payload), "HSK-3.0": sha256(hsk_payload)},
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
        count = collect(DEFAULT_LIMIT if args.limit is None else args.limit, args.output)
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
