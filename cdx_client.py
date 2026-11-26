"""Поиск по CDX-индексу Common Crawl.

Сначала пробуем index.commoncrawl.org (CDX API).
Если сервер режет соединение (rate limit) — читаем CDX-файлы
напрямую с data.commoncrawl.org (cluster.idx + Range).
"""

from __future__ import annotations

import gzip
import io
import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote

import requests

USER_AGENT = "datamining-prac1/1.0 (university lab; mailto:dev.arthurkh@gmail.com)"
COLLINFO_URL = "https://index.commoncrawl.org/collinfo.json"
DATA_BASE = "https://data.commoncrawl.org"

# запасные коллекции, если collinfo недоступен
FALLBACK_CRAWLS = [
    "CC-MAIN-2026-47",
    "CC-MAIN-2026-43",
    "CC-MAIN-2026-39",
    "CC-MAIN-2026-30",
]


def _session() -> requests.Session:
    sess = requests.Session()
    sess.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Connection": "close",
            "Accept": "*/*",
        }
    )
    return sess


def list_cdx_apis(session: Optional[requests.Session] = None, n: int = 3) -> List[str]:
    sess = session or _session()
    # collinfo часто режется rate limit'ом — пробуем коротко, иначе fallback
    for attempt in range(2):
        try:
            resp = sess.get(COLLINFO_URL, timeout=20)
            if resp.status_code in (429, 500, 502, 503, 504) or not resp.content:
                time.sleep(1.5)
                sess = _session()
                continue
            resp.raise_for_status()
            collections = resp.json()
            return [c["cdx-api"] for c in collections[:n]]
        except (requests.RequestException, ValueError):
            time.sleep(1.5)
            sess = _session()
    return [f"https://index.commoncrawl.org/{c}-index" for c in FALLBACK_CRAWLS[:n]]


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


def _query_cdx_api(
    sess: requests.Session,
    api: str,
    params: Dict[str, Any],
    retries: int = 2,
) -> List[Dict[str, Any]]:
    """Короткие ретраи: при ConnectionError сразу сдаёмся (пойдём в S3)."""
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            local = _session()
            resp = local.get(api, params=params, timeout=25)
            if resp.status_code == 404:
                return []
            if resp.status_code in (429, 500, 502, 503, 504) or not resp.content:
                time.sleep(1.5 * (attempt + 1))
                last_exc = requests.HTTPError(
                    f"{resp.status_code or 'empty'} for {api}", response=resp
                )
                continue
            resp.raise_for_status()
            return _parse_cdx_response(resp.text)
        except requests.RequestException as exc:
            last_exc = exc
            # обрыв соединения = rate limit CC, нет смысла долбить
            if isinstance(exc, requests.ConnectionError):
                raise
            time.sleep(1.5 * (attempt + 1))
    if last_exc:
        raise last_exc
    return []


def _keyword_aliases(parts: List[str]) -> List[str]:
    """Добавляем латиницу для частых кириллических запросов."""
    mapping = {
        "итас": ["itas", "itas"],
        "пермь": ["perm", "permy"],
        "пнипу": ["pstu", "pnipu"],
        "политех": ["pstu", "polytech"],
        "мгу": ["msu"],
        "мфти": ["mipt"],
    }
    out: List[str] = []
    seen = set()
    for p in parts:
        variants = [p, p.lower()]
        variants.extend(mapping.get(p.lower(), []))
        for v in variants:
            if v and v.lower() not in seen:
                seen.add(v.lower())
                out.append(v)
    return out


def _filter_by_keywords(records: List[Dict[str, Any]], parts: List[str]) -> List[Dict[str, Any]]:
    if not parts:
        return records
    needles = [p.lower() for p in _keyword_aliases(parts)]
    filtered = []
    for rec in records:
        url = unquote((rec.get("original") or rec.get("url") or "").lower())
        if any(n in url for n in needles):
            filtered.append(rec)
    return filtered


def _host_to_surt_prefix(host: str) -> str:
    host = host.strip().lower().lstrip(".")
    if host.startswith("www."):
        host = host[4:]
    parts = host.split(".")
    parts.reverse()
    return ",".join(parts) + ")"


# -------------------- S3 / cluster.idx fallback --------------------


