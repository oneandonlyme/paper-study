"""번역 점검(translate_check). 모델을 쓰지 않는 결정적 점검이다. paper_run.py translate가
용어집 사전 단계(check_glossary_plan), 덩어리 응답마다(check_chunk), 저장 직전 전체에(check_document) 부르고, 저장된
<citekey>-ko.json을 따로 점검할 때도 쓴다.

오류(하나라도 있으면 불통과 → 그 덩어리는 오류 목록을 붙여 1회 다시. 그래도 남으면 실행 실패, 최종 파일 없음)
  누락   번역할 문단(text·heading·caption)마다 비어 있지 않은 번역이 하나씩 있다. 모르는 ID·중복 ID가 없다. 원문에 소문자 영어
         낱말(URL·이메일·{식별자}·큰따옴표 인용 문자열 제외)이 4개 이상이면 번역에 한글이 있다(이름·소속·주소만 있는 줄은 영문
         그대로일 수 있다). "[원문 p.N 참조]"는 실행기만 쓴다(그림·수식 문단). 번역 문단에 쓰면 오류
  숫자   원문 문단의 숫자(소수·천 단위 쉼표 제거 뒤)가 번역에 글자 그대로 독립된 수로 있다. 부호가 붙은 수(-5, +3.2, −1: 앞이
         글자·숫자·닫는 괄호가 아닌 곳의 -·−·+)는 부호까지 같아야 한다(-5 → 5, (-.5) → (.5)는 불통과). 앞 0이 없는 소수(.5)는
         .5 또는 0.5로 있으면 된다(-.5는 -.5·-0.5). 서수(1st·2nd)는 뽑지 않는다.
         번역에만 있는 숫자는 경고(July 2007 → 2007년 7월처럼 정상일 수 있다)
  식별자 영문에 숫자가 붙은 낱말(GPT3·GPT-3·B2·T5·sample-model-002·Q15·x2)은 글자 그대로 번역에 있다(GPT3 → GPT4, B2 → B9는
         불통과). 하이픈 뒤에 숫자 없는 낱말이 이어지면(GPT-3-powered) 마지막 숫자 조각까지(GPT-3)만 본다. 소문자 낱말 끝에 숫자
         한 자리가 붙은 것(phenomenon2, 각주 번호)은 그 숫자만 숫자 점검에 넣는다
  인용   대괄호 인용 표기([12]·[3, 5]·[1–4])가 번역에 같은 모양(공백 무시)으로 있다. 저자-연도 인용(Kim et al.·Kim and Lee
         (2020)·(Kim, 2020)·Fakeworth and Mockley [9])의 성(라틴 글자)이 번역에 있다
  수식   수식·변수·코드 조각을 그대로 옮겼다: 수식 기호(= < > ≤ ≥ ± × ∑ ∈ → 등)·그리스 문자·_ ^ { } \\ 가 든 낱말과 URL은
         공백을 무시하고 번역에 그대로 있다. 띄어 쓴 연산식(피연산자 = 한 글자 변수·x_i·숫자·f(x), 연산자 = + - − × ÷ * / = < > ≤
         ≥ ≠ ≈ ± · ∈ → ≡)은 식 전체가 공백을 무시하고 글자 그대로 있다(x + y = z → x - y = z는 불통과). 띄우지 않은 식(x+y·a*b·
         x/y·2x+1·x_i+1·t-1·(-.5)를 뺀 n/2 같은 것: 피연산자 = 한 글자 변수(아래첨자 숫자·_x 허용)·숫자·.5, 연산자 = + * / × ÷ ·,
         - 는 한쪽이 한 글자 변수일 때만)도 같다(x+y → x/y는 불통과). w/o·I/O·A/B·n/a·s/he·y/n은 식으로 보지 않는다. 원문의 한 글자 변수(영문
         한 글자. a·A·I, 하이픈·아포스트로피·마침표에 붙은 글자, e.g.·U.S. 같은 약어는 제외)가 번역에도 한 글자로 있다
  형식   번역이 원문보다 지나치게 길지 않다(TRANSLATE_LIMITS ko_ratio: 원문 글자의 4배와 200자 중 큰 값 이하. 출력 부풀리기 차단)
  용어집 (아래 "용어 규칙") 처음 등장 문단의 "한국어(영문)" 모양, 다른 모든 등장 문단의 같은 번역어, 항목 형식·충돌·개수 상한,
         새 용어가 앞 덩어리에 이미 나온 경우, 저장된 first가 실제 처음 등장과 다름
  쪽     (check_document) 쪽마다 문단 재구성 글자가 pages.txt 글자와 맞는다: 리거처를 같은 규칙으로 풀고 글자·숫자만 세어
         pages.txt에 있는데 문단에 없는 글자가 그 쪽의 1%를 넘으면 오류. 1..쪽 수의 모든 쪽이 문단 또는 빈 쪽 목록에 있다.
         pages.txt가 없으면 쪽 점검을 하지 못한 것이므로 불통과("불완전")로 본다(CLI 단독 점검 포함)

용어 규칙
  용어집은 덩어리 번역 전에 문서 전체를 보고 정한다(paper_run의 glossary 단계, check_glossary_plan). 용어마다 first = 그 영문(또는
  aliases)이 처음 나오는 번역 대상 문단 ID를 이 모듈이 원문에서 계산한다(모델이 적은 first는 쓰지 않는다).
  등장 찾기(term_occurrences): 낱말 경계·대소문자 무시, 공백·하이픈·따옴표 자유, 마지막 낱말의 활용형(-s·-es·-d·-ed·-ing,
  y → ies, e → ing·ed)을 같은 용어로 본다. URL·이메일 안, 큰따옴표로 인용한 문자열(프롬프트 예시 등 원문 그대로 둘 것) 안의 등장은
  세지 않는다(제외 수를 따로 기록). 더 긴 용어의 등장 안에 든 짧은 용어(large language model 안의 language model)는 긴 쪽만 센다.
  서로 일부만 겹치는 두 용어(AI x-risk와 X-Risk Analysis)는 사전 단계에서 짧은 쪽을 빼고 경고한다(별칭은 aliases로 한 항목에).
  first 문단의 번역에는 "한국어(영문" 모양(영문 = en 또는 aliases, 공백·따옴표 무시, 대소문자·복수 무시)이 있어야 하고, 그 밖의 모든
  등장 문단(first 앞이 생길 수 없게 계산한다)의 번역에는 그 한국어가 공백을 무시하고 있어야 한다. 덩어리에서 새로 넣는 용어는 그
  덩어리보다 앞에 나온 적이 없어야 한다(앞에 나왔으면 넣지 말고 그 문단과 같은 번역어를 쓰라는 오류).
경고(통과 여부와 무관, 결과에 기록): 번역에만 있는 숫자, 사전 단계에서 뺀 용어(원문에 없음·일부 겹침)
한계: 글자 대조만 한다. 뜻이 맞는지, 조건·양태(may·should)가 남았는지, 해석·요약이 덧붙었는지, 숫자의 역할·순서(35와 4가 바뀜)는
  보지 못한다. 한국어 조사·띄어쓰기 변형 때문에 용어 일관성은 공백 제거 뒤 포함 여부로만 본다. 인용 문자열을 원문 그대로 두었는지는
  검사하지 않는다(지시문으로만).

실행: python scripts/translate_check.py <citekey>-ko.json [--pages pages.txt]
      (--pages 생략 시 JSON의 run_id로 records/runs/<run-id>/src/<citekey>/pages.txt. 못 찾으면 불완전 → 불통과)
종료 코드: 0 통과 / 1 불통과(불완전 포함) / 2 사용 오류
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from translate_segment import LIGATURES, PLACEHOLDER_KINDS, TRANSLATE_KINDS

PLACEHOLDER = "[원문 p.{page} 참조]"
PLACEHOLDER_RE = re.compile(r"\[원문 p\.\d+ 참조\]")
HANGUL_RE = re.compile(r"[가-힣]")
# URL·이메일·{식별자}·큰따옴표로 인용한 문자열(프롬프트 예시 등, 지시문이 원문 그대로 두게 한다)은 문장 낱말로 세지 않는다
NOT_PROSE_RE = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+|\{[^{}\s]*\}|\"[^\"]*\"|“[^”]*”")
PROSE_WORD_RE = re.compile(r"(?<![A-Za-z])[a-z]{2,}(?![A-Za-z])")   # 소문자 낱말(문장). 고유명사(소속·이름)만 있는 줄은 영문 그대로일 수 있다
NUM_RE = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)*(?!\d)")
SIGNED_RE = re.compile(r"(?:^|(?<=[\s(\[=:,;/]))([-−‒+])(\d+(?:\.\d+)*|\.\d+)(?![\d])")
BARE_DECIMAL_RE = re.compile(r"(?<![\w.])\.\d+(?![\w.])")                        # 앞 0이 없는 소수(.5)
ORDINAL_RE = re.compile(r"(?<![A-Za-z\d.])\d+(?:st|nd|rd|th)\b", re.I)
THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
IDENT_RE = re.compile(r"(?<![A-Za-z0-9_\-])[A-Za-z][A-Za-z0-9_\-]*\d[A-Za-z0-9_\-]*")
FOOTNOTE_WORD_RE = re.compile(r"^([a-z]{3,})(\d)$")
BRACKET_CITE_RE = re.compile(r"\[\s*\d+(?:\s*[,–—-]\s*\d+)*\s*\]")
NAME = r"[A-Z][A-Za-z’'\-]+"
AUTHOR_RES = (re.compile(rf"({NAME})(?:\s+(?:and|&)\s+({NAME}))?\s+et\s+al\."),
              re.compile(rf"({NAME})\s+(?:and|&)\s+({NAME})\s*(?:\[\d|\(\d{{4}})"),
              re.compile(rf"\(({NAME})(?:\s+(?:and|&)\s+({NAME}))?(?:\s+et\s+al\.)?,?\s+\d{{4}}[a-z]?[),;]"),
              re.compile(rf"({NAME})\s+\(\d{{4}}[a-z]?\)"))
NOT_NAMES = {"The", "This", "These", "That", "Those", "In", "On", "For", "And", "But", "We", "Our", "As", "See", "Table",
             "Figure", "Section", "Appendix", "Fig", "Eq"}
MATH_SYMS = "=<>≤≥≠≈±×÷∑∏∫∈∉⊂⊆∪∩→←↔⇒∀∃¬∧∨∞√∂∇_^{}\\"
VERBATIM_RE = re.compile(rf"\S*[{re.escape(MATH_SYMS)}Ͱ-Ͽ]\S*")
EXPR_OPS = {"+", "-", "−", "×", "÷", "*", "/", "=", "<", ">", "≤", "≥", "≠", "≈", "±", "·", "∈", "→", "≡"}
C_OPERAND = r"(?:[A-Za-zα-ωΑ-Ω](?:_[A-Za-z0-9]{1,3}|\d{1,2})?|\d+(?:\.\d+)?[A-Za-z]?|\.\d+)"
COMPACT_EXPR_RE = re.compile(rf"(?<![\w.\-−+*/×÷·]){C_OPERAND}(?:[-−+*/×÷·]{C_OPERAND})+(?![\w]|\.\d)")
COMPACT_STOP = {"w/o", "i/o", "a/b", "n/a", "s/he", "y/n", "and/or"}
OPERAND_RE = re.compile(r"^(?:[A-Za-zα-ωΑ-Ω](?:_?[A-Za-z0-9]{1,3}|\^\d)?|\d+(?:\.\d+)?%?|[A-Za-zα-ω]?\([A-Za-z0-9_,]{1,8}\))$")
URL_RE = re.compile(r"(?:https?://|www\.)\S+|\S+@\S+\.\w+")
QUOTE_RE = re.compile(r"\"[^\"\n]{1,400}\"|“[^”\n]{1,400}”")
EDGE_PUNCT = ".,;:()[]\"'“”‘’!?"
ABBREV_RE = re.compile(r"\b(?:[A-Za-z]\.){2,}|\b(?:et al|vs|cf|etc|Fig|Figs|Eq|Eqs|No|Sec|resp|approx|i\.e|e\.g)\.", re.I)
LAT = "A-Za-zÀ-ÖØ-öø-ÿĀ-ſ"                                                # 라틴 글자(악센트 포함). 한글은 경계로 본다
LETTER_RE = re.compile(rf"(?<![{LAT}’'\-.\\])[A-Za-z](?![{LAT}’'\-.])")
ERROR_KINDS = ("누락", "숫자", "식별자", "인용", "수식", "용어집", "쪽", "형식")
MINUS = str.maketrans({"−": "-", "‒": "-"})
DEFAULT_LIMITS = {"ko_ratio": 4, "ko_min": 200, "max_new_terms": 20, "max_terms": 150}


def nospace(s):
    return re.sub(r"\s+", "", s or "")


def numbers(text):
    t = THOUSANDS_RE.sub("", ORDINAL_RE.sub(" ", text))
    return NUM_RE.findall(t) + [m.group(2) for w in IDENT_RE.findall(t) for m in [FOOTNOTE_WORD_RE.match(w)] if m]


def bare_decimals(text):
    """앞 0이 없는 소수(.5, 부호 없이) → [".5"]."""
    return list(dict.fromkeys(BARE_DECIMAL_RE.findall(THOUSANDS_RE.sub("", URL_RE.sub(" ", text)))))


def has_bare_decimal(corpus, d):
    """.5는 .5 또는 0.5로 있으면 된다."""
    return re.search(rf"(?<![\d.])0?{re.escape(d)}(?!\d)", corpus) is not None


def signed_numbers(text):
    """부호가 붙은 수(앞이 글자·숫자·닫는 괄호가 아닌 곳의 -·−·+) → ["-5", "+3.2"](마이너스 기호는 -로 맞춘다)."""
    t = THOUSANDS_RE.sub("", text)
    return list(dict.fromkeys(m.group(1).translate(MINUS) + m.group(2) for m in SIGNED_RE.finditer(t)))


def has_number(corpus, n):
    """n이 corpus에 독립된 수로 있는가(앞뒤가 숫자·소수점+숫자가 아니면 일치. explain_check.has_number와 같은 경계)."""
    return re.search(rf"(?<!\d)(?<!\d\.){re.escape(n)}(?!\.?\d)", corpus) is not None


def has_signed(corpus, s):
    """-5는 -5로, -.5는 -.5 또는 -0.5로 있으면 된다(마이너스 기호 종류는 무시)."""
    alts = [s] + ([s[0] + "0" + s[1:]] if s[1:2] == "." else [])
    return any(re.search(rf"(?<![\d.]){re.escape(a)}(?!\.?\d)", corpus.translate(MINUS)) for a in alts)


def identifiers(text):
    """영문+숫자 식별자(GPT3·B2·sample-model-002) → 대조할 글자(뒤에 숫자 없는 하이픈 조각은 떼고, 각주가 붙은 낱말은 뺀다)."""
    out = []
    for w in IDENT_RE.findall(URL_RE.sub(" ", text)):
        w = w.rstrip("-_")
        if FOOTNOTE_WORD_RE.match(w):
            continue
        parts = w.split("-")
        last = max(i for i, p in enumerate(parts) if any(c.isdigit() for c in p))
        out.append("-".join(parts[:last + 1]))
    return list(dict.fromkeys(out))


def has_ident(corpus, ident):
    return re.search(rf"(?<![A-Za-z0-9_]){re.escape(ident)}(?![A-Za-z0-9_])", corpus) is not None


def authors(text):
    out = []
    for rx in AUTHOR_RES:
        for m in rx.finditer(text):
            out += [g for g in m.groups() if g and g not in NOT_NAMES]
    return list(dict.fromkeys(out))


def verbatim_tokens(text):
    toks = [u.rstrip(EDGE_PUNCT) for u in URL_RE.findall(text)]
    rest = URL_RE.sub(" ", text)
    for m in VERBATIM_RE.finditer(rest):
        t = m.group(0).strip(EDGE_PUNCT)
        if t and any(c in MATH_SYMS or "Ͱ" <= c <= "Ͽ" for c in t):
            toks.append(t)
    return list(dict.fromkeys(toks))


def _operand(tok):
    t = tok.rstrip(".,;:")
    if t.count("(") < t.count(")"):
        t = t.rstrip(")")
    if t.count("(") > t.count(")"):
        t = t.lstrip("(")
    return t if OPERAND_RE.match(t) else None


def expressions(text):
    """띄어 쓴 연산식(x + y = z, 72.4 ± 1.3, f(x) ≤ 3) → ["x + y = z", …](연산자 앞뒤가 피연산자일 때만)."""
    toks = URL_RE.sub(" ", text).split()
    out, i = [], 0
    while i < len(toks):
        a = _operand(toks[i])
        if a is None:
            i += 1
            continue
        expr, j = [a], i
        while j + 2 < len(toks) and toks[j + 1] in EXPR_OPS and _operand(toks[j + 2]) is not None:
            expr += [toks[j + 1], _operand(toks[j + 2])]
            j += 2
        if len(expr) >= 3:
            out.append(" ".join(expr))
            i = j + 1
        else:
            i += 1
    return list(dict.fromkeys(out))


def _compact_ok(expr):
    """띄우지 않은 식 후보 → 식으로 볼 것인가. - 는 한쪽이 한 글자 변수일 때만(2020-2022·B3-B5·Q1-Q3 같은 범위·식별자는 아님)."""
    if expr.lower() in COMPACT_STOP:
        return False
    parts = re.split(r"([-−+*/×÷·])", expr)
    for i in range(1, len(parts), 2):
        if parts[i] in "-−" and not (re.fullmatch(r"[A-Za-zα-ω]", parts[i - 1]) or re.fullmatch(r"[A-Za-zα-ω]", parts[i + 1])):
            return False
    return True


def compact_expressions(text):
    """띄우지 않은 연산식(x+y, a*b, x/y, 2x+1, x_i+1, t-1) → ["x+y", …]. URL·식별자 범위는 뺀다."""
    t = URL_RE.sub(" ", text)
    return list(dict.fromkeys(m.group(0) for m in COMPACT_EXPR_RE.finditer(t) if _compact_ok(m.group(0))))


def letters(text):
    t = ABBREV_RE.sub(" ", URL_RE.sub(" ", text))
    return {c for c in LETTER_RE.findall(t) if c not in "aAI"}


def error_kind(message):
    m = re.search(r"\[(" + "|".join(ERROR_KINDS) + r")\]", message)
    return m.group(1) if m else "형식"


def check_paragraph(p, ko, limits=None):
    """번역할 문단 1개 → 오류 문장 목록(각 문장 "<ID> [종류] …")."""
    lim = DEFAULT_LIMITS | (limits or {})
    pid, src = p["id"], p["text"]
    errs = []
    if not isinstance(ko, str) or not ko.strip():
        return [f"{pid} [누락] 번역이 비어 있다"]
    if len(ko) > max(lim["ko_min"], lim["ko_ratio"] * len(src)):
        return [f"{pid} [형식] 번역({len(ko)}자)이 원문({len(src)}자)보다 지나치게 길다(원문의 {lim['ko_ratio']}배·"
                f"{lim['ko_min']}자 중 큰 값 이하). 번역만 낸다"]
    if PLACEHOLDER_RE.search(ko):
        errs.append(f"{pid} [누락] '[원문 p.N 참조]'는 그림·수식 문단에만 실행기가 붙인다. 이 문단은 번역한다(깨진 수식 조각은 그대로 옮긴다)")
    if len(PROSE_WORD_RE.findall(NOT_PROSE_RE.sub(" ", src))) >= 4 and not HANGUL_RE.search(ko):
        errs.append(f"{pid} [누락] 한국어 번역이 아니다(한글 없음)")
    ko_n = THOUSANDS_RE.sub("", ko)
    miss = [n for n in dict.fromkeys(numbers(src)) if not has_number(ko_n, n)]
    if miss:
        errs.append(f"{pid} [숫자] 원문 숫자 {miss}이(가) 번역에 글자 그대로 없다")
    bare = [d for d in bare_decimals(src) if not has_bare_decimal(ko_n, d)]
    if bare:
        errs.append(f"{pid} [숫자] 원문 소수 {bare}이(가) 번역에 없다(.5는 .5 또는 0.5로 쓴다)")
    sign = [s for s in signed_numbers(src) if not has_signed(ko_n, s)]
    if sign:
        errs.append(f"{pid} [숫자] 부호가 붙은 수 {sign}을(를) 부호까지 그대로 쓴다")
    idents = [w for w in identifiers(src) if not has_ident(ko, w)]
    if idents:
        errs.append(f"{pid} [식별자] 영문·숫자 식별자 {idents[:8]}을(를) 글자 그대로 쓴다")
    ko_ns = nospace(ko)
    cites = [c for c in dict.fromkeys(BRACKET_CITE_RE.findall(src)) if nospace(c) not in ko_ns]
    if cites:
        errs.append(f"{pid} [인용] 인용 표기 {cites}이(가) 번역에 없다")
    names = [a for a in authors(src) if a not in ko]
    if names:
        errs.append(f"{pid} [인용] 인용 저자 이름 {names}을(를) 번역에서 라틴 글자 그대로 둔다")
    vtoks = verbatim_tokens(src)
    toks = [t for t in vtoks if nospace(t) not in ko_ns]
    if toks:
        errs.append(f"{pid} [수식] 수식·변수·코드·URL {toks[:8]}을(를) 번역에 그대로 옮긴다")
    ko_m = ko_ns.translate(MINUS)
    compact = [e for e in compact_expressions(src) if not any(nospace(e) in nospace(t) for t in vtoks)]  # 수식 낱말과 겹치면 한 번만
    exprs = [e for e in expressions(src) + compact if nospace(e).translate(MINUS) not in ko_m]
    if exprs:
        errs.append(f"{pid} [수식] 연산식 {exprs[:6]}을(를) 연산자·피연산자까지 그대로 옮긴다")
    lt = sorted(letters(src) - letters(ko))
    if lt:
        errs.append(f"{pid} [수식] 한 글자 변수 {lt}이(가) 번역에 없다(변수는 그대로 쓴다)")
    return errs


# ── 용어 ──

SEP = r"[\s\-‘’'\"“”]+"


def _last_word(word):
    w = re.escape(word)
    alts = [w + r"(?:s|es|d|ed|ing)?"]
    lw = word.lower()
    if len(lw) > 2 and lw.endswith("y"):
        alts.append(re.escape(word[:-1]) + "ies")
    if len(lw) > 2 and lw.endswith("e"):
        alts.append(re.escape(word[:-1]) + "(?:ing|ed)")
    return "(?:" + "|".join(alts) + ")"


def term_re(en):
    """영문 용어 → 원문에서 찾는 정규식(낱말 경계, 대소문자 무시, 공백·하이픈·따옴표 자유, 마지막 낱말 활용형)."""
    words = [w for w in re.split(SEP, (en or "").strip()) if w]
    if not words:
        return None
    body = SEP.join([re.escape(w) for w in words[:-1]] + [_last_word(words[-1])])
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", re.I)


def _en_key(en):
    return re.sub(r"[\s\-‘’'\"“”]+", " ", en.strip().lower())


def term_names(term):
    return [term["en"]] + [a for a in (term.get("aliases") or []) if isinstance(a, str) and a.strip()]


def _find(text, terms):
    """문단 원문에서 용어 등장 → (받아들인 [(시작, 끝, 키)], 제외 Counter{(키, url|quote|masked)}, 일부 겹침 {(짧은 키, 긴 키)})."""
    excl = [(m.start(), m.end(), "url") for m in URL_RE.finditer(text)] + \
           [(m.start(), m.end(), "quote") for m in QUOTE_RE.finditer(text)]
    cands = []
    for t in terms:
        key = _en_key(t["en"])
        for name in term_names(t):
            rx = term_re(name)
            if rx:
                cands += [(m.start(), m.end(), key) for m in rx.finditer(text)]
    cands.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
    taken, excluded, crossing = [], Counter(), set()
    for s0, e0, key in cands:
        kind = next((k for a, b, k in excl if s0 < b and a < e0), None)
        if kind:
            excluded[(key, kind)] += 1
            continue
        over = [(a, b, k) for a, b, k in taken if s0 < b and a < e0]
        if any(k == key for _, _, k in over):
            continue                                            # 같은 용어의 다른 이름이 같은 곳에 걸림
        if over:
            excluded[(key, "masked")] += 1
            for a, b, k in over:
                if not (a <= s0 and e0 <= b):
                    crossing.add((key, k))
            continue
        taken.append((s0, e0, key))
    return taken, excluded, crossing


def term_occurrences(glossary, paragraphs):
    """용어마다 등장 문단(문서 순서) → {키: {"pids": [...], "excluded": {"url", "quote", "masked"}}}, 일부 겹침 집합."""
    occ = {_en_key(t["en"]): {"pids": [], "excluded": Counter()} for t in glossary}
    crossing = set()
    for p in paragraphs:
        taken, excluded, cross = _find(p["text"], glossary)
        crossing |= cross
        for key in dict.fromkeys(k for _, _, k in taken):
            occ[key]["pids"].append(p["id"])
        for (key, kind), n in excluded.items():
            occ[key]["excluded"][kind] += n
    return occ, crossing


def first_form_ok(ko_text, term):
    """번역 안에 "한국어(영문" 모양이 있는가(영문 = en 또는 aliases, 공백·따옴표 무시, 대소문자·복수 무시)."""
    t = re.sub(r"[‘’'\"“”]", "", nospace(ko_text).lower())
    k = re.sub(r"[‘’'\"“”]", "", nospace(term["ko"]).lower())
    forms = set()
    for name in term_names(term):
        e = re.sub(r"[^a-z0-9]", "", name.lower())
        forms |= {e, e.rstrip("s"), e + "s", e + "es"}
    for m in re.finditer(r"\(([^)]*)", t):
        inside = re.sub(r"[^a-z0-9]", "", m.group(1))
        if t[:m.start()].endswith(k) and any(inside.startswith(f) for f in forms if f):
            return True
    return False


def _uses_ko(ko_text, term):
    return re.sub(r"[‘’'\"“”]", "", nospace(term["ko"])) in re.sub(r"[‘’'\"“”]", "", nospace(ko_text))


def term_errors(glossary, paras, ko_by_id, occ):
    """paras(번역한 문단) 안의 용어 등장 → 오류: first 문단은 "한국어(영문)", 그 밖은 같은 한국어."""
    errs = []
    ids = {p["id"] for p in paras}
    for t in glossary:
        for pid in occ.get(_en_key(t["en"]), {}).get("pids", []):
            if pid not in ids or pid not in ko_by_id:
                continue
            if pid == t.get("first"):
                if not first_form_ok(ko_by_id[pid], t):
                    errs.append(f"{pid} [용어집] '{t['en']}'이(가) 처음 나오는 문단이다. '{t['ko']}({t['en']})' 모양으로 쓴다")
            elif not _uses_ko(ko_by_id[pid], t):
                errs.append(f"{pid} [용어집] '{t['en']}'은(는) 용어집대로 '{t['ko']}'(으)로 쓴다(다른 번역어·영문만 금지)")
    return errs


def _entry(e):
    """용어집 항목 형식 확인 → (정규화한 항목, 오류 문장)."""
    if not (isinstance(e, dict) and isinstance(e.get("en"), str) and isinstance(e.get("ko"), str)):
        return None, f"[용어집] 항목 형식이 다르다(en·ko 문자열): {str(e)[:80]}"
    en, ko = e["en"].strip(), e["ko"].strip()
    aliases = e.get("aliases") or []
    if not isinstance(aliases, list) or len(aliases) > 5 or not all(isinstance(a, str) and 0 < len(a) <= 80 for a in aliases):
        return None, f"[용어집] '{en[:40]}'의 aliases는 영문 문자열 5개 이하 목록이다"
    if not re.search(r"[A-Za-z]", en) or len(en) > 80 or not HANGUL_RE.search(ko) or len(ko) > 60:
        return None, f"[용어집] 항목 형식: en은 영문(80자 이하), ko는 한글 포함(60자 이하): {en[:40]!r} → {ko[:40]!r}"
    return {"en": en, "ko": ko, "aliases": [a.strip() for a in aliases]}, None


def check_glossary_plan(data, paragraphs, max_terms=80):
    """용어집 사전 단계 응답 → {"errors", "warnings", "glossary": [{en, ko, aliases, first}]}.
    오류(1회 다시): 형식·개수 상한·영문 중복. 경고(빼고 계속): 원문에 등장이 없음, 다른 용어와 일부만 겹침(짧은 쪽을 뺀다)."""
    errors, warnings = [], []
    if not isinstance(data, dict) or not isinstance(data.get("glossary"), list):
        return {"errors": ["[형식] 응답은 {\"glossary\": [{\"en\", \"ko\", \"aliases\"}…]} JSON 객체다"], "warnings": [],
                "glossary": []}
    if len(data["glossary"]) > max_terms:
        errors.append(f"[용어집] 항목이 {len(data['glossary'])}개다(최대 {max_terms}개, 꼭 필요한 전문 용어만)")
    terms, seen = [], {}
    for e in data["glossary"][:max_terms]:
        t, err = _entry(e)
        if err:
            errors.append(err)
            continue
        key = _en_key(t["en"])
        if key in seen:
            errors.append(f"[용어집] '{t['en']}'이(가) 두 번 있다(한 항목으로, 다른 표기는 aliases)")
            continue
        seen[key] = t
        terms.append(t)
    if errors:
        return {"errors": errors, "warnings": warnings, "glossary": []}
    occ, crossing = term_occurrences(terms, paragraphs)
    drop = set()
    for a, b in sorted(crossing):
        ta, tb = seen[a], seen[b]
        short = a if len(ta["en"]) <= len(tb["en"]) else b
        drop.add(short)
        warnings.append(f"[용어집] '{ta['en']}'와 '{tb['en']}'이(가) 일부만 겹쳐 나온다 — '{seen[short]['en']}'을(를) 뺐다"
                        "(같은 개념이면 aliases로 한 항목에)")
    out = []
    for t in terms:
        key = _en_key(t["en"])
        if key in drop:
            continue
        pids = occ[key]["pids"]
        if not pids:
            warnings.append(f"[용어집] '{t['en']}'이(가) 번역할 원문에 보이지 않아(인용·URL 안 제외) 뺐다")
            continue
        out.append(t | {"first": pids[0]})
    if drop:                                                    # 뺀 용어가 가리던 등장을 다시 계산해 first를 맞춘다
        occ, _ = term_occurrences(out, paragraphs)
        out = [t | {"first": occ[_en_key(t["en"])]["pids"][0]} for t in out if occ[_en_key(t["en"])]["pids"]]
    return {"errors": errors, "warnings": warnings, "glossary": out}


def check_glossary_new(entries, glossary_before, paras, ko_by_id, earlier=None, limits=None):
    """덩어리가 새로 넣은 용어 → (오류, 경고, 받아들인 항목(first는 이 모듈이 계산)).
    earlier: {"paras": 앞 덩어리들의 번역 문단, "ko": {id: 번역}}."""
    lim = DEFAULT_LIMITS | (limits or {})
    errs, warns, accepted = [], [], []
    entries = entries if entries is not None else []
    if not isinstance(entries, list):
        return ["[용어집] glossary는 목록이어야 한다"], [], []
    if len(entries) > lim["max_new_terms"]:
        errs.append(f"[용어집] 새 용어가 {len(entries)}개다(덩어리당 최대 {lim['max_new_terms']}개)")
        entries = entries[:lim["max_new_terms"]]
    if len(glossary_before) + len(entries) > lim["max_terms"]:
        errs.append(f"[용어집] 용어집이 최대 {lim['max_terms']}개를 넘는다")
    known = {_en_key(t["en"]): t for t in glossary_before}
    earlier = earlier or {"paras": [], "ko": {}}
    for e in entries:
        t, err = _entry(e)
        if err:
            errs.append(err)
            continue
        key = _en_key(t["en"])
        if key in known:
            if nospace(known[key]["ko"]) != nospace(t["ko"]):
                errs.append(f"[용어집] 충돌: '{t['en']}'은(는) 용어집에서 '{known[key]['ko']}'(으)로 정했다. 같은 번역어를 쓴다")
            continue
        before, _ = term_occurrences([t], earlier["paras"])
        if before[key]["pids"]:
            pid = before[key]["pids"][0]
            snippet = (earlier["ko"].get(pid) or "")[:120]
            errs.append(f"[용어집] '{t['en']}'은(는) 앞 덩어리 {pid}에 이미 나왔다(그 번역: '{snippet}'). 새 용어로 넣지 말고 "
                        "그 문단과 같은 번역어를 쓴다")
            continue
        here, _ = term_occurrences(glossary_before + accepted + [t], paras)
        if not here[key]["pids"]:
            warns.append(f"[용어집] 새 용어 '{t['en']}'이(가) 이 덩어리 원문에 보이지 않아 뺐다")
            continue
        t["first"] = here[key]["pids"][0]
        known[key] = t
        accepted.append(t)
    return errs, warns, accepted


def consistency(glossary, paragraphs, ko_by_id):
    """용어별 결과 → [{"en", "ko", "aliases", "first", "first_actual", "first_ok", "occurrences", "consistent", "misses",
    "excluded": {"url", "quote", "masked"}}]. 등장은 처음부터 끝까지 모두 센다(first 앞 포함)."""
    occ, _ = term_occurrences(glossary, paragraphs)
    report = []
    for t in glossary:
        o = occ[_en_key(t["en"])]
        pids = [p for p in o["pids"] if p in ko_by_id]
        first_actual = pids[0] if pids else None
        ok, misses = 0, []
        for pid in pids:
            good = first_form_ok(ko_by_id[pid], t) if pid == first_actual else _uses_ko(ko_by_id[pid], t)
            if good:
                ok += 1
            else:
                misses.append(pid)
        report.append({"en": t["en"], "ko": t["ko"], "aliases": t.get("aliases") or [], "first": t.get("first"),
                       "first_actual": first_actual, "first_ok": first_actual is not None and first_actual not in misses,
                       "occurrences": len(pids), "consistent": ok, "misses": misses,
                       "excluded": {k: o["excluded"].get(k, 0) for k in ("url", "quote", "masked")}})
    return report


def check_chunk(paras, data, glossary_before, earlier=None, limits=None):
    """덩어리 응답(JSON dict) → {"errors", "warnings", "translations": {id: ko}, "glossary_new": [...], "stats"}.
    paras: 이 덩어리에서 번역할 문단(text·heading·caption). glossary_before: 용어집(사전 단계 + 앞 덩어리 추가, first 포함).
    earlier: {"paras", "ko"} 앞 덩어리들의 번역 문단과 번역(새 용어가 앞에 나왔는지 본다)."""
    errors, warnings = [], []
    if not isinstance(data, dict) or not isinstance(data.get("translations"), list):
        return {"errors": ["[형식] 응답은 {\"translations\": [{\"id\", \"ko\"}…], \"glossary\": [...]} JSON 객체다"],
                "warnings": [], "translations": {}, "glossary_new": [], "stats": {}}
    want = [p["id"] for p in paras]
    got, dup = {}, []
    for t in data["translations"]:
        if not isinstance(t, dict) or not isinstance(t.get("id"), str):
            errors.append(f"[형식] translations 항목 형식이 다르다: {str(t)[:80]}")
            continue
        if t["id"] in got:
            dup.append(t["id"])
        got[t["id"]] = t.get("ko") if isinstance(t.get("ko"), str) else ""
    unknown = [i for i in got if i not in want]
    missing = [i for i in want if i not in got]
    if dup:
        errors.append(f"[누락] 같은 ID를 두 번 냈다: {dup[:10]}")
    if unknown:
        errors.append(f"[누락] 이 덩어리에 없는 ID: {unknown[:10]}")
    if missing:
        errors.append(f"[누락] 번역이 없는 문단: {missing}")
    for p in paras:
        if p["id"] in got:
            errors += check_paragraph(p, got[p["id"]], limits)
    ko_by_id = {i: got[i] for i in want if i in got}
    g_err, g_warn, accepted = check_glossary_new(data.get("glossary"), glossary_before, paras, ko_by_id, earlier, limits)
    errors += g_err
    warnings += g_warn
    gl = glossary_before + accepted
    occ, _ = term_occurrences(gl, paras)
    errors += term_errors(gl, paras, ko_by_id, occ)
    extra = []
    for p in paras:
        if p["id"] in got:
            src_n = set(numbers(p["text"]))
            extra += [f"{p['id']}:{n}" for n in dict.fromkeys(numbers(got[p["id"]])) if n not in src_n]
    if extra:
        warnings.append(f"[숫자] 번역에만 있는 숫자 {extra[:12]}")
    stats = {"paragraphs": len(want), "translated": len(ko_by_id), "glossary_new": len(accepted),
             "src_chars": sum(len(p["text"]) for p in paras), "ko_chars": sum(len(v) for v in ko_by_id.values())}
    return {"errors": errors, "warnings": warnings, "translations": ko_by_id, "glossary_new": accepted, "stats": stats}


def _alnum(text):
    for a, b in LIGATURES.items():
        text = text.replace(a, b)
    return Counter(c for c in text if c.isalnum())


def coverage(paragraphs, pages, n_pages, empty_pages=(), tolerance=0.01):
    """쪽 누락 점검 → (오류 목록, 쪽별 {"pages", "chars", "missing"}). pages가 None이면 불완전(오류)."""
    errs, rows = [], []
    covered = set()
    for p in paragraphs:
        covered |= set(p.get("pages") or [p["page"]])
    absent = [n for n in range(1, n_pages + 1) if n not in covered and n not in set(empty_pages)]
    if absent:
        errs.append(f"[쪽] 문단이 하나도 없는 쪽: {absent}")
    if pages is None:
        errs.append("[쪽] pages.txt가 없어 쪽별 글자 대조를 하지 못했다(불완전 — 통과로 보지 않는다. --pages로 지정)")
        return errs, rows
    if max(pages, default=0) != n_pages:
        errs.append(f"[쪽] 쪽 수가 pages.txt({max(pages, default=0)})와 다르다({n_pages})")
    groups = []                                                # 쪽을 넘는 문단이 있어 쪽 범위 단위로 묶는다
    for p in paragraphs:
        span = set(p.get("pages") or [p["page"]])
        hit = [g for g in groups if g & span]
        for g in hit:
            span |= g
            groups.remove(g)
        groups.append(span)
    for g in sorted(groups, key=min):
        src = Counter()
        for n in g:
            src.update(_alnum(pages.get(n, "")))
        got = Counter()
        for p in paragraphs:
            if p["page"] in g:
                got.update(_alnum(p["text"]))
        miss = sum((src - got).values())
        total = sum(src.values())
        rows.append({"pages": sorted(g), "chars": total, "missing": miss})
        if total and miss / total > tolerance:
            errs.append(f"[쪽] p.{','.join(map(str, sorted(g)))}: pages.txt 글자 {total}자 중 {miss}자가 문단에 없다")
    return errs, rows


def check_document(paragraphs, ko_by_id, glossary, pages=None, n_pages=None, empty_pages=(), limits=None):
    """전체 점검(저장 직전·저장본 재점검) → {"errors", "warnings", "stats", "glossary_report", "coverage", "complete"}."""
    n_pages = n_pages or max((p["page"] for p in paragraphs), default=0)
    errors, warnings = [], []
    cov_err, cov_rows = coverage(paragraphs, pages, n_pages, empty_pages)
    errors += cov_err
    want = [p for p in paragraphs if p["kind"] in TRANSLATE_KINDS]
    for p in want:
        errors += check_paragraph(p, ko_by_id.get(p["id"]), limits)
    for p in paragraphs:
        if p["kind"] in PLACEHOLDER_KINDS and ko_by_id.get(p["id"]) not in (None, PLACEHOLDER.format(page=p["page"])):
            errors.append(f"{p['id']} [형식] 그림·수식 문단의 번역 칸은 '{PLACEHOLDER.format(page=p['page'])}'이다")
    seen, conflicts = {}, []
    for t in glossary:
        k = _en_key(t["en"])
        if k in seen and nospace(seen[k]) != nospace(t["ko"]):
            conflicts.append(t["en"])
        seen.setdefault(k, t["ko"])
    if conflicts:
        errors.append(f"[용어집] 같은 영문에 다른 번역어: {conflicts}")
    ko_want = {p["id"]: ko_by_id.get(p["id"], "") for p in want}
    report = consistency(glossary, want, ko_want)
    for r in report:
        if r["first_actual"] and r["first"] != r["first_actual"]:
            errors.append(f"[용어집] '{r['en']}'의 first({r['first']})가 실제 처음 등장({r['first_actual']})과 다르다")
        for pid in r["misses"]:
            errors.append(f"{pid} [용어집] '{r['en']}': " + (f"처음 나오는 곳에 '{r['ko']}({r['en']})' 모양이 없다"
                                                          if pid == r["first_actual"] else f"'{r['ko']}'(으)로 쓰지 않았다"))
    occ = sum(r["occurrences"] for r in report)
    ok = sum(r["consistent"] for r in report)
    kinds = Counter(p["kind"] for p in paragraphs)
    stats = {"paragraphs": len(paragraphs), "translated": sum(1 for p in want if (ko_by_id.get(p["id"]) or "").strip()),
             "kinds": dict(kinds), "glossary_terms": len(glossary), "glossary_occurrences": occ,
             "glossary_consistent": ok, "glossary_rate": round(ok / occ, 3) if occ else None,
             "glossary_excluded": {k: sum(r["excluded"][k] for r in report) for k in ("url", "quote", "masked")}}
    return {"errors": errors, "warnings": warnings, "stats": stats, "glossary_report": report, "coverage": cov_rows,
            "complete": pages is not None}


def main(argv=None):
    from check_quotes import load_pages
    from common import CACHE
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("json_path")
    ap.add_argument("--pages")
    args = ap.parse_args(argv)
    path = Path(args.json_path)
    if not path.is_file():
        print(f"파일 없음: {path}", file=sys.stderr)
        return 2
    d = json.loads(path.read_text("utf-8"))
    paras = [{"id": p["id"], "page": p["page"], "pages": p.get("pages") or [p["page"]], "kind": p["kind"],
              "text": p["src"]} for p in d.get("paragraphs", [])]
    ko = {p["id"]: p.get("ko") for p in d.get("paragraphs", []) if p.get("ko") is not None}
    pages_txt = Path(args.pages) if args.pages else CACHE / "runs" / str(d.get("run_id")) / "src" / str(d.get("citekey")) / "pages.txt"
    pages = load_pages(pages_txt) if pages_txt.is_file() else None
    glossary = [{"en": g["en"], "ko": g["ko"], "aliases": g.get("aliases") or [], "first": g.get("first")}
                for g in d.get("glossary", [])]
    res = check_document(paras, ko, glossary, pages, d.get("pages"), d.get("empty_pages") or ())
    json.dump({"json": str(path), "pages_txt": str(pages_txt) if pages else None, "pass": not res["errors"], **res},
              sys.stdout, ensure_ascii=False, indent=2)
    print()
    if pages is None:
        print(f"불완전: pages.txt를 찾지 못했다({pages_txt}). 쪽 누락 점검 없이 통과로 보지 않는다(--pages로 지정)", file=sys.stderr)
    return 0 if not res["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
