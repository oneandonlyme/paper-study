"""튜터(paper_run tutor) 응답 점검. 모델을 부르지 않는다.

모델 응답(JSON)을 작업(op)마다 점검해 화면에 보낼 수 있는 칸만 골라 낸다. 오류가 하나라도 있으면 그 응답은 쓰지 않는다
(paper_run tutor가 check_failed로 끝내고 오류 문장만 남긴다). 오류 문장에는 모델이 쓴 글을 옮기지 않는다(정답이 새지 않게).

  map        핵심 개념 1~7개, 쪽 범위(넣은 쪽 안, 첫 쪽 ≤ 끝 쪽, MAX_SPAN쪽 이하), 요점 2~4개(쪽이 범위 안), 사다리 5단계,
             목표(이해·발표·연구 적용)별 단계 1~5. 원문 표기(term)가 그 쪽 범위에 있는지 대조해 term_found로 표시한다(없어도 오류 아님).
             요점(points)은 채점 기준이라 부르는 쪽이 화면에 보내지 않는다. 순위·단계는 논문에 없는 AI의 구분이라 화면이 늘 그렇게 표시한다.
  explain    내 말 설명 확인: 통과 여부, 틀린 곳(내 문장 조각·쪽·자리), 빠진 곳(쪽·자리), 통과면 근거 원문.
             - 힌트 쪽은 개념 쪽 범위 안이어야 한다. 응답 길이 상한 EXPLAIN_RETRY_CHARS·EXPLAIN_PASS_CHARS.
             - 자유 글 칸이 없다: 자리는 정해진 종류(PLACES) + 번호(NUM_LABEL_RE, 여러 칸에 원문을 나눠 담지 못하게 글은 받지 않음)만,
               내 문장 조각은 내 설명에 그대로 있을 때만 남긴다(아니면 뺀다).
             - 통과가 아닌 응답 어디에든(내 문장 조각 제외) 원문이 LEAK_CHARS(40)자 이상 연속으로 있으면 응답 전체를 버린다(leak_run).
               통과가 아닌데 근거 문장을 넣어도 버린다.
  questions  질문 10개: ★1~5가 모두 있고 ★ 순서로 정렬, 개념 id, 보안 렌즈(위협 모델·가정·평가·일반화) 4개 이상(보안 논문은 네 가지 모두,
             아니면 두 가지 이상), 모범 답안·채점 기준·근거 인용(모두 화면에 보내지 않는 칸).
  grade      점수 0~10 정수, 근거 인용 1~3개.
  verify     항목마다 점수 0~10 정수, 근거 인용.
  근거 인용(evidence)은 check_quotes.check_claim으로 원문과 대조해 ok(exact·near_page이고 글자·숫자 QUOTE_MIN개 이상)를 붙인다. 맞지 않아도 오류가 아니며 화면이
  '근거 확인 안 됨'·'원문에서 확인 못 함'으로 표시한다.
한계: 원문 흘림 점검은 같은 글자의 연속만 본다(번역·바꿔 쓴 정답은 자유 글 칸을 없애서 막는다). 채점·통과 판정의 옳고 그름은 보지 않는다.
"""
import json
import re
import unicodedata

import check_quotes as cq

MAX_CONCEPTS, MAX_SPAN, MAX_ISSUES, LEAK_CHARS, QUOTE_MIN = 7, 8, 5, 40, 8
EXPLAIN_RETRY_CHARS, EXPLAIN_PASS_CHARS = 2_500, 4_000
STEPS = ("용어", "흐름", "이유", "직접 판단", "남의 결과 비판")
FOCUS = {True: {4: "위협 모델·가정 판단", 5: "평가 설계·기준선·일반화 비판"},
         False: {4: "가정·적용 조건 판단", 5: "평가 방법·근거·일반화 비판"}}
GOALS = ("understand", "present", "apply")
LENSES = ("threat_model", "assumption", "evaluation", "generalization")     # 보안 탑티어 관점. 그 밖은 "concept"
PLACES = ("section", "paragraph", "figure", "table", "equation", "algorithm", "list", "box", "footnote", "caption")
NUM_LABEL_RE = re.compile(r"(?:(?:fig(?:ure)?|table|box|eq|sec(?:tion)?|alg(?:orithm)?|appendix|그림|표|절|상자|수식|부록)\.? ?)?"
                          r"(?:[0-9]{1,3}|[IVX]{1,4}|[A-Z])(?:[.-][0-9]{1,2}){0,2}[a-z]?\.?", re.I)