def _latest_crawl_id(sess: requests.Session) -> str:
    try:
        # лёгкий HTML со списком коллекций — ходит на S3, не на index server
        resp = sess.get(
            f"{DATA_BASE}/cc-index/collections/index.html",
            timeout=60,
        )
        if resp.ok:
            ids = re.findall(r"CC-MAIN-\d{4}-\d{2}", resp.text)
            if ids:
                return ids[0]
    except requests.RequestException:
        pass
    return FALLBACK_CRAWLS[0]


def _idx_url(crawl: str) -> str:
    return f"{DATA_BASE}/cc-index/collections/{crawl}/indexes/cluster.idx"


def _cdx_file_url(crawl: str, filename: str) -> str:
    return f"{DATA_BASE}/cc-index/collections/{crawl}/indexes/{filename}"


def _idx_size(sess: requests.Session, crawl: str) -> int:
    resp = sess.head(_idx_url(crawl), timeout=60)
    resp.raise_for_status()
    return int(resp.headers["Content-Length"])


def _idx_read(sess: requests.Session, crawl: str, start: int, nbytes: int, size: int) -> bytes:
    end = min(size - 1, start + nbytes - 1)
    resp = sess.get(
        _idx_url(crawl),
        headers={"Range": f"bytes={start}-{end}"},
        timeout=60,
    )
    resp.raise_for_status()
    return resp.content


def _idx_line_at(sess: requests.Session, crawl: str, pos: int, size: int) -> str:
    data = _idx_read(sess, crawl, pos, 32768, size)
    text = data.decode("utf-8", errors="replace")
    if pos > 0:
        nl = text.find("\n")
        if nl != -1:
            text = text[nl + 1 :]
    return text.split("\n", 1)[0]


def _idx_key(line: str) -> str:
    return line.split("\t", 1)[0].split(" ", 1)[0]


def _idx_lower_bound(sess: requests.Session, crawl: str, target: str, size: int) -> int:
    lo, hi = 0, size
    for _ in range(46):
        if lo >= hi:
            break
        mid = (lo + hi) // 2
        key = _idx_key(_idx_line_at(sess, crawl, mid, size))
        if key < target:
            lo = mid + 1
        else:
            hi = mid
    return hi


def _parse_cluster_line(line: str) -> Optional[Tuple[str, str, int, int]]:
    tabs = line.split("\t")
    if len(tabs) < 4:
        return None
    return tabs[0], tabs[1], int(tabs[2]), int(tabs[3])


