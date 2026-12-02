"""PDF → <폴더>/<citekey>/pages.txt (쪽마다 "=== p.N ===" 줄로 구분) + meta.json.

meta.json: 쪽수(pages), 추출 글자 수(chars), 쪽당 글자 수(chars_per_page),
           scanned_suspect(쪽당 100자 미만이면 true: 스캔본 추정, OCR 필요),
           page_labels(PDF에 정의된 쪽 라벨, 쪽마다. 정의가 없으면 null),
           printed_pages(논문에 인쇄된 쪽 번호, 쪽마다. 각 쪽 머리·꼬리 3줄 중 숫자만 있는 줄, 또는 맨 앞·맨 끝의
                         숫자가 공백으로 떨어진 줄("34th USENIX Security Symposium    4401", "4402    34th USENIX …")에서
                         "인쇄 쪽 - 물리 쪽" 오프셋을 모아, 같은 꼬리말 글(숫자를 뺀 나머지. 숫자만 있는 줄은 빈 글)·같은
                         오프셋 쌍 중 가장 많이 나온 것이 2쪽 이상·전체 쪽의 절반 이상일 때만.
                         숫자가 안 보인 쪽(첫 쪽 등)도 같은 오프셋으로 채운다. 못 정하면 null),
           printed_pages_matched(그 오프셋이 실제로 보인 쪽 수),
           warnings(추출 텍스트 경고 [{code, detail}]. 해결은 하지 않고 표시만 한다):
             korean_spacing  한글이 200자 이상인데 한글 사이 공백이 한글 글자 수의 5% 미만(띄어쓰기 누락)
             reading_order   p.1에서 서론 제목("I. 서론", "1 Introduction". 줄로 나뉜 제목 포함)이
                             논문 제목(meta.json의 title 앞 10글자, 공백 무시)보다 먼저 추출됨
           meta.json이 이미 있으면(resolve_meta의 서지·초록) 그 위에 위 항목만 덮어쓴다.

실행: python scripts/extract_pdf.py [citekey ...]   (생략하면 papers의 모든 PDF)
"""
import argparse
import datetime
import json
import re
import sys
from pathlib import Path

import pymupdf

from common import CACHE, PAPERS, paper_os

SCANNED_CHARS_PER_PAGE = 100
INTRO_RE = re.compile(r"(?:[IVX]+|\d+)?\.?\s*(?:서\s*론|introduction)\W*", re.I)
FOLIO_RE = re.compile(r"(\d{1,5})(?:\s+(.+))?|(.+?)\s+(\d{1,5})")   # "4401", "4402  34th USENIX …", "… Symposium  4401"


def find_heading(lines, pattern, start=0):
    """pattern에 줄 전체가 맞는(또는 다음 줄과 이어 붙여 맞는) 첫 줄 번호. 없으면 None."""
    for i in range(start, len(lines)):
        if pattern.fullmatch(lines[i].strip()) or (
                i + 1 < len(lines) and pattern.fullmatch(lines[i].strip() + lines[i + 1].strip())):
            return i
    return None


def printed_pages(texts):
    """→ (쪽마다 인쇄 쪽 번호 목록 또는 None, 오프셋이 보인 쪽 수). 규칙은 모듈 docstring."""
    counts = {}
    for n, t in enumerate(texts, 1):
        lines = [l.strip() for l in t.splitlines() if l.strip()]
        for label, off in {(m[2] or m[3] or "", int(m[1] or m[4]) - n)
                           for m in map(FOLIO_RE.fullmatch, lines[:3] + lines[-3:]) if m}:
            if off >= 0:
                counts[label, off] = counts.get((label, off), 0) + 1
    (_, off), k = max(counts.items(), key=lambda x: x[1], default=((None, None), 0))
    if k < 2 or k * 2 < len(texts):
        return None, 0
    return [n + off for n in range(1, len(texts) + 1)], k


def text_warnings(texts, title=None):
    """추출 텍스트 경고 [{code, detail}]. 규칙은 모듈 docstring."""
    out, text = [], "".join(texts)
    hangul = len(re.findall(r"[가-힣]", text))
    gaps = len(re.findall(r"(?<=[가-힣]) (?=[가-힣])", text))
    if hangul >= 200 and gaps < hangul * 0.05:
        out.append({"code": "korean_spacing",
                    "detail": f"한글 {hangul}자, 한글 사이 공백 {gaps}개 — 추출 텍스트에 띄어쓰기가 거의 없음"})
    lines = [l for l in (texts[0] if texts else "").splitlines() if l.strip()]
    key = re.sub(r"\s", "", title or "")[:10].lower()
    intro = find_heading(lines, INTRO_RE)
    at = next((i for i, l in enumerate(lines) if key and key in re.sub(r"\s", "", l).lower()), None)
    if intro is not None and at is not None and intro < at:
        out.append({"code": "reading_order",
                    "detail": f"p.1 서론 제목(줄 {intro + 1}: {lines[intro].strip()[:20]})이 논문 제목(줄 {at + 1})보다 먼저 추출됨"})
    return out


def extract(pdf_path, cache_dir=CACHE, folder=None):
    """folder: cache_dir 안의 폴더 이름(생략하면 PDF 파일 이름)."""
    pdf_path = Path(pdf_path)
    citekey = pdf_path.stem
    with pymupdf.open(pdf_path) as doc:
        texts = [page.get_text() for page in doc]
        labels = [page.get_label() for page in doc]
    out = Path(cache_dir) / (folder or citekey)
    old = json.loads((out / "meta.json").read_text(encoding="utf-8")) if (out / "meta.json").exists() else {}
    chars = sum(len(t.strip()) for t in texts)
    printed, matched = printed_pages(texts)
    meta = {
        "citekey": citekey,
        "pdf": str(pdf_path),
        "pages": len(texts),
        "chars": chars,
        "chars_per_page": round(chars / len(texts), 1),
        "scanned_suspect": chars / len(texts) < SCANNED_CHARS_PER_PAGE,
        "page_labels": labels if any(labels) else None,
        "printed_pages": printed,
        "printed_pages_matched": matched,
        "warnings": text_warnings(texts, old.get("title")),
        "extracted_at": datetime.date.today().isoformat(),
    }
    out.mkdir(parents=True, exist_ok=True)
    meta = {**old, **meta}                     # resolve_meta가 쓴 서지·초록은 남긴다
    paper_os.write_text(out / "pages.txt", "".join(f"=== p.{n} ===\n{t.strip()}\n" for n, t in enumerate(texts, 1)))
    paper_os.write_text(out / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("citekeys", nargs="*")
    args = ap.parse_args()
    pdfs = [PAPERS / f"{c}.pdf" for c in args.citekeys] or sorted(PAPERS.glob("*.pdf"))
    json.dump([extract(p) for p in pdfs], sys.stdout, ensure_ascii=False, indent=2)
