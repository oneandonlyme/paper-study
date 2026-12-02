"""읽은 논문에서 찾은 빈틈 후보·아이디어의 점검. 모델을 쓰지 않는 결정적 점검이다.
paper_run.py reading(op gaps·ideas)이 답을 받을 때마다 부르고 결과를 그대로 출력 JSON에 넣는다. 불통과여도 다시 부르지 않는다.

번호  논문 Pk(고른 순서, 1~20), 검증 노트의 근거 행 R·C와 한계 L(scripts/reading_notes.py), 사용자가 보내기로 한 내 글 M, 고른 빈틈 G.
태그  [사실-Pk-R3-p.6]  근거 행이나 (저자) 한계. 그 번호가 노트에 사실로 있고 쪽이 같아야 한다.
      [해석-Pk-L9]      노트의 해석·AI 한계를 가리키거나 사실 행을 풀이한 문장. 번호가 노트에 있어야 한다.
      [내글-Pk-M1]      사용자의 의견(논문의 사실이 아님). 이번에 보낸 글이어야 하고, 그 글의 조각을 「」로 글자 그대로 인용한다(빈칸·줄바꿈만
                        다를 수 있음, 6자 이상 또는 글 전체). 「」 밖에는 사용자가 적었다는 말만 쓴다("사용자"가 있고 논문·저자·P번호가 없어야 한다).
      [빈틈-G1]         이번에 고른 빈틈(아이디어에서만).
      [해석] · [제안]    근거 번호가 없는 풀이·새 제안.
  문장마다 태그 하나(같은 종류의 번호 태그는 이어 붙일 수 있다). 사실·내글·해석을 한 문장에 섞으면 오류다(내 글을 논문의 사실로 쓰지 않게).
빈틈 구조  "# 제목"(선택) → "## 빈틈 k. <제목>" 3~7개(1부터 차례). 항목 "- 근거:"(번호 태그, 1개 이상) "- 빈틈:" "- 연구 질문:" "- 중요성:".
아이디어 구조  지금 연구 아이디어와 같다(ideas_check: 하위 절 8개·평가 계획 항목·자가 평가 5개 기준). '동기와 근거'에 [빈틈-Gn] 문장과
  번호 태그(사실·내글·해석-Pk) 문장이 각각 있어야 한다.
인용  없는 논문 번호·노트 번호·내 글·빈틈, 고른 논문의 것이 아닌 DOI·arXiv·OpenAlex ID·citekey 모양, 링크, 보낸 자료에 없는 저자 표기
  ("Smith et al."·"Smith (2023)"·"홍길동(2024)")는 오류다.
조건  가리킨 행에 "(조건: C16, C17)"이 있는데 그 번호를 함께 가리키지 않으면 경고한다(통과와 무관).
숫자  [사실] 문장의 숫자는 가리킨 행의 주장·원문 인용·핵심 결과 조건에 글자 그대로 있어야 한다(없으면 오류).
한계  번호·쪽·숫자·형식만 본다. 뜻은 보지 않는다: 사실 문장이 그 행과 반대로 쓰였는지, 아이디어가 그 빈틈과 이어지는지, 문장의 뜻이 그 행과 같은지, 빈틈이 정말 비어 있는지(다른 논문이 이미 했는지), 제안의 타당성은 보지 못한다. 연도 없이
  이름만 쓴 논문·시스템("SmoothLLM은 …")과 [해석]·[제안] 문장의 숫자는 잡지 못한다.
"""
import re

import explain_check as ec
import ideas_check as ic