def _parse_cdxj_block(raw: bytes) -> List[Dict[str, Any]]:
    text = gzip.GzipFile(fileobj=io.BytesIO(raw)).read().decode("utf-8", errors="replace")
    records: List[Dict[str, Any]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            left, js = line.rsplit(" {", 1)
            js = "{" + js
            _surt, ts = left.rsplit(" ", 1)
            obj = json.loads(js)
        except (ValueError, json.JSONDecodeError):
            continue
        if "timestamp" not in obj:
            obj["timestamp"] = ts
        item = _normalize_record(obj)
        if item:
            records.append(item)
    return records


def search_cdx_via_s3(
    domain: str,
    keywords: Optional[List[str]] = None,
    limit: int = 10,
    session: Optional[requests.Session] = None,
    crawl: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Поиск по домену через cluster.idx + Range к cdx-*.gz на S3."""
    sess = session or _session()
    crawl = crawl or _latest_crawl_id(sess)
    size = _idx_size(sess, crawl)
    prefix = _host_to_surt_prefix(domain)

    # блок, где начинается домен, и следующий после домена
    start_pos = _idx_lower_bound(sess, crawl, prefix, size)
    # предыдущий блок тоже может содержать начало домена
    start_pos = max(0, start_pos - 300000)
    end_pos = _idx_lower_bound(sess, crawl, prefix[:-1] + chr(ord(prefix[-1]) + 1), size)
    end_pos = min(size, max(end_pos, start_pos + 1) + 300000)

    # читаем окно cluster.idx
    data = b""
    cur = start_pos
    while cur < end_pos:
        chunk = _idx_read(sess, crawl, cur, 65536, size)
        if not chunk:
            break
        data += chunk
        cur += len(chunk)
        if len(data) > 2_000_000:
            break

    text = data.decode("utf-8", errors="replace")
    if start_pos > 0:
        nl = text.find("\n")
        if nl != -1:
            text = text[nl + 1 :]

    blocks = []
    for line in text.splitlines():
        parsed = _parse_cluster_line(line)
        if not parsed:
            continue
        key = _idx_key(line)
        # берём блоки, пересекающие наш SURT-префикс
        if key.startswith(prefix) or key.startswith(prefix.rstrip(")")):
            blocks.append(parsed)
        elif blocks and key > prefix + "\xff":
            break

    # если точных блоков мало — возьмём ближайший вокруг lower_bound
    if not blocks:
        mid_line = _idx_line_at(sess, crawl, _idx_lower_bound(sess, crawl, prefix, size), size)
        # и строку чуть раньше
        prev_line = _idx_line_at(
            sess, crawl, max(0, _idx_lower_bound(sess, crawl, prefix, size) - 5000), size
        )
        for line in (prev_line, mid_line):
            parsed = _parse_cluster_line(line)
            if parsed:
                blocks.append(parsed)

    parts = [k.strip() for k in (keywords or []) if k and k.strip()]
    records: List[Dict[str, Any]] = []
    seen = set()

    for _key, cdx_name, offset, length in blocks:
        url = _cdx_file_url(crawl, cdx_name)
        resp = sess.get(
            url,
            headers={"Range": f"bytes={offset}-{offset + length - 1}"},
            timeout=120,
        )
        if resp.status_code not in (200, 206):
            continue
        for rec in _parse_cdxj_block(resp.content):
            page_url = rec.get("original") or rec.get("url") or ""
            if domain.lower() not in page_url.lower():
                continue
            status = str(rec.get("statuscode") or rec.get("status") or "")
            if status and status != "200":
                # для show-text лучше 200, но оставляем и редиректы если мало результатов
                pass
            key = (page_url, rec.get("timestamp"))
            if key in seen:
                continue
            seen.add(key)
            records.append(rec)

        if len(records) >= limit * 3:
            break

    # предпочитаем status 200
    ok = [r for r in records if str(r.get("statuscode") or r.get("status")) == "200"]
    records = ok or records

    filtered = _filter_by_keywords(records, parts)
    records = filtered or records
    return records[:limit]


def search_cdx(
    keywords: List[str],
    domain: Optional[str] = None,
    limit: int = 10,
    cdx_api: Optional[str] = None,
    session: Optional[requests.Session] = None,
) -> List[Dict[str, Any]]:
    """
    Поиск в CDX.
    1) быстрая попытка live API
    2) если --domain и API мёртв — S3 cluster.idx (надёжный путь)
    """
    sess = session or _session()
    parts = [k.strip() for k in keywords if k and k.strip()]
    host = domain.strip().lstrip(".") if domain else None

    if not parts and not host:
        raise ValueError("Нужно указать keywords и/или --domain")

    records: List[Dict[str, Any]] = []
    api_error: Optional[Exception] = None

    # одна быстрая попытка live API (без минут ожидания)
    try:
        apis = [cdx_api] if cdx_api else list_cdx_apis(sess, n=1)
        api = apis[0]
        if host:
            params = {
                "url": host,
                "matchType": "domain",
                "output": "json",
                "filter": "status:200",
                "limit": str(max(limit * 3, limit)),
            }
            records = _query_cdx_api(sess, api, params, retries=1)
            filtered = _filter_by_keywords(records, parts)
            records = filtered or records
        else:
            word = _keyword_aliases(parts)[0]
            params = {
                "url": f"*{word}*",
                "output": "json",
                "filter": "status:200",
                "limit": str(limit),
            }
            records = _query_cdx_api(sess, api, params, retries=1)
    except Exception as exc:  # noqa: BLE001
        api_error = exc
        records = []

    if records:
        return records[:limit]

    if host:
        print(
            "CDX API недоступен/перегружен, читаю индекс с data.commoncrawl.org...",
            flush=True,
        )
        return search_cdx_via_s3(host, keywords=parts, limit=limit, session=sess)

    if api_error:
        raise RuntimeError(
            f"CDX API недоступен ({api_error}). "
            "Попробуй позже или добавь --domain для поиска через S3-индекс."
        ) from api_error
    return []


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
