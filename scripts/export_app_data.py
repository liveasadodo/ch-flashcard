from __future__ import annotations

import csv
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "data" / "chinese_vocabulary.csv"
OUTPUT_PATH = ROOT / "app-data.js"


def main() -> int:
    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = [
            {key: value.strip() for key, value in row.items()}
            for row in csv.DictReader(handle)
            if row.get("chinese", "").strip()
        ]

    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    OUTPUT_PATH.write_text(
        f"window.CH_FLASHCARD_DATA={payload};\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(rows)} cards to {OUTPUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