class Bad(Exception):
    """응답 형식 오류(문장에 모델이 쓴 글을 넣지 않는다)."""


def _obj(v, what):
    if not isinstance(v, dict):
        raise Bad(f"{what}이(가) JSON 객체가 아니다")
    return v


def _list(v, what, lo, hi):
    if not isinstance(v, list) or not lo <= len(v) <= hi:
        raise Bad(f"{what}은(는) {lo}~{hi}개 목록이어야 한다" + (f"({len(v)}개)" if isinstance(v, list) else ""))
    return v


def _text(v, what, lo, hi):
    """한 줄 글(제어 문자·줄바꿈은 빈칸으로)."""
    if not isinstance(v, str):
        raise Bad(f"{what}이(가) 글이 아니다")
    t = one_line(v)
    if not lo <= len(t) <= hi:
        raise Bad(f"{what}은(는) {lo}~{hi}자여야 한다({len(t)}자)")
    return t


def one_line(v):
    """제어 문자·줄바꿈은 빈칸으로, 보이지 않는 글자(Cf)·짝 없는 서로게이트(Cs)는 지운 한 줄 글."""
    kinds = {"Cc": " ", "Cf": "", "Cs": ""}
    return re.sub(r"\s+", " ", "".join(kinds.get(unicodedata.category(c), c) for c in v)).strip()


def _int(v, what, lo, hi):
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise Bad(f"{what}은(는) {lo}~{hi} 정수여야 한다")
    return v


# ── 원문 흘림(40자 이상 연속) ──

def _forms(text):
    """글 → 비교할 모양들: 공백을 한 칸으로(줄 끝 하이픈 잇기·남기기), 글자·숫자만."""
    return (cq.normalize(text), cq.normalize(text, join_hyphen=False),
            "".join(c for c in unicodedata.normalize("NFKC", text).lower() if c.isalnum()))


def source_forms(pages):
    return _forms("\n".join(pages[n] for n in sorted(pages)))


def leak_run(text, src):
    """text에 원문(source_forms의 결과)이 LEAK_CHARS자 이상 연속으로 들어 있는가."""
    for t, s in zip(_forms(text), src):
        if any(t[i:i + LEAK_CHARS] in s for i in range(len(t) - LEAK_CHARS + 1)):
            return True
    return False


def _leaves(v, out):
    if isinstance(v, str):
        out.append(v)
    elif isinstance(v, dict):
        for k, x in v.items():
            out.append(str(k))
            _leaves(x, out)
    elif isinstance(v, list):
        for x in v:
            _leaves(x, out)
    return out


# ── 근거 인용 ──

def evidence(v, what, pages, lo=1, hi=3):
    """[{page, quote}] → check_quotes로 대조한 [{page, stated_page, quote, verdict, ok}]. 쪽 번호가 틀린 near_page는 찾은 쪽으로 바꾼다."""
    out = []
    for e in _list(v, what, lo, hi):
        e = _obj(e, what)
        q = _text(e.get("quote"), f"{what}의 인용", 8, 400).strip(" \"'`“”‘’")
        n = e.get("page")
        n = n if isinstance(n, int) and not isinstance(n, bool) and 0 < n < 100_000 else 0
        r = cq.check_claim({"page": n, "quote": q}, pages)
        ok = r["verdict"] in ("exact", "near_page") and sum(c.isalnum() for c in q) >= QUOTE_MIN     # 한두 낱말은 근거로 치지 않는다
        out.append({"page": r["found_page"] if ok else n, "stated_page": n, "quote": q or "(빈 인용)", "verdict": r["verdict"] if ok else
                    r["verdict"] if r["verdict"] in ("fuzzy", "missing") else "missing", "ok": ok})
    return out


# ── 작업별 점검: → (결과, 경고). 형식 오류는 Bad ──

