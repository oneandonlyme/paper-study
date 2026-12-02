"""해설 노트 점검(explain_check). 모델을 쓰지 않는 결정적 점검이다. paper_run.py explain이 Claude 출력마다 부르고,
저장된 해설 노트를 따로 점검할 때도 쓴다. 결과는 JSON(errors·stats)이다.

노트 형식(config/prompts/explain.md가 정한다. 웹 화면도 이 형식을 읽는다)
  본문은 "# <제목>"으로 시작하고 아래 9개 절을 이 순서로 한 번씩 가진다(## 제목은 글자 그대로. 다른 ## 절은 없다).
    ## 1. 기본정보 / ## 2. 연구 배경 / ## 3. 이론적 배경·용어 / ## 4. 방법 / ## 5. 결과 / ## 6. 핵심 발견 / ## 7. 한계
    / ## 8. 내 연구와의 연결 / ## 나의 메모
  7절 안에는 "### 저자가 인정한 한계"와 "### AI가 본 한계"가 있다. "나의 메모"는 마지막 절이며 사용자 작성란이다(AI는 비워 둔다).
  문장 태그(정규 형식, TAG_RE): [사실-p.N] | [해석] | [배경]
    N은 pages.txt의 "=== p.N ===" 번호 = PDF 파일의 물리 쪽 순서(논문에 인쇄된 쪽 번호가 아니다). 웹 화면의 쪽 이동 기준이다.
    한 문장이 여러 쪽에 걸친 사실이면 [사실-p.3][사실-p.4]처럼 사실 태그만 붙여 쓴다. 사실 태그와 [해석]·[배경]을 한 문장에 섞지 않는다.
    태그는 문장 끝 마침표 앞에 둔다("…이다 [사실-p.3]."). 마침표 뒤("…이다. [사실-p.3]")도 받는다.

점검 항목
  1 구조: 본문이 "# "로 시작(frontmatter 없음), 9개 절의 순서·개수, 다른 ## 절 없음, 7절의 두 하위 절, 1~8절과 7절 하위 절마다
    태그 단위 1개 이상, "나의 메모"는 마지막이고 비어 있다(빈 줄·HTML 주석만 허용. 제목·수식·가로줄도 내용으로 본다)
  2 태그: 내용 줄(올바른 Markdown 제목("#" 뒤 공백)·빈 줄·가로줄·표 첫 줄(머리행)·표 구분선·HTML 주석 구간·$$ 수식 블록(절 안에서
    닫혀야 한다)·스크립트 안내문 BANNER 밖)의 문장·항목마다 태그가 있다. 주석은 구간만 지우고 사이의 글은 점검한다.
    제목과 표 머리행에는 태그를 쓰지 않는다(쓰면 오류. 면제되는 줄에 사실 태그를 숨기지 못하게).
    목록 항목·문단 줄은 태그 묶음 앞의 글이 한 단위다. 한 단위 안에 또 다른 문장 끝이 있으면 태그 없는 문장으로 본다(inner_sentence_end:
    한글+종결부호(+닫는 따옴표) 뒤 공백과 글, 한글+종결부호 바로 뒤 글(띄어쓰기 없음), 영문 단어+종결부호 뒤 공백과 한글. 닫는 따옴표
    바로 뒤 조사("…다."라고)와 영문 약어(et al., e.g., Fig. 등)는 제외). 마지막 태그 뒤에는 문장부호만 올 수 있다. 표 데이터 행은 행 전체가 한 단위다
    허용 형식이 아닌 태그 모양([사실], [사실-p.3-4], [사실 p.3], [추정], [p.3], [쪽 3] 등)은 오류다
  3 쪽 범위: [사실-p.N]의 N이 1..쪽 수 안이다
  4 숫자: [사실] 단위의 숫자가 그 태그 쪽 텍스트에 글자 그대로 있다. 숫자 추출은 numbers_in(
    구조 숫자 제외: p.N, 행 ID R1·C3·L2, S0, RQ1, N차·N주차·N단계·N절·N장·N번째)을 쓰고, 여기서 더 뺀다: 목록 번호("1. "),
    "2.1절"·"3.2 장" 같은 절 번호, 표·그림·식 번호(FIG_REF_RE: 계층 번호 "Figure 9.8"·"표 2a"까지 통째로. 바로 뒤가 개·장·편 같은
    수량 단위면 수량이라 남긴다).
    쉼표는 양쪽에서 지운다(1,000 = 1000).
    점이 둘 이상인 수(버전 4.0.9.6, 날짜 2025.1.2, 주소 10.0.0.1)는 쪼개지 않고 통째로 대조한다(DOTTED_RE.
    numbers_in은 "4.0.9.6"을 "4.0"·"9.6"으로 쪼갠다)
    쪽 텍스트와의 대조는 has_number: 앞뒤가 숫자이거나 소수점+숫자가 아니면 일치("15." 문장 끝 마침표는 허용, "3"과 "3.5"는 불일치)
한계: 글자 일치만 본다. 조건 누락, 해석 오류, 숫자의 뜻(무엇의 90%인가)의 오류, [해석]·[배경] 문장의 내용, 논문 밖 배경지식의
  오류는 잡지 못한다. 원문이 영어 단어로 쓴 수(five)를 아라비아 숫자로 옮기면 불통과다(지시문이 원문 표기를 쓰게 한다).
  $…$ 수식 속 숫자도 점검한다(추출 텍스트에서 수식이 깨지면 불통과할 수 있다). HTML 주석 구간·$$ 수식 블록·제목·표 머리행의 글과
  숫자는 점검하지 않는다(제목·머리행에는 태그를 쓸 수 없어 사실 주장 위치가 아니다). 문장 경계 판정은 휴리스틱이다("…다." 라고처럼
  닫는 따옴표 뒤 띄어쓴 조사는 오탐, 영문 문장끼리 이어진 것은 미탐).

오류 분류(error_kind): 오류 문장 → 구성 | 태그 | 쪽 | 숫자 | 메모 | 기타. 실행기가 회차별 실패 사유를 기록할 때 쓴다.

실행: python scripts/explain_check.py <해설.md> [--pages pages.txt]
      (--pages 생략 시 frontmatter source_run의 records/runs/<run-id>/src/<citekey>/pages.txt)
종료 코드: 0 통과 / 1 불통과 / 2 사용 오류
"""
import argparse
import json
import re
import sys
from pathlib import Path

