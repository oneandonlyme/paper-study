"""해설 노트(paper_run explain 결과) 읽기와 HTML 변환.

입력 계약: paper-pipeline `scripts/explain_check.py` docstring.
  - frontmatter(type: source, kind: paper-explain, citekey, title, pdf, pages, agent, model, created, source_run, check, status)
  - 본문: "# 제목" → 안내 콜아웃(> [!info] …) → "## 1. 기본정보" … "## 8. 내 연구와의 연결" → "## 나의 메모"(빈 사용자 칸)
  - 문장 태그: [사실-p.N] | [해석] | [배경]. N = PDF 물리 쪽(1부터) → PDF 뷰어 쪽 번호로 그대로 쓴다
  - 수식: 문장 안 $…$, 독립 블록 $$ 줄. 표는 파이프 표. 코드 블록·HTML·이미지는 계약상 없다

변환 규칙(서버에서 HTML을 만들고, 브라우저는 수식만 KaTeX로 그린다)
  - 원문 HTML은 그리지 않는다(markdown-it html=False). 이미지 문법은 끈다(외부 주소를 자동으로 불러오지 않게).
  - [사실-p.N] → <button class="ptag ptag-fact" data-page="N">. 쪽 수(frontmatter pages) 밖이면 ptag-bad를 더한다.
  - [해석]·[배경] → 모양이 다른 <span class="ptag ptag-interp|ptag-bg">. 태그 앞 문장 조각은 <span class="sent sent-…">로
    감싸 사실·해석·배경 문장을 구별해 보일 수 있게 한다(굵게·링크 같은 묶음을 가로지르면 감싸지 않는다).
  - 표 행은 태그 칸의 종류로 tr에 row-fact|row-interp|row-bg를 붙인다.
  - $…$ → <span class="math inline">, $$ 블록 → <div class="math block">(내용은 이스케이프). 가격 표기("$5 and $10")를
    수식으로 오인하지 않도록 여는 $ 바로 뒤·닫는 $ 바로 앞 공백, 닫는 $ 바로 뒤 숫자를 허용하지 않는다(pandoc 규칙).
  - "> [!info] …" 콜아웃 → <blockquote class="callout callout-info">.
"""
import datetime
import html
import re

import yaml
from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.dollarmath import dollarmath_plugin

TAG_RE = re.compile(r"\[(?:사실-p\.(\d+)|해석|배경)\]")          # explain_check.TAG_RE와 같은 식(입력 계약)
FM_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
CALLOUT_RE = re.compile(r"^\[!(\w+)\][ \t]*")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
LEAD_PUNCT_RE = re.compile(r"^[\s.,;:!?)\]」』\"'’”…·]+")
WORD_RE = re.compile(r"[0-9A-Za-z가-힣]")
SECTIONS = ["1. 기본정보", "2. 연구 배경", "3. 이론적 배경·용어", "4. 방법", "5. 결과", "6. 핵심 발견", "7. 한계",
            "8. 내 연구와의 연결"]
MEMO = "나의 메모"
REQUIRED_FM = ("type", "kind", "citekey", "title", "pdf", "pages", "agent", "model", "created", "source_run", "check",
               "status")
KIND_LABEL = {"fact": "사실", "interp": "해석", "bg": "배경"}


# ── 태그 ──

def tag_kind(tag_text):
    """태그 글자 → (종류, 쪽). 정규 형식이 아니면 None."""
    m = TAG_RE.fullmatch(tag_text)
    if not m:
        return None
    if m.group(1):
        return "fact", int(m.group(1))
    return ("interp" if tag_text == "[해석]" else "bg"), None


def find_tags(text):
    """본문 속 태그 목록: [{kind, page, start, end, text}]."""
    out = []
    for m in TAG_RE.finditer(text):
        kind, page = tag_kind(m.group(0))
        out.append({"kind": kind, "page": page, "start": m.start(), "end": m.end(), "text": m.group(0)})
    return out


def rendered_tags(text):
    """렌더링에서 실제로 칩이 되는 태그만(코드·수식 안의 태그 모양은 뺀다)."""
    out = []

    def walk(tokens):
        for t in tokens:
            if t.type == "paper_tag":
                out.append({"kind": t.meta["kind"], "page": t.meta["page"], "text": t.content})
            if t.children:
                walk(t.children)

    walk(_MD.parse(text or ""))
    return out


def tag_stats(text, pages=None, tags=None):
    """태그 통계. tags를 주지 않으면 렌더링 기준(rendered_tags)으로 센다."""
    tags = rendered_tags(text) if tags is None else tags
    fact_pages = sorted({t["page"] for t in tags if t["kind"] == "fact"})
    bad = sorted({p for p in fact_pages if not page_ok(p, pages)})
    return {"fact": sum(t["kind"] == "fact" for t in tags), "interp": sum(t["kind"] == "interp" for t in tags),
            "bg": sum(t["kind"] == "bg" for t in tags), "fact_pages": fact_pages, "out_of_range": bad}


