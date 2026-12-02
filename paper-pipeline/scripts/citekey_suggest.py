"""PDF 한 편 → citekey 제안. paper_run.py citekey <PDF|->가 부르고, 웹 화면(paper-workspace) 업로드가 그 명령을 쓴다.

규칙(resolve_meta.py와 같다): 첫 저자 성(소문자 ASCII, 한글 이름은 그대로) + 연도 + 제목 첫 핵심어(불용어 제외).
  조합은 resolve_meta.base_citekey를 그대로 부른다(성 = common.surname, 핵심어 = ascii_fold 뒤 resolve_meta.STOPWORDS 제외).
  저자를 못 찾으면 "anon", 연도를 못 찾으면 "nd"(resolve_meta와 같음). 겹침 접미사(a, b, …)는 여기서 붙이지 않는다
  (papers·registry·업로드와의 겹침은 부르는 쪽이 확인한다. paper-workspace app/citekeys.py).
정보원: PDF 메타데이터와 1쪽 텍스트만 읽는다. 외부 조회(Crossref·arXiv 등)는 하지 않는다(네트워크를 쓰는 함수를 부르지 않는다).
  제목: 메타데이터 title이 쓸 만하고(파일 이름·"Microsoft Word - …"·"untitled" 등이 아님) 1쪽 텍스트에 있으면 그것,
        아니면 1쪽 위쪽 절반에서 가장 큰 글자 크기의 가로 줄들(이어진 줄은 합침), 그것도 없으면 쓸 만한 메타데이터 title.
  저자: 메타데이터 author(쓸 만할 때, ";"·","·" and "로 나눈 첫 이름), 아니면 1쪽 제목 아래부터 Abstract 앞까지의 줄 가운데
        이름처럼 보이는 첫 줄(소속·주소·전자우편 줄 제외)의 첫 이름(각주 표시 ∗†‡§¶·숫자 제거).
  연도: 1쪽의 arXiv 번호(arXiv:YYMM.NNNNN → 20YY) → 학술지 머리말 "(2025) 30:123" → "Published (online) … 2025" → 저작권 표시
        (© 2007, Copyright 2007) → 월 이름+연도(July 2007. Received·Revised·Accepted·Submitted 뒤의 날짜는 뺀다)·학회/학술지 줄의
        연도·'23 같은 학회 약칭 → 1쪽에 가장 많이 나온 연도 → 메타데이터 creationDate의 연도 순. 연도 범위 1950 ~ 올해+1.
        arXiv 번호는 첫 제출 연도라 학회·학술지 발표 연도(등록부 기준)와 다를 수 있다(경고 없이 제안만 한다).
자원 제한: 입력 MAX_INPUT_BYTES(200MiB) 넘으면 거절. 이미지는 추출하지 않는다(dict 추출 flags에서
  TEXT_PRESERVE_IMAGES를 뺌, 1쪽 위 70%만). 줄 MAX_LINES개·글자 MAX_TEXT_CHARS자까지만 쓴다(넘으면 자르고 warnings에 적음).
  paper_run.py citekey는 시작할 때 apply_limits()로 CPU 시간(30초)을 걸고 주소 공간·데이터 제한은 시도만 한다(macOS는 거절).
  메모리 예산·동시 1건·앞선 요청 취소·벽시계 제한은 부르는 쪽(paper-workspace app/citekeys.py SuggestRunner)이 건다.
결과 JSON: citekey(기본 제안), author·year·title {value, source, evidence}, keyword, pages, warnings, rule.
  source: metadata | page1:<방식> | none. 사용자가 화면에서 고쳐 확정한다(제안은 추측이다).
"""
import datetime
import re
from collections import Counter

import pymupdf

from common import ascii_fold, surname
import paper_os
from resolve_meta import STOPWORDS, base_citekey

RULE = "첫 저자 성(소문자 ASCII, 한글 이름은 그대로) + 연도 + 제목 첫 핵심어(불용어 제외) — resolve_meta.base_citekey"
JUNK_TITLE_RE = re.compile(r"^(?:microsoft (?:word|powerpoint)|untitled|document\d*|paper|main|manuscript|article|"
                           r"slides?|presentation|title|template|draft)\b|\.(?:docx?|tex|dvi|pdf|ps|indd|rtf)\s*$", re.I)
JUNK_AUTHOR_RE = re.compile(r"^(?:user|admin(?:istrator)?|author|owner|unknown|anonymous|windows user|microsoft|ieee|acm|"
                            r"elsevier|springer|arxiv|editor|default)\b|@|https?:|\d", re.I)