from check_quotes import load_pages
from common import CACHE, read_note

SECTIONS = ["1. 기본정보", "2. 연구 배경", "3. 이론적 배경·용어", "4. 방법", "5. 결과", "6. 핵심 발견", "7. 한계",
            "8. 내 연구와의 연결"]
MEMO = "나의 메모"
LIMIT_SUBS = ["저자가 인정한 한계", "AI가 본 한계"]
TAG_RE = re.compile(r"\[(?:사실-p\.(\d+)|해석|배경)\]")                  # 정규 형식(웹 화면도 이 식을 쓴다)
FACT_TAG_RE = re.compile(r"\[사실-p\.(\d+)\]")
TAG_LIKE_RE = re.compile(r"\[\s*(?:(?:사실|해석|배경|추정)[^\[\]]*|(?:p|pp|쪽)\.?\s*\d[^\[\]]*)\]")  # 태그처럼 보이는 대괄호
GROUP_GAP_RE = re.compile(r"[\s,]*")                                     # 한 묶음 안 태그 사이에 올 수 있는 글
LIST_RE = re.compile(r"^\s*(?:>\s*)*(?:[-*+]|\d+[.)])\s+")
QUOTE_RE = re.compile(r"^\s*(?:>\s*)+")
CLOSERS = "\"'’”」』)"
# 단위 안의 또 다른 문장 끝: ① 한글+종결부호(+닫는 따옴표·괄호) 뒤 공백과 글, ② 한글+종결부호 바로 뒤 한글·영문(띄어쓰기 없음),
# ③ 영문+종결부호(+닫는 따옴표) 뒤 공백과 한글(영문 문장 + 한국어 문장). 닫는 따옴표 바로 뒤 한글("…다."라고)은 인용 조사라 제외
SENT_END_RES = (re.compile(rf"[가-힣][.!?][{CLOSERS}]*(?=\s+[^\s{CLOSERS}.,;:!?…·])"),
                re.compile(r"[가-힣][.!?](?=[가-힣A-Za-z])"),
                re.compile(rf"(?<![A-Za-z])([A-Za-z]+)[.!?][{CLOSERS}]*(?=\s+[가-힣])"))