COND_RE = re.compile(r"\(조건:\s*([^)]*)\)")                              # 근거 행 끝의 "(조건: C16, C17)"
ROW_ID_RE = re.compile(r"(?<![A-Za-z0-9])[RC]\d{1,3}(?!\d)")
PK = r"P(\d{1,2})"
TAG_RE = re.compile(rf"\[(?:사실-{PK}-([RCL]\d{{1,3}})-p\.(\d{{1,4}})|해석-{PK}-([RCL]\d{{1,3}})|내글-{PK}-(M\d{{1,3}})|빈틈-(G\d{{1,2}})|해석|제안)\]")
TAG_LIKE_RE = re.compile(r"\[\s*(?:(?:사실|해석|배경|추정|제안|내\s*글|빈틈)[^\[\]]*|(?:p|pp|쪽)\.?\s*\d[^\[\]]*|[PRCLMG]\d{1,3}(?![0-9A-Za-z])[^\[\]]*)\]")
QUOTE_RE = re.compile(r"「([^「」\n]*)」")
QUOTE_MIN = 6                                                                       # 인용의 글자 수(빈칸 빼고). 글 전체가 더 짧으면 전체
MINE_FORM_RE = re.compile(r"(?:근거:)?사용자는「」(?:(?:,|과|와|및|그리고)?「」)*이?라고도?(?:적었다|썼다)\.?")     # 인용을 비우고 빈칸을 뺀 [내글] 문장. 지시문의 꼴 하나뿐
TOKEN = "\ue000"                                                                   # 확인한 인용을 점검하는 동안 바꿔 두는 표시(본문에 없는 글자)
GAP_RE = re.compile(r"^##\s+빈틈\s+(\d+)\.\s+(\S.*)$")
GAP_LABELS = ("근거", "빈틈", "연구 질문", "중요성")
GAP_RANGE = (3, 7)
PLABEL_RE = re.compile(r"(?<![A-Za-z0-9-])P([1-9]|1\d|20)(?![0-9A-Za-z])")               # 논문은 20편까지(P95 지연시간 같은 글은 번호가 아님)
ID_RE = re.compile(rf"(?<![A-Za-z0-9-]){PK}\s*-\s*([RCLM]\d{{1,3}})(?![0-9A-Za-z])")
GLABEL_RE = re.compile(r"(?<![A-Za-z0-9-])G(\d{1,2})(?![0-9A-Za-z])")
LABEL_NUM_RE = re.compile(r"(?<![A-Za-z0-9])[PRCLMG]\d{1,3}(?![0-9A-Za-z])")          # 번호 표기는 숫자가 아님
CITEKEY_RE = re.compile(r"(?<![A-Za-z0-9가-힣_.-])(?:[a-z]{2,}|[가-힣]{2,4})(?:19|20)\d{2}(?!년)[a-z가-힣][0-9a-z가-힣]*")
AUTHOR_RES = (re.compile(r"(?<![A-Za-z])([A-Z][A-Za-z'’-]+)\s+et\s+al\b"),
              re.compile(r"(?<![A-Za-z])([A-Z][A-Za-z'’-]+)\s+등\s*\(\s*(?:19|20)\d{2}"),
              re.compile(r"(?<![A-Za-z])([A-Z][A-Za-z'’-]+)(?:\s*(?:and|&)\s*[A-Z][A-Za-z'’-]+)?\s*[(\[]\s*(?:19|20)\d{2}[a-z]?\s*[)\]]"),
              re.compile(r"(?<![가-힣])([가-힣]{2,4})(?:\s+등)?\s*\(\s*(?:19|20)\d{2}\s*\)"))


def _flat(s):
    return re.sub(r"\s+", " ", s).strip()