def check_map(d, pages, included):
    """included: 프롬프트에 넣은 마지막 쪽(쪽 범위의 끝)."""
    d, warns = _obj(d, "응답"), []
    if not isinstance(d.get("security"), bool):
        raise Bad("security는 true·false여야 한다")
    concepts = []
    for k, c in enumerate(_list(d.get("concepts"), "핵심 개념", 1, MAX_CONCEPTS), 1):
        c, w = _obj(c, f"개념 {k}"), f"개념 {k}"
        first = _int(c.get("first_page"), f"{w}의 첫 쪽", 1, included)
        last = _int(c.get("last_page"), f"{w}의 끝 쪽", first, included)
        if last - first + 1 > MAX_SPAN:
            raise Bad(f"{w}의 쪽 범위가 {last - first + 1}쪽으로 상한 {MAX_SPAN}쪽을 넘는다")
        term = _text(unicodedata.normalize("NFKC", str(c.get("term") or "")), f"{w}의 원문 표기", 1, 80)      # PDF 합자(ﬁ)를 풀어 보인다
        found = any(cq.normalize(term) in cq.normalize(pages.get(p, "")) for p in range(first, last + 1))
        if not found:
            warns.append(f"{w}: 원문 표기를 p.{first}~{last}에서 찾지 못함")
        points = []
        for p in _list(c.get("points"), f"{w}의 요점", 2, 4):
            p = _obj(p, f"{w}의 요점")
            points.append({"text": _text(p.get("text"), f"{w}의 요점", 4, 240), "page": _int(p.get("page"), f"{w}의 요점 쪽", first, last)})
        concepts.append({"id": f"c{k}", "name": _text(c.get("name"), f"{w}의 이름", 1, 60), "term": term, "term_found": found,
                         "first": first, "last": last, "points": points})
    if len({c["name"] for c in concepts}) != len(concepts):
        raise Bad("개념 이름이 겹친다")
    ladder = []
    for k, s in enumerate(_list(d.get("ladder"), "이해 사다리", 5, 5), 1):
        _int(_obj(s, "사다리").get("step"), "사다리 단계 번호", k, k)
        ladder.append({"step": k, "title": STEPS[k - 1], "focus": FOCUS[d["security"]].get(k),
                       "can_do": _text(s.get("can_do"), f"사다리 {k}단계", 4, 160)})
    t, targets = _obj(d.get("targets"), "목표"), {}
    for g in GOALS:
        x = _obj(t.get(g), f"목표 {g}")
        targets[g] = {"step": _int(x.get("step"), f"목표 {g}의 단계", 1, 5), "why": _text(x.get("why"), f"목표 {g}의 이유", 2, 160)}
    return {"security": d["security"], "concepts": concepts, "ladder": ladder, "targets": targets}, warns


def _place(v):
    """자리 표시 → {kind, label|None} | None. 종류는 PLACES, 이름은 번호(그림 2·3.1·부록 A.1)만."""
    if not isinstance(v, dict) or v.get("kind") not in PLACES:
        return None
    lab = one_line(v["label"]) if isinstance(v.get("label"), str) else ""
    return {"kind": v["kind"], "label": lab if NUM_LABEL_RE.fullmatch(lab) else None}


def check_explain(d, concept, text, pages, raw):
    """concept {first, last}, text: 사용자의 설명, raw: 모델 응답 원문(길이·흘림 점검용)."""
    d, warns = _obj(d, "응답"), []
    passed = d.get("pass")
    if not isinstance(passed, bool):
        raise Bad("pass는 true·false여야 한다")
    cap = EXPLAIN_PASS_CHARS if passed else EXPLAIN_RETRY_CHARS
    if len(raw) > cap:
        raise Bad(f"응답이 {len(raw)}자로 상한 {cap}자를 넘는다")
    first, last, mine = concept["first"], concept["last"], one_line(text)
    out = {"pass": passed, "wrong": [], "missing": [], "evidence": []}
    own = []
    for key, what in (("wrong", "틀린 곳"), ("missing", "빠진 곳")):
        for k, x in enumerate(_list(d.get(key), what, 0, MAX_ISSUES), 1):
            x = _obj(x, what)
            page = x.get("page")
            if not isinstance(page, int) or isinstance(page, bool) or not first <= page <= last:
                raise Bad(f"{what} {k}의 힌트 쪽이 개념의 쪽 범위 p.{first}~{last} 밖이다")
            item = {"page": page, "place": _place(x.get("place"))}
            if key == "wrong":
                y = one_line(x["yours"]) if isinstance(x.get("yours"), str) else ""
                item["yours"] = y if 2 <= len(y) <= 160 and y in mine else None
                if item["yours"]:
                    own.append(x["yours"])
                else:
                    warns.append(f"{what} {k}: 내 문장 조각이 설명에 그대로 없어 뺌")
            out[key].append(item)
    issues = len(out["wrong"]) + len(out["missing"])
    if passed and issues:
        raise Bad("통과인데 틀린 곳·빠진 곳을 적었다")
    if not passed and not issues:
        raise Bad("통과가 아닌데 틀린 곳·빠진 곳이 없다")
    if passed:
        out["evidence"] = evidence(d.get("evidence"), "근거", pages)
        return out, warns
    if d.get("evidence") not in (None, []):
        raise Bad("통과가 아닌데 근거 문장을 넣었다(정답 흘림)")
    src, leaves = source_forms(pages), [x for x in _leaves(d, []) if x not in own]
    rest = raw
    for y in own:                                              # 내 글에서 옮긴 조각만 한 번 뺀다(JSON 이스케이프된 모양 먼저)
        form = next((f for f in (json.dumps(y, ensure_ascii=False)[1:-1], json.dumps(y)[1:-1], y) if f in rest), None)
        rest = rest.replace(form, " ", 1) if form else rest
    if any(leak_run(x, src) for x in (*leaves, cq.BREAK.join(leaves), rest)):   # 이은 것은 여러 칸에 나눠 쓴 원문(글자·숫자만 볼 때)을 잡는다
        raise Bad(f"응답에 논문 원문이 {LEAK_CHARS}자 이상 연속으로 들어 있다(정답 흘림)")
    return out, warns


