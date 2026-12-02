"""후보 행의 중복을 병합하고 citekey를 붙인다(등록부 registry.json의 항목을 만드는 규칙). register_paper.py(관심 논문 추가)가 resolve를 쓰고,
수집(선택 기능, 기본 꺼짐)은 이 스크립트를 직접 실행해 <기록 폴더>/registry.json과 <기록 폴더>/<citekey>/meta.json에 저장한다.

입력: 어댑터가 낸 후보 행 JSON 배열(파일 경로, 생략하면 표준 입력).
중복 키: DOI → arXiv ID → 정규화한 제목(소문자, 글자·숫자만) 순서로 기존 항목을 찾는다.
병합: professor(수집 행에만 있음)는 목록으로 합친다. 기존 항목이 preprint이고 새 행이 학회·저널판이면
      게재 정보(venue, type, year, date, doi, url, in_period)를 새 행 값으로 바꾸고, 그 밖에는 빈 칸만 채운다.
citekey: 첫 저자 성(소문자 ASCII, 한글 이름은 그대로) + 연도 + 제목 첫 핵심어(불용어 제외).
         같은 키가 여럿이면 입력 순서대로 a, b, … 접미사를 붙인다.
         기존 등록부가 있으면 같은 논문(DOI → arXiv → 정규화 제목)의 citekey와 status를 그대로 쓰고,
         새 논문만 새 키를 받는다(기존 키와 겹치지 않게 접미사를 붙인다).
이어받기: 같은 논문의 기존 항목에서 status와 KEEP_FIELDS(Pass1 필드 = merge_pass1.FIELDS, 노트 동기화 필드
         = sync_notes.FIELDS, fixes)를 그대로 가져온다. 그래서 다시 실행해도 Pass1 판정·파이프라인 상태가 남는다.
fixes: 사람이 확인해 고친 값 {필드: {"value", "source"}}. 병합·보강 뒤 그 값으로 덮어쓰고(기간 판정 전),
         근거를 note 끝에 "<필드> = <값> (<source>)"로 붙인다(이미 있으면 다시 붙이지 않는다).
기간 판정(수집 설정의 period가 있을 때만, register는 하지 않는다): 정식 권호 발행일 기준, 없으면 최초 공개일. 둘 중 하나만 기간 안이면 경계 사례로 포함하고 period_note에 적는다.
         권호 발행일 = Crossref published-print, 없으면 journal-issue 발행일(온라인 전용 학술지)
                      (Crossref가 없으면 프리프린트가 아닌 행의 조사원 date).
         최초 공개일 = Crossref published-online·posted·created(DOI 등록일), arXiv ID의 연월, 권호 발행일 중 가장 이른 날.
Pass2 적격(기간 판정과 함께): 조사원 note에 "저자 확인 필요", "포스터", 정식 게재 미확인(발표만 확인)이 있으면 pass2_eligible=false와 사유.
--online: Crossref로 빈 서지 칸(doi, arxiv, venue, year, authors)과 날짜를 채우고(1초 간격, 제목·식별자만 전송,
          제목 검색 결과는 첫 저자 성이 맞을 때만 쓴다),
          초록을 OpenAlex(abstract_inverted_index 복원) → arXiv(abs 페이지) → Semantic Scholar 순으로 찾는다.
          arXiv API(export.arxiv.org)는 robots.txt가 전체 금지라 쓰지 않는다. 기간 밖 논문은 초록을 찾지 않는다.
          meta.json에 초록이 이미 있으면 다시 찾지 않는다.
초록 거르기: 정규화한 문자열(글자·숫자만)이 제목과 같은 초록은 초록이 아닌 것으로 본다(abstract·abstract_source = null,
          --online이면 다음 출처를 찾는다).

직접 실행: 등록부를 입력 행으로 다시 만들고, 입력에 없는 기존 항목(관심 논문 추가로 넣은 것 등)은 그대로 뒤에 둔다(지우지 않는다).
  citekey가 폴더 이름으로 쓸 수 없는 꼴이면(웹 화면과 같은 규칙 CITEKEY_RE) 아무것도 쓰지 않고 멈춘다. 먼저 --dry-run으로 본다.
실행: .venv/bin/python paper-pipeline/scripts/sources/lab_pages.py | .venv/bin/python paper-pipeline/scripts/resolve_meta.py [--source 이름] [--online] [--dry-run]
"""
import argparse
import datetime
import difflib
import html
import json
import re
import sys
import time

import requests

from common import CACHE, REGISTRY, USER_AGENT, ascii_fold, norm_title, paper_os, surname
from merge_pass1 import FIELDS as PASS1_FIELDS
from sources.lab_pages import Off, in_period, load_source
from sync_notes import FIELDS as NOTE_FIELDS

