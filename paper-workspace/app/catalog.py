"""논문 목록 구성(읽기 전용). paper-pipeline의 파일은 열어 읽기만 하고 고치지 않는다.

출처
  - records/registry.json의 papers(서지·관련도)
  - papers/<citekey>.pdf(해설을 citekey로 만들 수 있는 논문)
  - records/runs/*/state.json
      command == explain → 해설 run(상태·점검 결과·생성 시각). 노트는 results/runs/<run-id>/<citekey>-explain.md
      command in (read, verify) 이고 status == verified → verified 노트 있음
      command == translate → 번역 run. 결과 results/runs/<run-id>/<citekey>-ko.json(화면용)·-ko.md(사람용).
        진행은 state의 translate_plan(덩어리 수)·stages(chunk-NN 완료 수)·translate_attempts(비용·시간)에서 읽는다
  - 번역 시험 기록 폴더(settings.translate_source, 시험 인스턴스 전용)도 같은 방식으로 읽는다
  - 등록부 verify 칸(quotes·cross_model 모두 pass) → 실행 기록이 없는 검증 노트(<citekey>.md)
  - 시험(demo) 모드면 tests/fixtures/demo의 runs·outputs도 같은 방식으로 읽는다
run을 찾을 때는 이 목록에서만 고른다(요청 값으로 경로를 만들지 않는다).
citekey 규칙(한 곳): normalize_citekey(NFC·앞뒤 공백 제거, 그 밖에는 바꾸지 않음) → valid_citekey
  (CITEKEY_RE: 영문·숫자·한글로 시작, 영문·숫자·한글·_ . -, 100자 이하 + UTF-8 200바이트 이하. 파일·run 폴더 이름 255바이트 한도 안).
  검사·확정·저장·실행이 모두 이 두 함수를 쓴다. 검사에 통과한 이름은 그대로 저장한다(자르지 않는다).
심볼릭 링크인 PDF는 목록에 넣지 않는다.
"""
import datetime
import json
import re
import unicodedata
from pathlib import Path

from .notes import read_frontmatter
from .config import paper_os

CITEKEY_MAX_CHARS = paper_os.NAME_MAX if paper_os.IS_WINDOWS else 100
CITEKEY_MAX_BYTES = 200
CITEKEY_RE = re.compile(r"^[0-9A-Za-z가-힣][0-9A-Za-z가-힣_.-]{0,%d}$" % (CITEKEY_MAX_CHARS - 1))
RUN_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9A-Za-z가-힣_.-]+$")
EXPLAIN_SUFFIX = "-explain"
TRANSLATE_SUFFIX = "-translate"
TRANS_FORMAT = "paper-translation/1"
TRANS_ID_RE = re.compile(r"^p\d{1,4}-\d{2,4}$")
TRANS_KINDS = ("text", "heading", "caption", "figure", "math", "references", "furniture")
TRANS_MAX_BYTES = 30 * 1024 * 1024


def normalize_citekey(raw):
    """입력 → NFC로 맞추고 앞뒤 공백만 뗀다(다른 글자는 바꾸지 않는다). 문자열이 아니면 ""."""
    return unicodedata.normalize("NFC", raw).strip() if isinstance(raw, str) else ""


def valid_citekey(ck):
    """citekey 형식 하나의 규칙: CITEKEY_RE(CITEKEY_MAX_CHARS자) + UTF-8 CITEKEY_MAX_BYTES 이하 + Windows가 파일 이름으로 쓰지 못하는 것
    (예약 이름, 점으로 끝남) 아님. 정규화된 값을 넣는다."""
    return (isinstance(ck, str) and CITEKEY_RE.fullmatch(ck) is not None and not ck.endswith(".")
            and paper_os.RESERVED_RE.fullmatch(ck) is None and len(ck.encode("utf-8")) <= CITEKEY_MAX_BYTES)