class NoteRules:
    """검증 노트·내 글·빈틈 번호 규칙(ideas_check.PageRules와 같은 자리에 끼운다).
    notes {k: items(노트) 또는 {}}, texts {(k, "M1"): 글}, gaps {"G1"}, allowed {dois, arxiv, citekeys}, corpus 보낸 글 전체(저자 표기 확인)."""
    kinds, tag_like = ("fact", "해석", "제안", "내글", "빈틈"), TAG_LIKE_RE

    def __init__(self, notes, texts=(), gaps=(), allowed=None, corpus=""):
        self.notes, self.texts, self.gaps, self.allowed, self.corpus = notes, dict(texts), set(gaps), allowed or {}, corpus.lower()
        self.quotes = []                                                 # mask가 바꿔 둔 인용(확인한 것)
        self.cited = {}                                                  # "P1-C35" → {text, pages, fact, result}(가리킨 행과 그 조건 행. 화면이 펼쳐 보이고 기록에 남긴다)

    def mask(self, text):
        """보낸 내 글에 글자 그대로 있는 「인용」을 표시로 바꾼다: 사용자의 글 속 마침표·태그 모양·이름이 문장 나누기와 인용 점검에 섞이지 않게."""
        def swap(m):
            if not any(_flat(m.group(1)) in _flat(t) for t in self.texts.values()) or not _flat(m.group(1)):
                return m.group(0)
            self.quotes.append(m.group(1))
            return f"「{TOKEN}{len(self.quotes) - 1}」"
        return QUOTE_RE.sub(swap, text.replace(TOKEN, ""))

    def unmask(self, text):
        return re.sub(rf"{TOKEN}(\d+)", lambda m: self.quotes[int(m.group(1))], text)

    def my_text(self, i, info, unit, errors):
        """[내글] 문장: 인용이 있고 가리킨 글에 글자 그대로 있는지, 「」 밖이 사용자가 적었다는 말뿐인지."""
        mine = [_flat(self.texts[k, rid]) for _, k, rid in info if (k, rid) in self.texts]
        names = "·".join(f"P{k}-{rid}" for _, k, rid in info)
        quotes = [self.unmask(q) for q in QUOTE_RE.findall(unit)]
        if not quotes:
            errors.append(f"{i}행: 사용자의 글을 「」로 인용하지 않았다([내글-{names}]): {unit[:60]!r}")
        for q in quotes:
            if not any(_flat(q) in t for t in mine):
                errors.append(f"{i}행: 「{q[:40]}」이(가) {names}에 글자 그대로 없다")
            elif len(re.sub(r"\s", "", q)) < QUOTE_MIN and _flat(q) not in mine:
                errors.append(f"{i}행: 인용이 너무 짧다({QUOTE_MIN}자 이상): 「{q}」")
        if quotes and not MINE_FORM_RE.fullmatch(re.sub(r"[\s*]", "", QUOTE_RE.sub("「」", TAG_RE.sub("", unit)))):
            errors.append(f"{i}행: [내글] 문장의 「」 밖에는 사용자가 적었다는 말만 쓴다(논문·저자의 말처럼 쓰지 않음): {unit[:60]!r}")

    def group(self, tags):
        bad = [t for t in tags if not TAG_RE.fullmatch(t)]
        if bad:
            return None, (f"허용 형식이 아닌 태그 {bad}(허용: [사실-Pk-R1-p.N]·[해석-Pk-L1]·[내글-Pk-M1]·"
                          + ("[빈틈-G1]·" if self.gaps else "") + "[해석]·[제안])")
        kinds, refs = [], []
        for m in map(TAG_RE.fullmatch, tags):
            fk, fi, fp, ik, ii, mk, mi, g = m.groups()
            kinds.append("fact" if fk else "내글" if mk else "빈틈" if g else m.group(0)[1:-1] if not ik else "해석")
            refs.append(("fact", int(fk), fi, int(fp)) if fk else ("해석", int(ik), ii) if ik else ("내글", int(mk), mi) if mk
                        else ("빈틈", g) if g else None)
        if len(set(kinds)) != 1 or (len(tags) > 1 and None in refs):
            return None, f"한 문장에 태그를 섞거나 겹쳐 붙였다 {tags}(같은 종류의 번호 태그끼리만 이어 붙일 수 있다)"
        return kinds[0], [r for r in refs if r]

    def cites(self, unit):
        return PLABEL_RE.search(unit)

    def _resolve(self, i, ref, errors):
        """번호 하나 → 기록할 이름(없는 번호면 None과 오류)."""
        if ref[0] == "빈틈":
            if ref[1] not in self.gaps:
                errors.append(f"{i}행: [빈틈-{ref[1]}]은(는) 이번에 고른 빈틈이 아니다")
                return None
            return ref[1]
        k, rid = ref[1], ref[2]
        name = f"P{k}-{rid}"
        if k not in self.notes:
            errors.append(f"{i}행: P{k}은(는) 고른 논문(P1~P{len(self.notes)})이 아니다")
            return None
        if ref[0] == "내글":
            if (k, rid) not in self.texts:
                errors.append(f"{i}행: [내글-{name}]은(는) 이번에 보낸 내 글이 아니다")
                return None
            return name
        item = self.notes[k].get(rid)
        if item is None:
            errors.append(f"{i}행: {name}이(가) P{k}의 검증 노트에 없다(지어낸 번호)")
            return None
        if ref[0] == "fact":
            if not item["fact"]:
                errors.append(f"{i}행: {name}은(는) 노트의 사실 행이 아니다(해석·AI 한계는 [해석-{name}])")
                return None
            if ref[3] not in item["pages"]:
                errors.append(f"{i}행: [사실-{name}-p.{ref[3]}]의 쪽이 노트의 쪽(p.{','.join(map(str, item['pages']))})과 다르다")
                return None
        for x in [rid, *self.conditions(k, rid)]:
            if x in self.notes[k]:
                self.cited[f"P{k}-{x}"] = {f: self.notes[k][x][f] for f in ("text", "pages", "fact", "result")}
        return name

    def conditions(self, k, rid):
        """그 행이 적어 둔 조건 행 번호."""
        m = COND_RE.search(self.notes[k][rid]["text"])
        return ROW_ID_RE.findall(m.group(1)) if m else []

    def unit(self, i, kind, info, unit, cur, sub, errors, warnings, stats):
        names = [self._resolve(i, r, errors) for r in info]
        for holder in (cur, sub):
            if holder is not None:
                holder.setdefault("refs", [])
                holder["refs"] += [n for n in names if n and n not in holder["refs"]]
                if None in names:
                    holder["bad_refs"] = holder.get("bad_refs", 0) + 1
        if kind == "내글" and None not in names:
            self.my_text(i, info, unit, errors)
        if kind != "fact" or None in names:
            return
        corpus = " ".join(self.notes[r[1]][r[2]][x] for r in info for x in ("text", "quote", "result")).replace(",", "")
        miss = [n for n in ec.fact_numbers(LABEL_NUM_RE.sub(" ", unit)) if not ec.has_number(corpus, n)]
        if miss:
            errors.append(f"{i}행: [사실] 문장의 숫자 {miss}이(가) {', '.join(names)}에 글자 그대로 없다: {unit[:60]!r}")
        for _, k, rid, _ in info:
            ids = self.conditions(k, rid)
            if ids and not any(f"P{k}-{x}" in names for x in ids):
                warnings.append(f"{i}행: P{k}-{rid}의 조건({', '.join(ids)})을 함께 가리키지 않았다(조건 없이 일반화했을 수 있음): {unit[:60]!r}")

    def motivation(self, n, sub, errors):
        refs = sub.get("refs", [])
        if not any(r.startswith("G") for r in refs):
            errors.append(f"아이디어 {n} '동기와 근거'에 출발한 빈틈([빈틈-Gn]) 문장이 없다")
        if not any("-" in r for r in refs):
            errors.append(f"아이디어 {n} '동기와 근거'에 번호로 가리킨 근거([사실-Pk-…]·[해석-Pk-…]·[내글-Pk-…]) 문장이 없다")

    def citations(self, text, errors):
        body = TAG_LIKE_RE.sub(" ", text)
        for k in sorted({int(x) for x in PLABEL_RE.findall(body)}):
            if k not in self.notes:
                errors.append(f"논문 번호 P{k}은(는) 고른 논문(P1~P{len(self.notes)})이 아니다")
        for k, rid in dict.fromkeys(ID_RE.findall(body)):
            known = (int(k), rid) in self.texts if rid[0] == "M" else rid in self.notes.get(int(k), {})
            if not known:
                errors.append(f"P{k}-{rid}이(가) 검증 노트·보낸 내 글에 없다(지어낸 번호)")
        for g in sorted({f"G{x}" for x in GLABEL_RE.findall(body)} - self.gaps) if self.gaps else ():
            errors.append(f"{g}은(는) 이번에 고른 빈틈이 아니다")
        found = {"dois": list(dict.fromkeys(ic.norm_doi(x) for x in ic.DOI_RE.findall(text))), "arxiv": list(dict.fromkeys(ic.ARXIV_RE.findall(text))),
                 "works": list(dict.fromkeys(ic.W_RE.findall(text))), "citekeys": list(dict.fromkeys(CITEKEY_RE.findall(text)))}
        for what, label in (("dois", "DOI"), ("arxiv", "arXiv"), ("works", "OpenAlex ID"), ("citekeys", "citekey")):
            ok = {ic.norm_doi(d) for d in self.allowed.get(what) or ()} if what == "dois" else set(self.allowed.get(what) or ())
            for x in found[what]:
                if x not in ok:
                    errors.append(f"{label} {x}이(가) 고른 논문에 없다(없는 논문을 만들면 실패)")
        if ic.URL_RE.search(text):
            errors.append("링크(http·https)를 쓰지 않는다(지시문)")
        for rx in AUTHOR_RES:
            for name in dict.fromkeys(rx.findall(body)):
                if not re.search(rf"(?<![a-z]){re.escape(name.lower())}(?![a-z])", self.corpus):
                    errors.append(f"저자로 보이는 {name!r}이(가) 보낸 자료에 없다(없는 저자·논문을 만들면 실패)")
        return {"papers": [f"P{k}" for k in sorted({int(x) for x in PLABEL_RE.findall(text)})]} | {k: v for k, v in found.items() if k != "citekeys"}


