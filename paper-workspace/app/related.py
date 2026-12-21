"""연관 논문 탭: OpenAlex로 지금 논문의 참고문헌·피인용·관련 논문, 탑티어 탐색, 연구 관련도,
마인드맵 연관 가지용 항목, 관심 논문 추가(paper_run register).

논문 찾기: 등록부 DOI → (없으면) 등록부 arXiv ID의 DOI(10.48550/arXiv.<id>) → 제목 검색(title.search, 5건 중 제목 유사도 0.9 이상,
  같으면 citekey 연도·피인용 수). 등록부에 없는 논문(PDF만·업로드)은 목록 제목(해설 frontmatter title)으로 찾는다.
세 목록: 참고문헌 = work.referenced_works(최대 related_refs_max개, 100개씩 openalex: 묶음 조회), 피인용 = cites:<W> 피인용 수 내림차순
  상위 related_cited_n개, 관련 = work.related_works(묶음 조회). 목록마다 따로 실패할 수 있다(그 목록에 error, 나머지는 보인다).
항목: 제목·저자(앞 10명)·연도·학술지·학회(primary_location.source)·DOI(https://doi.org/…)·피인용 수·공개 원문 링크(best_oa_location
  pdf_url → landing_page_url → open_access.oa_url, http(s)만)·탑티어·내 라이브러리·관련도 점수. 바깥 글은 그대로 문자열로만 넘긴다
  (화면은 textContent로만 넣는다).
탑티어(자료 폴더 config/venues.yaml): 항목의 source(첫 위치와 모든 locations) ID가 sources에 있거나, 이름(소문자·공백 하나)이 match를 포함하고
  exclude를 포함하지 않거나 exact와 같으면 그 배지. 탐색은 source ID로만 거른다(OpenAlex에 이름 필터가 없음).
내 라이브러리: 목록(catalog)의 논문과 DOI·arXiv ID·정규화 제목(글자·숫자만 소문자, 12자 이상일 때만)이 같으면 citekey·PDF 있음·해설 있음.
관련도 점수(모델 없음): rq_keywords의 낱말이 제목(2배)·초록(abstract_inverted_index 복원)에 나온 횟수 × 무게의 합.
관심 논문 추가: OpenAlex work(단건) → 등록부 후보 행(resolve_meta 입력 형식) → paper_run register(등록부 병합·공개 PDF는
  paper-pipeline이 한다). 이미 내 라이브러리에 있으면 부르지 않는다. 한 번에 1건.
"""
import json
import re
import subprocess
import threading
import time
import unicodedata
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

import yaml

from . import catalog
from .config import paper_os
from .jobs import parse_output
from .openalex import DOI_RE, W_RE, Budget, Client, RelatedError

CONFIG_MAX_BYTES = 64 * 1024
LISTS = ("references", "cited_by", "related")
SELECT_ONE = ("id,doi,display_name,publication_year,publication_date,authorships,primary_location,locations,"
              "best_oa_location,open_access,cited_by_count,referenced_works,related_works,type")
SELECT_LIST = ("id,doi,display_name,publication_year,authorships,primary_location,locations,best_oa_location,"
               "open_access,cited_by_count,abstract_inverted_index")
TIER_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
SOURCE_RE = re.compile(r"^S\d{1,12}$")
ARXIV_RE = re.compile(r"(?:10\.48550/arxiv\.|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})", re.I)
KEYWORDS_RE = re.compile(r"^[^\x00-\x1f\x7f|,]{1,300}$")
MINDMAP_PER_LIST = 8
REGISTER_WAIT = 5
_register_gate = threading.Lock()


# ── 정규화(paper-pipeline resolve_meta.norm_doi·common.norm_title과 같은 규칙) ──

def norm_doi(doi):
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)\s*", "", (doi or "").strip(), flags=re.I).lower() \
        if isinstance(doi, str) else ""


def norm_arxiv(arxiv):
    return re.sub(r"v\d+$", "", re.sub(r"^arxiv:\s*", "", (arxiv or "").strip(), flags=re.I)) if isinstance(arxiv, str) else ""


def norm_title(title):
    s = unicodedata.normalize("NFKD", title or "") if isinstance(title, str) else ""
    s = unicodedata.normalize("NFC", "".join(c for c in s if not unicodedata.combining(c))).lower()
    return "".join(c for c in s if c.isalnum())