def citekey_problem(ck):
    """valid_citekey가 거절한 이유(사용자에게 보일 문구). 맞으면 None."""
    if not isinstance(ck, str) or not ck:
        return "citekey가 비어 있다"
    if len(ck) > CITEKEY_MAX_CHARS:
        return f"길이: {len(ck)}자(최대 {CITEKEY_MAX_CHARS}자)"
    if len(ck.encode("utf-8")) > CITEKEY_MAX_BYTES:
        return f"길이: UTF-8 {len(ck.encode('utf-8'))}바이트(최대 {CITEKEY_MAX_BYTES}바이트, 한글은 글자당 3바이트)"
    if not CITEKEY_RE.fullmatch(ck):
        return "형식: 영문·숫자·한글로 시작하고 영문·숫자·한글·_ . -만 쓴다"
    if not valid_citekey(ck):
        return "Windows에서 파일 이름으로 쓸 수 없는 이름이다(con·aux 같은 예약 이름이거나 점으로 끝남)"
    return None


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_fm(path):
    try:
        fm, _, _ = read_frontmatter(Path(path).read_text(encoding="utf-8"))
        return fm or {}
    except OSError:
        return {}


def load_registry(settings):
    data = _read_json(settings.registry) or {}
    papers = data.get("papers") if isinstance(data, dict) else None
    return {p["citekey"]: p for p in (papers or []) if isinstance(p, dict) and p.get("citekey")}


def list_pdfs(settings):
    """papers의 PDF → {citekey: 경로}. 파일 이름(확장자 앞, NFC로 맞춤)이 citekey다(Linux에 옮긴 NFD 이름도 같은 citekey)."""
    d = Path(settings.papers_dir)
    if not d.is_dir():
        return {}
    nfc = lambda p: unicodedata.normalize("NFC", p.stem)                                       # noqa: E731
    return {nfc(p): p for p in sorted(d.glob("*.pdf")) if not paper_os.is_link(p) and p.is_file() and valid_citekey(nfc(p))}


def _run_info(source, state_path):
    s = _read_json(state_path)
    if not isinstance(s, dict) or not s.get("run_id") or s.get("run_id") != state_path.parent.name:
        return None
    if not RUN_ID_RE.fullmatch(s["run_id"]) or not valid_citekey(s.get("citekey")):
        return None                                          # 경로를 만드는 값은 형식을 확인한다
    failure = s.get("failure") or {}
    result = s.get("result") or {}
    inp = s.get("input") or {}
    info = {
        "run_id": s["run_id"], "command": s.get("command"), "citekey": s.get("citekey"),
        "status": s.get("status"), "current": s.get("current"),
        "created": s.get("created"), "updated": s.get("updated"),
        "failure": ({"stage": failure.get("stage"), "code": failure.get("code"), "detail": failure.get("detail")}
                    if failure else None),
        "pdf_input": inp.get("pdf"), "source": source.label,
        "model": result.get("model"), "attempts": result.get("attempts"),
    }
    if info["command"] == "explain":
        note = Path(source.out_root) / info["run_id"] / f"{info['citekey']}-explain.md"
        info["note"] = str(note) if note.is_file() else None
        info["check"] = result.get("check") or (failure.get("code") if failure else None)
    elif info["command"] == "translate":
        out = Path(source.out_root) / info["run_id"]
        note, data = out / f"{info['citekey']}-ko.md", out / f"{info['citekey']}-ko.json"
        info["note"] = str(note) if note.is_file() and not paper_os.is_link(note) else None
        info["translation"] = str(data) if data.is_file() and not paper_os.is_link(data) else None
        info["check"] = result.get("check") or (failure.get("code") if failure else None)
        info["progress"] = _translate_progress(s)
    else:
        note = Path(source.out_root) / info["run_id"] / f"{info['citekey']}.md"
        info["note"] = str(note) if note.is_file() else None
    return info