def page_ok(page, pages):
    if page is None or page < 1:
        return False
    return not isinstance(pages, int) or pages <= 0 or page <= pages


# ── frontmatter ──

def _json_safe(v):
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    return v


class _Loader(yaml.SafeLoader):
    """별칭(*a)을 받지 않는 SafeLoader. 몇백 바이트의 별칭이 큰 값으로 펼쳐지거나 자기 자신을 가리키지 않게 한다(노트는 별칭을 쓰지 않는다)."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise yaml.YAMLError("별칭(*)은 받지 않음")
        return super().compose_node(parent, index)


def read_frontmatter(text):
    """노트 글 → (frontmatter dict 또는 None, 본문, 오류 문구 또는 None). 줄바꿈은 \\n으로 맞춘다."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    m = FM_RE.match(text)
    if not m:
        return None, text, ("frontmatter 없음" if not text.startswith("---") else "frontmatter가 닫히지 않음")
    try:
        fm = yaml.load(m.group(1), Loader=_Loader)
    except yaml.YAMLError as e:
        return None, text[m.end():], f"frontmatter YAML 오류: {str(e).splitlines()[0]}"
    except (ValueError, TypeError, OverflowError, RecursionError) as e:      # 따옴표 없는 잘못된 날짜, 너무 깊은 값 등
        return None, text[m.end():], f"frontmatter 값 오류: {str(e).splitlines()[0] if str(e) else type(e).__name__}"
    if fm is None:
        fm = {}
    if not isinstance(fm, dict):
        return None, text[m.end():], "frontmatter가 키-값 형식이 아님"
    return _json_safe(fm), text[m.end():], None


def frontmatter_warnings(fm):
    """해설 노트 계약과 다른 점(표시만 하고 화면은 그대로 보여 준다)."""
    if fm is None:
        return []
    warn = [f"frontmatter에 {k} 없음" for k in REQUIRED_FM if k not in fm]
    if fm.get("kind") not in (None, "paper-explain"):
        warn.append(f"kind가 paper-explain이 아님({fm.get('kind')})")
    if "check" in fm and fm.get("check") != "passed":
        warn.append(f"check가 passed가 아님({fm.get('check')})")
    if "pages" in fm and not (isinstance(fm["pages"], int) and not isinstance(fm["pages"], bool) and fm["pages"] > 0):
        warn.append(f"pages가 양의 정수가 아님({fm.get('pages')})")
    return warn


# ── 본문 나누기 ──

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
            if title is None and cur is None and line.startswith("# ") and not pre_has_text(pre):
                title = line[2:].strip()
                continue
            if line.startswith("## "):
                cur = [line[3:].strip(), []]
                sections.append(cur)
                continue
        (cur[1] if cur else pre).append(line)
    return title, "\n".join(pre).strip("\n"), [(h, "\n".join(b).strip("\n")) for h, b in sections]


def pre_has_text(lines):
    return any(l.strip() for l in lines)


# ── Markdown → HTML ──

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


def _render_tag(self, tokens, idx, options, env):
    meta = tokens[idx].meta
    kind, page = meta["kind"], meta["page"]
    if kind == "fact":
        pages = (env or {}).get("pages")
        ok = page_ok(page, pages)
        cls = "ptag ptag-fact" + ("" if ok else " ptag-bad")
        title = f"PDF {page}쪽 보기" if ok else f"쪽 범위 밖(이 PDF는 {pages}쪽)"
        return (f'<button type="button" class="{cls}" data-page="{page}" title="{title}">'
                f'<span class="ptag-k">사실</span>p.{page}</button>')
    title = "AI의 풀이·평가(원문 근거 아님)" if kind == "interp" else "논문 밖 일반 지식(출처 없음)"
    return f'<span class="ptag ptag-{kind}" title="{title}">{KIND_LABEL[kind]}</span>'


def _html_token(content):
    t = Token("html_inline", "", 0)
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


def _wrap_sentences(children):
    """태그 앞 문장 조각을 종류별 span으로 감싼다."""
    out, seg = [], []
    for ch in children:
        if ch.type != "paper_tag":
            seg.append(ch)
            continue
        lead = None
        if seg and seg[0].type == "text":                    # 앞 문장의 마침표·공백은 감싸지 않는다
            m = LEAD_PUNCT_RE.match(seg[0].content)
            if m and m.end() < len(seg[0].content):
                lead = Token("text", "", 0)
                lead.content = m.group(0)
                rest = Token("text", "", 0)
                rest.content = seg[0].content[m.end():]
                seg = [rest] + seg[1:]
        if lead:
            out.append(lead)
        if seg and _balanced(seg) and _visible(seg):
            out += [_html_token(f'<span class="sent sent-{ch.meta["kind"]}">'), *seg, _html_token("</span>")]
        else:
            out += seg
        out.append(ch)
        seg = []
    return out + seg


