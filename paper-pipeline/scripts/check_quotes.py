"""문헌노트의 [사실-p.N] 인용문이 pages.txt의 해당 쪽에 있는지 대조한다.

파싱 규칙("주장-근거표": | 주장 | 태그 | 쪽·표 | 인용 |)
  1. 대상은 Markdown 표의 행(`|`로 시작하는 줄)뿐이다. 표 밖 문장(핵심 요약 등)의 태그는 대조하지 않는다.
  2. 행의 어느 칸에든 `[사실-p.N]`(N은 정수)이 있으면 그 행을 대조한다. 쪽은 태그의 N을 쓴다
     ("쪽·표" 칸은 사람이 보는 정보이며 판정에 쓰지 않는다). N은 pages.txt의 "=== p.N ===" 번호,
     즉 PDF 파일의 물리적 쪽 순서다(논문에 인쇄된 쪽 번호가 아님).
  3. 인용문은 그 표의 머리행에서 이름에 "인용"이 들어간 칸의 값이다. 그런 머리행이 없으면 행의 마지막 칸이다.
  4. 인용문 양끝의 공백·따옴표("…", “…”, '…', `…`)는 뗀다. 칸 안의 `\\|`는 `|`로 읽는다.
  5. 인용문은 원문 그대로 한 덩어리여야 한다. 생략부호(…)로 이어 붙인 인용, 두 쪽에 걸친 인용은
     지원하지 않는다(fuzzy 또는 missing이 된다).
  6. [사실-p.N] 행인데 인용 칸이 비어 있으면 missing(reason: "인용 없음")이다.
  7. `[사실]`처럼 쪽이 없는 태그, [해석]·[추정] 행은 대조하지 않는다(쪽 누락은 lint_notes.py가 잡는다).

정규화(인용문·원문 모두): 유니코드 NFKC(합자 ﬁ → fi), 따옴표·대시 통일, 소프트 하이픈 제거,
  공백·줄바꿈을 한 칸으로 축약, 소문자화.
  줄 끝 하이픈("meth-\\nods", "state-of-\\nthe-art")은 자리마다 잇기·남기기를 따로 허용한다. 한 인용 안에
  단어 분리 하이픈과 실제 하이픈이 섞여도 찾는다("struc-\\nture … state-\\nof-the-art").
  인용의 글자 사이 "- "(하이픈 + 공백 1칸. 줄 끝 하이픈을 공백으로 옮긴 "back- ends")는 원문의 "- " 또는
  줄 끝 하이픈("back-\\nends")과 일치로 본다. 원문의 한 줄 안 "back-ends"·"backends"와는 일치로 보지 않는다.
  한글이 들어간 인용은 공백을 모두 지운 형태로도 비교한다(한국어 추출 텍스트는 띄어쓰기가 빠지는 일이 많다).
  이렇게 찾은 결과에는 space_ignored: true를 붙인다.

판정
  exact      태그의 쪽 N에서 정규화 후 부분 문자열로 일치
  near_page  N에서는 없고 N-1 또는 N+1쪽에서 일치(쪽 표시 오류)
  fuzzy      일치는 없지만 N, N±1쪽에서 가장 비슷한 구간의 difflib 유사도가 임계값(기본 0.9) 이상.
             그 구간(정규화한 원문: 소문자·공백 축약)을 matched_text로 함께 낸다
  missing    위에 해당 없음
missing이 하나라도 있으면 종료 코드 1.

실행: python scripts/check_quotes.py <노트.md> [--pages pages.txt] [--threshold 0.9]
      (--pages 생략 시 records/<citekey>/pages.txt. citekey는 frontmatter 값, 없으면 파일 이름)

검증자 JSON 모드(--verifier): 검증자·spin-check 결과 JSON의 인용을 줄바꿈을 지닌 채 그대로 대조한다.
  verify-extract   results[]·conclusions[]의 page·evidence_quote (id: 항목 id)
  verify-compare   mismatches[]의 page·evidence_quote (id: M1, M2, …)
  spin-check       paper[]의 claim_page·claim_quote, result_page·result_quote (id: <aspect>-claim, <aspect>-result),
                   note_flags[]의 result_page·result_quote (id: NF1-<note_ref>, …)
  spin-recheck     prior_flags[]·new_flags[]의 result_page·result_quote (id: PF1-<note_ref>, NF1-<note_ref>, …)
  쪽이나 인용이 null인 항목은 대조하지 않는다. 종류는 JSON의 키로 알아낸다.
  실행: python scripts/check_quotes.py --verifier records/<citekey>/spin-r0.json [--pages pages.txt]
      (--pages 생략 시 JSON의 citekey로 records/<citekey>/pages.txt)
"""
import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

