"""Точечная загрузка записи из WARC через HTTP Range."""

from __future__ import annotations

import io
import re
from typing import Dict, Optional, Tuple

import requests
from bs4 import BeautifulSoup
from warcio.archiveiterator import ArchiveIterator

from cdx_client import USER_AGENT, warc_location


def fetch_warc_record(
    record: Dict,
    session: Optional[requests.Session] = None,
    timeout: float = 60.0,
) -> Optional[bytes]:
    loc = warc_location(record)
    if not loc:
        return None

    offset = int(loc["offset"])
    length = int(loc["length"])
    end = offset + length - 1

    sess = session or requests.Session()
    headers = {
        "User-Agent": USER_AGENT,
        "Range": f"bytes={offset}-{end}",
    }
    resp = sess.get(loc["url"], headers=headers, timeout=timeout)
    # 206 Partial Content — ожидаемо; 200 тоже бывает
    if resp.status_code not in (200, 206):
        resp.raise_for_status()
    return resp.content


def parse_html_from_warc(warc_bytes: bytes) -> Tuple[str, str]:
    """Возвращает (title, text_snippet) из HTML внутри WARC-записи."""
    stream = io.BytesIO(warc_bytes)
    html = ""
    for warc_record in ArchiveIterator(stream):
        if warc_record.rec_type != "response":
            continue
        payload = warc_record.content_stream().read()
        # отрезаем HTTP-заголовки ответа, если они есть в payload
        if b"\r\n\r\n" in payload:
            payload = payload.split(b"\r\n\r\n", 1)[1]
        charset = "utf-8"
        try:
            html = payload.decode(charset, errors="replace")
        except Exception:
            html = payload.decode("latin-1", errors="replace")
        break

    if not html:
        return "", ""

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    title = ""
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split())
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = " ".join(h1.stripped_strings)

    text = " ".join(soup.stripped_strings)
    text = re.sub(r"\s+", " ", text).strip()
    # убираем куски похожие на встроенный JS
    text = re.sub(r"\bym\([^)]*\)[^ ]*", " ", text)
    text = re.sub(r"document\.addEventListener\([^)]*\)[^ ]*", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    snippet = text[:400] + ("…" if len(text) > 400 else "")
    return title, snippet


def enrich_with_text(
    record: Dict,
    session: Optional[requests.Session] = None,
) -> Dict[str, str]:
    try:
        raw = fetch_warc_record(record, session=session)
        if not raw:
            return {"title": "", "text": ""}
        title, snippet = parse_html_from_warc(raw)
        return {"title": title, "text": snippet}
    except Exception as exc:  # noqa: BLE001
        return {"title": "", "text": f"[ошибка загрузки WARC: {exc}]"}
