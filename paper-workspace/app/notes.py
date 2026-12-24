"""해설 노트(paper_run explain 결과) 읽기와 HTML 변환.

입력 계약: paper-pipeline `scripts/explain_check.py` docstring.
  - frontmatter(type: source, kind: paper-explain, citekey, title, pdf, pages, agent, model, created, source_run, check, status)
  - 본문: "# 제목" → 안내 콜아웃(> [!info] …) → "## 1. 기본정보" … "## 8. 내 연구와의 연결" → "## 나의 메모"(빈 사용자 칸)
  - 문장 태그: [사실-p.N] | [해석] | [배경]. N = PDF 물리 쪽(1부터) → PDF 뷰어 쪽 번호로 그대로 쓴다
  - 수식: 문장 안 $…$, 독립 블록 $$ 줄. 표는 파이프 표. 코드 블록·HTML·이미지는 계약상 없다

변환 규칙(서버에서 HTML을 만들고, 브라우저는 수식만 KaTeX로 그린다). 파서·문장 번호는 config/paper_keypoints.py(실행기와 같은 것)
  - 원문 HTML은 그리지 않는다(markdown-it html=False). 이미지 문법은 끈다(외부 주소를 자동으로 불러오지 않게).
  - [사실-p.N] → <button class="ptag ptag-fact" data-page="N">p.N</button>. 쪽 수(frontmatter pages) 밖이면 ptag-bad를 더한다.
  - [해석]·[배경] → 문장마다 <span class="ptag ptag-interp|ptag-bg">AI 해석|배경</span>. 태그 앞 문장은 <span class="sent sent-…">로
    감싸고 번호(data-n)를 단다. 핵심 표시(keys)에 든 번호는 <mark class="sent … kp">로 감싼다.
  - 문단(맨 바깥 <p>)은 화면에서만 나눈다: 핵심 문장 앞뒤, 문장 종류(사실·해석·배경)가 바뀌는 곳, 세 문장마다. 나눈 자리와 문단 끝의
    마침표만 남은 조각은 그리지 않는다. 한 문단(목록 항목)에서 같은 쪽 [사실] 문장이 이어지면 쪽 표시는 끝에 한 번만 둔다.
  - 나누지 않는 줄(목록 항목·인용 안 문단)에 핵심 문장이 있으면, 핵심 아닌 문장을 앞 조각·표지와 함께 <span class="kp-x">로
    감싼다(핵심만 보기에서 숨긴다. 전체 보기는 그대로). 항목 첫머리 굵은 라벨("**말**:")은 감싸지 않고 남긴다.
  - 표 행은 태그 칸의 종류로 tr에 row-fact|row-interp|row-bg를 붙인다.
  - $…$ → <span class="math inline">, 문장 안 $$…$$ → <span class="math inline double">(<p>·<mark> 안에 들어가게. 따로 줄은 CSS),
    $$ 블록 → <div class="math block">(내용은 이스케이프). 가격 표기("$5 and $10")를
    수식으로 오인하지 않도록 여는 $ 바로 뒤·닫는 $ 바로 앞 공백, 닫는 $ 바로 뒤 숫자를 허용하지 않는다(pandoc 규칙).
  - "> [!info] …" 콜아웃 → <blockquote class="callout callout-info">.
"""
import datetime
import html
import re

import yaml
from markdown_it.token import Token

from . import config  # noqa: F401  config/를 import 경로에 넣는다(paper_keypoints)
import paper_keypoints as kp  # noqa: E402

TAG_RE = kp.TAG_RE                                           # explain_check.TAG_RE와 같은 식(입력 계약)
FM_RE = kp.FM_RE
SECTIONS, MEMO = kp.SECTIONS, kp.MEMO
REQUIRED_FM = ("type", "kind", "citekey", "title", "pdf", "pages", "agent", "model", "created", "source_run", "check",
               "status")
KIND_LABEL = {"fact": "사실", "interp": "AI 해석", "bg": "배경"}
KIND_TITLE = {"interp": "AI의 풀이·평가(원문 근거 아님)", "bg": "논문 밖 일반 지식(출처 없음)"}
DROP_RE = re.compile(r"\s*\.?\s*")                           # 문단을 나눈 자리·문단 끝에서 그리지 않는 조각
LABEL_RE = re.compile(r"\s*[:：]\s*")                          # 항목 첫머리 굵은 라벨 뒤의 쌍점
PER_PARAGRAPH = 3                                            # 화면 문단 하나의 문장 수 상한