STOPWORDS = set("""a an the on of for in to and or with without towards toward via using from by at as is are be
into over under how what why when can do does not no its their your our""".split())
PUBLICATION_FIELDS = ["venue", "type", "year", "date", "doi", "url", "in_period"]
PERIOD_LABEL = {True: "기간 안", False: "기간 밖", "unknown": "미상"}
PASS2_BLOCKERS = [("저자 확인 필요", "저자 확인 필요"), ("포스터", "포스터"),
                  ("정식 논문집 게재 여부|발표만", "정식 게재 미확인(발표만 확인)")]
KEEP_FIELDS = PASS1_FIELDS + NOTE_FIELDS + ["fixes"]     # 다시 실행해도 기존 registry에서 이어받는 필드
CITEKEY_RE = re.compile(r"[0-9A-Za-z가-힣][0-9A-Za-z가-힣_.-]{0,99}")   # paper-workspace app/catalog.CITEKEY_RE와 같다(폴더·파일 이름)


def norm_doi(doi):
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)\s*", "", (doi or "").strip(), flags=re.I).lower()


def norm_arxiv(arxiv):
    return re.sub(r"v\d+$", "", re.sub(r"^arxiv:\s*", "", (arxiv or "").strip(), flags=re.I))


def keys(p):
    """(종류, 값) 중복 키 목록. DOI → arXiv → 제목 순."""
    out = [("doi", p["doi"]), ("arxiv", p["arxiv"]), ("title", norm_title(p["title"]))]
    return [k for k in out if k[1]]


def merge(rows):
    papers, index = [], {}
    for row in rows:
        p = dict(row)
        p["doi"] = norm_doi(p.get("doi")) or None
        p["arxiv"] = norm_arxiv(p.get("arxiv")) or None
        m = re.match(r"10\.48550/arxiv\.(.+)", p["doi"] or "")
        if m and not p["arxiv"]:
            p["arxiv"] = m.group(1)
        if p.get("professor") is not None:                 # 수집 행만(관심 논문 추가 행에는 칸을 만들지 않는다)
            profs = p["professor"]
            p["professor"] = [profs] if isinstance(profs, str) else list(profs)

        old = next((index[k] for k in keys(p) if k in index), None)
        if old is None:
            papers.append(p)
            old = p
        else:
            if p.get("professor"):
                old["professor"] = (old.get("professor") or []) + [x for x in p["professor"] if x not in (old.get("professor") or [])]
            if old.get("type") == "preprint" and p.get("type") not in (None, "preprint"):
                for f in PUBLICATION_FIELDS:
                    if p.get(f) not in (None, ""):
                        old[f] = p[f]
            if p.get("note") and p["note"] != old.get("note"):
                old["note"] = " / ".join(filter(None, [old.get("note"), p["note"]]))
            for f, v in p.items():
                if old.get(f) in (None, "", []):
                    old[f] = v
        for k in keys(old):
            index[k] = old
    return papers


def base_citekey(p):
    author = surname((p.get("authors") or [""])[0]) or "anon"
    words = re.findall(r"[^\W_]+", ascii_fold(p.get("title") or ""))
    keyword = next((w for w in words if w not in STOPWORDS), "")
    return f"{author}{p.get('year') or 'nd'}{keyword}"


def assign_citekeys(papers, previous=()):
    """previous(기존 등록부의 papers)에 같은 논문이 있으면 그 citekey·status·KEEP_FIELDS를 쓰고,
    새 논문만 새 키를 받는다."""
    old = {}
    for q in previous:
        for k in keys(q):
            old.setdefault(k, q)
    taken = {q["citekey"] for q in previous}
    used, fresh = set(), []
    for p in papers:
        q = next((old[k] for k in keys(p) if k in old), None)
        if q and q["citekey"] not in used:
            p["citekey"], p["status"] = q["citekey"], q.get("status") or "ingested"
            p.update({f: q[f] for f in KEEP_FIELDS if f in q})
            used.add(p["citekey"])
        else:
            fresh.append(p)
    bases = [base_citekey(p) for p in fresh]
    for p, base in zip(fresh, bases):
        if bases.count(base) == 1 and base not in taken | used:
            p["citekey"] = base
        else:
            p["citekey"] = base + next(c for c in "abcdefghijklmnopqrstuvwxyz" if base + c not in taken | used)
        p["status"] = "ingested"
        used.add(p["citekey"])
    return papers


# ---- 기간 판정 ----

