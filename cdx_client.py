"""Поиск по CDX-индексу Common Crawl (без загрузки WARC)."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional
from urllib.parse import unquote

import requests

USER_AGENT = "datamining-prac1/1.0 (university lab; mailto:dev.arthurkh@gmail.com)"
COLLINFO_URL = "https://index.commoncrawl.org/collinfo.json"
DATA_BASE = "https://data.commoncrawl.org"


def list_cdx_apis(session: Optional[requests.Session] = None, n: int = 3) -> List[str]:
    sess = session or requests.Session()
    resp = sess.get(COLLINFO_URL, timeout=60, headers={"User-Agent": USER_AGENT})
    resp.raise_for_status()
    collections = resp.json()
    if not collections:
        raise RuntimeError("Список коллекций Common Crawl пуст")
    return [c["cdx-api"] for c in collections[:n]]


def get_latest_cdx_api(session: Optional[requests.Session] = None) -> str:
    return list_cdx_apis(session, n=1)[0]


def _normalize_record(row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict):
        return None
    item = dict(row)
    if "original" not in item and "url" in item:
        item["original"] = item["url"]
    if "statuscode" not in item and "status" in item:
        item["statuscode"] = item["status"]
    return item


def _parse_cdx_response(text: str) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        item = _normalize_record(row)
        if item:
            records.append(item)
    return records


def _query_cdx(
    sess: requests.Session,
    api: str,
    params: Dict[str, Any],
    retries: int = 4,
) -> List[Dict[str, Any]]:
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            resp = sess.get(api, params=params, timeout=90)
            if resp.status_code == 404:
                return []
            if resp.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                last_exc = requests.HTTPError(f"{resp.status_code} for {resp.url}", response=resp)
                continue
            resp.raise_for_status()
            return _parse_cdx_response(resp.text)
        except requests.RequestException as exc:
            last_exc = exc
            time.sleep(1.5 * (attempt + 1))
    if last_exc:
        raise last_exc
    return []


def _filter_by_keywords(records: List[Dict[str, Any]], parts: List[str]) -> List[Dict[str, Any]]:
    if not parts:
        return records
    filtered = []
    for rec in records:
        url = unquote((rec.get("original") or rec.get("url") or "").lower())
        if any(p.lower() in url for p in parts):
            filtered.append(rec)
    return filtered


def search_cdx(
    keywords: List[str],
    domain: Optional[str] = None,
    limit: int = 10,
    cdx_api: Optional[str] = None,
    session: Optional[requests.Session] = None,
) -> List[Dict[str, Any]]:
    """
    Поиск в CDX.
    - с --domain: matchType=domain
    - keywords: фильтр URL; без домена — несколько URL-шаблонов
    """
    sess = session or requests.Session()
    sess.headers.update({"User-Agent": USER_AGENT})

    apis = [cdx_api] if cdx_api else list_cdx_apis(sess, n=3)
    parts = [k.strip() for k in keywords if k and k.strip()]
    host = domain.strip().lstrip(".") if domain else None

    records: List[Dict[str, Any]] = []

    for api in apis:
        if host:
            params = {
                "url": host,
                "matchType": "domain",
                "output": "json",
                "filter": "status:200",
                "limit": str(max(limit * 5, limit)),
            }
            records = _query_cdx(sess, api, params)
            filtered = _filter_by_keywords(records, parts)
            records = filtered or records
        else:
            if not parts:
                raise ValueError("Нужно указать keywords и/или --domain")
            seen = set()
            patterns = []
            for word in parts:
                patterns.extend(
                    [
                        f"*{word}*",
                        f"*.ru/*{word}*",
                        f"*.org/*{word}*",
                        f"*.com/*{word}*",
                    ]
                )
            for pattern in patterns:
                params = {
                    "url": pattern,
                    "output": "json",
                    "filter": "status:200",
                    "limit": str(limit),
                }
                try:
                    chunk = _query_cdx(sess, api, params)
                except requests.RequestException:
                    continue
                for rec in chunk:
                    key = (rec.get("original") or rec.get("url"), rec.get("timestamp"))
                    if key in seen:
                        continue
                    seen.add(key)
                    records.append(rec)
                    if len(records) >= limit:
                        break
                if len(records) >= limit:
                    break

        if records:
            break

    return records[:limit]


def format_timestamp(ts: str) -> str:
    """YYYYMMDDhhmmss -> YYYY-MM-DD HH:MM:SS"""
    ts = (ts or "").strip()
    if len(ts) >= 14 and ts.isdigit():
        return f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]} {ts[8:10]}:{ts[10:12]}:{ts[12:14]}"
    return ts


def warc_location(record: Dict[str, Any]) -> Optional[Dict[str, str]]:
    filename = record.get("filename")
    offset = record.get("offset")
    length = record.get("length")
    if not filename or offset is None or length is None:
        return None
    return {
        "url": f"{DATA_BASE}/{filename}",
        "offset": str(offset),
        "length": str(length),
    }
