"""관심 논문 추가: 후보 행 1개를 등록부(records/registry.json)에 넣고 공개 PDF를 받는다.
paper_run.py register가 부른다(표준 입력 JSON = resolve_meta 입력 행 1개, paper-workspace 연관 논문 탭이 OpenAlex work로 만든다).

병합(resolve_meta 규칙 그대로)
  resolve_meta.resolve(기존 등록부 항목 + 새 행, previous=기존)로 합친다: 중복 키 DOI → arXiv → 정규화 제목, citekey는
  첫 저자 성 + 연도 + 제목 첫 핵심어(겹치면 a, b …), 기존 항목의 citekey·status·KEEP_FIELDS 이어받기.
  resolve가 기존 항목을 한 글자라도 바꾸면 쓰지 않는다 — 같은 논문이 이미 있어 그 항목에 합쳐지면 exists(빈 칸 채움도 쓰지 않음),
  그 밖에 기존 항목이 달라지면 refused.
  서지를 온라인에서 더 찾지 않는다(새 외부 전송을 만들지 않음).
쓰기(되돌릴 수 있게)
  등록부 폴더의 registry.lock(flock) → 처음 읽은 등록부 sha256이 그대로인지 다시 확인(다르면 refused) → 원본 사본
  <등록부 폴더>/_backups/registry-<YYYYMMDD-HHMMSS>.json(O_EXCL) → 같은 폴더 임시 파일 → os.replace(원자적). generated_at·input_rows는
  그대로 두고 count만 고친다(resolve_meta와 같은 JSON 모양: indent 2, ensure_ascii False). 새 항목의 meta.json은
  resolve_meta.write_meta로 새 항목만 쓴다. 등록부를 바꾼 뒤 meta.json에서 실패하면 사본으로 되돌리고 failed.
PDF(fetch_pdf 규칙 그대로 + 바깥 주소 보호, guarded_fetch)
  새 항목에 pdf_url(http(s), 부르는 쪽이 OpenAlex best_oa_location의 공개 PDF만 넣는다)이 있을 때만 fetch_pdf.fetch(robots.txt
  RFC 9309·Crawl-delay·리다이렉트 단계별 확인, %PDF 확인)로 받는다. pdf_url은 바깥 데이터라 이 모듈이 더 막는다:
  리다이렉트 단계마다(robots.txt 확인 전에) 호스트 이름을 풀어 모든 주소가 공인(ipaddress is_global)일 때만 요청한다(127.0.0.1·사설·
  링크 로컬 금지), 본문은 나눠 읽어 PDF_MAX_BYTES(100 MiB)를 넘으면 멈춘다, 받은 파일은 <PDF 폴더>/.register-<pid>/에 먼저 쓰고
  os.link로 <citekey>.pdf에 새 이름만 붙인다(덮어쓰지 않음, 도중에 끊겨도 잘린 <citekey>.pdf가 남지 않음). 같은 이름 PDF가 있으면 받지 않는다.
  pdf_url이 없거나 실패·차단이면 "미확보"(사유). 결과는 fetch_pdf.write_log로 <등록부 폴더>/_logs/fetch-<시각>.json에도 남긴다.
  한계: 이름 풀이와 실제 연결 사이에 DNS 응답이 바뀌는 경우(DNS rebinding)까지는 막지 못한다.
기록: <등록부 폴더>/_logs/register-paper.jsonl(추가만) {at, citekey, title, doi, arxiv, action, backup, pdf_status, pdf_reason}.
입력 검사: title 1~1000자 필수, authors 문자열 목록(100개·200자), year 1900~2100 정수 또는 null, 나머지 칸(date·venue·type·doi·arxiv·
  url·pdf_url·note)은 문자열(2000자) 또는 null, source는 "paper-workspace". 모르는 칸이 있으면 거절.
"""
import copy
import datetime
import hashlib
import ipaddress
import json
import os
import re
import socket
from pathlib import Path
from urllib.parse import urlsplit

import fetch_pdf
import paper_os
import resolve_meta as rm

PDF_MAX_BYTES = 100 * 1024 * 1024

FIELDS = {"title", "authors", "year", "date", "venue", "type", "doi", "arxiv", "url", "pdf_url", "source", "note"}
TEXT_FIELDS = ("date", "venue", "type", "doi", "arxiv", "url", "pdf_url", "note")


class RegisterError(Exception):
    pass