def _translate_progress(s):
    """번역 run state → {"chunks_total", "chunks_done", "calls", "in_flight", "cost_usd", "cost_unknown"}(형식이 이상하면 빈 값).
    paper_run은 모델을 부르기 직전에 회차를 stopped: pending으로 먼저 적는다. 그 회차는 호출 수에는 넣고
    "비용 미확인"이 아니라 진행 중(in_flight)으로 센다."""
    plan = s.get("translate_plan") if isinstance(s.get("translate_plan"), dict) else {}
    stages = s.get("stages") if isinstance(s.get("stages"), dict) else {}
    log = s.get("translate_attempts") if isinstance(s.get("translate_attempts"), list) else []
    log = [a for a in log if isinstance(a, dict)]
    total = plan.get("total") if isinstance(plan.get("total"), int) else None
    done = sum(1 for n, st in stages.items() if isinstance(n, str) and n.startswith("chunk-") and isinstance(st, dict)
               and st.get("status") == "done")
    cost = sum(a["cost_usd"] for a in log if isinstance(a.get("cost_usd"), (int, float)))
    pending = sum(1 for a in log if a.get("stopped") == "pending")
    return {"chunks_total": total, "chunks_done": done, "calls": len(log), "in_flight": pending, "cost_usd": round(cost, 4),
            "cost_unknown": sum(1 for a in log if a.get("cost_unknown") and a.get("stopped") != "pending")}


def scan_runs(settings):
    """모든 출처의 run 목록(explain·read·verify·translate). 번역 시험 기록 폴더(translate_source)도 읽는다."""
    runs = []
    for src in settings.all_sources():
        root = Path(src.runs_root)
        if not root.is_dir():
            continue
        for st in sorted(root.glob("*/state.json")):
            info = _run_info(src, st)
            if info and info["command"] in ("explain", "read", "verify", "translate") and info["citekey"]:
                runs.append(info)
    return runs


def find_run(settings, run_id):
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        return None
    return next((r for r in scan_runs(settings) if r["run_id"] == run_id), None)


def is_allowed_pdf(settings, path):
    """PDF 내보내기 허용: 지정 폴더(Papers·uploads·시험 폴더) 안의 .pdf 파일만."""
    if not path:
        return False
    try:
        p = Path(path).resolve()
    except (OSError, RuntimeError):
        return False
    if p.suffix.lower() != ".pdf" or not p.is_file():
        return False
    return any(p.is_relative_to(Path(r).resolve()) for r in settings.pdf_roots())


def note_pdf_path(settings, run):
    """run의 PDF: 노트 frontmatter pdf(자료 폴더 기준 상대 경로) → 없으면 state의 입력 PDF. 허용 폴더 밖이면 None."""
    cands = []
    if run.get("note"):
        rel = _read_fm(run["note"]).get("pdf")
        if isinstance(rel, str) and rel:
            p = Path(rel)
            cands.append(p if p.is_absolute() else Path(settings.workspace) / p)
    if run.get("pdf_input"):
        cands.append(Path(run["pdf_input"]))
    return next((c for c in cands if is_allowed_pdf(settings, c)), None)


def _short_authors(authors):
    if not isinstance(authors, list) or not authors:
        return None
    first = str(authors[0])
    return first if len(authors) == 1 else f"{first} 외 {len(authors) - 1}명"


def _legacy_verified(settings, reg):
    v = (reg or {}).get("verify") or {}
    if v.get("quotes") == "pass" and v.get("cross_model") == "pass":
        note = Path(settings.legacy_notes_dir) / f"{reg['citekey']}.md"
        return {"source": "legacy", "checked": v.get("checked"), "note": str(note) if note.is_file() else None}
    return None


def _local_time(v):
    """ISO 시각 → 이 컴퓨터 시각 "YYYY-MM-DDTHH:MM:SS"(시간대 표기가 있으면 바꾼다. 문자열 순서 = 실제 순서). 읽지 못하면 None."""
    try:
        t = datetime.datetime.fromisoformat(v.replace("Z", "+00:00"))
        if t.tzinfo:
            t = t.astimezone()
    except (AttributeError, ValueError, OverflowError, OSError):
        return None
    return t.replace(tzinfo=None).isoformat(timespec="seconds")