def arxiv_month(arxiv):
    """arXiv ID(YYMM.NNNNN) → 최초 제출 연월 'YYYY-MM'."""
    m = re.match(r"(\d{2})(\d{2})\.\d{4,5}$", arxiv or "")
    return f"20{m.group(1)}-{m.group(2)}" if m else None


def period_dates(p):
    """(권호 발행일, 최초 공개일). 날짜는 'YYYY', 'YYYY-MM', 'YYYY-MM-DD' 문자열."""
    own = p.get("date") or (str(p["year"]) if p.get("year") else None)
    d = p.get("crossref_dates")
    if d:
        issue = d.get("print") or d.get("issue")
        cands = [d.get("online"), d.get("posted"), d.get("created")]
    else:
        issue = own if p.get("type") != "preprint" else None
        cands = [own]
    first = min(filter(None, cands + [arxiv_month(p.get("arxiv"))]), default=None)
    # 최초 공개일은 권호 발행일보다 늦을 수 없다. 권호가 확실히 더 이를 때만(정밀도 고려) 권호로 바꾼다.
    if issue and (first is None or issue + "-99-99"[:10 - len(issue)] < first):
        first = issue
    return issue, first


def judge_period(issue, first, period):
    """정식 권호 발행일(issue) 기준, 없으면 최초 공개일(first). period = (시작일, 끝일). → (in_period, period_note)

    둘의 판정이 다르고 하나라도 기간 안이면 경계 사례로 포함(true)하고 사유를 적는다.
    권호가 기간 밖이면 false, 권호가 미상이고 최초 공개가 기간 밖이면 "unknown"(사유 기록).
    """
    vi = in_period(issue, None, period) if issue else None
    vf = in_period(first, None, period) if first else None
    if vi is None or vf is None or vi == vf:
        v = vi if vi is not None else vf
        return ("unknown" if v is None else v), None
    note = f"권호 {issue}({PERIOD_LABEL[vi]}), 최초 공개 {first}({PERIOD_LABEL[vf]})"
    if True in (vi, vf):
        return True, "경계 사례 포함: " + note
    return (False if vi is False else "unknown"), note


def apply_fixes(p):
    """fixes {필드: {"value", "source"}}의 값으로 덮어쓰고 근거를 note에 남긴다."""
    for field, fix in (p.get("fixes") or {}).items():
        p[field] = fix["value"]
        memo = f"{field} = {fix['value']} ({fix['source']})"
        if memo not in (p.get("note") or ""):
            p["note"] = " / ".join(filter(None, [p.get("note"), memo]))
    return p


def pass2(p):
    """→ (pass2_eligible, 사유 또는 None). Pass1은 모두 대상이다."""
    reasons = [label for pat, label in PASS2_BLOCKERS if re.search(pat, p.get("note") or "")]
    return not reasons, "; ".join(reasons) or None


# ---- 온라인 보강(check_citations.py에서 옮김: 요청 간격·Crossref 기록) ----

def title_sim(a, b):
    return difflib.SequenceMatcher(None, norm_title(a), norm_title(b), autojunk=False).ratio()


def _get(url, params=None):
    """요청 간격 1초. 429를 받으면 간격을 5·15·45초로 늘려 다시 요청한다."""
    for wait in (1, 5, 15, 45):
        time.sleep(wait)
        r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=30)
        if r.status_code != 429:
            break
    return r


def _crossref_date(item, field):
    """Crossref date-parts → 'YYYY', 'YYYY-MM', 'YYYY-MM-DD' 또는 None."""
    parts = [x for x in ((item.get(field) or {}).get("date-parts") or [[None]])[0] if x]
    return "-".join([str(parts[0])] + [f"{x:02d}" for x in parts[1:]]) if parts else None


def _crossref_record(item):
    issued = (item.get("issued", {}).get("date-parts") or [[None]])[0]
    return {
        "title": (item.get("title") or [""])[0],
        "authors": [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in item.get("author", [])],
        "year": issued[0] if issued else None,
        "venue": (item.get("container-title") or [""])[0],
        "doi": item.get("DOI"),
        "arxiv": None,
        # 기간 판정용(resolve_meta): 권호 발행일(print), 권호 자체의 발행일(issue: 온라인 전용 학술지),
        # 온라인 공개일, 프리프린트 게시일, DOI 등록일
        "dates": {"print": _crossref_date(item, "published-print"),
                  "issue": _crossref_date(item.get("journal-issue") or {}, "published-print")
                  or _crossref_date(item.get("journal-issue") or {}, "published-online"),
                  "online": _crossref_date(item, "published-online"),
                  "posted": _crossref_date(item, "posted"), "created": _crossref_date(item, "created")},
    }


