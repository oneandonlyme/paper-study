"""연구 아이디어 점검(ideas_check). 모델을 쓰지 않는 결정적 점검이다.
paper_run.py ideas가 답을 받을 때마다 부르고 결과(pass·errors·warnings·stats)를 그대로 출력 JSON에 넣는다. 불통과여도 다시 부르지 않는다
(웹 화면이 "태그·인용 점검 불통과"와 이유를 보인다).

태그(정규 형식 IDEA_TAG_RE): [사실-Pk-p.N] | [해석] | [제안]
  Pk는 고른 논문 번호(P1~P5, 고른 순서), N은 그 논문 pages.txt "=== p.N ===" 번호(PDF 물리 쪽)이며 프롬프트에 넣은 쪽까지만 받는다
  (원문 합계 상한 때문에 뒤쪽을 뺐으면 그 쪽은 모델이 보지 못했으므로 범위 밖이다). 여러 편이라 해설·조교의 [사실-p.N]에 논문 번호를
  더했다. [배경]은 받지 않는다(문장마다 세 태그 중 하나, 새 아이디어는 반드시 [제안]).
  문장 경계·태그 묶음 규칙은 explain_check와 같다(inner_sentence_end·LIST_RE·QUOTE_RE·TRAIL_OK_RE를 그대로 쓴다. explain_check는 보호
  파일이라 고치지 않고, 그 TAG_LIKE_RE가 [제안]을 모르므로 묶음 찾기만 이 파일의 TAG_LIKE_RE로 한다).

점검 항목
  구조: 맨 앞 "# 제목"(선택) → "## 아이디어 k. <제목>" 3~5개(k = 1부터 차례, 요청한 개수와 같아야 한다) → 아이디어마다 "### " 하위 절
    SUBSECTIONS 8개를 이 순서로 한 번씩. 다른 ##·### 제목은 오류(#### 이하는 면제). 하위 절마다 태그 단위 1개 이상.
    동기와 근거: [사실-Pk-p.N] 단위 1개 이상. 아이디어마다 [제안] 단위 1개 이상.
    평가 계획: "- 위협 모델:", "- 지표:", "- 데이터:"로 시작하는 항목이 각각 있다(굵게 표시 허용).
    자가 평가: CRITERIA 5개가 "- <기준>: N/5 …" 항목으로 한 번씩, N은 1~5. "- 보강할 점:" 항목이 있다. 이 절에는 [사실] 태그를
    쓰지 않는다(점수·근거는 [해석]이나 [제안]).
  태그: 내용 줄의 문장·항목마다 태그, 허용 형식이 아닌 태그 모양([사실], [사실-p.3], [사실-P1-p.3-4], [배경], [추정] …) 오류, 사실 태그와
    [해석]·[제안]을 한 문장에 섞으면 오류, 제목에 태그 오류, 표·코드 울타리 오류(지시문이 금지).
  쪽 범위: Pk가 1..고른 편수, N이 1..그 논문에 넣은 쪽 수.
  인용(없는 논문·DOI를 만들면 실패): 글 전체에서 OpenAlex ID(W숫자)·DOI(10.xxxx/…)·arXiv ID(arXiv:NNNN.NNNNN)는 허용 목록(고른 논문의
    DOI·arXiv + paper-workspace가 넘긴 캐시된 OpenAlex 항목의 ID·DOI)에 있어야 한다. 논문 번호 P0·P6~P9처럼 고르지 않은 번호는 오류.
    "et al."이 든 문장에 P 번호·허용된 W ID가 없으면 오류(출처를 밝히지 않은 논문 언급). 링크(http·https)는 오류(지시문이 금지).
  경고(통과와 무관): [사실] 문장의 숫자가 그 쪽 텍스트에 글자 그대로 없음(explain_check.fact_numbers·has_number. 논문 번호 P1·W ID는
    숫자로 세지 않는다).
  통계: 아이디어마다 제목·단위·사실·해석·제안 수·점수, 논문별 사실 쪽, 인용한 W ID·DOI·P 번호.
한계: 글자 규칙만 본다. [사실] 문장의 뜻이 그 쪽 내용과 같은지, [해석]·[제안]의 타당성, 점수의 적절성, 식별자 없이 이름·제목만으로 언급한
  다른 논문(예: "Smith(2023)는")은 "et al." 말고는 잡지 못한다. 문장 경계는 explain_check와 같은 휴리스틱이다.

실행: python scripts/ideas_check.py <아이디어.md> --pages P1=pages.txt [--pages P2=…] [--count 3] [--allowed allowed.json]
      (종료 코드 0 통과 / 1 불통과 / 2 사용 오류)
"""
import argparse
import json
import re
import sys
from pathlib import Path