def title_sim(a, b):
    return SequenceMatcher(None, norm_title(a), norm_title(b), autojunk=False).ratio()


def short_id(url):
    s = str(url or "").rsplit("/", 1)[-1]
    return s if W_RE.fullmatch(s) else None


def http_url(u):
    """http(s) 주소만(그 밖의 스킴·공백·제어 문자는 버림)."""
    if not isinstance(u, str) or len(u) > 2000 or re.search(r"[\s\x00-\x1f\x7f]", u):
        return None
    return u if re.match(r"^https?://[^/\s]+", u, re.I) else None


def _s(v, limit):
    return v[:limit] if isinstance(v, str) else None


# ── 설정(자료 폴더 config/venues.yaml) ──

def _str_list(v, limit=20, size=100):
    return [x.strip().lower()[:size] for x in v[:limit] if isinstance(x, str) and x.strip()] if isinstance(v, list) else []


def load_config(settings):
    """→ {"tiers": [...], "explore": {...}, "rq": [...], "problems": [...], "error": str|None}. 잘못된 항목은 빼고 이유를 남긴다."""
    res = {"tiers": [], "explore": {"years": 3, "keywords": '"machine learning"', "per_page": 25}, "rq": [],
           "problems": [], "error": None}
    path = Path(settings.venues_path)
    try:
        if paper_os.is_link(path):
            raise ValueError("심볼릭 링크는 읽지 않는다")
        with open(path, "rb") as f:
            raw = f.read(CONFIG_MAX_BYTES + 1)
        if len(raw) > CONFIG_MAX_BYTES:
            raise ValueError(f"{CONFIG_MAX_BYTES}바이트를 넘는다")
        data = yaml.safe_load(raw.decode("utf-8"))
    except FileNotFoundError:
        res["error"] = f"탑티어 설정 파일이 없습니다: {path.name}"
        return res
    except (OSError, ValueError, UnicodeDecodeError, yaml.YAMLError) as e:
        res["error"] = f"탑티어 설정 파일을 읽지 못했습니다({type(e).__name__}): {str(e)[:200]}"
        return res
    if not isinstance(data, dict) or data.get("version") != 1:
        res["error"] = "탑티어 설정 파일 형식이 아닙니다(version: 1 필요)"
        return res
    seen = set()
    for i, t in enumerate((data.get("tiers") or [])[:30] if isinstance(data.get("tiers"), list) else [], 1):
        t = t if isinstance(t, dict) else {}
        tid, name, badge = t.get("id"), t.get("name"), t.get("badge")
        sources = [s for s in (t.get("sources") or []) if isinstance(s, str) and SOURCE_RE.fullmatch(s)][:20] \
            if isinstance(t.get("sources"), list) else []
        if not (isinstance(tid, str) and TIER_ID_RE.fullmatch(tid)) or tid in seen:
            res["problems"].append(f"{i}번째 탑티어: id 형식이 아니거나 겹침")
            continue
        if not (isinstance(name, str) and 0 < len(name) <= 60 and isinstance(badge, str) and 0 < len(badge) <= 20):
            res["problems"].append(f"{tid}: name(60자)·badge(20자)가 필요")
            continue
        seen.add(tid)
        res["tiers"].append({"id": tid, "name": name, "badge": badge, "sources": sources,
                             "match": _str_list(t.get("match")), "exact": _str_list(t.get("exact")),
                             "exclude": _str_list(t.get("exclude"))})
    ex = data.get("explore") if isinstance(data.get("explore"), dict) else {}
    if isinstance(ex.get("years"), int) and 1 <= ex["years"] <= 10:
        res["explore"]["years"] = ex["years"]
    if isinstance(ex.get("keywords"), str) and KEYWORDS_RE.fullmatch(ex["keywords"].strip() or "x"):
        res["explore"]["keywords"] = ex["keywords"].strip()
    if isinstance(ex.get("per_page"), int) and 1 <= ex["per_page"] <= 50:
        res["explore"]["per_page"] = ex["per_page"]
    for k in (data.get("rq_keywords") or [])[:50] if isinstance(data.get("rq_keywords"), list) else []:
        if isinstance(k, dict) and isinstance(k.get("term"), str) and 0 < len(k["term"].strip()) <= 60 \
                and isinstance(k.get("weight"), (int, float)) and not isinstance(k.get("weight"), bool) \
                and 0 < k["weight"] <= 10:
            res["rq"].append({"term": k["term"].strip(), "weight": k["weight"]})
    return res