def crossref_by_doi(doi):
    r = _get("https://api.crossref.org/works/" + doi)
    return _crossref_record(r.json()["message"]) if r.status_code == 200 else None


def crossref_by_title(title):
    r = _get("https://api.crossref.org/works", {"query.bibliographic": title, "rows": 3})
    if r.status_code != 200:
        return None
    for item in r.json()["message"]["items"]:
        rec = _crossref_record(item)
        if title_sim(title, rec["title"]) >= 0.9:
            return rec
    return None



def crossref_lookup(p):
    """Crossref(DOI, 없으면 제목 검색). arXiv만 있는 논문은 조회하지 않는다(export.arxiv.org robots.txt 전체 금지)."""
    if p.get("doi"):
        return crossref_by_doi(p["doi"])
    if p.get("arxiv"):
        return None
    rec = crossref_by_title(p["title"])
    # 제목 검색 결과는 첫 저자 성이 맞을 때만 쓴다("Comments on <원논문 제목>"이 원논문에 맞춰지는 것을 막는다)
    first = surname((p.get("authors") or [""])[0])
    if rec and first and first not in [surname(a) for a in rec["authors"]]:
        return None
    return rec


def enrich_online(papers, lookup=crossref_lookup):
    for p in papers:
        try:
            rec = lookup(p)
        except (requests.RequestException, KeyError, ValueError) as e:          # 응답 한 건이 이상해도 나머지는 보강한다(건수는 main이 알린다)
            p["lookup_error"] = f"{type(e).__name__}: {e}"[:300]
            continue
        p["crossref_dates"] = rec.get("dates") if rec else None
        if rec is None:
            continue
        for f in ("doi", "arxiv", "venue", "year", "authors"):
            if p.get(f) in (None, "", []) and rec.get(f):
                p[f] = rec[f].lower() if f == "doi" else rec[f]
    return papers


def openalex_abstract(p):
    """OpenAlex 단건 조회(DOI, 없으면 arXiv DOI). 제목 검색은 하지 않는다(무료 일일 한도 소모)."""
    doi = p.get("doi") or (f"10.48550/arxiv.{p['arxiv']}" if p.get("arxiv") else None)
    if not doi:
        return None
    r = _get("https://api.openalex.org/works/doi:" + doi, {"select": "abstract_inverted_index"})
    inv = r.json().get("abstract_inverted_index") if r.status_code == 200 else None
    if not inv:
        return None
    return " ".join(w for _, w in sorted((i, w) for w, idx in inv.items() for i in idx))


def arxiv_abstract(p):
    """arxiv.org/abs/<id> 페이지의 citation_abstract. robots.txt: /abs 허용, Crawl-delay 15초."""
    if not p.get("arxiv"):
        return None
    time.sleep(14)                                  # _get의 1초와 합쳐 15초
    r = _get("https://arxiv.org/abs/" + p["arxiv"])
    m = re.search(r'<meta name="citation_abstract" content="(.*?)"\s*/?>', r.text, re.S) if r.status_code == 200 else None
    return " ".join(html.unescape(m.group(1)).split()) if m else None


def s2_abstract(p):
    """Semantic Scholar: DOI → arXiv → 제목 일치 검색(유사도 0.9 이상)."""
    base = "https://api.semanticscholar.org/graph/v1/paper/"
    if p.get("doi") or p.get("arxiv"):
        pid = "DOI:" + p["doi"] if p.get("doi") else "arXiv:" + p["arxiv"]
        r = _get(base + pid, {"fields": "title,abstract"})
        return r.json().get("abstract") if r.status_code == 200 else None
    r = _get(base + "search/match", {"query": p["title"], "fields": "title,abstract"})
    data = (r.json().get("data") or [None])[0] if r.status_code == 200 else None
    return data.get("abstract") if data and title_sim(p["title"], data.get("title") or "") >= 0.9 else None


ABSTRACT_SOURCES = [("openalex", openalex_abstract), ("arxiv", arxiv_abstract), ("semanticscholar", s2_abstract)]


def read_meta(citekey, cache_dir=CACHE):
    path = cache_dir / citekey / "meta.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def is_abstract(text, title):
    """초록으로 쓸 수 있는가: 비어 있지 않고, 정규화하면 제목과 같은 문자열이 아니다."""
    return bool(text) and norm_title(text) != norm_title(title)