def _post_process(state):
    tokens = state.tokens
    row_open, row_kind = None, None
    quotes = []                                              # 열린 blockquote마다 콜아웃인지(콜아웃 안 문장은 감싸지 않는다)
    for i, tok in enumerate(tokens):
        if tok.type == "blockquote_close" and quotes:
            quotes.pop()
        if tok.type == "tr_open":
            row_open, row_kind = tok, None
        elif tok.type == "tr_close" and row_open is not None:
            if row_kind:
                row_open.attrSet("class", f"row-{row_kind}")
            row_open = None
        elif tok.type == "blockquote_open" and i + 2 < len(tokens) and tokens[i + 1].type == "paragraph_open" \
                and tokens[i + 2].type == "inline":
            kids = tokens[i + 2].children or []
            if kids and kids[0].type == "text":
                m = CALLOUT_RE.match(kids[0].content)
                if m:
                    kids[0].content = kids[0].content[m.end():]
                    tok.attrSet("class", f"callout callout-{m.group(1).lower()}")
        if tok.type == "blockquote_open":
            quotes.append((tok.attrGet("class") or "").startswith("callout"))
        if tok.type == "inline" and tok.children and any(c.type == "paper_tag" for c in tok.children):
            if row_open is not None and row_kind is None:
                row_kind = next(c.meta["kind"] for c in tok.children if c.type == "paper_tag")
            if not any(quotes):
                tok.children = _wrap_sentences(tok.children)


def _render_link_open(self, tokens, idx, options, env):
    tok = tokens[idx]
    href = tok.attrGet("href") or ""
    if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I):          # 바깥 주소는 새 창(클릭할 때만 열린다)
        tok.attrSet("target", "_blank")
        tok.attrSet("rel", "noopener noreferrer")
    return self.renderToken(tokens, idx, options, env)


def _math_renderer(content, token_meta):
    return html.escape(content)


def build_markdown():
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.disable("image")
    dollarmath_plugin(md, allow_labels=False, allow_space=False, allow_digits=False, double_inline=True)
    md.inline.ruler.before("link", "paper_tag", _tag_rule)
    md.add_render_rule("paper_tag", _render_tag)
    md.add_render_rule("link_open", _render_link_open)
    md.core.ruler.push("paper_post", _post_process)
    return md


_MD = build_markdown()


def render_markdown(text, pages=None):
    return _MD.render(text or "", {"pages": pages})


def render_note(text):
    """노트 글 → 화면용 dict(frontmatter, 경고, 제목, 머리말 HTML, 절 목록, 태그 통계)."""
    fm, body, fm_error = read_frontmatter(text)
    warnings = ([fm_error] if fm_error else []) + frontmatter_warnings(fm)
    pages = (fm or {}).get("pages")
    pages = pages if isinstance(pages, int) and not isinstance(pages, bool) and pages > 0 else None
    title, preface, sections = split_body(body)
    out_sections, seen = [], []
    for n, (heading, md_text) in enumerate(sections, 1):
        memo = heading == MEMO
        seen.append(heading)
        stats = tag_stats(md_text, pages)
        out_sections.append({
            "id": "memo" if memo else f"s{n}", "heading": heading, "memo": memo,
            "html": render_markdown(md_text, pages), "empty": not re.sub(r"<!--.*?-->", "", md_text, flags=re.S).strip(),
            "counts": {k: stats[k] for k in ("fact", "interp", "bg")},
        })
    expected = SECTIONS + [MEMO]
    if seen != expected:
        missing = [h for h in expected if h not in seen]
        extra = [h for h in seen if h not in expected]
        warnings.append("절 구성이 해설 노트 형식과 다름" + (f" · 없음: {', '.join(missing)}" if missing else "")
                        + (f" · 추가: {', '.join(extra)}" if extra else ""))
    memo_sec = next((s for s in out_sections if s["memo"]), None)
    if memo_sec and not memo_sec["empty"]:
        warnings.append("'나의 메모' 절에 내용이 있음(사용자 칸)")
    all_text = "\n".join(t for _, t in sections)
    stats = tag_stats(all_text, pages)
    if stats["out_of_range"]:
        warnings.append(f"쪽 범위 밖 [사실] 태그: p.{', p.'.join(map(str, stats['out_of_range']))}")
    return {"frontmatter": fm, "warnings": warnings, "title": title or (fm or {}).get("title"),
            "preface_html": render_markdown(preface, pages), "sections": out_sections, "stats": stats, "pages": pages}