import explain_check as ec
from check_quotes import load_pages

IDEA_TAG_RE = re.compile(r"\[(?:사실-P([1-5])-p\.(\d+)|해석|제안)\]")
FACT_RE = re.compile(r"\[사실-P([1-5])-p\.(\d+)\]")
TAG_LIKE_RE = re.compile(r"\[\s*(?:(?:사실|해석|배경|추정|제안)[^\[\]]*|(?:p|pp|쪽)\.?\s*\d[^\[\]]*)\]")
SUBSECTIONS = ["문제 정의", "동기와 근거", "방법 스케치", "평가 계획", "예상 기여", "위험·한계", "이어지는 빈틈",
               "탑티어 기준 자가 평가(일반 기준)"]
EVAL_ITEMS = ("위협 모델", "지표", "데이터")
CRITERIA = ("새로움", "의의·영향", "기술적 타당성", "평가의 충실성", "실현 가능성")
SELF_EVAL = SUBSECTIONS[-1]
IDEA_RE = re.compile(r"^##\s+아이디어\s+(\d+)\.\s+(\S.*)$")
SUB_RE = re.compile(r"^###\s+(\S.*?)\s*$")
LABEL_RE = re.compile(r"^\s*[-*]\s+(?:\*\*)?([^:：*]{1,20}?)(?:\*\*)?\s*[:：]")
SCORE_RE = re.compile(r"^\s*[-*]\s+(?:\*\*)?([^:：*]{1,20}?)(?:\*\*)?\s*[:：]\s*(?:\*\*)?(\d+)\s*/\s*5(?!\d)")
W_RE = re.compile(r"(?<![A-Za-z0-9])W\d{4,12}(?![0-9])")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._()/:A-Za-z0-9]+")       # Crossref 권장 글자(괄호 포함, ; 빼고). 짝 없는 닫는 괄호는 norm_doi가 뗀다
ARXIV_RE = re.compile(r"arXiv\s*:?\s*(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
PLABEL_RE = re.compile(r"(?<![A-Za-z0-9])P([0-9])(?![0-9A-Za-z])")
ETAL_RE = re.compile(r"\bet\s*al\b", re.I)
URL_RE = re.compile(r"https?://", re.I)
COUNT_RANGE = (3, 5)


def norm_doi(d):
    d = (d or "").strip().lower().removeprefix("https://doi.org/").removeprefix("doi:")
    while True:                                                  # 끝 문장부호·짝 없는 닫는 괄호("(10.1/x)"의 ")")를 뗀다
        e = re.sub(r"[.,;:]+$", "", d)
        if e.endswith(")") and e.count(")") > e.count("("):
            e = e[:-1]
        if e == d:
            return d
        d = e


def tag_groups(line, tag_like=TAG_LIKE_RE):
    """줄 → [(시작, 끝, [태그 글자…])]. explain_check.tag_groups와 같되 [제안]도 태그 모양으로 본다."""
    groups = []
    for m in tag_like.finditer(line):
        if groups and ec.GROUP_GAP_RE.fullmatch(line[groups[-1][1]:m.start()]):
            groups[-1] = (groups[-1][0], m.end(), groups[-1][2] + [m.group(0)])
        else:
            groups.append((m.start(), m.end(), [m.group(0)]))
    return groups


def group_kind(tags):
    """태그 묶음 → ("fact", [(Pk, 쪽)…]) | ("해석"|"제안", []) | (None, 오류 문장)."""
    bad = [t for t in tags if not IDEA_TAG_RE.fullmatch(t)]
    if bad:
        return None, f"허용 형식이 아닌 태그 {bad}(허용: [사실-Pk-p.N]·[해석]·[제안]. [배경]·[사실-p.N]은 쓰지 않는다)"
    facts = [tuple(map(int, FACT_RE.fullmatch(t).groups())) for t in tags if FACT_RE.fullmatch(t)]
    if facts and len(facts) == len(tags):
        return "fact", facts
    if len(tags) == 1:
        return tags[0][1:-1], []
    return None, f"한 문장에 태그를 섞거나 겹쳐 붙였다 {tags}(사실 태그끼리만 이어 붙일 수 있다)"


def units_of_line(line, tag_like=TAG_LIKE_RE):
    """문단·목록 줄 → ([(글, 태그 묶음)], 오류 문장 목록). explain_check.units_of_line과 같은 규칙."""
    body = ec.QUOTE_RE.sub("", ec.LIST_RE.sub("", line, count=1), count=1)
    units, errors, prev = [], [], 0
    for start, end, tags in tag_groups(body, tag_like):
        core = re.sub(r"^[\s.,;:!?)\]」』\"'’”…·]+", "", body[prev:start])
        if not re.search(r"[0-9A-Za-z가-힣$]", core):
            errors.append(f"태그 앞에 문장이 없다: {''.join(tags)}")
        else:
            cut = ec.inner_sentence_end(core)
            if cut is not None:
                errors.append(f"태그 없는 문장: {core[:cut].strip()[:60]!r}")
            units.append((core.strip(), tags))
        prev = end
    if not ec.TRAIL_OK_RE.fullmatch(body[prev:]):
        errors.append(f"태그 없는 문장: {body[prev:].strip()[:60]!r}")
    return units, errors


def _citations(text, n_papers, allowed, errors):
    """글 전체의 W ID·DOI·arXiv·P 번호를 허용 목록과 대조한다. → 인용 통계."""
    works, dois, arx = set(allowed.get("works") or ()), {norm_doi(d) for d in allowed.get("dois") or ()}, \
        set(allowed.get("arxiv") or ())
    cited = {"works": [], "dois": [], "arxiv": [], "papers": []}
    for w in dict.fromkeys(W_RE.findall(text)):
        cited["works"].append(w)
        if w not in works:
            errors.append(f"OpenAlex ID {w}이(가) 고른 논문·캐시된 연관 논문 목록에 없다(없는 논문을 만들면 실패)")
    for d in dict.fromkeys(norm_doi(x) for x in DOI_RE.findall(text)):
        cited["dois"].append(d)
        if d not in dois:
            errors.append(f"DOI {d}이(가) 고른 논문·캐시된 연관 논문 목록에 없다(없는 DOI를 만들면 실패)")
    for a in dict.fromkeys(ARXIV_RE.findall(text)):
        cited["arxiv"].append(a)
        if a not in arx:
            errors.append(f"arXiv {a}이(가) 고른 논문·캐시된 연관 논문 목록에 없다")
    for k in sorted({int(x) for x in PLABEL_RE.findall(text)}):
        cited["papers"].append(f"P{k}")
        if not 1 <= k <= n_papers:
            errors.append(f"논문 번호 P{k}은(는) 고른 논문(P1~P{n_papers})이 아니다")
    if URL_RE.search(text):
        errors.append("링크(http·https)를 쓰지 않는다(지시문). 다른 논문은 P 번호나 OpenAlex ID로만 가리킨다")
    return cited


class PageRules:
    """고른 논문 원문으로 만든 아이디어의 태그·인용 규칙. 같은 구조를 다른 태그로 점검하는 곳(reading_check)은 이 클래스의 메서드를 바꿔 끼운다."""
    kinds, tag_like = ("fact", "해석", "제안"), TAG_LIKE_RE

    def __init__(self, papers, allowed):
        self.papers, self.allowed = papers, allowed

    def group(self, tags):
        return group_kind(tags)

    def cites(self, unit):
        """et al. 문장이 어느 논문인지 밝혔는가."""
        return PLABEL_RE.search(unit) or W_RE.search(unit)

    def unit(self, i, kind, info, unit, cur, sub, errors, warnings, stats):
        """문장 하나의 근거 대조. cur·sub는 지금 아이디어·하위 절(없으면 None)."""
        if kind != "fact":
            return
        papers = self.papers
        for k, p in info:
            pp = papers.get(k)
            if pp is None:
                errors.append(f"{i}행: [사실-P{k}-p.{p}]의 P{k}은(는) 고른 논문(P1~P{len(papers)})이 아니다")
                continue
            if not 1 <= p <= pp["n_pages"]:
                errors.append(f"{i}행: [사실-P{k}-p.{p}]의 쪽이 범위(1~{pp['n_pages']}, 프롬프트에 넣은 쪽) 밖이다")
                continue
            stats["fact_pages"].setdefault(f"P{k}", set()).add(p)
        ok = [(k, p) for k, p in info if k in papers and 1 <= p <= papers[k]["n_pages"]]
        if ok and len({k for k, _ in ok}) == 1:
            k = ok[0][0]
            corpus = " ".join(papers[k]["pages"].get(p, "") for _, p in ok).replace(",", "")
            miss = [n for n in ec.fact_numbers(PLABEL_RE.sub(" ", W_RE.sub(" ", unit)))   # 논문 번호·W ID는 숫자가 아님
                    if not ec.has_number(corpus, n)]
            if miss:
                warnings.append(f"{i}행: [사실] 문장의 숫자 {miss}이(가) P{k} p.{','.join(str(p) for _, p in ok)} 텍스트에 글자 "
                                f"그대로 없다: {unit[:60]!r}")

    def motivation(self, n, sub, errors):
        if "fact" not in sub["kinds"]:
            errors.append(f"아이디어 {n} '동기와 근거'에 고른 논문의 [사실-Pk-p.N] 문장이 없다")

    def citations(self, text, errors):
        return _citations(text, len(self.papers), self.allowed, errors)


def check_ideas(text, papers, allowed=None, count=None, rules=None):
    """아이디어 글(Markdown) + {k: {"pages": {쪽: 글}, "n_pages": 넣은 쪽 수}} + 허용 목록 → {"pass", "errors", "warnings", "stats"}.
    papers의 k는 1부터의 논문 번호(P1…). allowed = {"works": [W…], "dois": […], "arxiv": […]}. count는 요청한 아이디어 수.
    rules: 태그·인용 규칙(기본 PageRules)."""
    rules = rules or PageRules(papers, allowed or {})
    errors, warnings = [], []
    text = text or ""
    zero = dict.fromkeys(rules.kinds, 0)
    stats = {"ideas": [], "units": 0, **zero, "fact_pages": {}, "cited": {}}
    if not text.strip():
        errors.append("빈 답이다")
    ideas, cur, sub, fenced, in_fence, title_seen, before = [], None, None, False, False, False, True
    for i, raw in enumerate(text.splitlines(), 1):
        s = ec.COMMENT_SPAN_RE.sub("", raw.strip()).strip()
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            if not fenced:
                errors.append(f"{i}행: 코드 울타리를 쓰지 않는다(안의 글은 태그 점검을 할 수 없다)")
                fenced = True
            continue
        if in_fence or not s or ec.HR_RE.match(s):
            continue
        h = ec.HEADING_RE.match(s)
        if h:
            if rules.tag_like.search(s):
                errors.append(f"{i}행: 제목에는 태그를 쓰지 않는다: {s[:60]!r}")
            level, m = len(h.group(1)), IDEA_RE.match(s)
            if level == 1:
                if title_seen or not before:
                    errors.append(f"{i}행: '# 제목'은 맨 앞에 한 번만 쓴다")
                title_seen = True
            elif level == 2:
                if not m:
                    errors.append(f"{i}행: 다른 ## 절을 쓰지 않는다('## 아이디어 k. <제목>'만): {s[:60]!r}")
                    cur = sub = None                             # 뒤 줄을 앞 아이디어에 세지 않는다
                    continue
                before = False
                cur = {"n": int(m.group(1)), "title": m.group(2).strip()[:200], "line": i, "subs": [],
                       "units": 0, **zero, "scores": {}, "labels": {}}
                ideas.append(cur)
                sub = None
            elif level == 3:
                name = SUB_RE.match(s).group(1)
                if cur is None:
                    errors.append(f"{i}행: 아이디어 밖의 ### 절: {s[:60]!r}")
                    continue
                if name not in SUBSECTIONS:
                    errors.append(f"{i}행: 아이디어 {cur['n']}에 정해지지 않은 하위 절 {name!r}(허용: {', '.join(SUBSECTIONS)})")
                sub = {"name": name, "units": 0, "fact": 0, "kinds": set()}
                cur["subs"].append(sub)
            continue
        if s.startswith("|"):
            errors.append(f"{i}행: 표를 쓰지 않는다(지시문). 목록으로 쓴다: {s[:60]!r}")
            continue
        units, errs = units_of_line(s, rules.tag_like)
        errors += [f"{i}행: {e}" for e in errs]
        if cur is not None and sub is not None:
            lab = LABEL_RE.match(s)
            if lab:
                cur["labels"].setdefault(sub["name"], []).append(lab.group(1).strip())
            sc = SCORE_RE.match(s)
            if sc and sub["name"] == SELF_EVAL:
                name, score = sc.group(1).strip(), int(sc.group(2))
                if name in cur["scores"]:
                    errors.append(f"{i}행: 아이디어 {cur['n']} 자가 평가 '{name}'이(가) 두 번 나온다")
                cur["scores"][name] = score
                if not 1 <= score <= 5:
                    errors.append(f"{i}행: 아이디어 {cur['n']} 자가 평가 '{name}' 점수 {score}이(가) 1~5 밖이다")
        elif cur is not None and units:
            errors.append(f"{i}행: 아이디어 {cur['n']}의 하위 절(###) 앞에 글이 있다")
        for unit, tags in units:
            kind, info = rules.group(tags)
            if kind is None:
                errors.append(f"{i}행: {info}")
                continue
            stats["units"] += 1
            stats[kind] += 1
            if cur is not None:
                cur["units"] += 1
                cur[kind] += 1
                if sub is not None:
                    sub["units"] += 1
                    sub["kinds"].add(kind)
            if ETAL_RE.search(unit) and not rules.cites(unit):
                errors.append(f"{i}행: 'et al.'로 다른 논문을 언급했지만 P 번호·OpenAlex ID가 없다(출처를 밝히지 않은 논문): {unit[:60]!r}")
            if kind == "fact" and sub is not None and sub["name"] == SELF_EVAL:
                errors.append(f"{i}행: 자가 평가에는 [사실] 태그를 쓰지 않는다(점수·근거는 [해석]·[제안])")
            rules.unit(i, kind, info, unit, cur, sub, errors, warnings, stats)
    lo, hi = COUNT_RANGE
    want = count if isinstance(count, int) and lo <= count <= hi else None
    if not lo <= len(ideas) <= hi:
        errors.append(f"아이디어가 {len(ideas)}개다({lo}~{hi}개, '## 아이디어 k. <제목>')")
    elif want and len(ideas) != want:
        errors.append(f"아이디어가 {len(ideas)}개로 요청한 {want}개와 다르다")
    for k, idea in enumerate(ideas, 1):
        n = idea["n"]
        if n != k:
            errors.append(f"{idea['line']}행: 아이디어 번호가 {n}이다({k}이어야 한다, 1부터 차례로)")
        names = [s["name"] for s in idea["subs"]]
        if names != SUBSECTIONS:
            errors.append(f"아이디어 {n}의 하위 절 구성이 다르다: {names}(필요: {SUBSECTIONS} 순서로 한 번씩)")
        for s in idea["subs"]:
            if s["units"] == 0:
                errors.append(f"아이디어 {n} '{s['name']}'에 태그 붙은 문장이 없다")
        moti = next((s for s in idea["subs"] if s["name"] == "동기와 근거"), None)
        if moti:
            rules.motivation(n, moti, errors)
        if idea["제안"] == 0:
            errors.append(f"아이디어 {n}에 [제안] 문장이 없다(새로 제안하는 내용은 반드시 [제안])")
        labels = idea["labels"]
        miss = [x for x in EVAL_ITEMS if x not in labels.get("평가 계획", [])]
        if "평가 계획" in names and miss:
            errors.append(f"아이디어 {n} '평가 계획'에 항목 {miss}이(가) 없다('- 위협 모델: …', '- 지표: …', '- 데이터: …')")
        if SELF_EVAL in names:
            miss = [c for c in CRITERIA if c not in idea["scores"]]
            if miss:
                errors.append(f"아이디어 {n} 자가 평가에 기준 {miss}의 'N/5' 점수가 없다")
            extra = [c for c in idea["scores"] if c not in CRITERIA]
            if extra:
                errors.append(f"아이디어 {n} 자가 평가에 정해지지 않은 기준 {extra}(허용: {', '.join(CRITERIA)})")
            if "보강할 점" not in labels.get(SELF_EVAL, []):
                errors.append(f"아이디어 {n} 자가 평가에 '- 보강할 점: …' 항목이 없다")
        stats["ideas"].append({k2: idea[k2] for k2 in ("n", "title", "units", *rules.kinds, "scores")}
                              | ({"refs": idea["refs"]} if "refs" in idea else {}))
    stats["fact_pages"] = {k: sorted(v) for k, v in sorted(stats["fact_pages"].items())}
    stats["cited"] = rules.citations(text, errors)
    return {"pass": not errors, "errors": errors, "warnings": warnings, "stats": stats}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("ideas")
    ap.add_argument("--pages", action="append", required=True, help="Pk=pages.txt(고른 순서)")
    ap.add_argument("--count", type=int)
    ap.add_argument("--allowed", help='{"works": [...], "dois": [...], "arxiv": [...]} JSON 파일')
    args = ap.parse_args(argv)
    papers = {}
    for item in args.pages:
        m = re.fullmatch(r"P([1-5])=(.+)", item)
        if not m or not Path(m.group(2)).is_file():
            print(f"--pages 형식이 아니거나 파일이 없다: {item}", file=sys.stderr)
            return 2
        pages = load_pages(Path(m.group(2)))
        papers[int(m.group(1))] = {"pages": pages, "n_pages": max(pages) if pages else 0}
    allowed = json.loads(Path(args.allowed).read_text("utf-8")) if args.allowed else {}
    res = check_ideas(Path(args.ideas).read_text(encoding="utf-8"), papers, allowed, args.count)
    json.dump(res, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
