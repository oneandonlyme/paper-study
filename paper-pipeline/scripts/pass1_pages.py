"""Pass1 입력 쪽 고르기: p.1, p.2, 결론 쪽.

결론 쪽
  1. 결론 제목이 있는 쪽. 제목 = 줄 전체가 "(번호) 결론·맺음말·Conclusion(s)·Concluding Remarks"인 줄
     (뒤에 "및 …"·"and …" 허용, 대소문자 무시). "V. 결" / "론"처럼 두 줄로 나뉜 제목은 다음 줄과 이어 붙여 본다.
     문장 속 "결론을제시한다"는 제목이 아니다. 여러 쪽에 있으면 마지막 쪽.
  2. 결론 제목이 없으면 참고문헌 제목(References·Bibliography·참고문헌, 마지막 것)이 있는 쪽.
     그 제목이 쪽의 처음 3줄 안에 있으면(본문이 앞 쪽에서 끝남) 바로 앞 쪽.
  3. 둘 다 없으면 결론 쪽 없음(p.1·p.2만).
쪽 번호는 pages.txt의 "=== p.N ===" 번호(PDF 물리 쪽)다.

실행: python scripts/pass1_pages.py <citekey> [...] [--pages pages.txt]   (--pages는 citekey 1개일 때만)
출력(JSON): [{"citekey", "pages", "conclusion_page", "basis": "heading" | "before_references" | null, "heading"}]
"""
import argparse
import json
import re
import sys

from check_quotes import load_pages
from common import CACHE
from extract_pdf import find_heading

CONCLUSION_RE = re.compile(r"(?:[IVX]+|\d+)?\.?\s*(?:결\s*론|맺\s*음\s*말|conclusions?|concluding\s+remarks)"
                           r"(?:\s*(?:및|and|&)\s*[^\W\d][\w\s]{0,30})?\W*", re.I)
REFERENCES_RE = re.compile(r"(?:[IVX]+|\d+)?\.?\s*(?:references|bibliography|참\s*고\s*문\s*헌)\W*", re.I)


def last_heading(pages, pattern):
    """→ (쪽, 그 쪽에서의 줄 번호(빈 줄 제외), 제목 줄) 또는 None. 여러 쪽에 있으면 마지막 쪽."""
    found = None
    for n in sorted(pages):
        lines = [l for l in pages[n].splitlines() if l.strip()]
        i = find_heading(lines, pattern)
        if i is not None:
            text = lines[i].strip()
            found = (n, i, text if pattern.fullmatch(text) else f"{text} {lines[i + 1].strip()}")   # 두 줄 제목
    return found


def select(pages):
    """pages({쪽: 본문}) → {"pages", "conclusion_page", "basis", "heading"}."""
    hit, basis, page = last_heading(pages, CONCLUSION_RE), "heading", None
    if hit:
        page = hit[0]
    else:
        hit, basis = last_heading(pages, REFERENCES_RE), "before_references"
        if hit:
            page = hit[0] - 1 if hit[1] < 3 and hit[0] > 1 else hit[0]
    return {"pages": sorted({n for n in (1, 2, page) if n in pages}), "conclusion_page": page,
            "basis": basis if hit else None, "heading": hit[2] if hit else None}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("citekeys", nargs="+")
    ap.add_argument("--pages", help="pages.txt 경로(기본: records/<citekey>/pages.txt)")
    args = ap.parse_args()
    if args.pages and len(args.citekeys) > 1:
        ap.error("--pages는 citekey 1개일 때만 쓴다")
    out = [{"citekey": c, **select(load_pages(args.pages or CACHE / c / "pages.txt"))} for c in args.citekeys]
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
