"""해설 노트의 문장 번호와 핵심 표시 답의 규칙을 정하는 한 곳.

paper-pipeline(scripts/paper_run.py keypoints)과 paper-workspace(app/notes.py)가 이 모듈의 같은 파서·같은 함수로 번호를 매긴다.
그래서 실행기가 AI에 보인 번호와 화면의 번호는 늘 같은 문장이다(두 프로젝트의 시험이 묶는다).

문장(단위): 태그 묶음 앞의 글. explain_check.units_of_line과 같은 뜻이고, 화면이 <span class="sent">로 감싸던 조각과 같다.
  - 태그 묶음 = [사실-p.N]·[해석]·[배경]이 공백·쉼표로만 이어진 것(GAP_RE, explain_check.GROUP_GAP_RE와 같은 식).
  - 앞 문장의 마침표·공백은 빼고, 굵게·링크 같은 묶음을 가로지르거나 글자가 없으면 문장으로 보지 않는다.
  - 번호는 1~8절에서 나온 순서대로 1, 2, …(절이 바뀌어도 이어 센다). 안내 콜아웃(> [!info]) 안·표 칸·제목 줄·머리말·
    "나의 메모" 절의 문장에는 번호를 매기지 않는다(고를 수 없다).
답(AI가 낸 JSON): {"summary": {"problem"|"method"|"result"|"caution"|"use": 번호 또는 null}, "body": [번호…]}.
  글은 받지 않는다. 화면에 보이는 핵심 문장은 늘 노트의 그 문장 그대로다(check_answer).
"""
import re

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.dollarmath import dollarmath_plugin

FORMAT = "paper-keypoints/1"
TAG_RE = re.compile(r"\[(?:사실-p\.(\d+)|해석|배경)\]")          # explain_check.TAG_RE와 같은 식(입력 계약)
FM_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
CALLOUT_RE = re.compile(r"^\[!(\w+)\][ \t]*")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
# 앞 문장 끝 부호. " '는 태그 바로 뒤에 붙었을 때만 닫는 따옴표다(공백·줄바꿈·문단 첫머리 뒤면 다음 문장을 연다).
# explain_check는 판정만 하므로 따옴표를 모두 벗기는 식을 그대로 둔다
LEAD_PUNCT_RE = re.compile(r"^(?:[\s.,;:!?)\]」』’”…·]|(?<!\s)[\"'])+")
LEAD_OPEN_RE = re.compile(r"^[\s.,;:!?)\]」』’”…·]+")
WORD_RE = re.compile(r"[0-9A-Za-z가-힣]")
GAP_RE = re.compile(r"[\s,]*")
SECTIONS = ["1. 기본정보", "2. 연구 배경", "3. 이론적 배경·용어", "4. 방법", "5. 결과", "6. 핵심 발견", "7. 한계",
            "8. 내 연구와의 연결"]
MEMO = "나의 메모"
# 핵심 요약 칸: (키, 화면 이름, 고를 수 있는 절, [사실] 문장만)
SLOTS = (("problem", "무슨 문제인가", (2,), True), ("method", "무엇을 했나", (4,), True), ("result", "결과는", (5, 6), True),
         ("caution", "주의할 점", (7,), False), ("use", "내 연구에 쓸 것", (8,), False))
METHOD_FALLBACK = (1, 2)                                        # 4절에 고를 문장이 없을 때만
MAX_PER_SECTION = 2                                             # 절마다 표시 문장(요약 포함)
MAX_MARKS = 12                                                  # 노트 전체 표시 문장(요약 포함)
MAX_FILE_BYTES = 256 * 1024                                     # 결과 파일 하나의 읽기 상한(번호 몇 개와 기록뿐이다)
RECENT_FILES = 50                                               # run 하나에서 최근 것부터 볼 결과 파일 수


def tag_kind(tag_text):
    """태그 글자 → (종류, 쪽). 정규 형식이 아니면 None."""
    m = TAG_RE.fullmatch(tag_text)
    if not m:
        return None
    if m.group(1):
        return "fact", int(m.group(1))
    return ("interp" if tag_text == "[해석]" else "bg"), None


# ── 본문 나누기 ──

