"""<기록 폴더>/<citekey>/pass1.json(Pass1 1차 선별 결과)을 <기록 폴더>/registry.json에 병합한다.

검사(config/prompts/pass1.md "출력 검사"와 같다):
  필수 키(citekey, basis_scope, abstract_only, five_c, relevance, relevance_reason, depth), citekey가 폴더 이름과 같음,
  relevance 1~5 정수, depth skip/pass2/pass3, depth가 관련도 규칙과 맞음(1~3 skip, 4 pass2, 5 pass2·pass3),
  basis_scope 허용 값, 본문이 없으면 abstract_only true, five_c 5항목에 text·basis.
부가 키: judged_at, evidence, evidence_note(선택)로 통일한다. 그 밖의 키는 unknown_keys로 보고한다(오류는 아님).
         evidence가 없으면 basis_scope로 채운다(서지 → title_only, 서지+초록 → abstract, 본문 포함 → fulltext).
병합 필드: relevance, depth, relevance_reason, evidence, evidence_note, judged_at,
          boundary(사유의 "경계(a/b)" → "a/b", 없으면 null), pass1_error(검사 위반 목록, 없으면 null).
          검사를 통과하고 status가 ingested이면 screened로 바꾼다(그 뒤 단계 상태는 그대로 둔다).
pass1.json이 없는 본표 논문은 missing, registry에 없는 citekey의 pass1.json은 orphans로 보고한다.
resolve_meta.py는 다시 실행해도 기존 registry의 Pass1 필드를 이어받는다(KEEP_FIELDS). 새로 만들거나 고친
pass1.json을 반영할 때 이 스크립트를 실행한다.

수집 선택 기능: 직접 실행은 수집 설정(<자료 폴더>/config/sources/*.yaml)이 없으면 꺼져 있다(종료 1, 읽기·쓰기 없음).
실행: .venv/bin/python paper-pipeline/scripts/merge_pass1.py [--dry-run]   (표준 출력은 집계 JSON)
"""
import argparse
import json
import re
import sys

from common import CACHE, REGISTRY, paper_os

REQUIRED = ["citekey", "basis_scope", "abstract_only", "five_c", "relevance", "relevance_reason", "depth"]
FIVE_C = ["category", "context", "correctness", "contributions", "clarity"]
EVIDENCE = {"서지": "title_only", "서지+초록": "abstract", "서지+초록+본문": "fulltext", "서지+본문": "fulltext"}
EXTRA = ["judged_at", "evidence", "evidence_note"]
FIELDS = ["relevance", "depth", "relevance_reason", "evidence", "evidence_note", "judged_at", "boundary", "pass1_error"]
BOUNDARY = re.compile(r"경계\s*[(（]\s*(\d)\s*/\s*(\d)\s*[)）]")


def normalize(d):
    """evidence가 없으면 basis_scope로 채운다. → (새 dict, 정해진 이름 밖의 키 목록)"""
    out = dict(d)
    if not out.get("evidence") and out.get("basis_scope") in EVIDENCE:
        out["evidence"] = EVIDENCE[out["basis_scope"]]
    return out, [k for k in d if k not in REQUIRED + EXTRA]