def check_questions(d, concepts, pages, included, security):
    ids, items = [c["id"] for c in concepts], []
    for k, q in enumerate(_list(_obj(d, "응답").get("questions"), "질문", 10, 10), 1):
        q, w = _obj(q, f"질문 {k}"), f"질문 {k}"
        if q.get("concept") not in ids:
            raise Bad(f"{w}의 개념 id가 목록에 없다")
        if q.get("lens") not in (*LENSES, "concept"):
            raise Bad(f"{w}의 관점(lens)이 정해진 값이 아니다")
        ev = evidence([q.get("evidence")], f"{w}의 근거", pages, 1, 1)[0]
        if not 1 <= ev["stated_page"] <= included:
            raise Bad(f"{w}의 근거 쪽이 넣은 쪽 1~{included} 밖이다")
        item = {"stars": _int(q.get("stars"), f"{w}의 ★", 1, 5), "concept": q["concept"], "lens": q["lens"],
                "question": _text(q.get("question"), f"{w}의 글", 8, 400), "answer": _text(q.get("answer"), f"{w}의 모범 답안", 8, 900),
                "rubric": [_text(r, f"{w}의 채점 기준", 2, 240) for r in _list(q.get("rubric"), f"{w}의 채점 기준", 2, 5)], "evidence": ev}
        if leak_run(item["question"], _forms(item["answer"])):
            raise Bad(f"{w}의 글에 모범 답안이 들어 있다")
        items.append(item)
    if {q["stars"] for q in items} != {1, 2, 3, 4, 5}:
        raise Bad("★1~5가 모두 있어야 한다")
    if len({q["question"] for q in items}) != 10:
        raise Bad("같은 질문이 있다")
    lens = [q["lens"] for q in items if q["lens"] in LENSES]
    need = len(LENSES) if security else 2
    if len(lens) < 4 or len(set(lens)) < need:
        raise Bad(f"위협 모델·가정·평가·일반화 관점 질문이 4개 이상, 서로 다른 관점 {need}가지 이상이어야 한다({len(lens)}개·{len(set(lens))}가지)")
    items.sort(key=lambda q: q["stars"])                       # 쉬운 것부터(같은 ★은 모델 순서)
    bad = sum(not q["evidence"]["ok"] for q in items)
    return ({"questions": [{"n": n} | q for n, q in enumerate(items, 1)]},
            [f"질문 근거 인용 {bad}개가 원문과 맞지 않음(채점 때는 원문을 기준으로 함)"] if bad else [])


def check_grade(d, pages):
    d = _obj(d, "응답")
    return {"score": _int(d.get("score"), "점수", 0, 10), "evidence": evidence(d.get("evidence"), "근거", pages)}, []


def check_verify(d, ns, pages):
    items = {}
    for x in _list(_obj(d, "응답").get("items"), "채점 항목", len(ns), len(ns)):
        x = _obj(x, "채점 항목")
        n = x.get("n")
        if not isinstance(n, int) or isinstance(n, bool) or n not in ns or n in items:
            raise Bad("채점 항목의 질문 번호가 요청과 다르다")
        items[n] = {"n": n, "score": _int(x.get("score"), f"질문 {n}의 점수", 0, 10),
                    "evidence": evidence(x.get("evidence"), f"질문 {n}의 근거", pages)}
    return {"items": [items[n] for n in ns]}, []