# ── 태그 ──

tag_kind = kp.tag_kind                                       # 태그 글자 → (종류, 쪽). 정규 형식이 아니면 None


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

split_body = kp.split_body                                   # 본문 → (제목, 머리말, [(절 제목, 절 Markdown)])


# ── Markdown → HTML ──

def tag_html(kind, page, pages=None):
    """태그 하나의 화면 표시(본문·핵심 요약 공용). [사실]은 PDF로 가는 단추, [해석]·[배경]은 글자 표지."""
    if kind == "fact":
        ok = page_ok(page, pages)
        cls = "ptag ptag-fact" + ("" if ok else " ptag-bad")
        title = f"PDF {page}쪽 보기" if ok else f"쪽 범위 밖(이 PDF는 {pages}쪽)"
        return f'<button type="button" class="{cls}" data-page="{page}" title="{title}" aria-label="사실, {title}">p.{page}</button>'
    return f'<span class="ptag ptag-{kind}" title="{KIND_TITLE[kind]}">{KIND_LABEL[kind]}</span>'


def _render_tag(self, tokens, idx, options, env):
    meta = tokens[idx].meta
    return tag_html(meta["kind"], meta["page"], (env or {}).get("pages"))


def _key(meta, env):
    return meta.get("n") is not None and meta["n"] in ((env or {}).get("keys") or ())


def _render_unit_open(self, tokens, idx, options, env):
    meta = tokens[idx].meta
    n = f' data-n="{meta["n"]}"' if meta.get("n") is not None else ""
    if _key(meta, env):
        return f'<mark class="sent sent-{meta["kind"]} kp"{n}>'
    return f'<span class="sent sent-{meta["kind"]}"{n}>'


def _render_unit_close(self, tokens, idx, options, env):
    return "</mark>" if _key(tokens[idx].meta, env) else "</span>"


def _items(children):
    """문장으로 감싼 inline 자식 → ([{"lead", "unit", "tags", "meta"}], 끝 조각) 또는 None(문장 밖 태그가 있어 나누지 않는다)."""
    items, glue, i, n = [], [], 0, len(children)
    while i < n:
        c = children[i]
        if c.type == "paper_tag":
            return None
        if c.type != "paper_unit_open":
            glue.append(c)
            i += 1
            continue
        j = next(k for k in range(i + 1, n) if children[k].type == "paper_unit_close" and children[k].meta is c.meta)
        k = j + 1
        while k < n and children[k].type == "paper_tag" or (k + 1 < n and children[k].type == "text"
                                                            and kp.GAP_RE.fullmatch(children[k].content)
                                                            and children[k + 1].type == "paper_tag" and k > j + 1):
            k += 1
        items.append({"lead": glue, "unit": children[i:j + 1], "tags": children[j + 1:k], "meta": c.meta})
        glue, i = [], k
    return items, glue


def _text(content):
    t = Token("text", "", 0)
    t.content = content
    return t


def _label(piece):
    """나누지 않는 줄의 첫 조각 → (첫머리 굵은 라벨 "**말**:" 토큰, 나머지). 라벨이 없으면 ([], piece)."""
    i = 1
    while i < len(piece) and piece[i].type == "text" and not piece[i].content:   # 파서가 둔 빈 글 조각
        i += 1
    if piece[0].type != "paper_unit_open" or i >= len(piece) or piece[i].type != "strong_open":
        return [], piece
    j = next((k for k in range(i + 1, len(piece)) if piece[k].type == "strong_close"), None)
    m = j is not None and j + 1 < len(piece) and piece[j + 1].type == "text" and LABEL_RE.match(piece[j + 1].content)
    if not m:
        return [], piece
    rest = piece[j + 1].content[m.end():]
    return piece[i:j + 1] + [_text(m.group(0))], [piece[0]] + ([_text(rest)] if rest else []) + piece[j + 2:]


def _hidden(piece):
    """핵심만 보기에서 숨길 조각 → <span class="kp-x">로 감싼 토큰(열고 닫는 것이 맞지 않으면 그대로)."""
    if sum(t.nesting for t in piece):
        return piece
    opener, closer = Token("kp_hide_open", "span", 1), Token("kp_hide_close", "span", -1)
    opener.attrSet("class", "kp-x")
    return [opener, *piece, closer]