def add_abstracts(papers, cache_dir=CACHE, sources=ABSTRACT_SOURCES):
    """abstract·abstract_source를 채운다. meta.json에 초록이 있으면 그것을 쓰고, 기간 밖 논문은 찾지 않는다.
    제목과 같은 문자열은 초록으로 보지 않는다."""
    for p in papers:
        meta = read_meta(p["citekey"], cache_dir)
        p["abstract"], p["abstract_source"] = meta.get("abstract"), meta.get("abstract_source")
        if not is_abstract(p["abstract"], p.get("title")):
            p["abstract"], p["abstract_source"] = None, None
        if p["abstract"] or p.get("in_period") is False:
            continue
        for name, fn in sources:
            try:
                text = fn(p)
            except requests.RequestException:
                text = None
            if is_abstract(text, p.get("title")):
                p["abstract"], p["abstract_source"] = text, name
                break
    return papers


def write_meta(papers, cache_dir=CACHE):
    """<기록 폴더>/<citekey>/meta.json = 기존 내용(extract_pdf 결과 등) + 등록부 항목(초록 포함)."""
    bad = [p.get("citekey") for p in papers if not (isinstance(p.get("citekey"), str) and CITEKEY_RE.fullmatch(p["citekey"]) and not p["citekey"].endswith("."))]
    if bad:                                              # 경로 조각(/·..)이 든 citekey가 기록 폴더 밖에 쓰지 않게, 하나라도 있으면 아무것도 쓰지 않는다
        raise ValueError(f"폴더 이름으로 쓸 수 없는 citekey: {bad[:5]}(저자·연도 칸을 확인하고 fixes로 고친다)")
    for p in papers:
        out = cache_dir / p["citekey"]
        out.mkdir(parents=True, exist_ok=True)
        meta = {**read_meta(p["citekey"], cache_dir), **p}
        paper_os.write_text(out / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))


def resolve(rows, previous=(), online=False, lookup=crossref_lookup, period=None):
    """period(수집 기간)가 있으면 기간 판정·Pass2 적격까지 한다(수집). 없으면 병합·citekey·fixes만(관심 논문 추가)."""
    papers = merge(rows)
    if online:
        papers = merge(enrich_online(papers, lookup))    # 보강으로 DOI가 같아진 항목을 다시 합친다
    papers = assign_citekeys(papers, previous)           # 기존 키·상태·KEEP_FIELDS(fixes 포함)를 이어받는다
    for p in papers:
        apply_fixes(p)
        if period:
            p["issue_date"], p["first_public"] = period_dates(p)
            p["in_period"], p["period_note"] = judge_period(p["issue_date"], p["first_public"], period)
            p["pass2_eligible"], p["pass2_reason"] = pass2(p)
    return papers


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("input", nargs="?", help="후보 행 JSON 파일(생략하면 표준 입력)")
    ap.add_argument("--source", help="수집 설정 config/sources/<이름>.yaml(하나뿐이면 생략). 기간 판정에 쓴다")
    ap.add_argument("--online", action="store_true", help="Crossref 서지·날짜 보강, 초록 조회")
    ap.add_argument("--dry-run", action="store_true", help="registry.json·meta.json을 저장하지 않는다")
    args = ap.parse_args(argv)
    try:
        period = load_source(args.source)["period"]
    except Off as e:
        print(e, file=sys.stderr)
        return 1
    with open(args.input, encoding="utf-8") if args.input else sys.stdin as f:
        rows = json.load(f)
    previous = json.loads(REGISTRY.read_text(encoding="utf-8"))["papers"] if REGISTRY.exists() else []
    papers = resolve(rows, previous, args.online, period=period)
    papers = add_abstracts(papers, sources=ABSTRACT_SOURCES if args.online else ())
    kept = {p["citekey"] for p in papers}
    rest = [q for q in previous if q.get("citekey") not in kept]                   # 입력에 없는 기존 항목은 지우지 않는다
    try:
        if not args.dry_run:
            write_meta(papers)
    except ValueError as e:
        raise SystemExit(f"resolve_meta: {e}. 등록부·meta.json을 쓰지 않았다") from None
    errors = sum(1 for p in papers if p.get("lookup_error"))
    if errors:
        print(f"주의: Crossref 조회 실패 {errors}건(lookup_error 칸). 그 논문은 기간 판정이 조사원 날짜로만 됐다", file=sys.stderr)
    papers += rest
    papers = [{k: v for k, v in p.items() if k != "abstract"} for p in papers]   # 초록 본문은 meta.json에만 둔다
    registry = {"generated_at": datetime.date.today().isoformat(), "input_rows": len(rows), "kept_previous": len(rest),
                "lookup_errors": errors, "count": len(papers), "papers": papers}
    if not args.dry_run:
        paper_os.write_text(REGISTRY, json.dumps(registry, ensure_ascii=False, indent=2))
    json.dump({"saved": None if args.dry_run else str(REGISTRY), **registry}, sys.stdout, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