def validate(d, citekey):
    """→ 위반 목록(없으면 [])."""
    errs = [f"키 없음: {k}" for k in REQUIRED if k not in d]
    if d.get("citekey") not in (None, citekey):
        errs.append(f"citekey 불일치: {d.get('citekey')}")
    rel, depth, scope = d.get("relevance"), d.get("depth"), d.get("basis_scope")
    if "relevance" in d and not (isinstance(rel, int) and not isinstance(rel, bool) and 1 <= rel <= 5):
        errs.append(f"relevance 값 오류: {rel!r}")
    if "depth" in d and depth not in ("skip", "pass2", "pass3"):
        errs.append(f"depth 값 오류: {depth!r}")
    elif isinstance(rel, int) and 1 <= rel <= 5 and depth not in ({1: ("skip",), 2: ("skip",), 3: ("skip",),
                                                                   4: ("pass2",), 5: ("pass2", "pass3")}[rel]):
        errs.append(f"depth가 관련도 규칙과 다름: relevance {rel}, depth {depth}")
    if "basis_scope" in d and scope not in EVIDENCE:
        errs.append(f"basis_scope 값 오류: {scope!r}")
    elif scope and "본문" not in scope and d.get("abstract_only") is not True:
        errs.append("본문 없이 abstract_only가 true가 아님")
    if scope in EVIDENCE and d.get("evidence") != EVIDENCE[scope]:
        errs.append(f"evidence({d.get('evidence')})가 basis_scope({scope})와 맞지 않음")
    if "five_c" in d:
        fc = d["five_c"] if isinstance(d["five_c"], dict) else {}
        errs += [f"five_c.{k} 형식 오류" for k in FIVE_C
                 if not (isinstance(fc.get(k), dict) and fc[k].get("text") and fc[k].get("basis"))]
    if not isinstance(d.get("relevance_reason", ""), str) or ("relevance_reason" in d and not d["relevance_reason"]):
        errs.append("relevance_reason 비어 있음")
    return errs


def boundary(reason):
    m = BOUNDARY.search(reason or "")
    return f"{m.group(1)}/{m.group(2)}" if m else None


def load(citekey, cache_dir=CACHE):
    """→ (pass1 dict 또는 None, 위반 목록, 정해진 이름 밖의 키). 파일이 없으면 (None, None, [])."""
    path = cache_dir / citekey / "pass1.json"
    if not path.exists():
        return None, None, []
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {}, [f"JSON 읽기 실패: {e}"], []
    if not isinstance(d, dict):
        return {}, ["JSON 객체가 아님"], []
    d, unknown = normalize(d)
    return d, validate(d, citekey), unknown


def merge(registry, cache_dir=CACHE):
    """registry의 papers에 Pass1 필드를 넣는다. → 집계 dict"""
    papers = registry["papers"]
    known = {p["citekey"] for p in papers}
    summary = {"merged": 0, "errors": {}, "missing": [], "unknown_keys": {}, "relevance": {}, "depth": {},
               "evidence": {}, "boundary": 0, "screened": 0}
    for p in papers:
        d, errs, unknown = load(p["citekey"], cache_dir)
        if d is None:
            if p.get("in_period") is not False:
                summary["missing"].append(p["citekey"])
            continue
        p.update({"relevance": d.get("relevance"), "depth": d.get("depth"),
                  "relevance_reason": d.get("relevance_reason"), "evidence": d.get("evidence"),
                  "evidence_note": d.get("evidence_note"), "judged_at": d.get("judged_at"),
                  "boundary": boundary(d.get("relevance_reason")), "pass1_error": "; ".join(errs) or None})
        summary["merged"] += 1
        if errs:
            summary["errors"][p["citekey"]] = errs
        elif p.get("status") in (None, "ingested"):
            p["status"] = "screened"
            summary["screened"] += 1
        if unknown:
            summary["unknown_keys"][p["citekey"]] = unknown
        for key, field in (("relevance", "relevance"), ("depth", "depth"), ("evidence", "evidence")):
            v = str(p.get(field))
            summary[key][v] = summary[key].get(v, 0) + 1
        summary["boundary"] += bool(p["boundary"])
    summary["orphans"] = sorted(x.parent.name for x in cache_dir.glob("*/pass1.json") if x.parent.name not in known)
    summary["main"] = sum(p.get("in_period") is not False for p in papers)
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="registry.json을 저장하지 않는다")
    args = ap.parse_args()
    from sources.lab_pages import Off, require_on        # 직접 실행은 수집 선택 기능(수집 설정이 없으면 읽지도 쓰지도 않는다)
    try:
        require_on()
    except Off as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    summary = merge(registry)
    if not args.dry_run:
        paper_os.write_text(REGISTRY, json.dumps(registry, ensure_ascii=False, indent=2))
    json.dump({"saved": None if args.dry_run else str(REGISTRY), **summary}, sys.stdout, ensure_ascii=False, indent=2)