def _explain_summary(run):
    if not run:
        return None
    return {k: run.get(k) for k in ("run_id", "status", "check", "updated", "current", "model", "source")} | {
        "created": _local_time(run.get("created")) or run.get("created"),   # 화면에 보이는 값 = 목록 정렬에 쓰는 값
        "note": bool(run.get("note")),
        "failure_code": (run.get("failure") or {}).get("code"),
        "failure_detail": (run.get("failure") or {}).get("detail"),
    }


def build_catalog(settings):
    """목록 → {papers: [...], counts: {...}}. 정렬: 최근 해설 실행의 생성 시각(목록 "생성" 칸, 실패 실행 포함)이 있는 논문을 최신순(같으면
    citekey순) → 시각이 없는 논문은 그 아래에 해설 있음 → PDF·업로드 있음 → verified → citekey."""
    registry = load_registry(settings)
    pdfs = list_pdfs(settings)
    runs = scan_runs(settings)
    by_ck = {}
    for r in runs:
        by_ck.setdefault(r["citekey"], []).append(r)
    keys = set(registry) | set(pdfs) | set(by_ck)
    papers = []
    for ck in keys:
        reg = registry.get(ck)
        cruns = sorted(by_ck.get(ck, []), key=lambda r: r["run_id"], reverse=True)
        explains = [r for r in cruns if r["command"] == "explain"]
        latest = explains[0] if explains else None
        trans = [r for r in cruns if r["command"] == "translate"]
        passed = next((r for r in explains if r["status"] == "passed" and r.get("note")), None)
        ver_run = next((r for r in cruns if r["command"] in ("read", "verify") and r["status"] == "verified"), None)
        verified = ({"source": "run", "run_id": ver_run["run_id"], "note": ver_run.get("note")} if ver_run
                    else _legacy_verified(settings, reg))
        title = (reg or {}).get("title")
        if not title and passed:
            title = _read_fm(passed["note"]).get("title")
        if not title and ver_run and ver_run.get("note"):
            title = _read_fm(ver_run["note"]).get("title")
        upload = bool(latest and latest.get("pdf_input")
                      and Path(latest["pdf_input"]).resolve().is_relative_to(Path(settings.uploads_dir).resolve()))
        papers.append({
            "citekey": ck, "title": title or ck,
            "authors": _short_authors((reg or {}).get("authors")), "year": (reg or {}).get("year"),
            "venue": (reg or {}).get("venue"), "relevance": (reg or {}).get("relevance"),
            "in_registry": reg is not None,
            "pdf": ck in pdfs,                               # citekey로 해설을 만들 수 있다
            "upload": upload,
            "explain": {"count": len(explains), "latest": _explain_summary(latest),
                        "passed_run": passed["run_id"] if passed else None,
                        "passed_created": passed.get("created") if passed else None,
                        "run_ids": [r["run_id"] for r in explains]},   # 화면이 작업의 run_id와 맞춰 웹 실행 횟수를 센다
            "translate": {"count": len(trans), "latest": _translate_summary(trans[0]) if trans else None,
                          "run_ids": [r["run_id"] for r in trans]},
            "verified": ({k: v for k, v in verified.items() if k != "note"} | {"note": bool(verified.get("note"))}
                         if verified else None),
            "demo": bool(latest and latest.get("source") != settings.main_source.label),
        })
    created = lambda p: _local_time((p["explain"]["latest"] or {}).get("created"))   # noqa: E731
    papers.sort(key=lambda p: p["citekey"].lower())                               # 안정 정렬: 아래에서 같은 것은 citekey순
    timed = sorted((p for p in papers if created(p)), key=created, reverse=True)
    rest = sorted((p for p in papers if not created(p)),
                  key=lambda p: (not p["explain"]["count"], not (p["pdf"] or p["upload"]), not p["verified"]))
    papers = timed + rest
    counts = {"total": len(papers), "registry": len(registry), "pdf": len(pdfs),
              "explained": sum(1 for p in papers if p["explain"]["passed_run"]),
              "verified": sum(1 for p in papers if p["verified"])}
    return {"papers": papers, "counts": counts}