def check_ideas(text, rules, count):
    """아이디어 글 → ideas_check와 같은 결과 + 아이디어마다 refs, cited(가리킨 번호의 글·쪽)."""
    res = ic.check_ideas(rules.mask(text or ""), {}, None, count, rules=rules)
    for key in ("errors", "warnings"):
        res[key] = [rules.unmask(x) for x in res[key]]
    for idea in res["stats"]["ideas"]:
        idea["title"] = rules.unmask(idea["title"])
    res["stats"]["cited_items"] = rules.cited
    return res


def check_gaps(text, rules):
    """빈틈 글 → {"pass", "errors", "warnings", "stats": {"gaps": [{n, title, text, refs, bad_refs}], "cited_items", "cited"}}."""
    errors, warnings, gaps, cur, title_seen, text = [], [], [], None, False, rules.mask(text or "")
    if not text.strip():
        errors.append("빈 답이다")
    for i, raw in enumerate(text.splitlines(), 1):
        s = ec.COMMENT_SPAN_RE.sub("", raw.strip()).strip()
        if not s or ec.HR_RE.match(s):
            continue
        if s.startswith(("```", "~~~", "|")):
            errors.append(f"{i}행: 표·코드 울타리를 쓰지 않는다: {s[:60]!r}")
            continue
        h = ec.HEADING_RE.match(s)
        if h:
            m = GAP_RE.match(s)
            if TAG_LIKE_RE.search(s):
                errors.append(f"{i}행: 제목에는 태그를 쓰지 않는다: {s[:60]!r}")
            if m:
                cur = {"n": int(m.group(1)), "title": m.group(2).strip()[:200], "line": i, "lines": [s], "labels": [], "refs": [], "evidence": 0, "bad_refs": 0}
                gaps.append(cur)
            elif len(h.group(1)) == 1 and not title_seen and not gaps:
                title_seen = True
            else:
                errors.append(f"{i}행: 정해지지 않은 제목('## 빈틈 k. <제목>'만): {s[:60]!r}")
                cur = None
            continue
        units, errs = ic.units_of_line(s, TAG_LIKE_RE)
        errors += [f"{i}행: {e}" for e in errs]
        if cur is None:
            if units:
                errors.append(f"{i}행: 빈틈 밖에 글이 있다: {s[:60]!r}")
            continue
        cur["lines"].append(s)
        lab = ic.LABEL_RE.match(s)
        label = lab.group(1).strip() if lab else None
        if label not in GAP_LABELS:
            errors.append(f"{i}행: 빈틈 {cur['n']}의 항목은 {', '.join('- ' + x + ':' for x in GAP_LABELS)}만 쓴다: {s[:60]!r}")
        else:
            cur["labels"].append(label)
        for unit, tags in units:
            kind, info = rules.group(tags)
            if kind is None:
                errors.append(f"{i}행: {info}")
                continue
            if ic.ETAL_RE.search(unit) and not rules.cites(unit):
                errors.append(f"{i}행: 'et al.'로 다른 논문을 언급했지만 P 번호가 없다: {unit[:60]!r}")
            if label == "근거":
                cur["evidence"] += bool(info)
                if not info:
                    errors.append(f"{i}행: 빈틈 {cur['n']}의 '근거'는 번호 태그([사실-Pk-…]·[해석-Pk-…]·[내글-Pk-…])로 쓴다: {unit[:60]!r}")
            rules.unit(i, kind, info, unit, cur, None, errors, warnings, {})
    lo, hi = GAP_RANGE
    if not lo <= len(gaps) <= hi:
        errors.append(f"빈틈이 {len(gaps)}개다({lo}~{hi}개, '## 빈틈 k. <제목>')")
    for k, g in enumerate(gaps, 1):
        if g["n"] != k:
            errors.append(f"{g['line']}행: 빈틈 번호가 {g['n']}이다({k}이어야 한다, 1부터 차례로)")
        miss = [x for x in GAP_LABELS if x not in g["labels"]]
        if miss:
            errors.append(f"빈틈 {g['n']}에 항목 {miss}이(가) 없다")
        if "근거" in g["labels"] and not g["evidence"]:
            errors.append(f"빈틈 {g['n']}에 번호로 가리킨 근거가 없다")
    for g in gaps:                                                       # 없는 논문·저자·DOI가 든 빈틈도 다음 단계에 쓰지 않게 센다
        bad = []
        rules.citations("\n".join(g["lines"]), bad)
        g["bad_refs"] += len(bad)
    cited = rules.citations(text, errors)
    return {"pass": not errors, "errors": [rules.unmask(x) for x in errors], "warnings": [rules.unmask(x) for x in warnings],
            "stats": {"gaps": [{"n": g["n"], "title": rules.unmask(g["title"]), "text": rules.unmask("\n".join(g["lines"])), "refs": g["refs"], "bad_refs": g["bad_refs"]} for g in gaps],
                      "cited_items": rules.cited, "cited": cited}}