def body_of(text):
    """노트 글 → frontmatter를 뺀 본문(줄바꿈은 \\n). 웹 notes.read_frontmatter와 같은 규칙."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    m = FM_RE.match(text)
    return text[m.end():] if m else text


def split_body(body):
    """본문 → (제목, 머리말 Markdown, [(절 제목, 절 Markdown)]). 코드 울타리·$$ 블록 안의 '## '는 절로 보지 않는다."""
    title, pre, sections = None, [], []
    cur = None
    in_fence = in_math = False
    for line in body.split("\n"):
        s = line.strip()
        special = in_fence or in_math                        # 울타리·수식 블록 안(또는 그 경계) 줄은 제목으로 보지 않는다
        if not in_math and FENCE_RE.match(line):
            in_fence, special = not in_fence, True
        elif not in_fence:
            if in_math:
                in_math = not s.endswith("$$")
            elif s.startswith("$$"):
                in_math, special = not (len(s) > 4 and s.endswith("$$")), True
        if not special:
            if title is None and cur is None and line.startswith("# ") and not any(l.strip() for l in pre):
                title = line[2:].strip()
                continue
            if line.startswith("## "):
                cur = [line[3:].strip(), []]
                sections.append(cur)
                continue
        (cur[1] if cur else pre).append(line)
    return title, "\n".join(pre).strip("\n"), [(h, "\n".join(b).strip("\n")) for h, b in sections]


# ── 파서(웹은 이 파서에 그리기 규칙만 더한다) ──

def _tag_rule(state, silent):
    if state.src[state.pos] != "[":
        return False
    m = TAG_RE.match(state.src, state.pos)
    if not m or m.end() > state.posMax:
        return False
    if not silent:
        kind, page = tag_kind(m.group(0))
        tok = state.push("paper_tag", "", 0)
        tok.content = m.group(0)
        tok.meta = {"kind": kind, "page": page}
    state.pos = m.end()
    return True


def _text(content):
    t = Token("text", "", 0)
    t.content = content
    return t


def _balanced(seg):
    depth = 0
    for t in seg:
        depth += t.nesting
        if depth < 0:
            return False
    return depth == 0


def _visible(seg):
    return any(t.type in ("text", "code_inline", "math_inline") and WORD_RE.search(t.content or "") for t in seg)


def _gap(seg):
    return all(t.type == "text" for t in seg) and GAP_RE.fullmatch("".join(t.content for t in seg))


def _units(children, env, numbered):
    """inline 자식 → 문장마다 paper_unit_open·close로 감싼 새 목록. 태그 묶음의 쪽을 그 문장 meta에 모은다."""
    out, seg, units, last = [], [], [], None             # last: 바로 앞 태그가 닫은 문장(묶음이 이어지면 쪽을 더한다)
    after = False                                          # seg가 태그 바로 뒤에서 시작한다
    for ch in children:
        if ch.type != "paper_tag":
            seg.append(ch)
            continue
        if last is not None and _gap(seg):                  # 같은 묶음의 다음 태그
            if ch.meta["kind"] == "fact" and last["kind"] == "fact":
                last["pages"].append(ch.meta["page"])
            else:
                last["mixed"] = True                          # 점검을 통과한 노트에는 없다(고를 수 없게 둔다)
            out += seg + [ch]
            seg = []
            continue
        lead = LEAD_PUNCT_RE if after else LEAD_OPEN_RE
        while seg and (seg[0].type in ("softbreak", "hardbreak")   # 앞 문장의 마침표·공백·줄바꿈은 감싸지 않는다
                       or seg[0].type == "text" and lead.fullmatch(seg[0].content)) and len(seg) > 1:
            out.append(seg.pop(0))
            lead = LEAD_OPEN_RE                                 # 태그에서 떨어졌다
        if seg and seg[0].type == "text":
            m = lead.match(seg[0].content)
            if m and m.end() < len(seg[0].content):
                out.append(_text(m.group(0)))
                seg = [_text(seg[0].content[m.end():])] + seg[1:]
        last = None
        if seg and _balanced(seg) and _visible(seg):
            meta = {"kind": ch.meta["kind"], "pages": [ch.meta["page"]] if ch.meta["kind"] == "fact" else [],
                    "n": None, "section": env.get("section")}
            opener, closer = Token("paper_unit_open", "span", 1), Token("paper_unit_close", "span", -1)
            opener.meta = closer.meta = meta
            out += [opener, *seg, closer]
            units.append(meta)
            last = meta
        else:
            out += seg
        out.append(ch)
        seg, after = [], True
    if numbered:
        for meta in units:
            if not meta.pop("mixed", False):
                env["unit_n"] += 1
                meta["n"] = env["unit_n"]
    return out + seg


def _annotate(state):
    """콜아웃 표시와 문장 단위. 번호는 env에 unit_n이 있을 때만(note_sections가 1~8절에 넣는다)."""
    env = state.env if isinstance(state.env, dict) else {}
    numbering = isinstance(env.get("unit_n"), int)
    tokens = state.tokens
    quotes, table = [], 0                                    # 열린 blockquote마다 콜아웃인지(콜아웃 안 문장은 감싸지 않는다)
    for i, tok in enumerate(tokens):
        if tok.type == "blockquote_close" and quotes:
            quotes.pop()
        elif tok.type == "blockquote_open":
            callout = False
            if i + 2 < len(tokens) and tokens[i + 1].type == "paragraph_open" and tokens[i + 2].type == "inline":
                kids = tokens[i + 2].children or []
                m = CALLOUT_RE.match(kids[0].content) if kids and kids[0].type == "text" else None
                if m:
                    kids[0].content = kids[0].content[m.end():]
                    tok.attrSet("class", f"callout callout-{m.group(1).lower()}")
                    callout = True
            quotes.append(callout)
        elif tok.type in ("table_open", "table_close"):
            table += 1 if tok.type == "table_open" else -1
        elif tok.type == "inline" and tok.children and not any(quotes) \
                and any(c.type == "paper_tag" for c in tok.children):
            heading = i > 0 and tokens[i - 1].type == "heading_open"
            tok.children = _units(tok.children, env, numbering and not table and not heading)


def parser():
    """노트 Markdown 파서(그리기 규칙 없음). 원문 HTML·이미지 끔, 표·취소선·$수식$·문장 태그."""
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.disable("image")
    # 가격 표기("$5 and $10")를 수식으로 보지 않게: 여는 $ 바로 뒤·닫는 $ 바로 앞 공백, 닫는 $ 바로 뒤 숫자 금지(pandoc 규칙)
    dollarmath_plugin(md, allow_labels=False, allow_space=False, allow_digits=False, double_inline=True)
    md.inline.ruler.before("link", "paper_tag", _tag_rule)
    md.core.ruler.push("paper_units", _annotate)
    return md


_PARSER = parser()


def note_sections(body, md=None, env=None):
    """본문 → (제목, 머리말 Markdown, [{"heading", "number", "memo", "md", "tokens", "env"}]).
    md: 이 모듈의 parser()에 그리기 규칙만 더한 것(웹). env: 절마다 넣을 값(웹의 쪽 수 등). 번호는 1~8절에서 이어 센다."""
    md = md or _PARSER
    title, preface, sections = split_body(body)
    out, n = [], 0
    for heading, src in sections:
        number = SECTIONS.index(heading) + 1 if heading in SECTIONS else None
        e = dict(env or {}) | ({"unit_n": n, "section": number} if number else {})
        tokens = md.parse(src, e)
        n = e.get("unit_n", n)
        out.append({"heading": heading, "number": number, "memo": heading == MEMO, "md": src, "tokens": tokens, "env": e})
    return title, preface, out


def unit_spans(tokens):
    """절 토큰 → [(meta, 문장 안 토큰 목록)] (번호가 있는 문장만, 나온 순서)."""
    out = []
    for tok in tokens:
        kids = tok.children or []
        for i, ch in enumerate(kids):
            if ch.type == "paper_unit_open" and ch.meta.get("n"):
                j = next(k for k in range(i + 1, len(kids)) if kids[k].type == "paper_unit_close" and kids[k].meta is ch.meta)
                out.append((ch.meta, kids[i + 1:j]))
    return out


def plain(seg):
    """문장 토큰 → AI에 보일 글(수식은 $…$, 코드는 `…`, 굵게·링크 표시는 뺀다)."""
    parts = []
    for t in seg:
        if t.type == "text":
            parts.append(t.content)
        elif t.type == "code_inline":
            parts.append(f"`{t.content}`")
        elif t.type == "math_inline":
            parts.append(f"${t.content}$")
        elif t.type == "math_inline_double":
            parts.append(f"$${t.content}$$")
        elif t.type in ("softbreak", "hardbreak"):
            parts.append(" ")
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def note_units(text):
    """노트 글(frontmatter 포함) → [{"n", "section", "kind", "pages", "text"}] (고를 수 있는 문장, 번호 순)."""
    _, _, sections = note_sections(body_of(text))
    return [{"n": m["n"], "section": m["section"], "kind": m["kind"], "pages": list(m["pages"]), "text": plain(seg)}
            for sec in sections for m, seg in unit_spans(sec["tokens"])]


# ── 답 검사 ──

def _number(v):
    return isinstance(v, int) and not isinstance(v, bool)


def check_answer(answer, units):
    """AI 답(JSON 값) → (고른 번호 {"summary": {키: 번호|None}, "body": [번호…]} 또는 None, 오류 목록).
    없는 번호·중복·상한 초과·절 범위 밖·[사실]이 아닌 앞 세 칸·다른 키·글은 모두 오류다(하나라도 있으면 None)."""
    keys = [s[0] for s in SLOTS]
    if not isinstance(answer, dict) or set(answer) != {"summary", "body"}:
        got = f"키 {len(answer)}개인 객체" if isinstance(answer, dict) else type(answer).__name__   # 답의 글은 오류에 옮기지 않는다
        return None, [f"답은 summary·body 두 키만 있는 JSON 객체여야 한다(받은 것: {got})"]
    summary, body = answer["summary"], answer["body"]
    errors = []
    if not isinstance(summary, dict) or set(summary) != set(keys):
        errors.append(f"summary는 {'·'.join(keys)} 다섯 키만 있는 객체여야 한다")
    if not isinstance(body, list):
        errors.append("body는 번호 목록이어야 한다")
    if errors:
        return None, errors
    by_n = {u["n"]: u for u in units}
    has4 = any(u["section"] == 4 for u in units)

    def known(v, where):
        if not _number(v):
            errors.append(f"{where}: 번호는 정수여야 한다(받은 것: {type(v).__name__})")
        elif v not in by_n:
            errors.append(f"{where}: 없는 번호 {v}")
        else:
            return True
        return False

    picks = {}
    for key, label, secs, fact_only in SLOTS:
        v = summary[key]
        picks[key] = None
        if v is None or not known(v, f"summary.{key}({label})"):
            continue
        u = by_n[v]
        allowed = METHOD_FALLBACK if key == "method" and not has4 else secs
        if u["section"] not in allowed:
            errors.append(f"summary.{key}({label}): {v}번은 {u['section']}절 문장이다({'·'.join(map(str, allowed))}절에서만 고른다)")
        if fact_only and u["kind"] != "fact":
            errors.append(f"summary.{key}({label}): {v}번은 [사실] 문장이 아니다(앞 세 칸은 [사실] 문장만)")
        picks[key] = v
    chosen = [v for v in picks.values() if v is not None]
    if len(set(chosen)) != len(chosen):
        errors.append("summary의 두 칸에 같은 번호를 골랐다")
    extra = []
    for i, v in enumerate(body):
        if not known(v, f"body[{i}]"):
            continue
        if by_n[v]["section"] == 1:
            errors.append(f"body[{i}]: {v}번은 1절 문장이다(본문 핵심은 2~8절에서 고른다)")
        if v in extra or v in chosen:
            errors.append(f"body[{i}]: {v}번을 두 번 골랐다(summary에 고른 번호는 body에 다시 넣지 않는다)")
        extra.append(v)
    marks = set(chosen) | set(extra)
    if len(marks) > MAX_MARKS:
        errors.append(f"표시 문장은 summary와 body를 합쳐 {MAX_MARKS}개까지다({len(marks)}개)")
    per = {}
    for v in marks:
        if v in by_n:
            per[by_n[v]["section"]] = per.get(by_n[v]["section"], 0) + 1
    errors += [f"{s}절에 {c}문장을 골랐다(절마다 summary와 body를 합쳐 {MAX_PER_SECTION}문장까지)"
               for s, c in sorted(per.items()) if c > MAX_PER_SECTION]
    return (None, errors) if errors else ({"summary": picks, "body": extra}, [])


def marked(picks):
    """고른 번호 → 본문에 표시할 번호 집합(요약 문장도 본문에 표시한다)."""
    return {v for v in picks["summary"].values() if v is not None} | set(picks["body"])


def stored_picks(doc, run_id, digest, units):
    """결과 파일 내용 → 지금 노트(sha256 digest, 문장 units)에 쓸 수 있는 성공 결과면 고른 번호, 아니면 None.
    웹 화면(표시)과 실행기(같은 노트면 다시 부르지 않음)가 같은 판정을 쓴다."""
    if (not isinstance(doc, dict) or doc.get("format") != FORMAT or doc.get("run_id") != run_id
            or doc.get("note_sha256") != digest or doc.get("status") != "ok"):
        return None
    picks, errors = check_answer({"summary": doc.get("summary"), "body": doc.get("body")}, units)
    return None if errors else picks