ABBREV = {"al", "etc", "e.g", "eg", "i.e", "ie", "vs", "fig", "figs", "eq", "eqs", "sec", "no", "cf", "approx", "resp"}
TRAIL_OK_RE = re.compile(r"^[\s.,;:!?)\]」』\"'’”…·]*$")
SECTION_NUM_RE = re.compile(r"\d+(?:\.\d+)+\s*(?:절|장)|§\s*\d+(?:\.\d+)*")
# 표·그림·식 번호(계층 번호 9.8, 2a 포함). 바로 뒤가 수량 단위(개·장·편 …)면 수량이므로 남긴다(possessive로 되돌아가지 않음)
FIG_REF_RE = re.compile(r"(?:표|그림|식|Table|Tab\.|Figure|Fig\.?|Eq\.?|Equation)\s*\d++(?:\.\d++)*+[A-Za-z]?+"
                        r"(?!\s*(?:개|장|편|건|회|명|종|가지|쪽|줄))", re.I)
DOTTED_RE = re.compile(r"(?<![\d.])\d+(?:\.\d+){2,}(?!\d)")           # 점이 둘 이상인 수(버전·날짜·주소): 통째로 대조
COMMENT_SPAN_RE = re.compile(r"<!--.*?-->")
HEADING_RE = re.compile(r"^(#{1,6})\s+(\S.*)$")                          # 올바른 ATX 제목("#" 뒤 공백)
HR_RE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")                          # 가로줄
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
BANNER = ("> [!info] 자동 해설(scripts/paper_run.py explain). 점검(explain_check)은 문장 태그·쪽 범위·[사실] 문장 숫자의 글자 일치만 "
          "본다. 조건 누락·해석 오류·논문 밖 배경지식([배경]은 출처를 대지 않은 일반 지식)의 오류는 잡지 못하므로 중요한 문장은 "
          "[사실-p.N]의 쪽을 열어 직접 확인한다. 독립 검증이 필요하면 paper_run read를 쓴다.")


STRUCT_NUM_RE = re.compile(r"p\.\d+|(?<![A-Za-z0-9])[RCL]\d+(?![0-9])|(?<![A-Za-z0-9])S\d(?![0-9])|RQ\d|\d+(?:차|주차|단계|절|장|번째)(?![가-힣])")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def numbers_in(text):
    """글의 숫자(구조 숫자 STRUCT_NUM_RE는 뺌, 쉼표는 지움)."""
    return NUM_RE.findall(STRUCT_NUM_RE.sub(" ", text).replace(",", ""))


def has_number(corpus, n):
    """n이 corpus에 독립된 수로 있는가. 앞: 숫자·"숫자." 아님, 뒤: 숫자·".숫자" 아님(문장 끝 마침표는 허용)."""
    return re.search(rf"(?<!\d)(?<!\d\.){re.escape(n)}(?!\.?\d)", corpus) is not None


