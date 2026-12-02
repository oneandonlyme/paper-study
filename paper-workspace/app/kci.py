"""KCI 국내 논문 조회. 키가 있을 때만 켜진다(자료 폴더 config/.env의 KCI_API_KEY, 앱만 읽는다).

엔드포인트(고정): KCI Open API 논문 검색 https://open.kci.go.kr/po/openapi/openApiSearch.kci?apiCode=articleSearch
  - 요청 변수(KCI 포털 "KCI Open API 검색" 표, 확인): key, apiCode, title, keyword, doi, displayCount(최대 100), page.
  - 키 없이 부른 응답(실제 확인): <MetaData><inputData>…</inputData><outputData><result><resultMsg>…</resultMsg>…
  - 검색 결과 칸(record > journalInfo(journal-name, pub-year) · articleInfo(article-id 속성, article-title, author-group/author,
    doi, url, citation-count))은 KCI "논문 상세" 명세(openDataView dtstSeqNo=21)에서 옮긴 추정이다. 검색 응답에서 같은 이름인지는
    키가 없어 확인하지 못했다(README "KCI" 절). 이름이 다르면 항목이 비고 "형식 미확인"으로 보인다(깨지지 않는다).
  - 공공데이터포털 "한국연구재단_KCI 논문정보서비스"(apis.data.go.kr/B552540/KCIOpenApi/artiInfo)의 논문 조회는 논문명(artiNm)만
    받고(키워드·DOI 없음) 오퍼레이션별 주소가 공개 페이지에서 보이지 않아 이번에는 쓰지 않았다.
보내는 값: 제목·키워드·DOI 중 하나(+ key·apiCode·displayCount·page). 그 밖의 값(본문·메모 등)은 보내지 않는다.
경계: 주소 고정, 리다이렉트 안 따라감, 응답 2MiB, UTF-8이 아니거나 DOCTYPE·ENTITY가 있는 XML은 읽지 않음, 캐시(web/related/kci-cache,
  유효 기간은 OpenAlex와 같음. 원문이 아니라 정리한 항목만, 결과가 있는 응답만), 하루(이 컴퓨터 날짜) 요청 수 상한(related_daily_requests),
  한 번에 1건. 키는 캐시 키·기록·응답에 넣지 않는다.
"""
import hashlib
import json
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from .openalex import DOI_RE, RelatedError, _safe_dir, _write_json, env_value, http_get
from .config import paper_os

BASE = "https://open.kci.go.kr/po/openapi/openApiSearch.kci"
API_CODE = "articleSearch"
MAX_BYTES = 2 * 1024 * 1024
FIELDS = ("title", "keyword", "doi")
DISPLAY = 20
GATE_WAIT = 30
NO_KEY = ("KCI 키 미설정: KCI 국내 논문 조회는 꺼져 있습니다. KCI Open API 인증키를 신청해 자료 폴더 config/.env에 KCI_API_KEY=…로 넣고 "
          "서버를 다시 켜세요(README \"KCI\" 절).")
_gate = threading.Lock()


def enabled(settings):
    return bool(env_value(settings, "KCI_API_KEY"))


def _text(el, name):
    if el is None:
        return None
    for x in el.iter(name):
        t = "".join(x.itertext()).strip()
        if t:
            return t[:1000]
    return None


def parse(xml_bytes):
    """KCI 응답 XML → (항목 목록, 메시지 목록). 형식이 다르면 빈 목록과 메시지."""
    try:
        text = xml_bytes.decode("utf-8")              # UTF-8이 아니면(UTF-16 등) 아래 검사를 피할 수 있어 읽지 않는다
    except UnicodeDecodeError:
        raise RelatedError("KCI 응답이 UTF-8이 아니어서 읽지 않았습니다.", 502)
    if "<!doctype" in text.lower() or "<!entity" in text.lower():
        raise RelatedError("KCI 응답에 DOCTYPE·ENTITY가 있어 읽지 않았습니다.", 502)
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise RelatedError(f"KCI 응답이 XML이 아닙니다: {str(e)[:100]}", 502)
    msgs = ["".join(m.itertext()).strip()[:300] for m in root.iter("resultMsg") if "".join(m.itertext()).strip()][:10]
    items = []
    for rec in list(root.iter("record"))[:100]:
        art = next(rec.iter("articleInfo"), None)
        jour = next(rec.iter("journalInfo"), None)
        authors = []
        for a in (list(art.iter("author"))[:50] if art is not None else []):
            name = _text(a, "name") or "".join(a.itertext()).strip()
            if name:
                authors.append(name[:200])
        year = _text(jour, "pub-year")
        doi = (_text(art, "doi") or "").strip().lower()
        url = _text(art, "url")
        cited = _text(art, "citation-count")
        items.append({"id": (art.get("article-id") if art is not None else None) or None,
                      "title": _text(art, "article-title") or "(제목 없음)", "authors": authors[:10],
                      "authors_total": len(authors), "year": int(year) if year and year.isdigit() else None,
                      "venue": _text(jour, "journal-name"), "doi": doi if DOI_RE.fullmatch(doi) else None,
                      "doi_url": f"https://doi.org/{doi}" if DOI_RE.fullmatch(doi) else None,
                      "cited_by": int(cited) if cited and cited.isdigit() else None,
                      "oa_url": url if url and re.match(r"^https?://[^\s]+$", url, re.I) else None})
    return items, msgs


