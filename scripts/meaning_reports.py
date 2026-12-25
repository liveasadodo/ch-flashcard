"""Apply meaning corrections reported from the flashcard app through GitHub Issues."""
from __future__ import annotations

import http.client
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable


REPORT_OWNER = "liveasadodo"
REPORT_REPOSITORY = "liveasadodo/ch-flashcard"
REPORT_TITLE = "[flashcard-report]"
ISSUES_URL = f"https://api.github.com/repos/{REPORT_REPOSITORY}/issues"
PAGE_SIZE = 100

FIELDS = ("japanese_meaning", "other_meanings")
CLAUDE_MODEL = "claude-opus-5-6"
CLAUDE_BATCH_SIZE = 20

SYSTEM_PROMPT = """\
You correct Japanese glosses on Chinese flashcards for Japanese learners of Mandarin.
Most of the glosses were machine-translated from English dictionary senses, so typical faults are
a wrong sense, romaji, leftover English, unnatural Japanese, or a dictionary note instead of a meaning.

Each item has an id, the word, the reported field, and the gloss that a learner reported as wrong.
Use the dictionary senses and example sentences as evidence.
- japanese_meaning: return exactly one gloss for the word's most common sense. Near-synonyms may be
  joined with "；" inside it.
- other_meanings: return one gloss for each further common sense, at most three, without repeating
  japanese_meaning. Return an empty list if the word has no other common sense.
Write short, natural dictionary-style Japanese without pinyin or explanations. If the reported gloss
is already right, return it unchanged. Return every id once."""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "corrections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "meanings": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "meanings"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["corrections"],
    "additionalProperties": False,
}


class ReportError(Exception):
    """Reports could not be fetched or corrected; they stay pending for the next run."""