AFFIL_RE = re.compile(r"universit|institut|college|school|department|dept\.|laborator|\blab\b|center|centre|research|"
                      r"inc\.|corp|gmbh|ltd|company|academy|faculty|hospital|technolog|대학|연구|학과|학부|센터|기관|회사|"
                      r"@|https?:|www\.|\.com|\.org|\.edu|\.ac\.|street|road|\bst\.|avenue|korea|usa|china|germany|"
                      r"canada|japan|france|italy|india|switzerland|united|republic|abstract|keywords?|received|accepted|"
                      r"studio|group|team|foundation|systems|solutions|google|microsoft|amazon|ibm|nvidia|samsung|"
                      r"openai|deepmind|anthropic|\bmeta\b",
                      re.I)
ABSTRACT_RE = re.compile(r"^\s*(?:abstract|summary|요\s*약|초\s*록|keywords?|index terms|(?:[1I][.\s]+)?introduction)\b",
                         re.I)
FOOTNOTE_RE = re.compile(r"[\d∗*†‡§¶⋆★✉#]+|\([^)]*\)|\[[^\]]*\]")
NAME_WORD_RE = re.compile(r"^(?:[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ'’\-]*\.?|[A-Z]\.(?:-?[A-Z]\.)*|van|von|der|de|del|da|di|la|le|"
                          r"du|dos|bin|al)$")
HANGUL_NAME_RE = re.compile(r"^[가-힣]{2,5}$")
MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
          "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
ARXIV_RE = re.compile(r"arxiv:\s*(\d{2})(\d{2})\.\d{4,5}", re.I)
JOURNAL_HEAD_RE = re.compile(r"\(((?:19|20)\d{2})\)\s*\d+\s*[:(]")                 # "… Technologies (2025) 30:12321"
PUBLISHED_RE = re.compile(rf"published(?:\s+online)?\s*:?\s*(?:\d{{1,2}}\s+)?(?:(?:{MONTHS})\.?\s+)?(?:\d{{1,2}},?\s+)?"
                          r"((?:19|20)\d{2})\b", re.I)
NOT_PUB_RE = re.compile(r"(?:received|revised|accepted|submitted)\s*:?[^/;\n]{0,25}$", re.I)   # 접수·수정·채택 날짜는 발표 연도가 아니다
COPYRIGHT_RE = re.compile(r"(?:©|\(c\)|copyright)\s*(?:by\s+)?(?:[A-Za-z.]+\s+){0,3}?((?:19|20)\d{2})", re.I)
MONTH_YEAR_RE = re.compile(rf"\b(?:{MONTHS})\.?\s+(?:\d{{1,2}}(?:\s*[-–]\s*\d{{1,2}})?,?\s+)?((?:19|20)\d{{2}})\b", re.I)
VENUE_YEAR_RE = re.compile(r"(?:proceedings|conference|symposium|workshop|journal|review|transactions|letters|"
                           r"학술대회|논문지|학회지)[^\n]{0,80}?\b((?:19|20)\d{2})\b", re.I)
VENUE_SHORT_RE = re.compile(r"\b[A-Z][A-Za-z&]{1,12}\s?['’](\d{2})\b")
YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
MAX_INPUT_BYTES = 200 * 1024 * 1024                          # paper-workspace 업로드 상한과 같다
MAX_LINES = 4000                                            # 1쪽 dict 줄 상한
MAX_TEXT_CHARS = 100_000                                    # 1쪽 글자 상한(연도 찾기)
DICT_FLAGS = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES   # 이미지 바이트를 뽑지 않는다
CPU_SECONDS = 30


class SuggestError(Exception):
    """PDF가 아니거나 열 수 없다."""


def _year_ok(y, this_year):
    return 1950 <= int(y) <= this_year + 1


def plausible_title(t):
    t = " ".join((t or "").split())
    return t if 4 <= len(t) <= 300 and len(re.findall(r"[^\W\d_]", t)) >= 4 and not JUNK_TITLE_RE.search(t) else ""


def _norm(s):
    return "".join(c for c in ascii_fold(s or "") if c.isalnum())


def apply_limits(cpu_seconds=CPU_SECONDS):
    """이 프로세스에 CPU 시간 제한을 건다(주소 공간·데이터 제한은 시도만). → {이름: "set"|"unsupported: …"}"""
    if paper_os.IS_WINDOWS:
        paper_os.limit_self(2 * 1024 ** 3, cpu_seconds)
        return {"cpu": "set", "memory": "set"}
    import resource
    out = {}
    for name, value in (("cpu", cpu_seconds), ("as", 2 * 1024 ** 3), ("data", 2 * 1024 ** 3)):
        res = {"cpu": resource.RLIMIT_CPU, "as": resource.RLIMIT_AS, "data": resource.RLIMIT_DATA}[name]
        try:
            resource.setrlimit(res, (value, value))
            out[name] = "set"
        except (ValueError, OSError) as e:
            out[name] = f"unsupported: {e}"
    return out


