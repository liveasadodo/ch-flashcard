import contextlib
import csv
import io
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

        self.assertEqual(
            collector.parse_subtlex(subtlex), [{"chinese": "你好", "count": 500, "per_million": 12.5}]
        )
        entries = collector.parse_hsk(hsk)
        self.assertEqual(entries["你好"]["hsk_level"], 1)

    def test_merge_is_deduplicated_and_writes_csv(self):
        subtlex = [{"chinese": "你好", "count": 500, "per_million": 12.5}]
        sns = [{"chinese": "你好", "count": 100, "per_million": 7.5, "source": "LCCC-base"}]
        hsk = {"你好": {"chinese": "你好", "pinyin": "nǐ hǎo", "part_of_speech": "代", "hsk_level": 1}}

        rows = collector.merge_entries(subtlex, sns, hsk)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["frequency_count"], 600)
        self.assertEqual(rows[0]["frequency_per_million"], 10.0)
        self.assertIn("LCCC-base", rows[0]["sources"])
        self.assertIn("SUBTLEX-CH-WF", rows[0]["sources"])
        self.assertIn("HSK-3.0", rows[0]["sources"])

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "vocabulary.csv"
            collector.write_csv(output, rows)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                result = list(csv.DictReader(handle))
            self.assertEqual(result[0]["chinese"], "你好")
            self.assertEqual(result[0]["pinyin"], "nǐ hǎo")

    def test_conversation_and_social_media_frequency_decide_the_order(self):
        subtlex = [
            {"chinese": "甲", "count": 1, "per_million": 30.0},
            {"chinese": "乙", "count": 1, "per_million": 20.0},
        ]
        sns = [
            {"chinese": "乙", "count": 1, "per_million": 20.0, "source": "LCCC-base"},
            {"chinese": "丙", "count": 1, "per_million": 50.0, "source": "weibo_senti_100k"},
        ]
        hsk = {
            word: {"chinese": word, "pinyin": "", "part_of_speech": "", "hsk_level": level}
            for word, level in (("甲", 1), ("丁", 1), ("戊", 2))
        }
        rows = collector.merge_entries(subtlex, sns, hsk)
        self.assertEqual([row["chinese"] for row in rows], ["丙", "乙", "甲", "丁", "戊"])
        self.assertEqual([row["frequency_rank"] for row in rows], [1, 2, 3, "", ""])
        self.assertEqual([row["conversation_priority"] for row in rows], [100, 94, 90, 0, 0])
        self.assertEqual(rows[0]["subtitle_per_million"], "")

    def test_excluded_and_unknown_words_are_dropped(self):
        subtlex = [{"chinese": word, "count": 1, "per_million": 1.0} for word in "甲乙丙丁"]
        hsk = {"甲": {"chinese": "甲", "pinyin": "", "part_of_speech": "", "hsk_level": 1}}
        rows = collector.merge_entries(subtlex, [], hsk, dictionary={"乙", "丙"}, excluded={"丙"})
        self.assertEqual({row["chinese"] for row in rows}, {"甲", "乙"})

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "excluded.txt"
            path.write_text("# names\n甲 乙  # note\n\n丙\n", encoding="utf-8")
            self.assertEqual(collector.read_word_list(path), {"甲", "乙", "丙"})

    def test_only_reselect_deletes_rows_below_the_limit(self):
        candidates = [
            {"chinese": word, "frequency_rank": rank, "conversation_priority": 100 - rank}
            for rank, word in enumerate("甲乙丙", start=1)
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out.csv"
            for reselect, expected in ((False, ["乙", "丙"]), (True, ["甲", "乙"])):
                collector.write_csv(output, [
                    {"chinese": "丙", "japanese_meaning": "三"}, {"chinese": "乙", "japanese_meaning": "二"},
                ])
                with patch.object(collector, "download", return_value=b""), \
                     patch.object(collector, "parse_subtlex", return_value=[]), \
                     patch.object(collector, "parse_hsk", return_value={}), \
                     patch.object(collector, "parse_cedict", return_value={}), \
                     patch.object(collector, "merge_entries", return_value=candidates):
                    collector.collect(2, output, reselect)
                rows = collector.read_existing_rows(output)
                self.assertEqual([row["chinese"] for row in rows], expected)
                self.assertEqual({row["chinese"]: row["japanese_meaning"] for row in rows}["乙"], "二")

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

    def test_limit_caps_new_rows_without_dropping_existing(self):
        existing = [{"chinese": "甲"}, {"chinese": "乙"}]
        collected = [{"chinese": "丙"}, {"chinese": "丁"}, {"chinese": "乙", "pinyin": "yǐ"}]

        result = collector.merge_existing_rows(existing, collected, limit=3)
        self.assertEqual([row["chinese"] for row in result], ["甲", "乙", "丙"])
        self.assertEqual(result[1]["pinyin"], "yǐ")
        self.assertEqual(len(collector.merge_existing_rows(existing, collected, limit=1)), 2)

    def test_other_meanings_never_repeat_primary(self):
        cedict = {"懂": [{"simplified": "懂", "traditional": "懂", "senses": "to understand|to comprehend|to know"}]}
        translations = {"to understand": "理解する", "to comprehend": "理解する", "to know": "知る"}
        with patch.object(collector, "translate_to_japanese", side_effect=translations.get), \
             patch.object(collector, "fetch_tatoeba_examples", return_value=[]):
            result = collector.enrich_row({"chinese": "懂"}, cedict)
        self.assertEqual(result["japanese_meaning"], "理解する")
        self.assertEqual(result["other_meanings"], "知る")

    def test_translation_quota_warning_is_not_a_meaning(self):
        payload = {"responseData": {"translatedText": "MYMEMORY WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS"}}
        response = io.BytesIO(json.dumps(payload).encode())
        with patch("urllib.request.urlopen", return_value=response):
            self.assertEqual(collector.translate_to_japanese("to die"), "")

    def test_enrich_limit_keeps_remaining_rows_and_records_licenses(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out.csv"
            collector.write_csv(output, [{"chinese": "甲"}, {"chinese": "乙"}])
            with patch.object(collector, "download", return_value=b""), \
                 patch.object(collector, "parse_cedict", return_value={}), \
                 patch.object(collector, "fetch_tatoeba_examples", return_value=[]):
                self.assertEqual(collector.enrich_csv(output, output, limit=1), 1)
            self.assertEqual([row["chinese"] for row in collector.read_existing_rows(output)], ["甲", "乙"])
            metadata = json.loads((Path(directory) / "sources.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["row_count"], 2)
            self.assertTrue(all(source["license"] for source in metadata["sources"]))

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            output = str(Path(directory) / "out.csv")
            self.assertEqual(collector.main(["--limit", "0", "--output", output]), 1)
            self.assertEqual(collector.main(["--enrich-only", "--output", output]), 1)
            with self.assertRaises(SystemExit) as raised:
                collector.main(["--limit", "abc"])
            self.assertEqual(raised.exception.code, 1)
            with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
                self.assertEqual(collector.main(["--output", output]), 2)

    def test_shipped_data_follows_spec(self):
        root = Path(__file__).resolve().parents[1]
        rows = collector.read_existing_rows(root / "data" / "chinese_vocabulary.csv")
        self.assertEqual(rows, sorted(rows, key=collector.ranking_key))
        self.assertEqual(len(rows), len({row["chinese"] for row in rows}))
        for row in rows:
            self.assertNotIn("、", row["part_of_speech"])
            if row["japanese_meaning"]:
                self.assertNotIn(row["japanese_meaning"], row["other_meanings"].split(" | "))
        app_data = (root / "app-data.js").read_text(encoding="utf-8")
        exported = json.loads(app_data.removeprefix("window.CH_FLASHCARD_DATA=").strip().removesuffix(";"))
        self.assertEqual(exported, [{key: value.strip() for key, value in row.items()} for row in rows])

    def test_card_back_shows_all_required_fields(self):
        html = (Path(__file__).resolve().parents[1] / "index.html").read_text(encoding="utf-8")
        front, back = html.split('id="card-back"')
        for element_id in ("card-pinyin", "card-meaning", "card-part-of-speech", "card-level", "card-examples"):
            self.assertIn(f'id="{element_id}"', back)
            self.assertNotIn(f'id="{element_id}"', front)


if __name__ == "__main__":
    unittest.main()