def fact_numbers(text):
    """[사실] 단위 글 → 점검할 숫자 목록(태그·목록 번호·절 번호·표/그림 번호를 뺀 뒤, 점 둘 이상인 수는 통째로,
    나머지는 numbers_in)."""
    t = TAG_LIKE_RE.sub(" ", text)
    t = LIST_RE.sub(" ", t, count=1)
    t = SECTION_NUM_RE.sub(" ", t)
    t = FIG_REF_RE.sub(" ", t)
    return DOTTED_RE.findall(t) + numbers_in(DOTTED_RE.sub(" ", t))


ERROR_KINDS = (("메모", ("나의 메모",)),
               ("구성", ("절 구성", "본문이 '# <제목>'", "하위 절이 없다", "태그 붙은 문장이 없다", "닫히지 않은 $$",
                        "frontmatter")),
               ("쪽", ("범위(",)),
               ("숫자", ("숫자",)),
               ("태그", ("태그", "문장이 없다")))


def error_kind(message):
    """오류 문장 → 구성 | 태그 | 쪽 | 숫자 | 메모 | 기타(회차별 실패 사유 집계용)."""
    for kind, keys in ERROR_KINDS:
        if any(k in message for k in keys):
            return kind
    return "기타"


def inner_sentence_end(core):
    """단위 글 안에 또 다른 문장 끝이 있으면 그 끝 위치, 없으면 None(SENT_END_RES, 영문 약어 ABBREV는 제외)."""
    for rx in SENT_END_RES:
        for m in rx.finditer(core):
            if m.groups() and (len(m.group(1)) == 1 or m.group(1).lower() in ABBREV):   # 약어·머리글자(e.g., U.S.)
                continue
            return m.end()
    return None


def tag_groups(line):
    """줄 → [(시작, 끝, [태그 글자…])]. 태그 사이가 공백·쉼표뿐이면 한 묶음이다."""
    groups = []
    for m in TAG_LIKE_RE.finditer(line):
        if groups and GROUP_GAP_RE.fullmatch(line[groups[-1][1]:m.start()]):
            groups[-1] = (groups[-1][0], m.end(), groups[-1][2] + [m.group(0)])
        else:
            groups.append((m.start(), m.end(), [m.group(0)]))
    return groups


def group_kind(tags):
    """태그 묶음 → ("fact", [쪽…]) | ("해석"|"배경", []) | (None, 오류 문장)."""
    bad = [t for t in tags if not TAG_RE.fullmatch(t)]
    if bad:
        return None, f"허용 형식이 아닌 태그 {bad}(허용: [사실-p.N]·[해석]·[배경])"
    pages = [int(FACT_TAG_RE.fullmatch(t).group(1)) for t in tags if FACT_TAG_RE.fullmatch(t)]
    if pages and len(pages) == len(tags):
        return "fact", pages
    if len(tags) == 1:
        return tags[0][1:-1], []
    return None, f"한 문장에 태그를 섞거나 겹쳐 붙였다 {tags}(사실 태그끼리만 이어 붙일 수 있다)"


def units_of_line(line):
    """문단·목록 줄 → ([(글, 태그 묶음)], 오류 문장 목록)."""
    body = LIST_RE.sub("", line, count=1)
    body = QUOTE_RE.sub("", body, count=1)
    units, errors, prev = [], [], 0
    for start, end, tags in tag_groups(body):
        text = body[prev:start]
        core = re.sub(r"^[\s.,;:!?)\]」』\"'’”…·]+", "", text)
        if not re.search(r"[0-9A-Za-z가-힣$]", core):
            errors.append(f"태그 앞에 문장이 없다: {''.join(tags)}")
        else:
            cut = inner_sentence_end(core)
            if cut is not None:
                errors.append(f"태그 없는 문장: {core[:cut].strip()[:60]!r}")
            units.append((core.strip(), tags))
        prev = end
    tail = body[prev:]
    if not TRAIL_OK_RE.fullmatch(tail):
        errors.append(f"태그 없는 문장: {tail.strip()[:60]!r}")
    return units, errors