def _drop(tokens):
    """나눈 자리·문단 끝 조각: 공백·줄바꿈·마침표 하나뿐이면 빼고, 그 밖(닫는 괄호 등)은 앞뒤 공백만 뺀다."""
    if not all(t.type in ("text", "softbreak", "hardbreak") for t in tokens):
        return tokens
    joined = "".join(t.content if t.type == "text" else " " for t in tokens)
    if DROP_RE.fullmatch(joined):
        return []
    t = Token("text", "", 0)
    t.content = joined.strip()
    return [t]


def _layout(children, keys, split):
    """inline 자식 → 화면 문단마다의 자식 목록(split이 아니면 하나). 같은 쪽 [사실] 문장이 이어지면 앞 문장의 쪽 표시를 뺀다."""
    parsed = _items(children)
    if not parsed or not parsed[0]:
        return [children]
    items, tail = parsed
    for it in items:
        it["key"] = it["meta"].get("n") is not None and it["meta"]["n"] in keys
    wrap = not split and any(it["key"] for it in items)          # 나누지 않는 줄에 핵심 문장이 있다
    chunks = []
    for it in items:
        prev = chunks[-1][-1] if chunks else None
        if not chunks or split and (it["key"] or prev["key"] or it["meta"]["kind"] != prev["meta"]["kind"]
                                    or len(chunks[-1]) >= PER_PARAGRAPH):
            chunks.append([])
        chunks[-1].append(it)
    out = []
    for ci, chunk in enumerate(chunks):
        kids = []
        for ii, it in enumerate(chunk):
            nxt = chunk[ii + 1] if ii + 1 < len(chunk) else None
            hide = (nxt is not None and not it["key"] and not nxt["key"] and it["meta"]["kind"] == nxt["meta"]["kind"] == "fact"
                    and it["meta"]["pages"] == nxt["meta"]["pages"])
            lead = [] if ii == 0 and ci > 0 else it["lead"]            # 나눈 자리의 앞 조각은 앞 문단 끝으로 옮겼다
            unit = list(it["unit"])
            if hide and len(unit) > 2 and unit[-2].type == "text":       # "문장 [사실-p.1]. 다음" → "문장. 다음"
                unit[-2] = _text(unit[-2].content.rstrip())
            piece = unit + ([] if hide else it["tags"])
            if not wrap:
                kids += lead + piece
                continue
            # 다음 문장 앞 조각(". ")은 이 문장의 끝이다: 문장·표지와 한 덩어리로 두고, 핵심이 아니면 함께 숨긴다(첫머리 라벨은 남김)
            kids += lead if ii == 0 else []
            piece += nxt["lead"] if nxt is not None else []
            if not it["key"]:
                label, piece = _label(piece) if ii == 0 else ([], piece)
                piece = label + _hidden(piece)
            kids += piece
        if ci + 1 < len(chunks):                                       # 다음 문단 첫 조각의 닫는 괄호 등은 이 문단 끝에 둔다
            kids += _drop(chunks[ci + 1][0]["lead"])
        out.append(kids)
    out[-1] += _drop(tail)
    return out


def _post_process(state):
    tokens, keys = state.tokens, (state.env or {}).get("keys") or set()
    row_open, row_kind = None, None
    for tok in tokens:
        if tok.type == "tr_open":
            row_open, row_kind = tok, None
        elif tok.type == "tr_close" and row_open is not None:
            if row_kind:
                row_open.attrSet("class", f"row-{row_kind}")
            row_open = None
        elif tok.type == "inline" and row_open is not None and row_kind is None and tok.children:
            row_kind = next((c.meta["kind"] for c in tok.children if c.type == "paper_tag"), None)
    out = []
    for i, tok in enumerate(tokens):                                   # 문단 나누기(맨 바깥 문단만)·쪽 표시 합치기
        p_open = out[-1] if out and out[-1].type == "paragraph_open" else None
        if p_open is None or tok.type != "inline" or not any(c.type == "paper_unit_open" for c in tok.children or ()):
            out.append(tok)
            continue
        chunks = _layout(tok.children, keys, split=p_open.level == 0 and not p_open.hidden)
        for ci, kids in enumerate(chunks):
            if ci:
                close, again = Token("paragraph_close", "p", -1), Token("paragraph_open", "p", 1)
                for t in (close, again):
                    t.level, t.block = p_open.level, True
                out += [close, again]
            part = Token("inline", "", 0)
            part.children, part.level, part.map = kids, tok.level, tok.map
            out.append(part)
    state.tokens = out