def check_row(row):
    if not isinstance(row, dict):
        raise RegisterError("입력은 JSON 객체(후보 행 1개)여야 한다")
    extra = set(row) - FIELDS
    if extra:
        raise RegisterError(f"모르는 칸: {', '.join(sorted(extra))}")
    if not isinstance(row.get("title"), str) or not 1 <= len(row["title"].strip()) <= 1000:
        raise RegisterError("title(1~1000자)이 필요하다")
    authors = row.get("authors") or []
    if not isinstance(authors, list) or len(authors) > 100 or not all(isinstance(a, str) and len(a) <= 200 for a in authors):
        raise RegisterError("authors는 200자 이하 문자열 100개 이하 목록이어야 한다")
    y = row.get("year")
    if y is not None and (not isinstance(y, int) or isinstance(y, bool) or not 1900 <= y <= 2100):
        raise RegisterError("year는 1900~2100 정수나 null이어야 한다")
    for k in TEXT_FIELDS:
        if row.get(k) is not None and (not isinstance(row[k], str) or len(row[k]) > 2000):
            raise RegisterError(f"{k}는 2000자 이하 문자열이나 null이어야 한다")
    for k in ("url", "pdf_url"):
        if row.get(k) and not re.match(r"^https?://[^\s]+$", row[k], re.I):
            raise RegisterError(f"{k}는 http(s) 주소여야 한다")
    if row.get("source") != "paper-workspace":
        raise RegisterError("source는 paper-workspace여야 한다")
    return {k: row.get(k) for k in FIELDS} | {"authors": list(authors), "title": row["title"].strip()}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class _Blocked(Exception):
    pass


def _public(url):
    """호스트의 모든 주소가 공인 주소인가(127.0.0.1·사설·링크 로컬·IPv6 loopback 등이면 False, 이름을 못 풀어도 False)."""
    host = urlsplit(url).hostname
    try:
        infos = socket.getaddrinfo(host, None) if host else []
    except (OSError, UnicodeError):
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


def guarded_fetch(paper, papers_dir):
    """fetch_pdf.fetch + 공인 주소만·크기 상한·원자적 새 이름(모듈 docstring "PDF"). → fetch_pdf.fetch와 같은 결과 dict."""
    papers_dir = Path(papers_dir)
    dest = papers_dir / f"{paper['citekey']}.pdf"
    if dest.exists() or paper_os.is_link(dest):
        return {"citekey": paper["citekey"], "status": "skipped", "path": str(dest)}
    orig_allowed, orig_request = fetch_pdf.allowed, fetch_pdf.requests.request

    def allowed(url):
        if not _public(url):
            raise _Blocked(f"공개 주소가 아님: {urlsplit(url).hostname}")
        return orig_allowed(url)

    def request(method, url, **kw):
        r = orig_request(method, url, stream=True, **kw)
        if r.status_code != 200:
            return r
        buf = bytearray()
        for chunk in r.iter_content(1 << 16):
            buf += chunk
            if len(buf) > PDF_MAX_BYTES:
                r.close()
                raise fetch_pdf.requests.RequestException(f"PDF가 상한 {PDF_MAX_BYTES // 2 ** 20} MiB를 넘어 멈춤")
        r._content = bytes(buf)                     # shortcut: requests.Response의 본문 칸에 읽은 것을 둔다(fetch가 r.content로 읽음)
        return r

    tmpdir = papers_dir / f".register-{os.getpid()}"
    tmpdir.mkdir(parents=True, exist_ok=True)
    fetch_pdf.allowed, fetch_pdf.requests.request = allowed, request    # 한 번 실행하고 끝나는 paper_run 안에서만 바꾼다
    try:
        try:
            res = fetch_pdf.fetch(paper, tmpdir)
        except _Blocked as e:
            res = {"citekey": paper["citekey"], "status": "failed", "url": paper.get("pdf_url"), "reason": str(e)}
    finally:
        fetch_pdf.allowed, fetch_pdf.requests.request = orig_allowed, orig_request
    tmp = tmpdir / dest.name
    try:
        if res.get("status") == "downloaded":
            paper_os.link_new(tmp, dest)             # 새 이름만(있으면 FileExistsError, 덮어쓰지 않음)
            res["path"] = str(dest)
    except FileExistsError:
        res = {"citekey": paper["citekey"], "status": "skipped", "path": str(dest)}
    finally:
        tmp.unlink(missing_ok=True)
        try:
            tmpdir.rmdir()
        except OSError:
            pass
    return res