def page_lines(page, warnings=None):
    """1쪽 위 70% → 가로 줄 목록 [(y0, x0, 글자 크기, 글)] (위→아래, 왼→오른쪽). 이미지는 추출하지 않고, 블록 안팎을 합쳐 본 줄이
    MAX_LINES개를 넘으면 멈춘다. (dict는 PyMuPDF가 한 번에 만든 뒤 자르므로 네이티브 추출 메모리 자체의 상한은 아니다.)"""
    rows, seen, full = [], 0, False
    r = page.rect
    clip = pymupdf.Rect(r.x0, r.y0, r.x1, r.y0 + r.height * 0.7)
    for b in page.get_text("dict", flags=DICT_FLAGS, clip=clip).get("blocks", []):
        for line in b.get("lines", []):
            seen += 1                                       # 블록 안의 줄도 센다(한 블록에 줄이 아주 많아도 멈춤)
            if seen > MAX_LINES:
                full = True
                break
            d = line.get("dir") or (1, 0)
            text = " ".join("".join(s.get("text", "") for s in line.get("spans", [])).split())
            if not text or abs(d[0] - 1) > 0.01:
                continue
            size = max((s.get("size") or 0) for s in line.get("spans", []))
            rows.append((line["bbox"][1], line["bbox"][0], round(size, 1), text))
        if full:
            break
    if full and warnings is not None:
        warnings.append(f"1쪽 줄이 {MAX_LINES}개를 넘어 앞부분만 봤다")
    return sorted(rows, key=lambda r: (round(r[0]), r[1]))


def title_from_lines(rows, page_height):
    """위쪽 절반에서 가장 큰 글자 줄들(세로로 이어진 것만) → (제목, 마지막 제목 줄 번호)."""
    cands = [(i, r) for i, r in enumerate(rows) if r[0] < page_height * 0.5 and plausible_title(r[3])]
    if not cands:
        return "", -1
    top = max(r[2] for _, r in cands)
    if sum(r[2] >= top - 0.5 for _, r in cands) > 6:          # 큰 글자가 너무 많으면 제목이 아니다(본문 쪽)
        return "", -1
    first_i, first = next((i, r) for i, r in cands if r[2] >= top - 0.5)
    parts, last_i, last_y = [first[3]], first_i, first[0]
    for i in range(first_i + 1, len(rows)):
        y, _, size, text = rows[i]
        if size >= top - 0.5 and y - last_y <= top * 2.2:
            if abs(y - last_y) < 1 and parts:                     # 같은 줄이 둘로 잘린 경우
                parts[-1] += " " + text
            else:
                parts.append(text)
            last_i, last_y = i, y
        elif y - last_y > top * 2.2:
            break
    title = " ".join(parts)
    title = re.sub(r"(\w)- (\w)", r"\1\2", title)                # 줄 끝 하이픈 이음
    return plausible_title(title), last_i


def first_name_in(line):
    """저자 줄 → 첫 이름(이름처럼 보이지 않으면 "")."""
    chunk = re.split(r",|;|\band\b|&|·|∙|\s{2,}|\|", line.strip(" ·∙,;"))[0]
    chunk = " ".join(FOOTNOTE_RE.sub(" ", chunk).split())
    if AFFIL_RE.search(chunk):
        return ""
    if HANGUL_NAME_RE.match(chunk.replace(" ", "")):
        return chunk
    words = chunk.split()
    if 2 <= len(words) <= 5 and all(NAME_WORD_RE.match(w) for w in words) and NAME_WORD_RE.match(words[-1]) \
            and len(words[-1].rstrip(".")) > 1:
        return chunk
    return ""


def author_from_lines(rows, after):
    for _, _, _, text in rows[after + 1:after + 25]:
        if ABSTRACT_RE.match(text):
            break
        name = first_name_in(text)
        if name:
            return name, text
    return "", ""


def author_from_meta(raw):
    raw = " ".join((raw or "").split())
    if not raw or JUNK_AUTHOR_RE.search(raw):
        return ""
    first = re.split(r";|,(?=\s*[A-Z가-힣][^,]*\s)|\band\b|&", raw)[0].strip()
    first = " ".join(FOOTNOTE_RE.sub(" ", first).split())
    if "," in raw and not ";" in raw and len(raw.split(",")[0].split()) == 1:   # "성, 이름." 형식
        first = raw.split(";")[0]
    return first if re.search(r"[^\W\d_]{2}", first) else ""