def public_config(cfg):
    return {"tiers": [{k: t[k] for k in ("id", "name", "badge", "sources")} for t in cfg["tiers"]],
            "explore": cfg["explore"], "rq": cfg["rq"], "problems": cfg["problems"], "error": cfg["error"]}


def _name(n):
    return re.sub(r"\s+", " ", n or "").strip().lower() if isinstance(n, str) else ""


def tier_of(sources, tiers):
    """sources: [(source id S…, 이름)] → 처음 맞는 탑티어 {"id", "name", "badge", "by"}(by: id|name) 또는 None."""
    for t in tiers:
        for sid, _ in sources:
            if sid and sid in t["sources"]:
                return {"id": t["id"], "name": t["name"], "badge": t["badge"], "by": "id"}
    for t in tiers:
        for _, name in sources:
            n = _name(name)
            if n and (n in t["exact"] or any(m in n for m in t["match"])) and not any(x in n for x in t["exclude"]):
                return {"id": t["id"], "name": t["name"], "badge": t["badge"], "by": "name"}
    return None


# ── 내 라이브러리(catalog) ──

def library_index(settings):
    reg = catalog.load_registry(settings)
    idx = {"doi": {}, "arxiv": {}, "title": {}}
    # 같은 DOI·제목이 두 citekey면 통과한 해설이 있는 쪽(목록 순서는 최신순이라 그대로 쓰지 않는다)
    for p in sorted(catalog.build_catalog(settings)["papers"], key=lambda p: not p["explain"]["passed_run"]):
        r = reg.get(p["citekey"]) or {}
        entry = {"citekey": p["citekey"], "pdf": bool(p["pdf"] or p["upload"]), "explained": bool(p["explain"]["passed_run"]),
                 "in_registry": p["in_registry"]}
        doi = norm_doi(r.get("doi"))
        arxiv = norm_arxiv(r.get("arxiv")) or ((ARXIV_RE.search(doi) or [None, None])[1] if doi else None)
        title = r.get("title") or (p["title"] if p["title"] != p["citekey"] else None)
        if doi:
            idx["doi"].setdefault(doi, entry)
        if arxiv:
            idx["arxiv"].setdefault(arxiv.lower(), entry)
        t = norm_title(title)
        if len(t) >= 12:
            idx["title"].setdefault(t, entry)
    return idx


def library_match(idx, doi, arxiv, title):
    t = norm_title(title)
    return (idx["doi"].get(doi) if doi else None) or (idx["arxiv"].get(arxiv.lower()) if arxiv else None) \
        or (idx["title"].get(t) if len(t) >= 12 else None)


# ── 항목 정리 ──

def abstract_text(inv, limit=6000):
    if not isinstance(inv, dict):
        return ""
    pos = []
    for word, places in list(inv.items())[:5000]:
        if isinstance(word, str) and isinstance(places, list):
            pos.extend((p, word) for p in places[:200] if isinstance(p, int) and 0 <= p < 20000)
    return " ".join(w for _, w in sorted(pos))[:limit]


def rq_score(title, abstract, terms):
    score, hits = 0.0, []
    for t in terms:
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(t["term"]) + r"(?![A-Za-z0-9])", re.I)
        n = 2 * len(pat.findall(title or "")) + len(pat.findall(abstract or ""))
        if n:
            score += n * t["weight"]
            hits.append(t["term"])
    return round(score, 2), hits


def _sources(w):
    out = []
    for loc in [w.get("primary_location")] + (w.get("locations") if isinstance(w.get("locations"), list) else [])[:20]:
        src = loc.get("source") if isinstance(loc, dict) and isinstance(loc.get("source"), dict) else None
        if src:
            sid = str(src.get("id") or "").rsplit("/", 1)[-1]
            out.append((sid if SOURCE_RE.fullmatch(sid) else None, _s(src.get("display_name"), 300)))
    return out