def fetch_issues(timeout: int = 30) -> list[dict]:
    """Return the owner's report issues, oldest first."""
    issues: list[dict] = []
    page = 1
    while True:
        request = urllib.request.Request(
            f"{ISSUES_URL}?creator={REPORT_OWNER}&state=all&per_page={PAGE_SIZE}&page={page}",
            headers={"User-Agent": "ch-flashcard-collector/1.0", "Accept": "application/vnd.github+json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                batch = json.loads(response.read().decode("utf-8"))
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise ReportError(f"Unable to download reports from GitHub: {exc}") from exc
        if not isinstance(batch, list):
            raise ReportError("GitHub returned an unexpected response for the reports")
        issues.extend(batch)
        if len(batch) < PAGE_SIZE:
            break
        page += 1
    # The repository is public, so never trust an issue that somebody else opened.
    return sorted(
        (
            issue
            for issue in issues
            if issue.get("user", {}).get("login") == REPORT_OWNER
            and str(issue.get("title", "")).startswith(REPORT_TITLE)
            and "pull_request" not in issue
        ),
        key=lambda issue: issue["number"],
    )


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""


def split_meanings(value: str) -> list[str]:
    parts = (clean(part) for part in re.split(r"[|｜\r\n]+", value))
    return list(dict.fromkeys(part for part in parts if part))


def format_meaning(field: str, meanings: list[str]) -> str:
    return ("；" if field == "japanese_meaning" else " | ").join(meanings)


def parse_issue(issue: dict) -> list[dict]:
    """Read the JSON block that the app writes into an issue body."""
    match = re.search(r"^```json\s*\n(.*?)\n```", str(issue.get("body") or "").replace("\r\n", "\n"), re.S | re.M)
    try:
        items = json.loads(match.group(1)) if match else None
    except ValueError:
        items = None
    if not isinstance(items, list):
        print(f"Warning: issue #{issue['number']} has no readable report", file=sys.stderr)
        return []

    reports = []
    for item in items:
        if not isinstance(item, dict) or item.get("field") not in FIELDS or not clean(item.get("chinese")):
            print(f"Warning: skipped an invalid report in issue #{issue['number']}", file=sys.stderr)
            continue
        correction = item.get("correction")
        reports.append({
            "issue": issue["number"],
            "chinese": clean(item["chinese"]),
            "field": item["field"],
            "current": clean(item.get("current")),
            "note": clean(item.get("note")),
            "value": format_meaning(
                item["field"], split_meanings(correction if isinstance(correction, str) else "")
            ),
        })
    return reports


def correction_key(item: dict) -> tuple[int, str, str]:
    return item["issue"], item["chinese"], item["field"]


def load_corrections(path: Path) -> list[dict]:
    if not path.exists():
        return []
    # An unreadable file must stop the run: treating it as empty would overwrite it.
    try:
        corrections = json.loads(path.read_text(encoding="utf-8"))["corrections"]
        return sorted(corrections, key=correction_key)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Invalid corrections file {path}: {exc!r}") from exc


def save_corrections(path: Path, corrections: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(f"{path.name}.tmp")
    temporary_path.write_text(
        json.dumps({"corrections": corrections}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary_path.replace(path)


def ask_claude(items: list[dict]) -> dict[int, list[str]]:
    """Return corrected meanings by item id."""
    try:
        import anthropic
    except ImportError as exc:
        raise ReportError("the anthropic package is missing; run: python -m pip install -r requirements.txt") from exc

    try:
        response = anthropic.Anthropic().beta.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM_PROMPT,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
            messages=[{"role": "user", "content": json.dumps(items, ensure_ascii=False)}],
        )
    except anthropic.AuthenticationError as exc:
        raise ReportError("Claude API credentials were rejected") from exc
    except anthropic.RateLimitError as exc:
        raise ReportError("Claude API rate limit reached") from exc
    except anthropic.APIStatusError as exc:
        raise ReportError(f"Claude API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise ReportError("could not connect to the Claude API") from exc
    except (anthropic.AnthropicError, TypeError) as exc:
        # The SDK raises these before sending when it finds no credentials.
        raise ReportError(f"Claude API is not configured: {exc}") from exc

    if response.stop_reason != "end_turn":
        raise ReportError(f"Claude returned no usable correction ({response.stop_reason})")
    try:
        text = "".join(block.text for block in response.content if block.type == "text")
        return {item["id"]: item["meanings"] for item in json.loads(text)["corrections"]}
    except (ValueError, KeyError, TypeError) as exc:
        raise ReportError("Claude returned an unreadable correction") from exc


def correct_with_claude(
    reports: list[dict], rows: dict[str, dict], load_senses: Callable[[], dict[str, list[dict]]]
) -> list[dict]:
    senses = load_senses()
    corrected = []
    for start in range(0, len(reports), CLAUDE_BATCH_SIZE):
        batch = reports[start:start + CLAUDE_BATCH_SIZE]
        items = []
        for index, report in enumerate(batch):
            row = rows[report["chinese"]]
            items.append({
                "id": index,
                "chinese": report["chinese"],
                "pinyin": row.get("pinyin", ""),
                "field": report["field"],
                "reported_gloss": report["current"] or row.get(report["field"], ""),
                "learner_note": report["note"],
                "japanese_meaning": row.get("japanese_meaning", ""),
                "other_meanings": row.get("other_meanings", ""),
                "dictionary_senses": [entry["senses"] for entry in senses.get(report["chinese"], [])],
                "examples": row.get("examples", ""),
                "example_japanese": row.get("example_japanese", ""),
            })
        try:
            answers = ask_claude(items)
        except ReportError as exc:
            print(f"Warning: {exc}", file=sys.stderr)
            break
        for index, report in enumerate(batch):
            meanings = answers.get(index)
            if meanings is None:
                continue
            meanings = split_meanings("\n".join(meanings))
            if report["field"] == "japanese_meaning" and not meanings:
                continue
            corrected.append({**report, "value": format_meaning(report["field"], meanings)})
    return corrected


def apply_corrections(rows: list[dict], corrections: list[dict]) -> int:
    """Write corrections into the rows; a newer issue wins over an older one."""
    by_text = {row["chinese"]: row for row in rows}
    changed = set()
    for item in sorted(corrections, key=correction_key):
        row = by_text.get(item["chinese"])
        if row is None:
            continue
        before = [row.get(field) or "" for field in FIELDS]
        row[item["field"]] = item["value"]
        others = split_meanings(row.get("other_meanings") or "")
        if row.get("japanese_meaning") in others:
            # Additional meanings must never repeat the primary meaning.
            others.remove(row["japanese_meaning"])
            row["other_meanings"] = format_meaning("other_meanings", others)
        if before != [row.get(field) or "" for field in FIELDS]:
            changed.add(item["chinese"])
    return len(changed)


def process_reports(
    rows: list[dict], corrections_path: Path, load_senses: Callable[[], dict[str, list[dict]]]
) -> tuple[int, int]:
    """Resolve new reports, then apply every known correction. Returns (changed, pending)."""
    corrections = load_corrections(corrections_path)
    resolved = {correction_key(item) for item in corrections}
    by_text = {row["chinese"]: row for row in rows}

    try:
        found = {correction_key(report): report for issue in fetch_issues() for report in parse_issue(issue)}
    except ReportError as exc:
        print(f"Warning: {exc}", file=sys.stderr)
        found = {}
    reports = [report for key, report in found.items() if key not in resolved]

    new = [{**report, "source": "user"} for report in reports if report["value"]]
    unanswered = [report for report in reports if not report["value"] and report["chinese"] in by_text]
    if unanswered:
        new.extend(
            {**report, "source": CLAUDE_MODEL}
            for report in correct_with_claude(unanswered, by_text, load_senses)
        )
    if new:
        corrections = sorted(corrections + new, key=correction_key)
        save_corrections(corrections_path, corrections)

    for item in new:
        print(f"Corrected {item['chinese']} {item['field']}: {item['current']} -> {item['value']} ({item['source']})")
    pending = [report for report in reports if correction_key(report) not in {correction_key(item) for item in new}]
    for report in pending:
        print(
            f"Pending report: {report['chinese']} {report['field']} (issue #{report['issue']})", file=sys.stderr
        )
    return apply_corrections(rows, corrections), len(pending)