def find_year(text, meta_date, this_year):
    """→ (연도 문자열 또는 None, 출처, 근거 글)."""
    m = ARXIV_RE.search(text)
    if m and _year_ok(2000 + int(m.group(1)), this_year) and 1 <= int(m.group(2)) <= 12:
        return str(2000 + int(m.group(1))), "page1:arxiv", m.group(0)
    for rx, how in ((JOURNAL_HEAD_RE, "page1:journal-header"), (PUBLISHED_RE, "page1:published"),
                    (COPYRIGHT_RE, "page1:copyright"), (MONTH_YEAR_RE, "page1:month-year"), (VENUE_YEAR_RE, "page1:venue")):
        for m in rx.finditer(text):
            if rx is MONTH_YEAR_RE and NOT_PUB_RE.search(text[max(0, m.start() - 40):m.start()]):
                continue
            if _year_ok(m.group(1), this_year):
                return m.group(1), how, " ".join(m.group(0).split())[:80]
    for m in VENUE_SHORT_RE.finditer(text):
        y = 2000 + int(m.group(1)) if int(m.group(1)) <= this_year % 100 + 1 else 1900 + int(m.group(1))
        if _year_ok(y, this_year):
            return str(y), "page1:venue-short", m.group(0)
    years = [y for y in YEAR_RE.findall(text) if _year_ok(y, this_year)]
    if years:
        y, n = Counter(years).most_common(1)[0]
        return y, "page1:most-common", f"{y} ({n}회)"
    m = re.match(r"D:((?:19|20)\d{2})", meta_date or "")
    if m and _year_ok(m.group(1), this_year):
        return m.group(1), "metadata:creationDate", meta_date
    return None, "none", ""


def suggest(data, today=None):
    """PDF 바이트 → 제안 dict(모듈 docstring)."""
    if not data or not bytes(data[:1024]).lstrip().startswith(b"%PDF-"):
        raise SuggestError("PDF 형식이 아니다(파일 머리 %PDF- 없음)")
    if len(data) > MAX_INPUT_BYTES:
        raise SuggestError(f"PDF가 너무 크다({len(data)} 바이트, 최대 {MAX_INPUT_BYTES})")
    this_year = (today or datetime.date.today()).year
    try:
        doc = pymupdf.open(stream=bytes(data), filetype="pdf")
    except Exception as e:                                     # PyMuPDF는 여러 예외 형식을 낸다
        raise SuggestError(f"PDF를 열 수 없다: {type(e).__name__}: {e}")
    with doc:
        if doc.page_count < 1:
            raise SuggestError("쪽이 없는 PDF다")
        meta = doc.metadata or {}
        page = doc[0]
        warnings = []
        rows = page_lines(page, warnings)
        text = page.get_text("text", flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_IMAGES)
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS]
            warnings.append(f"1쪽 글자가 {MAX_TEXT_CHARS}자를 넘어 앞부분만 봤다")
        height = page.rect.height
        pages = doc.page_count
    # 제목
    meta_title = plausible_title(meta.get("title"))
    line_title, last_i = title_from_lines(rows, height)
    if meta_title and _norm(meta_title)[:40] in _norm(text):
        title, t_src = meta_title, "metadata"
    elif line_title:
        title, t_src = line_title, "page1:largest-font"
    elif meta_title:
        title, t_src = meta_title, "metadata"
        warnings.append("제목을 1쪽에서 확인하지 못해 메타데이터 title을 썼다")
    else:
        title, t_src = "", "none"
        warnings.append("제목을 찾지 못했다(핵심어 없음)")
    if t_src == "metadata" and last_i < 0:
        key = _norm(title)[:20]
        last_i = next((i for i, r in enumerate(rows) if key and key in _norm(r[3])), -1)
    # 저자
    m_author = author_from_meta(meta.get("author"))
    if m_author:
        author, a_src, a_ev = m_author, "metadata", meta.get("author")
    else:
        author, a_ev = author_from_lines(rows, last_i)
        a_src = "page1:after-title" if author else "none"
        if not author:
            warnings.append("첫 저자를 찾지 못했다(anon)")
    # 연도
    year, y_src, y_ev = find_year(text, meta.get("creationDate"), this_year)
    if not year:
        warnings.append("연도를 찾지 못했다(nd)")
    elif y_src in ("page1:most-common", "metadata:creationDate"):
        warnings.append(f"연도 근거가 약하다({y_src}). 발표 연도인지 확인한다")
    ck = base_citekey({"authors": [author] if author else [], "year": year, "title": title})
    words = re.findall(r"[^\W_]+", ascii_fold(title))
    keyword = next((w for w in words if w not in STOPWORDS), None)
    if keyword and len(keyword) > 15:
        warnings.append(f"제목 핵심어가 길다({len(keyword)}자, 추출 텍스트에 띄어쓰기가 없을 수 있다). 짧게 고쳐 쓴다")
    return {"citekey": ck,
            "author": {"value": author or None, "surname": surname(author) or None, "source": a_src,
                       "evidence": (a_ev or "")[:120]},
            "year": {"value": year, "source": y_src, "evidence": y_ev},
            "title": {"value": title or None, "source": t_src},
            "keyword": keyword,
            "pages": pages, "warnings": warnings, "rule": RULE}