from common import CACHE, read_note

TAG_RE = re.compile(r"\[사실-p\.(\d+)\]")
PAGE_RE = re.compile(r"^=== p\.(\d+) ===$", re.M)
QUOTES = dict.fromkeys(map(ord, "“”„‟«»"), '"') | dict.fromkeys(map(ord, "‘’‚‛`´"), "'")
DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
BREAK = "\uffff"                      # 줄 끝 하이픈 자리 표시(원문에 나오지 않는 글자)
HANGUL = re.compile(r"[가-힣]")


def normalize(text, join_hyphen=True):
    """join_hyphen: True면 줄 끝 하이픈을 잇고, False면 남기고, 문자열이면 그 문자열로 바꾼다(BREAK)."""
    text = unicodedata.normalize("NFKC", text).translate(QUOTES | DASHES).replace("­", "")
    text = re.sub(r"-[ \t]*\n\s*", {True: "", False: "-"}.get(join_hyphen, join_hyphen), text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _pattern(quote):
    """BREAK가 표시된 인용 → 원문(BREAK 표시)에서 찾을 정규식. 줄 끝 하이픈 자리마다 잇기·남기기를 허용한다.
    글자 사이의 "- "(줄 끝 하이픈을 공백으로 옮긴 인용 "back- ends")는 원문의 "- " 또는 줄 끝 하이픈과 맞춘다."""
    tokens = re.findall(r"(?<=[^\W\d_])- (?=[^\W\d_])|.", quote)
    parts = [f"(?:- |{BREAK})" if c == "- " else f"[-{BREAK}]" if c == "-" else f"[-{BREAK}]?" if c == BREAK
             else re.escape(c) for c in tokens]
    return re.compile(f"{BREAK}?".join(parts))


def load_pages(pages_txt):
    """pages.txt → {쪽 번호: 본문}."""
    parts = PAGE_RE.split(Path(pages_txt).read_text(encoding="utf-8"))
    return {int(n): body for n, body in zip(parts[1::2], parts[2::2])}


def parse_claims(text):
    """노트 텍스트 → [{"line", "page", "quote"}] (파싱 규칙은 모듈 docstring)."""
    claims, quote_col, in_table = [], None, False
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            in_table, quote_col = False, None
            continue
        cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if not in_table:                       # 표의 첫 줄 = 머리행
            in_table = True
            quote_col = next((i for i, c in enumerate(cells) if "인용" in c), None)
            continue
        m = TAG_RE.search(line)
        if not m:
            continue
        cell = cells[quote_col] if quote_col is not None and quote_col < len(cells) else cells[-1]
        if TAG_RE.fullmatch(cell):             # 인용 칸이 없어 태그 칸이 잡힌 경우
            cell = ""
        claims.append({"line": lineno, "page": int(m.group(1)), "quote": cell.strip(" \"'`“”‘’")})
    return claims


def similarity(quote, page_text):
    """page_text에서 quote와 가장 비슷한 구간 → (유사도 0~1, 그 구간)."""
    sm = difflib.SequenceMatcher(None, page_text, quote, autojunk=False)
    m = sm.find_longest_match(0, len(page_text), 0, len(quote))
    start = max(0, m.a - m.b)
    seg = page_text[start:start + len(quote)]
    return difflib.SequenceMatcher(None, seg, quote, autojunk=False).ratio(), seg


def check_claim(claim, pages, threshold=0.9):
    quote = normalize(claim["quote"], join_hyphen=BREAK)
    if not quote:
        return {**claim, "verdict": "missing", "reason": "인용 없음"}
    n = claim["page"]
    marked = {p: normalize(pages[p], join_hyphen=BREAK) for p in (n, n - 1, n + 1) if p in pages}
    nospace = (False, True) if HANGUL.search(quote) else (False,)
    for p in (n, n - 1, n + 1):
        for ns in nospace:
            if p in marked and _pattern(quote.replace(" ", "") if ns else quote).search(
                    marked[p].replace(" ", "") if ns else marked[p]):
                out = {**claim, "verdict": "exact" if p == n else "near_page", "found_page": p}
                return {**out, "space_ignored": True} if ns else out
    best, best_page, best_text = 0.0, None, None
    for p, text in marked.items():
        for ns in nospace:
            q = quote.replace(BREAK, "")
            for t in (text.replace(BREAK, ""), text.replace(BREAK, "-")):
                score, seg = similarity(q.replace(" ", ""), t.replace(" ", "")) if ns else similarity(q, t)
                if score > best:
                    best, best_page, best_text = score, p, seg
    if best >= threshold:
        return {**claim, "verdict": "fuzzy", "found_page": best_page, "similarity": round(best, 3),
                "matched_text": best_text}
    return {**claim, "verdict": "missing", "found_page": None, "similarity": round(best, 3)}


def summarize(results):
    return {v: sum(r["verdict"] == v for r in results) for v in ("exact", "near_page", "fuzzy", "missing")}


def check_note(note_path, pages_txt=None, threshold=0.9):
    fm, _ = read_note(note_path)
    citekey = (fm or {}).get("citekey") or Path(note_path).stem
    pages = load_pages(pages_txt or CACHE / citekey / "pages.txt")
    text = Path(note_path).read_text(encoding="utf-8")       # 줄 번호를 파일 기준으로 내기 위해 전체를 읽는다
    results = [check_claim(c, pages, threshold) for c in parse_claims(text)]
    return {"note": str(note_path), "citekey": citekey, "threshold": threshold,
            "total": len(results), "summary": summarize(results), "results": results}


def verifier_claims(data):
    """검증자·spin-check·spin-recheck JSON → (종류, [{"id", "page", "quote"}]). 쪽·인용이 없는 항목은 뺀다."""
    if "mismatches" in data:
        kind = "compare"
        items = [(f"M{i}", m.get("page"), m.get("evidence_quote")) for i, m in enumerate(data["mismatches"], 1)]
    elif "paper" in data or "note_flags" in data:
        kind = "spin"
        items = [(f"{a['aspect']}-{w}", a.get(f"{w}_page"), a.get(f"{w}_quote"))
                 for a in data.get("paper") or [] for w in ("claim", "result")]
        items += [(f"NF{i}-{f.get('note_ref')}", f.get("result_page"), f.get("result_quote"))
                  for i, f in enumerate(data.get("note_flags") or [], 1)]
    elif "prior_flags" in data or "new_flags" in data:
        kind = "spin-recheck"
        items = [(f"{tag}{i}-{f.get('note_ref')}", f.get("result_page"), f.get("result_quote"))
                 for key, tag in (("prior_flags", "PF"), ("new_flags", "NF"))
                 for i, f in enumerate(data.get(key) or [], 1)]
    else:
        kind = "extract"
        items = [(x.get("id"), x.get("page"), x.get("evidence_quote"))
                 for x in (data.get("results") or []) + (data.get("conclusions") or [])]
    return kind, [{"id": i, "page": p, "quote": q} for i, p, q in items if p is not None and q]


def check_verifier(json_path, pages_txt=None, threshold=0.9):
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    pages = load_pages(pages_txt or CACHE / data["citekey"] / "pages.txt")
    kind, claims = verifier_claims(data)
    results = [check_claim(c, pages, threshold) for c in claims]
    return {"source": str(json_path), "kind": kind, "threshold": threshold,
            "total": len(results), "summary": summarize(results), "results": results}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("note", nargs="?")
    ap.add_argument("--verifier", help="검증자·spin-check·spin-recheck 결과 JSON(노트 대신)")
    ap.add_argument("--pages", help="pages.txt 경로(기본: records/<citekey>/pages.txt)")
    ap.add_argument("--threshold", type=float, default=0.9, help="fuzzy 유사도 임계값")
    args = ap.parse_args()
    if bool(args.note) == bool(args.verifier):
        ap.error("노트 또는 --verifier 중 하나만 준다")
    if args.verifier:
        report = check_verifier(args.verifier, args.pages, args.threshold)
    else:
        report = check_note(args.note, args.pages, args.threshold)
    json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
    sys.exit(1 if report["summary"]["missing"] else 0)
