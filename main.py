#!/usr/bin/env python3
"""Практика 1: поиск по архиву Common Crawl (CDX + опционально WARC)."""

from __future__ import annotations

import argparse
import sys
import warnings
from typing import List

warnings.filterwarnings("ignore", message="urllib3 v2 only supports OpenSSL")

import requests
from tabulate import tabulate
from tqdm import tqdm

from cdx_client import format_timestamp, search_cdx
from warc_fetch import enrich_with_text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Поиск страниц в Common Crawl по ключевым словам и/или домену",
    )
    parser.add_argument(
        "keywords",
        nargs="*",
        help="Одно или несколько ключевых слов для поиска",
    )
    parser.add_argument(
        "--domain",
        default=None,
        help="Фильтр по домену (например, pstu.ru)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Ограничение числа результатов (по умолчанию 10)",
    )
    parser.add_argument(
        "--show-text",
        action="store_true",
        help="Загрузить фрагмент текста страницы из WARC (Range-запрос)",
    )
    return parser


def run(keywords: List[str], domain: str | None, limit: int, show_text: bool) -> int:
    if not keywords and not domain:
        print("Укажите keywords и/или --domain", file=sys.stderr)
        return 2

    print("Ищу в CDX-индексе Common Crawl...", flush=True)
    try:
        records = search_cdx(keywords=list(keywords), domain=domain, limit=limit)
    except Exception as exc:  # noqa: BLE001
        print(f"Ошибка CDX: {exc}", file=sys.stderr)
        return 1

    if not records:
        print("Ничего не найдено.")
        return 0

    session = requests.Session()
    rows = []
    iterator = records
    if show_text:
        iterator = tqdm(records, desc="WARC", unit="page")

    for rec in iterator:
        url = rec.get("original") or rec.get("url") or ""
        date = format_timestamp(rec.get("timestamp", ""))
        title = ""
        text = ""
        if show_text:
            extra = enrich_with_text(rec, session=session)
            title = extra.get("title") or ""
            text = extra.get("text") or ""
        row = [url, date, title]
        if show_text:
            row.append(text)
        rows.append(row)

    headers = ["URL", "Дата архивации", "Заголовок"]
    if show_text:
        headers.append("Фрагмент текста")

    print(tabulate(rows, headers=headers, tablefmt="grid", maxcolwidths=[50, 20, 30, 50][: len(headers)]))
    print(f"\nНайдено: {len(rows)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return run(args.keywords, args.domain, args.limit, args.show_text)


if __name__ == "__main__":
    raise SystemExit(main())