def _translate_summary(r):
    return {k: r.get(k) for k in ("run_id", "status", "check", "created", "updated", "current", "source", "progress")} | {
        "translation": bool(r.get("translation")),
        "failure_code": (r.get("failure") or {}).get("code"),
        "failure_detail": (r.get("failure") or {}).get("detail"),
    }


def paper_detail(settings, citekey):
    """한 논문: 목록 행 + 해설 run 전체(최근 순) + 기본으로 열 run + PDF 위치 + 번역 run."""
    if not valid_citekey(citekey):
        return None
    cat = build_catalog(settings)
    row = next((p for p in cat["papers"] if p["citekey"] == citekey), None)
    if not row:
        return None
    runs = sorted((r for r in scan_runs(settings) if r["citekey"] == citekey and r["command"] == "explain"),
                  key=lambda r: r["run_id"], reverse=True)
    default = row["explain"]["passed_run"]
    pdf_run = next((r for r in runs if note_pdf_path(settings, r)), None)
    trans = sorted((r for r in scan_runs(settings) if r["citekey"] == citekey and r["command"] == "translate"),
                   key=lambda r: r["run_id"], reverse=True)
    passed_t = next((r for r in trans if r["status"] == "passed" and r.get("translation")), None)
    return row | {
        "runs": [_explain_summary(r) for r in runs],
        "default_run": default,
        "pdf_available": bool(row["pdf"] or pdf_run or any(note_pdf_path(settings, r) for r in trans)),
        "translations": [_translate_summary(r) for r in trans],
        "default_translation": passed_t["run_id"] if passed_t else None,
        "translate_source": settings.translate_runs.label,
    }


def _str(v, limit):
    return v[:limit] if isinstance(v, str) else None


