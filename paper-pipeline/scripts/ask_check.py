"""조교 답변 점검(ask_check). 모델을 쓰지 않는 결정적 점검이다. paper_run.py ask가 답을 받을 때마다 부르고,
결과(pass·errors·warnings·stats)를 그대로 출력 JSON에 넣는다. 불통과여도 다시 부르지 않는다(웹 화면이 "점검 불통과"로 표시).

태그 체계는 해설(explain_check)과 같다: 정규식 TAG_RE `\\[(?:사실-p\\.(\\d+)|해석|배경)\\]`, N = pages.txt "=== p.N ==="의 번호
(PDF 물리 쪽). 문장 단위 판정·태그 묶음·허용 형식은 explain_check의 함수(units_of_line·tag_groups·group_kind)를 그대로 쓴다
(explain_check는 고치지 않는다, 보호 파일).

점검 항목
  오류(불통과): 빈 답 / 허용 형식이 아닌 태그 모양([사실], [추정], [p.3] …) / 태그 없는 문장·목록 항목 / 사실 태그와 [해석]·[배경]을
    한 문장에 섞음 / [사실-p.N]의 N이 1..쪽 수 밖 / 제목 줄에 태그 / 코드 울타리(지시문이 금지, 안의 글은 점검할 수 없음)
  경고(통과와 무관): [사실] 문장의 숫자가 그 쪽 텍스트에 글자 그대로 없음(explain_check.fact_numbers·has_number, 해설에서는 오류지만
    조교 답은 짧은 대화라 표시만 한다) / 표 줄(지시문이 금지하나 태그 규칙으로 점검은 한다)
  통계: 단위 수, 사실·해석·배경 수, 사실 쪽 목록, "원문에서 확인되지 않"는다고 밝힌 문장이 있는가(not_in_source_statement)
면제 줄: 빈 줄, 가로줄, HTML 주석 구간, 올바른 Markdown 제목(태그 없이), 표 구분선.
한계: 글자 규칙만 본다. 사실 문장의 뜻·조건이 원문과 같은지, [해석]·[배경]의 내용, 원문에 없는 내용을 사실처럼 쓴 것([사실] 태그를
  붙였지만 그 쪽에 없는 주장)은 숫자 경고 말고는 잡지 못한다. 문장 경계는 explain_check와 같은 휴리스틱이다.

실행: python scripts/ask_check.py <답변.txt> --pages pages.txt   (종료 코드 0 통과 / 1 불통과 / 2 사용 오류)
"""
import argparse
import json
import re
import sys
from pathlib import Path

import explain_check as ec
from check_quotes import load_pages

TAG_RE = ec.TAG_RE                                                         # 해설과 같은 식(웹 화면 notes.TAG_RE도 같다)
NOT_IN_SOURCE_RE = re.compile(r"원문에서\s*(?:확인되지|찾을\s*수\s*없|찾지\s*못|다루지\s*않|언급되지\s*않)|원문에\s*없")


def check_answer(text, pages):
    """조교 답(Markdown 글) + {쪽: 텍스트} → {"pass", "errors", "warnings", "stats"}."""
    errors, warnings = [], []
    stats = {"units": 0, "fact": 0, "해석": 0, "배경": 0, "fact_pages": [], "pages": max(pages) if pages else 0,
             "not_in_source_statement": bool(NOT_IN_SOURCE_RE.search(text or ""))}
    n_pages = stats["pages"]
    if not (text or "").strip():
        errors.append("빈 답이다")
    fact_pages, fenced, in_fence = set(), False, False
    for i, raw in enumerate((text or "").splitlines(), 1):
        s = ec.COMMENT_SPAN_RE.sub("", raw.strip()).strip()
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            if not fenced:
                errors.append(f"{i}행: 코드 울타리를 쓰지 않는다(안의 글은 태그 점검을 할 수 없다)")
                fenced = True
            continue
        if in_fence or not s or ec.HR_RE.match(s):
            continue
        if ec.HEADING_RE.match(s):
            if ec.TAG_LIKE_RE.search(s):
                errors.append(f"{i}행: 제목에는 태그를 쓰지 않는다: {s[:60]!r}")
            continue
        if s.startswith("|"):
            if ec.TABLE_SEP_RE.match(s):
                continue
            warnings.append(f"{i}행: 표를 쓰지 않는다(지시문). 행 전체를 한 단위로 점검했다")
            groups = ec.tag_groups(s)
            if not groups:
                errors.append(f"{i}행: 표 행에 태그가 없다: {s[:60]!r}")
                continue
            units = [(s, [t for g in groups for t in g[2]])]
        else:
            units, errs = ec.units_of_line(s)
            errors += [f"{i}행: {e}" for e in errs]
        for unit, tags in units:
            kind, info = ec.group_kind(tags)
            if kind is None:
                errors.append(f"{i}행: {info}")
                continue
            stats["units"] += 1
            stats[kind] += 1
            if kind != "fact":
                continue
            out = [p for p in info if not 1 <= p <= n_pages]
            if out:
                errors.append(f"{i}행: [사실-p.{out[0]}]의 쪽이 범위(1~{n_pages}) 밖이다")
                continue
            fact_pages |= set(info)
            corpus = " ".join(pages.get(p, "") for p in info).replace(",", "")
            miss = [n for n in ec.fact_numbers(unit) if not ec.has_number(corpus, n)]
            if miss:
                warnings.append(f"{i}행: [사실] 문장의 숫자 {miss}이(가) p.{','.join(map(str, info))} 텍스트에 글자 그대로 없다: "
                                f"{unit[:60]!r}")
    stats["fact_pages"] = sorted(fact_pages)
    return {"pass": not errors, "errors": errors, "warnings": warnings, "stats": stats}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("answer")
    ap.add_argument("--pages", required=True)
    args = ap.parse_args(argv)
    a, p = Path(args.answer), Path(args.pages)
    if not a.is_file() or not p.is_file():
        print("답변 파일이나 pages.txt가 없다", file=sys.stderr)
        return 2
    res = check_answer(a.read_text(encoding="utf-8"), load_pages(p))
    json.dump(res, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
