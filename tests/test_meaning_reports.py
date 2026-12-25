import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import collect_vocabulary as collector
import meaning_reports as reports


def report(chinese="完", field="japanese_meaning", correction="", current="owaru", note=""):
    return {"chinese": chinese, "field": field, "current": current, "correction": correction, "note": note}


def issue(number, items, login=reports.REPORT_OWNER, title=f"{reports.REPORT_TITLE} 1件"):
    body = f"報告です。\r\n\r\n```json\r\n{json.dumps(items, ensure_ascii=False)}\r\n```\r\n"
    return {"number": number, "title": title, "user": {"login": login}, "body": body}


class MeaningReportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "corrections.json"
        self.rows = [
            {"chinese": "完", "japanese_meaning": "owaru", "other_meanings": "終わる | 1個"},
            {"chinese": "钱", "japanese_meaning": "姓：銭", "other_meanings": "コイン | 資金"},
        ]

    def run_reports(self, issues, claude=None):
        fetch = {"side_effect": issues} if isinstance(issues, Exception) else {"return_value": issues}
        ask = {"side_effect": claude or AssertionError("Claude must not be called")}
        self.stderr = io.StringIO()
        with patch.object(reports, "fetch_issues", **fetch), patch.object(reports, "ask_claude", **ask) as mock, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(self.stderr):
            result = reports.process_reports(self.rows, self.path, lambda: {})
        self.claude_calls = mock.call_count
        return result

    def test_user_correction_is_applied_recorded_and_not_repeated(self):
        issues = [issue(1, [report(correction="終わる；終える")])]
        self.assertEqual(self.run_reports(issues), (1, 0))
        self.assertEqual(self.rows[0]["japanese_meaning"], "終わる；終える")
        self.assertEqual(reports.load_corrections(self.path)[0]["source"], "user")
        self.assertEqual(self.run_reports(issues), (0, 0))
        self.assertEqual(len(reports.load_corrections(self.path)), 1)

    def test_corrections_survive_rebuild_and_github_outage(self):
        self.run_reports([issue(1, [report(correction="終える")])])
        self.rows[0]["japanese_meaning"] = "owaru"
        self.assertEqual(self.run_reports(reports.ReportError("offline")), (1, 0))
        self.assertEqual(self.rows[0]["japanese_meaning"], "終える")
        self.assertIn("offline", self.stderr.getvalue())

    def test_primary_correction_is_removed_from_other_meanings(self):
        self.run_reports([issue(1, [report(correction="終わる")])])
        self.assertEqual(self.rows[0]["other_meanings"], "1個")

    def test_claude_corrects_reports_without_a_correction(self):
        answer = {0: ["お金"], 1: ["費用", "資金"]}
        items = [report("钱"), report("钱", "other_meanings")]
        self.assertEqual(self.run_reports([issue(1, items)], lambda _: answer), (1, 0))
        self.assertEqual(self.rows[1]["japanese_meaning"], "お金")
        self.assertEqual(self.rows[1]["other_meanings"], "費用 | 資金")
        self.assertEqual(self.claude_calls, 1)

    def test_claude_failure_keeps_report_pending(self):
        issues = [issue(1, [report("钱"), report(correction="終える")])]
        self.assertEqual(self.run_reports(issues, reports.ReportError("no key")), (1, 1))
        self.assertEqual(self.rows[1]["japanese_meaning"], "姓：銭")
        self.assertEqual(self.run_reports(issues, lambda _: {0: ["お金"]}), (1, 0))
        self.assertEqual(self.run_reports(issues), (0, 0))

    def test_empty_primary_answer_stays_pending(self):
        self.assertEqual(self.run_reports([issue(1, [report("钱")])], lambda _: {0: []}), (0, 1))

    def test_newer_issue_wins_and_unknown_word_is_harmless(self):
        issues = [issue(9, [report(correction="新")]), issue(3, [report(correction="旧"), report("无", correction="x")])]
        self.assertEqual(self.run_reports(issues), (1, 0))
        self.assertEqual(self.rows[0]["japanese_meaning"], "新")

    def test_only_owner_report_issues_are_fetched(self):
        listing = [
            issue(3, []), issue(2, [], login="stranger"), issue(1, [], title="Bug"), {**issue(4, []), "pull_request": {}},
        ]
        response = io.BytesIO(json.dumps(listing).encode())
        with patch("urllib.request.urlopen", return_value=response):
            self.assertEqual([item["number"] for item in reports.fetch_issues()], [3])
        with patch("urllib.request.urlopen", side_effect=TimeoutError("slow")), self.assertRaises(reports.ReportError):
            reports.fetch_issues()

    def test_malformed_reports_are_skipped(self):
        bad = [None, {"field": "pinyin", "chinese": "完"}, {"field": "japanese_meaning"}]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(reports.parse_issue(issue(1, bad)), [])
            self.assertEqual(reports.parse_issue({"number": 1, "body": None}), [])

    def test_unreadable_corrections_file_is_not_overwritten(self):
        self.path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_reports([])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{}")

    def test_command_applies_reports_unless_disabled(self):
        output = self.path.with_name("out.csv")
        collector.write_csv(output, self.rows)
        issues = [issue(1, [report(correction="終える")])]
        arguments = ["--enrich-only", "--output", str(output)]
        with patch.object(collector, "enrich_csv", return_value=0), \
             patch.object(reports, "fetch_issues", return_value=issues) as fetch, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(collector.main([*arguments, "--no-reports"]), 0)
            fetch.assert_not_called()
            self.assertEqual(collector.main(arguments), 0)
        self.assertEqual(collector.read_existing_rows(output)[0]["japanese_meaning"], "終える")

    def test_app_and_collector_agree_on_the_report_format(self):
        root = Path(__file__).resolve().parents[1]
        javascript = (root / "app.js").read_text(encoding="utf-8")
        html = (root / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'REPORT_TITLE = "{reports.REPORT_TITLE}"', javascript)
        self.assertIn(f"https://github.com/{reports.REPORT_REPOSITORY}/issues/new", javascript)
        for field in reports.FIELDS:
            self.assertIn(f'data-field="{field}"', html)


if __name__ == "__main__":
    unittest.main()
