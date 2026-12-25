import csv
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import collect_vocabulary as collector


class CollectorTests(unittest.TestCase):
    def test_flashcard_assets_exist_and_reference_csv(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "index.html").read_text(encoding="utf-8")
        javascript = (root / "app.js").read_text(encoding="utf-8")
        css = (root / "app.css").read_text(encoding="utf-8")
        app_data = (root / "app-data.js").read_text(encoding="utf-8")

        self.assertIn('id="card"', html)
        self.assertIn('id="known-button"', html)
        self.assertNotIn("もう一度", html)
        self.assertNotIn("難しい", html)
        self.assertIn('id="front-examples"', html)
        self.assertIn('id="card-back-chinese"', html)
        self.assertIn('id="card-pinyin"', html)
        self.assertIn('id="search-input-inline"', html)
        self.assertIn('id="level-select-inline"', html)
        self.assertIn("app-data.js", html)
        self.assertIn("CH_FLASHCARD_DATA", app_data)
        self.assertNotIn("fetch(", javascript)
        self.assertIn("cardFront.hidden", javascript)
        self.assertIn("chinese.forEach", javascript)
        self.assertIn("scheduleNextReview", javascript)
        self.assertIn("nextReviewAt", javascript)
        self.assertIn("3 * (2 ** (knownCount - 1))", javascript)
        self.assertIn("localStorage", javascript)
        self.assertIn(".card", css)
        self.assertIn("overflow-y: hidden", css)
        self.assertIn("flex-direction: column", css)
        self.assertIn("[hidden]", css)
        self.assertIn("elements.back.hidden = !revealed", javascript)

    def test_vocabulary_csv_has_required_app_columns(self):
        root = Path(__file__).resolve().parents[1]
        csv_path = root / "data" / "chinese_vocabulary.csv"
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            row = next(reader)
            required = {
                "chinese",
                "pinyin",
                "hsk_level",
                "japanese_meaning",
                "examples",
                "example_pinyin",
                "example_japanese",
            }
            self.assertTrue(required.issubset(set(reader.fieldnames or [])))
            self.assertTrue(row["chinese"])

    def test_normalize_and_chinese_filter(self):
        self.assertEqual(collector.normalize(" 你好 "), "你好")
        self.assertTrue(collector.contains_chinese("你好"))
        self.assertFalse(collector.contains_chinese("hello"))

    def test_parse_subtlex_and_hsk(self):
        subtlex = json.dumps({
            "data": [
                {"Word": "你好", "WCount": 500, "W/million": 12.5},
                {"Word": "english", "WCount": 1, "W/million": 0.1},
            ]
        }).encode()
        hsk = "hanzi,pinyin,part_of_speech,level\n你好,nǐ hǎo,代,1\n".encode("utf-8")

        self.assertEqual(len(collector.parse_subtlex(subtlex)), 1)
        entries = collector.parse_hsk(hsk)
        self.assertEqual(entries["你好"]["hsk_level"], 1)

    def test_merge_is_deduplicated_and_writes_csv(self):
        subtlex = [{"chinese": "你好", "frequency_count": 500, "frequency_per_million": 12.5, "frequency_rank": 1}]
        hsk = {"你好": {"chinese": "你好", "pinyin": "nǐ hǎo", "part_of_speech": "代", "hsk_level": 1}}

        rows = collector.merge_entries(subtlex, hsk)
        self.assertEqual(len(rows), 1)
        self.assertIn("SUBTLEX-CH-WF", rows[0]["sources"])
        self.assertIn("HSK-3.0", rows[0]["sources"])

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "vocabulary.csv"
            collector.write_csv(output, rows)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                result = list(csv.DictReader(handle))
            self.assertEqual(result[0]["chinese"], "你好")
            self.assertEqual(result[0]["pinyin"], "nǐ hǎo")

    def test_limit_rejects_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(collector.CollectionError):
                collector.collect(0, Path(directory) / "out.csv")

    def test_cedict_parser(self):
        import gzip
        payload = gzip.compress(
            "# CC-CEDICT\n你好 你好 [ni3 hao3] /hello/hi/\n".encode("utf-8")
        )
        entries = collector.parse_cedict(payload)
        self.assertEqual(entries["你好"][0]["senses"], "hello|hi")

    def test_enrichment_columns_are_written(self):
        rows = [{
            "chinese": "你好",
            "pinyin": "nǐ hǎo",
            "japanese_meaning": "",
            "examples": "",
            "other_meanings": "",
            "other_meaning_examples": "",
            "other_meaning_example_pinyin": "",
            "other_meaning_example_japanese": "",
        }]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out.csv"
            collector.write_csv(output, rows)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                result = list(csv.DictReader(handle))
            self.assertIn("japanese_meaning", result[0])
            self.assertIn("other_meaning_example_japanese", result[0])

    def test_optional_meaning_columns_are_blank_without_other_sense(self):
        row = {"chinese": "猫"}
        cedict = {
            "猫": [{
                "simplified": "猫",
                "traditional": "貓",
                "senses": "cat",
            }]
        }
        with patch.object(collector, "translate_to_japanese", return_value="ねこ"), \
             patch.object(collector, "fetch_tatoeba_examples", return_value=[]):
            result = collector.enrich_row(row, cedict)

        self.assertEqual(result["japanese_meaning"], "ねこ")
        self.assertEqual(result["other_meanings"], "")
        self.assertEqual(result["other_meaning_examples"], "")
        self.assertEqual(result["other_meaning_example_pinyin"], "")
        self.assertEqual(result["other_meaning_example_japanese"], "")

    def test_existing_rows_and_enriched_fields_are_preserved(self):
        existing = [{
            "chinese": "你好",
            "japanese_meaning": "既存の訳",
            "examples": "既存の例文",
        }]
        collected = [{
            "chinese": "你好",
            "japanese_meaning": "新しい訳",
            "examples": "新しい例文",
            "frequency_count": "500",
        }, {
            "chinese": "再见",
            "japanese_meaning": "",
            "frequency_count": "100",
        }]

        result = collector.merge_existing_rows(existing, collected)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["japanese_meaning"], "既存の訳")
        self.assertEqual(result[0]["examples"], "既存の例文")
        self.assertEqual(result[0]["frequency_count"], "500")
        self.assertEqual(result[1]["chinese"], "再见")


if __name__ == "__main__":
    unittest.main()