def _log(logs, rec):
    logs.mkdir(parents=True, exist_ok=True)
    with paper_os.open_text(logs / "register-paper.jsonl", "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def register(row, registry, papers_dir, fetch=None, now=None):
    """후보 행 → {"action": registered|exists|refused|failed, "citekey", "backup", "pdf": {...}, …}."""
    registry, papers_dir = Path(registry), Path(papers_dir)
    fetch = fetch or guarded_fetch
    row = check_row(row)
    root, logs = registry.parent, registry.parent / "_logs"
    stamp = (now or datetime.datetime.now()).strftime("%Y%m%d-%H%M%S")
    if paper_os.is_link(registry) or not registry.is_file():
        raise RegisterError(f"등록부가 일반 파일이 아니다: {registry}")
    raw = registry.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    previous = data.get("papers") if isinstance(data, dict) else None
    if not isinstance(previous, list):
        raise RegisterError("등록부 형식이 아니다(papers 목록 없음)")
    out = rm.resolve(copy.deepcopy(previous) + [copy.deepcopy(row)], copy.deepcopy(previous))
    base = {"title": row["title"], "doi": rm.norm_doi(row.get("doi")) or None}
    if len(out) == len(previous):                              # 새 행이 기존 항목에 합쳐짐 = 이미 있음
        probe = rm.merge([copy.deepcopy(row)])[0]
        hit = next((q for q in previous if set(rm.keys(probe)) & set(rm.keys(q))), None)
        return base | {"action": "exists", "citekey": hit["citekey"] if hit else None,
                       "reason": "같은 논문(DOI·arXiv·제목)이 이미 등록부에 있다(쓰지 않음)"}
    if len(out) != len(previous) + 1 or out[:-1] != previous:
        return base | {"action": "refused", "reason": "병합하면 기존 항목이 바뀐다(쓰지 않음)"}
    new = out[-1]
    why = paper_os.name_problem(new["citekey"])
    if why:
        return base | {"action": "refused", "citekey": new["citekey"], "reason": f"citekey를 Windows에서 쓸 수 없다: {why}"}
    with paper_os.open_text(root / "registry.lock", "a") as lock:            # 닫으면 잠금도 풀린다
        paper_os.lock(lock.fileno(), blocking=True)
        if _sha(registry.read_bytes()) != _sha(raw):
            return base | {"action": "refused", "citekey": new["citekey"], "reason": "읽는 동안 등록부가 바뀌었다(다시 시도)"}
        (root / "_backups").mkdir(exist_ok=True)
        for k in range(1, 100):                                # 같은 초에 두 번이면 -2, -3 …(사본을 덮어쓰지 않음)
            backup = root / "_backups" / f"registry-{stamp}{'' if k == 1 else f'-{k}'}.json"
            try:
                fd = paper_os.open_nofollow(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                break
            except FileExistsError:
                continue
        else:
            raise RegisterError("등록부 사본 이름을 정하지 못했다")
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        saved = [{k: v for k, v in p.items() if k != "abstract"} for p in out]
        doc = dict(data) | {"count": len(saved), "papers": saved}
        tmp = root / f".registry.json.{os.getpid()}.tmp"
        paper_os.write_text(tmp, json.dumps(doc, ensure_ascii=False, indent=2))
        paper_os.replace(tmp, registry)
        try:
            rm.write_meta([new], root)
        except Exception as e:                                 # 무엇이든 등록부를 되돌린다(사본은 남긴다)
            try:
                paper_os.write_bytes(tmp, raw)
                paper_os.replace(tmp, registry)
            except OSError as e2:
                return base | {"action": "failed", "citekey": new["citekey"], "backup": str(backup),
                               "error": f"meta.json 실패({type(e).__name__}) 뒤 등록부를 되돌리지 못했다({type(e2).__name__}). "
                                        f"사본 {backup}으로 직접 복원해야 한다"}
            _log(logs, {"at": stamp, "citekey": new["citekey"], "title": new["title"], "action": "failed",
                        "backup": str(backup), "error": f"{type(e).__name__}: {e}"})
            return base | {"action": "failed", "citekey": new["citekey"], "backup": str(backup),
                           "error": f"meta.json을 쓰지 못해 등록부를 되돌렸다: {type(e).__name__}"}
    pdf = {"status": "none", "reason": "공개 PDF 주소 없음(미확보)"}
    if new.get("pdf_url"):
        papers_dir.mkdir(parents=True, exist_ok=True)
        try:
            pdf = fetch(new, papers_dir)
        except Exception as e:                                 # 등록은 끝났으므로 PDF 실패는 미확보로 알린다
            pdf = {"citekey": new["citekey"], "status": "failed", "reason": f"{type(e).__name__}: {str(e)[:200]}"}
        if pdf.get("status") == "skipped":
            pdf["reason"] = "같은 이름 PDF가 이미 있어 내려받지 않음(같은 논문인지 확인)"
        try:
            pdf["log"] = str(fetch_pdf.write_log({"summary": {pdf["status"]: 1}, "results": [pdf]}, logs))
        except OSError:
            pass
    log_error = None
    try:
        _log(logs, {"at": stamp, "citekey": new["citekey"], "title": new["title"], "doi": new.get("doi"),
                    "arxiv": new.get("arxiv"), "action": "registered", "backup": str(backup),
                    "pdf_status": pdf.get("status"), "pdf_reason": pdf.get("reason")})
    except OSError as e:                                       # 등록부는 이미 바뀌었으므로 registered를 유지하고 알린다
        log_error = f"{type(e).__name__}: {e}"
    return base | {"log_error": log_error, "action": "registered", "citekey": new["citekey"], "registry": str(registry), "backup": str(backup),
                   "count": len(saved), "pdf": pdf}
