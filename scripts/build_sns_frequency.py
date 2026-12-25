"""Count word frequencies in Weibo texts for data/sns_frequency.csv.

LCCC-base supplies the counts. Its authors deleted every conversation that contains a word
on their block list, such as 微信 or 中国, so words missing there are counted in
weibo_senti_100k instead.

The corpora are large downloads, so the resulting table is committed and the collector only
reads that. Rerun this script to rebuild the table:

    python -m pip install jieba
    python scripts/build_sns_frequency.py lccc_base_train.jsonl.gz weibo_senti_100k.csv
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sys
from collections import Counter
from collections.abc import Iterator
from itertools import islice
from multiprocessing import Pool
from pathlib import Path

from collect_vocabulary import (
    CEDICT_URL,
    EXTRA_WORDS_PATH,
    SNS_FREQUENCY_PATH,
    contains_chinese,
    download,
    normalize,
    parse_cedict,
    read_word_list,
)

CORPUS_URL = "https://huggingface.co/datasets/silver/lccc/resolve/main/lccc_base_train.jsonl.gz"
POSTS_URL = "https://huggingface.co/datasets/dirtycomputer/weibo_senti_100k/resolve/main/weibo_senti_100k.csv"
MIN_PER_MILLION = 1.0
# The smaller corpus needs more evidence per word.
MIN_POST_COUNT = 10
# Laughter and crying are typed at any length; count every length as one word.
REPEATED = re.compile(r"([哈呵嘿嘻呜啊嗯哦])\1{2,}")

tokenizer = None


def start_worker(words: list[str], extra_words: set[str]) -> None:
    global tokenizer
    import jieba

    tokenizer = jieba.Tokenizer()
    tokenizer.initialize()
    for word in words:
        if len(word) > 1 and not tokenizer.FREQ.get(word):
            # A low frequency still lets the dictionary word win over its single characters.
            tokenizer.add_word(word, freq=3)
    for word in extra_words:
        # The default frequency is high enough to keep the word whole.
        tokenizer.add_word(word)


def utterances(line: str) -> list[str]:
    return [REPEATED.sub(r"\1\1", re.sub(r"\s+", "", text)) for text in json.loads(line)]


def post_text(text: str) -> str:
    """Drop reposted text, user names, links, and [emoticon] codes."""
    text = re.sub(r"//\s*@.*", "", text)
    return REPEATED.sub(r"\1\1", re.sub(r"https?://\S+|回复\s*@[^:：]*[:：]|@[\w-]+|\[[^\]]*\]|\s+", "", text))


def count_posts(texts: list[str]) -> Counter:
    counts: Counter = Counter()
    for text in {post_text(text) for text in texts}:
        counts.update(word for word in tokenizer.cut(text) if contains_chinese(word))
    return counts


def count_lines(lines: list[str]) -> Counter:
    counts: Counter = Counter()
    seen: set[str] = set()
    for line in lines:
        for text in utterances(line):
            # A post is stored once per reply. Short texts are often repeated by different people.
            if len(text) >= 10:
                if text in seen:
                    continue
                seen.add(text)
            counts.update(word for word in tokenizer.cut(text) if contains_chinese(word))
    return counts


def batches(path: Path, sample: int, size: int = 4000) -> Iterator[list[str]]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        # Whole blocks are sampled so that repeated posts stay together and can be dropped.
        for index in range(sys.maxsize):
            block = list(islice(handle, size))
            if not block:
                return
            if index % sample == 0:
                yield block


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("corpus", type=Path, help=f"LCCC file, from {CORPUS_URL}")
    parser.add_argument("posts", type=Path, help=f"weibo_senti_100k file, from {POSTS_URL}")
    parser.add_argument("--sample", type=int, default=6, help="Read one of every N blocks (default: 6)")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()

    cache = SNS_FREQUENCY_PATH.parent / "cache" / "cedict.txt.gz"
    words = [word for word in parse_cedict(download(CEDICT_URL, cache)) if len(word) <= 6 and contains_chinese(word)]
    with args.posts.open("r", encoding="utf-8-sig", newline="") as handle:
        texts = [row["review"] for row in csv.DictReader(handle)]
    counts: Counter = Counter()
    post_counts: Counter = Counter()
    with Pool(args.jobs, start_worker, (words, read_word_list(EXTRA_WORDS_PATH))) as pool:
        for part in pool.imap_unordered(count_posts, [texts[i:i + 5000] for i in range(0, len(texts), 5000)]):
            post_counts.update(part)
        for part in pool.imap_unordered(count_lines, batches(args.corpus, args.sample)):
            counts.update(part)

    def table(source: str, counter: Counter, minimum: float) -> dict[str, tuple[int, float, str]]:
        total = sum(counter.values())
        print(f"Counted {total} words in {source}")
        return {
            normalize(word): (count, round(count * 1_000_000 / total, 2), source)
            for word, count in counter.items()
            if count >= minimum and count * 1_000_000 / total >= MIN_PER_MILLION
        }

    merged = {**table("weibo_senti_100k", post_counts, MIN_POST_COUNT), **table("LCCC-base", counts, 1)}
    rows = sorted(((word, *values) for word, values in merged.items()), key=lambda row: (-row[2], row[0]))
    with SNS_FREQUENCY_PATH.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("chinese", "count", "per_million", "source"))
        writer.writerows(rows)
    print(f"Wrote {len(rows)} to {SNS_FREQUENCY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