def _arxiv_of(w, doi):
    m = ARXIV_RE.search(doi or "")
    if m:
        return m.group(1)
    for loc in (w.get("locations") if isinstance(w.get("locations"), list) else [])[:20]:
        if isinstance(loc, dict):
            m = ARXIV_RE.search(str(loc.get("landing_page_url") or ""))
            if m:
                return m.group(1)
    return None


def oa_link(w):
    best = w.get("best_oa_location") if isinstance(w.get("best_oa_location"), dict) else {}
    oa = w.get("open_access") if isinstance(w.get("open_access"), dict) else {}
    for u in (best.get("pdf_url"), best.get("landing_page_url"), oa.get("oa_url")):
        if http_url(u):
            return u
    return None


def item(w, cfg, lib):
    """OpenAlex work → 화면 항목(형식을 확인한 칸만)."""
    if not isinstance(w, dict) or not short_id(w.get("id")):
        return None
    doi = norm_doi(w.get("doi"))
    doi = doi if DOI_RE.fullmatch(doi or "") else None
    title = _s(w.get("display_name"), 1000) or _s(w.get("title"), 1000) or "(제목 없음)"
    authors = []
    for a in (w.get("authorships") if isinstance(w.get("authorships"), list) else [])[:200]:
        au = a.get("author") if isinstance(a, dict) else None
        name = _s(au.get("display_name") if isinstance(au, dict) else None, 200)
        if name:
            authors.append(name)
    srcs = _sources(w)
    arxiv = _arxiv_of(w, doi)
    score, hits = rq_score(title, abstract_text(w.get("abstract_inverted_index")), cfg["rq"])
    year = w.get("publication_year")
    cited = w.get("cited_by_count")
    return {
        "id": short_id(w["id"]), "title": title, "authors": authors[:10], "authors_total": len(authors),
        "year": year if isinstance(year, int) and not isinstance(year, bool) else None,
        "venue": srcs[0][1] if srcs else None,
        "doi": doi, "doi_url": f"https://doi.org/{doi}" if doi else None, "arxiv": arxiv,
        "cited_by": cited if isinstance(cited, int) and not isinstance(cited, bool) else None,
        "oa_url": oa_link(w), "tier": tier_of(srcs, cfg["tiers"]),
        "library": library_match(lib, doi, arxiv, title), "rq_score": score, "rq_terms": hits,
    }


def _items(results, cfg, lib):
    return [x for x in (item(w, cfg, lib) for w in (results or [])[:200]) if x]


# ── 지금 논문 찾기 ──

def _paper(settings, citekey):
    ck = catalog.normalize_citekey(citekey)
    if not catalog.valid_citekey(ck):
        raise RelatedError("citekey 형식이 아닙니다.", 404)
    row = next((p for p in catalog.build_catalog(settings)["papers"] if p["citekey"] == ck), None)
    if not row:
        raise RelatedError("논문이 목록에 없습니다.", 404)
    reg = catalog.load_registry(settings).get(ck) or {}
    return ck, row, reg


def _clean_query(title):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", title)).strip()[:250]


def identify(client, settings, citekey, budget, offline=False):
    """→ (work dict, 찾은 방법 doi|arxiv|title) 또는 RelatedError(404). offline이면 캐시만 보고 없으면 (None, None)."""
    ck, row, reg = _paper(settings, citekey)
    doi = norm_doi(reg.get("doi"))
    arxiv = norm_arxiv(reg.get("arxiv")) or ((ARXIV_RE.search(doi) or [None, None])[1] if doi else "")
    tried = []
    for how, d in (("doi", doi), ("arxiv", f"10.48550/arxiv.{arxiv}" if arxiv else "")):
        if d and DOI_RE.fullmatch(d) and not re.search(r"[?#]", d):   # 주소에 못 넣는 DOI는 제목 검색으로 넘어간다
            status, w = client.get(f"/works/doi:{d}", {"select": SELECT_ONE}, budget, offline=offline)
            if status is None:
                return None, None
            if status == 200 and short_id((w or {}).get("id")):
                return w, how
            tried.append(how)
    title = reg.get("title") or (row["title"] if row["title"] != ck else None)
    q = _clean_query(title) if isinstance(title, str) else ""
    if len(q) >= 8:
        status, d = client.get("/works", {"filter": f"title.search:{q}", "per_page": 5, "select": SELECT_ONE},
                               budget, offline=offline)
        if status is None:
            return None, None
        year = re.search(r"(19|20)\d{2}", ck)
        cands = [w for w in ((d or {}).get("results") or []) if isinstance(w, dict) and short_id(w.get("id"))
                 and title_sim(w.get("display_name") or "", title) >= 0.9]
        if cands:
            cands.sort(key=lambda w: (round(title_sim(w.get("display_name") or "", title), 3),
                                      bool(year and w.get("publication_year") == int(year.group(0))),
                                      w.get("cited_by_count") or 0), reverse=True)
            return cands[0], "title"
        tried.append("title")
    if not tried:
        raise RelatedError("이 논문은 DOI·arXiv ID·제목이 없어 OpenAlex에서 찾을 수 없습니다.", 404)
    raise RelatedError(f"OpenAlex에서 이 논문을 찾지 못했습니다(시도: {', '.join(tried)}).", 404)


