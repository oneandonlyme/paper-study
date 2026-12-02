"""문헌노트 폴더 점검(JSON 보고).

대상: 폴더의 .md 파일. frontmatter의 type이 source가 아닌 파일(등록부·요약 등)은 skipped로 둔다.
규칙
  no_frontmatter   frontmatter가 없음
  missing_field    필수 필드가 없거나 비어 있음(REQUIRED 참조. doi·arxiv는 필수 아님)
  fact_without_page  `[사실` 태그에 쪽 번호가 없음(`[사실-p.N]` 형식이 아님)
  untagged_summary "핵심 요약" 절에 태그([사실-p.N]·[해석]·[추정]) 없는 문장이 있음.
                   문장은 줄 단위로 보고, 태그 앞 구간이 ". "·"? "·"! "로 나뉘면 앞 문장을 태그 없음으로 본다
                   ("et al. " 같은 약어는 오탐할 수 있다).
  broken_link      [[위키 링크]] 대상 파일이 같은 폴더, 노트 폴더(설정 notes_dir), 결과 폴더 어디에도 없음(<대상>.md 또는 <대상> 그대로. "폴더/이름"은 이름만 본다)
  verify_not_passed  verify.quotes가 pass가 아니거나 verify.cross_model이 fail
                     (spin: flag는 차단 사유가 아니므로 보고하지 않는다)
  needs_fix_without_reason  pipeline이 needs-fix인데 verify.reason이 비어 있음
  key_results_count  key_results 항목 수와 주장-근거표의 R행 수가 다름
  key_results_page   key_results[i] 끝의 p.N과 R{i+1}행의 [사실-p.N] 쪽이 다름(둘 다 있을 때만)
  fact_without_row   표 밖 `[사실-p.N]` 앞 구간(줄 처음 또는 앞 태그 뒤부터)에 근거 행 ID(R1·C3 등)가 없음
  fact_row_page_mismatch  그 구간의 근거 행 가운데 쪽이 N인 [사실] 행이 없음(없는 ID 포함)
  long_korean_quote  주장-근거표 [사실] 행의 인용에 한글이 있고 공백을 뺀 길이가 100자를 넘음(경고)

실행: python scripts/lint_notes.py <노트 폴더>
"""
import argparse
import json
import re
import sys
from pathlib import Path

from check_quotes import parse_claims
from common import NOTES, SETTINGS, read_note

REQUIRED = ["type", "category", "status", "pipeline", "citekey", "title", "authors", "year", "venue",
            "pdf", "relevance", "depth", "verify", "created"]
TAG_RE = re.compile(r"\[사실-p\.\d+\]|\[해석\]|\[추정\]")
BAD_FACT_RE = re.compile(r"\[사실(?!-p\.\d+\])")
LINK_RE = re.compile(r"\[\[([^\]|#]+)[^\]]*\]\]")
FACT_RE = re.compile(r"\[사실-p\.(\d+)\]")
ROW_ID_RE = re.compile(r"(?<![A-Za-z0-9])([RC]\d+)(?![0-9])")
PAGE_END_RE = re.compile(r"p\.(\d+)\s*$")
LINK_ROOTS = (SETTINGS["notes_dir"], NOTES)
KOREAN_QUOTE_MAX = 100                    # 한국어 인용 길이 상한(공백 제외 글자 수)
_names = {}


def untagged_sentences(section):
    out = []
    for line in section.splitlines():
        line = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line).strip()
        if not line or line.startswith(("|", ">", "<!--")):
            continue
        parts = TAG_RE.split(line)
        for seg in parts[:-1]:
            out += re.split(r"(?<=[.!?])\s+", seg.strip())[:-1]
        tail = parts[-1].strip(" .")
        if tail:
            out.append(tail)
    return [s for s in out if s.strip(" .")]


def file_names(roots):
    """roots 아래 모든 파일 이름(한 번만 모은다)."""
    key = tuple(map(str, roots))
    if key not in _names:
        _names[key] = {p.name for r in roots if Path(r).is_dir() for p in Path(r).rglob("*") if p.is_file()}
    return _names[key]


def table_rows(text):
    """주장-근거표 행 → {ID: [사실-p.N]의 N 또는 None}. ID는 첫 칸이 R1·C3 형식이고 나머지 칸이 비지 않은 행."""
    rows = {}
    for line in text.splitlines():
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))] if line.lstrip().startswith("|") else []
        if cells and re.fullmatch(r"[RC]\d+", cells[0]) and any(cells[1:]):
            m = FACT_RE.search(line)
            rows[cells[0]] = int(m.group(1)) if m else None
    return rows