def load_translation(settings, run):
    """번역 run의 화면용 JSON(<citekey>-ko.json)을 읽어 형식을 확인하고 필요한 칸만 돌려준다. 형식이 다르면 ValueError.
    글은 그대로 문자열로만 넘긴다(화면은 textContent로만 넣는다. HTML로 해석하지 않는다)."""
    path = Path(run.get("translation") or "")
    src = next((x for x in settings.all_sources() if x.label == run.get("source")), None)
    if not run.get("translation") or src is None or paper_os.is_link(path) or not path.is_file():
        raise ValueError("번역 파일이 없다")
    if not path.resolve().is_relative_to(Path(src.out_root).resolve()):
        raise ValueError("번역 파일이 출처 폴더 밖에 있다")
    if path.stat().st_size > TRANS_MAX_BYTES:
        raise ValueError("번역 파일이 너무 크다")
    d = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(d, dict) or d.get("format") != TRANS_FORMAT:
        raise ValueError("번역 파일 형식(format)이 다르다")
    if d.get("citekey") != run["citekey"] or d.get("run_id") != run["run_id"]:
        raise ValueError("번역 파일의 citekey·run-id가 run과 다르다")
    pages = d.get("pages")
    if not isinstance(pages, int) or not 1 <= pages <= 5000:
        raise ValueError("쪽 수가 이상하다")
    paras, seen = [], set()
    for p in d.get("paragraphs") or []:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not TRANS_ID_RE.fullmatch(p["id"]):
            raise ValueError("문단 ID 형식이 다르다")
        if p["id"] in seen or p.get("kind") not in TRANS_KINDS or not isinstance(p.get("page"), int) \
                or not 1 <= p["page"] <= pages or not isinstance(p.get("src"), str) \
                or not (p.get("ko") is None or isinstance(p.get("ko"), str)):
            raise ValueError(f"문단 {p['id']} 형식이 다르다")
        span = [n for n in (p.get("pages") or [p["page"]]) if isinstance(n, int) and 1 <= n <= pages][:50]
        seen.add(p["id"])
        paras.append({"id": p["id"], "page": p["page"], "pages": span or [p["page"]], "kind": p["kind"],
                      "src": p["src"][:200000], "ko": _str(p.get("ko"), 200000)})
        if len(paras) > 50000:
            raise ValueError("문단이 너무 많다")
    gloss = []
    for g in (d.get("glossary") or [])[:5000]:
        if isinstance(g, dict) and isinstance(g.get("en"), str) and isinstance(g.get("ko"), str):
            ex = g.get("excluded") if isinstance(g.get("excluded"), dict) else {}
            gloss.append({"en": g["en"][:200], "ko": g["ko"][:200], "first": _str(g.get("first"), 20),
                          "aliases": [a[:200] for a in (g.get("aliases") or []) if isinstance(a, str)][:5],
                          "occurrences": g.get("occurrences") if isinstance(g.get("occurrences"), int) else None,
                          "consistent": g.get("consistent") if isinstance(g.get("consistent"), int) else None,
                          "misses": [m for m in (g.get("misses") or []) if isinstance(m, str)
                                     and TRANS_ID_RE.fullmatch(m)][:500],
                          "excluded": {k: ex[k] for k in ("url", "quote", "masked") if isinstance(ex.get(k), int)}})
    rep = d.get("check_report") if isinstance(d.get("check_report"), dict) else {}
    stats = rep.get("stats") if isinstance(rep.get("stats"), dict) else {}
    totals = d.get("totals") if isinstance(d.get("totals"), dict) else {}
    order = d.get("reading_order") if isinstance(d.get("reading_order"), dict) else {}
    gs = d.get("glossary_step") if isinstance(d.get("glossary_step"), dict) else {}
    nums = lambda xs: [n for n in (xs or []) if isinstance(n, int)][:5000]   # noqa: E731
    return {
        "citekey": run["citekey"], "run_id": run["run_id"], "title": _str(d.get("title"), 500) or run["citekey"],
        "pages": pages, "model": _str(d.get("model"), 100), "created": _str(d.get("created"), 40),
        "check": "passed" if d.get("check") == "passed" else _str(d.get("check"), 40),
        "paragraphs": paras, "glossary": gloss,
        "chunks": len(d.get("chunks") or []) if isinstance(d.get("chunks"), list) else None,
        "totals": {k: totals.get(k) for k in ("calls", "retries", "stopped", "cost_usd", "cost_unknown", "model_seconds",
                                              "wall_seconds") if isinstance(totals.get(k), (int, float))},
        "stats": {k: stats.get(k) for k in ("paragraphs", "translated", "glossary_terms", "glossary_occurrences",
                                            "glossary_consistent", "glossary_rate") if isinstance(stats.get(k), (int, float))},
        "glossary_step": {k: gs.get(k) for k in ("terms", "attempts", "cost_usd", "wall_seconds")
                          if isinstance(gs.get(k), (int, float))},
        "warnings": [w[:500] for w in (rep.get("warnings") or []) if isinstance(w, str)][:300],
        "reading_order": {"two_column_pages": nums(order.get("two_column_pages")),
                          "reordered_pages": nums(order.get("reordered_pages"))},
    }


def citekey_pdf(settings, citekey):
    """citekey의 PDF: Papers/<citekey>.pdf → 없으면 그 논문의 최근 해설 run의 PDF(업로드 포함)."""
    if not valid_citekey(citekey):
        return None
    p = list_pdfs(settings).get(citekey)
    if p and is_allowed_pdf(settings, p):
        return p
    runs = sorted((r for r in scan_runs(settings) if r["citekey"] == citekey and r["command"] == "explain"),
                  key=lambda r: r["run_id"], reverse=True)
    return next((x for x in (note_pdf_path(settings, r) for r in runs) if x), None)