def _batch(client, ids, cfg, lib, budget, offline):
    """100개씩 묶음 조회 → (항목, 캐시에 없는 묶음이 있었나, 뒤 묶음 실패 사유). 첫 묶음이 실패하면 RelatedError."""
    items, missing = [], False
    for i in range(0, len(ids), 100):
        part = ids[i:i + 100]
        try:
            status, d = client.get("/works", {"filter": "openalex:" + "|".join(part), "per_page": 100,
                                              "select": SELECT_LIST}, budget, offline=offline)
        except RelatedError as e:
            if not items:
                raise
            return items, missing, f"일부만 보임: {e}"           # 앞 묶음에서 받은 항목은 버리지 않는다
        if status is None:
            missing = True
            continue
        items += _items((d or {}).get("results"), cfg, lib)
    return items, missing, None


def lookup(settings, citekey, client=None, offline=False):
    """→ 화면 JSON. offline=True면 캐시만(바깥 요청 없음). 목록마다 따로 실패할 수 있다."""
    client = client or Client(settings)
    cfg = load_config(settings)
    budget = Budget(settings.related_lookup_requests)
    w, how = identify(client, settings, citekey, budget, offline=offline)
    out = {"citekey": catalog.normalize_citekey(citekey), "cached_only": offline, "config_error": cfg["error"],
           "tiers": public_config(cfg)["tiers"]}
    if w is None:
        return out | {"found": False, "lists": {}, "budget": client.budget_view(), "sent": 0, "cost_usd": 0}
    lib = library_index(settings)
    me = item(w, cfg, lib) or {}
    lists = {}
    wid = short_id(w["id"])
    plans = (("references", lambda: _batch(client, [x for x in map(short_id, (w.get("referenced_works") or [])[:5000]) if x]
                                           [:settings.related_refs_max], cfg, lib, budget, offline),
              len(w.get("referenced_works") or [])),
             ("cited_by", None, w.get("cited_by_count")),
             ("related", lambda: _batch(client, [x for x in map(short_id, (w.get("related_works") or [])[:500]) if x],
                                        cfg, lib, budget, offline), len(w.get("related_works") or [])))
    for name, run, total in plans:
        try:
            if name == "cited_by":
                status, d = client.get("/works", {"filter": f"cites:{wid}", "sort": "cited_by_count:desc",
                                                  "per_page": settings.related_cited_n, "select": SELECT_LIST},
                                       budget, offline=offline)
                items, missing, err = (_items((d or {}).get("results"), cfg, lib), status is None, None)
            else:
                items, missing, err = run()
            lists[name] = {"items": items, "total": total if isinstance(total, int) else None,
                           "error": err or ("캐시에 없음(연관 논문 탭에서 먼저 조회)" if missing else None)}
        except RelatedError as e:
            lists[name] = {"items": [], "total": total if isinstance(total, int) else None, "error": str(e),
                           "budget_stop": e.status == 429}
    return out | {"found": True, "matched_by": how, "work": me, "lists": lists, "budget": client.budget_view(),
                  "sent": budget.sent, "cost_usd": round(budget.cost, 6)}


# ── 탑티어 탐색 ──