def lint_note(path, link_roots=LINK_ROOTS):
    fm, body = read_note(path)
    if fm is None:
        return [{"rule": "no_frontmatter"}]
    issues = [{"rule": "missing_field", "detail": f} for f in REQUIRED if fm.get(f) in (None, "", [], {})]
    text = path.read_text(encoding="utf-8")
    for lineno, line in enumerate(text.splitlines(), 1):
        if BAD_FACT_RE.search(line):
            issues.append({"rule": "fact_without_page", "line": lineno, "detail": line.strip()[:120]})
    m = re.search(r"^#+ [^\n]*핵심 요약[^\n]*\n(.*?)(?=^#+ |\Z)", body, re.S | re.M)
    if m:
        issues += [{"rule": "untagged_summary", "detail": s[:120]} for s in untagged_sentences(m.group(1))]
    names = file_names(link_roots)
    for target in sorted(set(t.strip() for t in LINK_RE.findall(body))):
        name = target.rsplit("/", 1)[-1]
        if not (path.parent / f"{target}.md").exists() and not (path.parent / target).exists() \
                and f"{name}.md" not in names and name not in names:
            issues.append({"rule": "broken_link", "detail": target})
    verify = fm.get("verify") if isinstance(fm.get("verify"), dict) else {}
    if verify.get("quotes") != "pass" or verify.get("cross_model") == "fail":
        issues.append({"rule": "verify_not_passed",
                       "detail": f"quotes={verify.get('quotes')}, cross_model={verify.get('cross_model')}"})
    if fm.get("pipeline") == "needs-fix" and not verify.get("reason"):
        issues.append({"rule": "needs_fix_without_reason", "detail": f"verify.reason={verify.get('reason')}"})

    rows = table_rows(text)
    results = fm.get("key_results") if isinstance(fm.get("key_results"), list) else []
    r_ids = [k for k in rows if k.startswith("R")]
    if len(results) != len(r_ids):
        issues.append({"rule": "key_results_count", "detail": f"key_results {len(results)}개, R행 {len(r_ids)}개"})
    for i, item in enumerate(results):
        pm, page = PAGE_END_RE.search(str(item)), rows.get(f"R{i + 1}")
        if pm and page is not None and int(pm.group(1)) != page:
            issues.append({"rule": "key_results_page", "detail": f"key_results[{i}] p.{pm.group(1)}, R{i + 1} p.{page}"})
    in_front = text.startswith("---\n")
    for lineno, line in enumerate(text.splitlines(), 1):
        if in_front:
            in_front = not (lineno > 1 and line == "---")
            continue
        if line.lstrip().startswith(("|", "<!--")):
            continue
        start = 0
        for fact in FACT_RE.finditer(line):
            ids = ROW_ID_RE.findall(line[start:fact.start()])
            start = fact.end()
            if not ids:
                issues.append({"rule": "fact_without_row", "line": lineno, "detail": line.strip()[:120]})
            elif all(rows.get(i) != int(fact.group(1)) for i in ids):
                issues.append({"rule": "fact_row_page_mismatch", "line": lineno,
                               "detail": f"p.{fact.group(1)}, 근거 " + ", ".join(f"{i}=p.{rows.get(i)}" for i in ids)})
    for c in parse_claims(text):
        n = len(re.sub(r"\s", "", c["quote"]))
        if re.search(r"[가-힣]", c["quote"]) and n > KOREAN_QUOTE_MAX:
            issues.append({"rule": "long_korean_quote", "line": c["line"], "detail": f"공백 제외 {n}자"})
    return issues


def lint_folder(folder, link_roots=LINK_ROOTS):
    results, skipped = [], []
    for path in sorted(Path(folder).glob("*.md")):
        fm, _ = read_note(path)
        if fm is not None and fm.get("type") != "source":
            skipped.append(path.name)
            continue
        results.append({"file": path.name, "issues": lint_note(path, link_roots)})
    return {"notes": len(results), "issues_total": sum(len(r["issues"]) for r in results),
            "skipped": skipped, "results": results}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    args = ap.parse_args()
    json.dump(lint_folder(args.folder), sys.stdout, ensure_ascii=False, indent=2)