def search(settings, body, http=None, now=time.time):
    """body: {"field": title|keyword|doi, "query": 문자열} → {"enabled", "items", "messages", …}. 키가 없으면 enabled False."""
    if not enabled(settings):
        return {"enabled": False, "items": [], "messages": [NO_KEY]}
    http = http or http_get
    body = body if isinstance(body, dict) else {}
    field, query = body.get("field"), body.get("query")
    if field not in FIELDS or not isinstance(query, str) or not 1 <= len(query.strip()) <= 200 \
            or re.search(r"[\x00-\x1f\x7f]", query):
        raise RelatedError("KCI 검색은 field(title·keyword·doi)와 1~200자 query가 필요합니다.", 400)
    query = query.strip()
    if field == "doi" and not DOI_RE.fullmatch(query.lower()):
        raise RelatedError("DOI 형식이 아닙니다(10.xxxx/…).", 400)
    params = {"apiCode": API_CODE, field: query, "displayCount": DISPLAY, "page": 1}
    d = Path(settings.related_dir)
    cache = d / "kci-cache" / (hashlib.sha256(json.dumps(sorted(params.items()), ensure_ascii=False).encode()).hexdigest() + ".json")
    try:
        hit = json.loads(cache.read_text(encoding="utf-8")) if not paper_os.is_link(cache) else None
    except (OSError, ValueError):
        hit = None
    if isinstance(hit, dict) and isinstance(hit.get("at"), (int, float)) and isinstance(hit.get("items"), list) \
            and now() - hit["at"] <= settings.related_ttl_days * 86400:
        return {"enabled": True, "items": hit["items"], "messages": hit.get("messages") or [], "cached": True}
    if not _gate.acquire(timeout=GATE_WAIT):
        raise RelatedError("다른 KCI 조회가 진행 중입니다.", 503)
    try:
        _safe_dir(d)
        _safe_dir(d / "kci-cache")
        bpath = d / "kci-budget.json"
        try:
            st = json.loads(bpath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st = {}
        today = datetime.fromtimestamp(now()).strftime("%Y-%m-%d")
        if not isinstance(st, dict) or st.get("date") != today:
            st = {"date": today, "requests": 0}
        if st["requests"] >= settings.related_daily_requests:
            raise RelatedError(f"이 서버의 오늘 KCI 요청 상한 {settings.related_daily_requests}건에 닿았습니다.", 429)
        url = BASE + "?" + urllib.parse.urlencode({**params, "key": env_value(settings, "KCI_API_KEY") or ""})
        status, _, raw = http(url, settings.related_timeout, MAX_BYTES)
        st["requests"] += 1
        _write_json(bpath, st)
        if status != 200:
            raise RelatedError(f"조회 실패·오프라인: KCI HTTP {status}", 502)
        items, msgs = parse(raw)
        if items:                                     # 원문이 아니라 정리한 칸만 둔다(응답이 key를 되돌려 줘도 남지 않게). 빈·오류 응답은 두지 않는다
            try:
                _write_json(cache, {"at": now(), "items": items, "messages": msgs})
            except OSError:
                pass
        return {"enabled": True, "items": items, "messages": msgs, "cached": False}
    except OSError as e:
        raise RelatedError(f"KCI 기록 폴더(web/related)에 쓰지 못했습니다: {type(e).__name__}", 500)
    finally:
        _gate.release()