def explore(settings, body, client=None):
    """body: {"tiers": [id…](없으면 전부), "years": 1~10, "keywords": 검색식, "sort": recent|cited} → 화면 JSON."""
    client = client or Client(settings)
    cfg = load_config(settings)
    body = body if isinstance(body, dict) else {}
    want = body.get("tiers")
    if want is not None and (not isinstance(want, list) or not all(isinstance(x, str) for x in want)):
        raise RelatedError("tiers는 탑티어 id 목록이어야 합니다.", 400)
    chosen = [t for t in cfg["tiers"] if want is None or t["id"] in want]
    sources = list(dict.fromkeys(s for t in chosen for s in t["sources"]))[:100]
    if not sources:
        raise RelatedError("고른 탑티어에 OpenAlex source ID가 없습니다(자료 폴더 config/venues.yaml).", 400)
    years = body.get("years", cfg["explore"]["years"])
    if not isinstance(years, int) or isinstance(years, bool) or not 1 <= years <= 10:
        raise RelatedError("years는 1~10이어야 합니다.", 400)
    kw = body.get("keywords", cfg["explore"]["keywords"])
    if not isinstance(kw, str) or not KEYWORDS_RE.fullmatch(kw.strip() or "\x00"):
        raise RelatedError("키워드는 1~300자이고 |·쉼표·제어 문자는 쓸 수 없습니다.", 400)
    if len(re.findall(r"\b(?:AND|OR|NOT)\b", kw)) > 8:
        raise RelatedError("검색식의 AND·OR·NOT은 8개까지입니다.", 400)
    sort = body.get("sort", "recent")
    if sort not in ("recent", "cited"):
        raise RelatedError("sort는 recent·cited만 받습니다.", 400)
    cur = date.today().year
    params = {"filter": f"primary_location.source.id:{'|'.join(sources)},publication_year:{cur - years + 1}-{cur}",
              "search": kw.strip(), "sort": "publication_date:desc" if sort == "recent" else "cited_by_count:desc",
              "per_page": cfg["explore"]["per_page"], "select": SELECT_LIST}
    budget = Budget(settings.related_lookup_requests)
    status, d = client.get("/works", params, budget)
    meta = (d or {}).get("meta") if isinstance((d or {}).get("meta"), dict) else {}
    return {"items": _items((d or {}).get("results"), cfg, library_index(settings)),
            "total": meta.get("count") if isinstance(meta.get("count"), int) else None,
            "query": {"tiers": [t["id"] for t in chosen], "years": years, "from_year": cur - years + 1, "to_year": cur,
                      "keywords": kw.strip(), "sort": sort},
            "tiers": public_config(cfg)["tiers"], "budget": client.budget_view(), "sent": budget.sent,
            "cost_usd": round(budget.cost, 6)}


def decorate(settings, items):
    """바깥(KCI) 항목에 내 라이브러리·관련도 점수를 붙인다(탑티어는 KCI 학술지에 없음)."""
    cfg, lib = load_config(settings), library_index(settings)
    for x in items:
        x["tier"] = None
        x["library"] = library_match(lib, x.get("doi"), None, x.get("title"))
        x["rq_score"], x["rq_terms"] = rq_score(x.get("title"), "", cfg["rq"])
    return items


# ── 마인드맵 연관 가지 ──

def mindmap_items(settings, citekey, client=None):
    """캐시된 연관 논문만(바깥 요청 없음) → 목록마다 탑티어 먼저·피인용 수 순 상위 MINDMAP_PER_LIST개. 웹 가지와 Canvas가 같이 쓴다."""
    res = lookup(settings, citekey, client=client, offline=True)
    out = []
    for name in LISTS:
        items = (res.get("lists", {}).get(name) or {}).get("items") or []
        items = sorted(items, key=lambda x: (x["tier"] is None, -(x["cited_by"] or 0)))[:MINDMAP_PER_LIST]
        out += [{"list": name, "title": x["title"][:300], "year": x["year"], "venue": (x["venue"] or "")[:200] or None,
                 "doi": x["doi"], "tier": x["tier"]["badge"] if x["tier"] else None, "cited_by": x["cited_by"]}
                for x in items]
    return {"found": res.get("found", False), "items": out}


# ── 관심 논문 추가 ──

