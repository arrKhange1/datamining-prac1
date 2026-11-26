"""Поиск по CDX-индексу Common Crawl (без загрузки WARC)."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import requests

USER_AGENT = "datamining-prac1/0.1 (university lab)"
COLLINFO_URL = "https://index.commoncrawl.org/collinfo.json"
DATA_BASE = "https://data.commoncrawl.org"


def get_latest_cdx_api(session: Optional[requests.Session] = None) -> str:
    sess = session or requests.Session()
    resp = sess.get(COLLINFO_URL, timeout=60, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    return resp.json()[0]["cdx-api"]


def search_cdx(keywords, domain=None, limit=10, session=None):
    sess = session or requests.Session()
    sess.headers.update({"User-Agent": USER_AGENT})
    api = get_latest_cdx_api(sess)
    if domain:
        params = {"url": domain, "matchType": "domain", "output": "json", "filter": "status:200", "limit": str(limit)}
    else:
        word = keywords[0] if keywords else "*"
        params = {"url": f"*{word}*", "output": "json", "filter": "status:200", "limit": str(limit)}
    resp = sess.get(api, params=params, timeout=90)
    if resp.status_code == 404:
        return []
    resp.raise_for_status()
    records = []
    for line in resp.text.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if isinstance(row, dict):
            if "original" not in row and "url" in row:
                row["original"] = row["url"]
            records.append(row)
    return records[:limit]


def format_timestamp(ts: str) -> str:
    ts = (ts or "").strip()
    if len(ts) >= 14 and ts.isdigit():
        return f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]} {ts[8:10]}:{ts[10:12]}:{ts[12:14]}"
    return ts


def warc_location(record):
    filename = record.get("filename")
    offset = record.get("offset")
    length = record.get("length")
    if not filename or offset is None or length is None:
        return None
    return {"url": f"{DATA_BASE}/{filename}", "offset": str(offset), "length": str(length)}