def split_sections(lines):
    """본문 줄 → [(## 제목 또는 None, [(줄 번호, 줄)…])]. 첫 ## 앞은 제목 None."""
    secs = [(None, [])]
    for i, line in enumerate(lines, 1):
        m = re.match(r"^##\s+(.*?)\s*$", line)
        if m and not line.startswith("###"):
            secs.append((m.group(1), []))
        else:
            secs[-1][1].append((i, line))
    return secs


def check_text(body, pages):
    """해설 본문(frontmatter 없는 Markdown) + {쪽: 텍스트} → {"errors": [...], "stats": {...}}.
    frontmatter가 붙은 노트를 주면 frontmatter를 떼고 점검한다(저장된 노트 재점검용)."""
    errors, stats = [], {"units": 0, "fact": 0, "해석": 0, "배경": 0, "fact_pages": [], "sections": {}}
    if body.startswith("---\n") and body.find("\n---", 3) > 0:
        body = body[body.find("\n---", 3) + 4:].lstrip("\n")
    n_pages = max(pages) if pages else 0
    lines = body.splitlines()
    first = next((l for l in lines if l.strip()), "")
    if not first.startswith("# "):
        errors.append("본문이 '# <제목>' 줄로 시작하지 않는다(frontmatter·설명 없이 제목부터 쓴다)")
    secs = split_sections(lines)
    titles = [t for t, _ in secs[1:]]
    expected = SECTIONS + [MEMO]
    if titles != expected:
        missing = [t for t in expected if t not in titles]
        extra = [t for t in titles if t not in expected]
        dup = sorted({t for t in titles if titles.count(t) > 1})
        errors.append("절 구성이 다르다: " + "; ".join(x for x in (
            f"없는 절 {missing}" if missing else "", f"허용되지 않는 ## 절 {extra}" if extra else "",
            f"중복 절 {dup}" if dup else "",
            "순서가 다르다" if not (missing or extra or dup) else "") if x) + f" (기대: {expected})")
    fact_pages = set()
    for title, body_lines in secs:
        sec_units, sub, sub_units, in_math = 0, None, {}, False
        for idx, (i, line) in enumerate(body_lines):
            raw = line.strip()
            s = COMMENT_SPAN_RE.sub("", raw).strip()           # 주석 구간만 지운다(주석 사이의 보이는 글은 남는다)
            if title == MEMO:                                  # 사용자 작성란: 빈 줄·주석만 허용(제목·수식도 내용이다)
                if s:
                    errors.append(f"{i}행: '나의 메모'는 사용자 작성란이라 비워 둔다(AI가 채우지 않는다)")
                continue
            if in_math:                                        # 여러 줄 $$ 수식 블록 안
                in_math = not raw.endswith("$$")
                continue
            if raw.startswith("$$"):                           # "$$ … $$" 한 줄이면 그 줄만, "$$"로 열면 닫을 때까지
                in_math = not (len(raw) > 4 and raw.endswith("$$"))
                continue
            if not s or s == BANNER or HR_RE.match(s):
                continue
            hm = HEADING_RE.match(s)
            if hm:                                             # 올바른 Markdown 제목만 면제. 제목에는 태그를 쓰지 않는다
                if TAG_LIKE_RE.search(s):
                    errors.append(f"{i}행: 제목에는 문장 태그를 쓰지 않는다: {s[:60]!r}")
                if len(hm.group(1)) == 3:
                    sub = hm.group(2).strip()
                    if title == SECTIONS[6]:
                        sub_units.setdefault(sub, 0)
                continue
            if s.startswith("|"):
                nxt = body_lines[idx + 1][1] if idx + 1 < len(body_lines) else ""
                prv = body_lines[idx - 1][1].strip() if idx > 0 else ""
                if TABLE_SEP_RE.match(s) or (TABLE_SEP_RE.match(nxt.strip()) and not prv.startswith("|")):
                    if TAG_LIKE_RE.search(s):                  # 면제되는 머리행에 태그를 숨기지 않는다
                        errors.append(f"{i}행: 표 머리행에는 태그를 쓰지 않는다: {s[:60]!r}")
                    continue                                   # 구분선, 표 첫 줄(머리행)만 면제
                groups = tag_groups(s)
                if not groups:
                    errors.append(f"{i}행: 표 행에 태그가 없다: {s[:60]!r}")
                    continue
                kinds = [group_kind(g[2]) for g in groups]
                bad = [k[1] for k in kinds if k[0] is None]
                kset = {k[0] for k in kinds}
                if bad:
                    errors.append(f"{i}행: {bad[0]}")
                    continue
                if len(kset) > 1:
                    errors.append(f"{i}행: 표 행 하나에 서로 다른 태그 {sorted(kset)}")
                    continue
                units = [(s, [t for g in groups for t in g[2]])]
            else:
                units, errs = units_of_line(s)
                errors += [f"{i}행: {e}" for e in errs]
            for text, tags in units:
                kind, info = group_kind(tags)
                if kind is None:
                    errors.append(f"{i}행: {info}")
                    continue
                sec_units += 1
                if sub:
                    sub_units[sub] = sub_units.get(sub, 0) + 1
                stats["units"] += 1
                stats[kind] += 1
                if kind != "fact":
                    continue
                out = [p for p in info if not 1 <= p <= n_pages]
                if out:
                    errors.append(f"{i}행: [사실-p.{out[0]}]의 쪽이 범위(1~{n_pages}) 밖이다")
                    continue
                fact_pages |= set(info)
                corpus = " ".join(pages[p] for p in info).replace(",", "")
                miss = [n for n in fact_numbers(text) if not has_number(corpus, n)]
                if miss:
                    errors.append(f"{i}행: [사실] 문장의 숫자 {miss}이(가) p.{','.join(map(str, info))} 텍스트에 글자 그대로 없다: "
                                  f"{text[:60]!r}")
        if in_math:
            errors.append(f"'{title or '머리말'}' 절에 닫히지 않은 $$ 수식 블록이 있다")
        if title is not None:
            stats["sections"][title] = sec_units
        if title in SECTIONS and sec_units == 0:
            errors.append(f"'{title}' 절에 태그 붙은 문장이 없다")
        if title == SECTIONS[6]:
            for name in LIMIT_SUBS:
                if name not in sub_units:
                    errors.append(f"'{title}' 절에 '### {name}' 하위 절이 없다")
                elif sub_units[name] == 0:
                    errors.append(f"'### {name}'에 태그 붙은 문장이 없다")
    stats["fact_pages"] = sorted(fact_pages)
    return {"errors": errors, "stats": stats}


def default_pages(note_path):
    fm, _ = read_note(note_path)
    fm = fm or {}
    run, ck = fm.get("source_run"), fm.get("citekey")
    if not run or not ck:
        raise SystemExit("--pages가 없고 frontmatter에 source_run·citekey도 없다")
    return CACHE / "runs" / str(run) / "src" / str(ck) / "pages.txt"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("note")
    ap.add_argument("--pages")
    args = ap.parse_args(argv)
    note = Path(args.note)
    if not note.is_file():
        print(f"노트 없음: {note}", file=sys.stderr)
        return 2
    pages_txt = Path(args.pages) if args.pages else default_pages(note)
    if not pages_txt.is_file():
        print(f"pages.txt 없음: {pages_txt}", file=sys.stderr)
        return 2
    res = check_text(note.read_text(encoding="utf-8"), load_pages(pages_txt))
    json.dump({"note": str(note), "pages": str(pages_txt), "pass": not res["errors"], **res}, sys.stdout,
              ensure_ascii=False, indent=2)
    print()
    return 0 if not res["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