def candidate_row(w):
    """OpenAlex work → register_paper 입력 행. 값은 형식을 확인한 것만."""
    doi = norm_doi(w.get("doi"))
    doi = doi if DOI_RE.fullmatch(doi or "") else None
    srcs = _sources(w)
    src = (w.get("primary_location") or {}).get("source") if isinstance(w.get("primary_location"), dict) else None
    stype = src.get("type") if isinstance(src, dict) else None
    best = w.get("best_oa_location") if isinstance(w.get("best_oa_location"), dict) else {}
    pdate = w.get("publication_date") if isinstance(w.get("publication_date"), str) \
        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", w.get("publication_date")) else None
    year = w.get("publication_year") if isinstance(w.get("publication_year"), int) else None
    authors = [a["author"]["display_name"][:200] for a in (w.get("authorships") or [])[:100]
               if isinstance(a, dict) and isinstance(a.get("author"), dict) and isinstance(a["author"].get("display_name"), str)]
    landing = (w.get("primary_location") or {}).get("landing_page_url") if isinstance(w.get("primary_location"), dict) else None
    return {"title": _s(w.get("display_name"), 1000), "authors": authors, "year": year, "date": pdate,
            "venue": srcs[0][1] if srcs else None,
            "type": "preprint" if stype == "repository" else (_s(w.get("type"), 40) or None),
            "doi": doi, "arxiv": _arxiv_of(w, doi), "url": http_url(landing) or (f"https://doi.org/{doi}" if doi else None),
            "pdf_url": http_url(best.get("pdf_url")), "source": "paper-workspace",
            "note": f"관심 논문(paper-workspace 연관 논문 탭, OpenAlex {short_id(w.get('id'))})"}


def register(settings, work_id, client=None, runner=subprocess.run):
    """OpenAlex work id → paper_run register(등록부 병합·공개 PDF). → paper_run 결과 JSON."""
    if not isinstance(work_id, str) or not W_RE.fullmatch(work_id):
        raise RelatedError("OpenAlex work id(W…) 형식이 아닙니다.", 400)
    client = client or Client(settings)
    status, w = client.get(f"/works/{work_id}", {"select": SELECT_ONE}, Budget(settings.related_lookup_requests))
    if status != 200 or not isinstance(w, dict) or short_id(w.get("id")) != work_id:
        raise RelatedError("OpenAlex에서 이 work를 찾지 못했습니다.", 404)
    row = candidate_row(w)
    if not row["title"]:
        raise RelatedError("제목이 없는 work는 등록부에 넣지 않습니다.", 422)
    hit = library_match(library_index(settings), row["doi"], row["arxiv"], row["title"])
    if hit:
        raise RelatedError(f"이미 내 목록에 있습니다: {hit['citekey']}", 409)
    argv = [str(settings.pipeline_python), str(settings.paper_run), "register"]
    if settings.register_target:                          # 시험 인스턴스: 임시 등록부·PDF 폴더
        reg_path, papers = settings.register_target
        argv += ["--registry", str(reg_path), "--papers-dir", str(papers)]
    if not _register_gate.acquire(timeout=REGISTER_WAIT):
        raise RelatedError("다른 관심 논문 추가가 진행 중입니다. 끝난 뒤 다시 하세요.", 503)
    try:
        p = runner(argv, input=json.dumps(row, ensure_ascii=False), capture_output=True, text=True, encoding="utf-8",
                   timeout=settings.register_timeout, cwd=str(settings.workspace))
    except subprocess.TimeoutExpired:
        raise RelatedError(f"관심 논문 추가가 {settings.register_timeout}초 안에 끝나지 않았습니다. 등록부·PDF가 이미 바뀌었을 수 "
                           "있으니 목록을 새로 고쳐 확인하세요.", 504)
    except (OSError, subprocess.SubprocessError) as e:
        raise RelatedError(f"paper_run register를 실행하지 못했습니다: {type(e).__name__}", 500)
    finally:
        _register_gate.release()
    out = parse_output(p.stdout)
    if not out:
        tail = " / ".join((p.stderr or "").strip().splitlines()[-2:])[:300]
        raise RelatedError(f"관심 논문 추가 출력이 JSON이 아닙니다: {tail}", 500)
    if out.get("action") == "exists":
        raise RelatedError(f"이미 등록부에 있습니다: {out.get('citekey')}", 409)
    if out.get("action") != "registered":
        raise RelatedError(f"등록부에 넣지 않았습니다: {out.get('error') or out.get('action')}",
                           500 if out.get("action") == "failed" else 409)
    return out | {"work_id": work_id, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