def _render_link_open(self, tokens, idx, options, env):
    tok = tokens[idx]
    href = tok.attrGet("href") or ""
    if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I):          # 바깥 주소는 새 창(클릭할 때만 열린다)
        tok.attrSet("target", "_blank")
        tok.attrSet("rel", "noopener noreferrer")
    return self.renderToken(tokens, idx, options, env)


def _render_math_double(self, tokens, idx, options, env):
    # 문장 안 $$…$$: 플러그인 기본 <div>는 브라우저가 <p>·<mark>를 그 앞에서 닫아 문장·표지가 갈라진다
    return f'<span class="math inline double">{html.escape(tokens[idx].content.strip())}</span>'


def build_markdown():
    md = kp.parser()                                         # 실행기(paper_run keypoints)와 같은 파서·문장 번호
    md.add_render_rule("math_inline_double", _render_math_double)
    md.add_render_rule("paper_tag", _render_tag)
    md.add_render_rule("paper_unit_open", _render_unit_open)
    md.add_render_rule("paper_unit_close", _render_unit_close)
    md.add_render_rule("link_open", _render_link_open)
    md.core.ruler.push("paper_post", _post_process)
    return md


_MD = build_markdown()


def render_markdown(text, pages=None, keys=None):
    return _MD.render(text or "", {"pages": pages, "keys": set(keys or ())})


def _render_tokens(tokens, env):
    return _MD.renderer.render(tokens, _MD.options, env)


def render_note(text, keys=(), want=()):
    """노트 글 → 화면용 dict(frontmatter, 경고, 제목, 머리말 HTML, 절 목록, 태그 통계, units).
    keys: 본문에 표시할 문장 번호(핵심 표시). want: 글도 돌려줄 번호(핵심 요약) → units {번호: {"html", "kind", "pages", "section"}}."""
    fm, body, fm_error = read_frontmatter(text)
    warnings = ([fm_error] if fm_error else []) + frontmatter_warnings(fm)
    pages = (fm or {}).get("pages")
    pages = pages if isinstance(pages, int) and not isinstance(pages, bool) and pages > 0 else None
    title, preface, sections = kp.note_sections(body, _MD, {"pages": pages, "keys": set(keys)})
    out_sections, seen, units = [], [], {}
    for n, sec in enumerate(sections, 1):
        heading, md_text, memo = sec["heading"], sec["md"], sec["memo"]
        seen.append(heading)
        stats = tag_stats(md_text, pages)
        out_sections.append({
            "id": "memo" if memo else f"s{n}", "heading": heading, "memo": memo,
            "html": _render_tokens(sec["tokens"], sec["env"]),
            "empty": not re.sub(r"<!--.*?-->", "", md_text, flags=re.S).strip(),
            "counts": {k: stats[k] for k in ("fact", "interp", "bg")},
        })
        for meta, seg in kp.unit_spans(sec["tokens"]):
            if meta["n"] in want:
                units[meta["n"]] = {"html": _MD.renderer.renderInline(seg, _MD.options, sec["env"]), "kind": meta["kind"],
                                    "pages": list(meta["pages"]), "section": meta["section"]}
    expected = SECTIONS + [MEMO]
    if seen != expected:
        missing = [h for h in expected if h not in seen]
        extra = [h for h in seen if h not in expected]
        warnings.append("절 구성이 해설 노트 형식과 다름" + (f" · 없음: {', '.join(missing)}" if missing else "")
                        + (f" · 추가: {', '.join(extra)}" if extra else ""))
    memo_sec = next((s for s in out_sections if s["memo"]), None)
    if memo_sec and not memo_sec["empty"]:
        warnings.append("'나의 메모' 절에 내용이 있음(사용자 칸)")
    all_text = "\n".join(s["md"] for s in sections)
    stats = tag_stats(all_text, pages)
    if stats["out_of_range"]:
        warnings.append(f"쪽 범위 밖 [사실] 태그: p.{', p.'.join(map(str, stats['out_of_range']))}")
    return {"frontmatter": fm, "warnings": warnings, "title": title or (fm or {}).get("title"),
            "preface_html": render_markdown(preface, pages), "sections": out_sections, "stats": stats, "pages": pages,
            "units": units}
