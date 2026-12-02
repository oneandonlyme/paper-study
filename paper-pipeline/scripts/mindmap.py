"""논문 마인드맵. 모델을 부르지 않는 결정적 변환이다.
점검을 통과한 해설 노트(explain_check 형식) → 트리 JSON. 웹 마인드맵 탭(paper_run mindmap)과 Obsidian Canvas 내보내기
(paper_run mindmap-export)가 이 모듈의 같은 트리를 쓴다. 이 모듈 밖에서 트리를 따로 만들지 않는다.

트리(format "paper-mindmap/1")
  root(논문 제목) → section(## 1~8절. "나의 메모"는 넣지 않는다) → heading(### 이하. 더 깊은 제목은 가까운 얕은 제목 아래) → leaf
  section의 side: 앞 절 반(올림)은 "right", 나머지는 "left"(웹·Canvas가 같은 쪽에 그린다).
  leaf = explain_check가 세는 태그 단위 하나(문장·목록 항목은 태그 묶음 앞의 글, 표 데이터 행은 행 전체를 " · "로 이음).
    tag: fact | interp | bg, tags: 원래 태그 글자(예 ["[사실-p.3]", "[사실-p.4]"]), pages: 사실 쪽(PDF 물리 쪽, 해석·배경은 []),
    text: 전체 글(강조 기호 ** __ `만 빼고 공백을 하나로. 수식 $…$은 그대로), label: text가 LABEL_MAX자를 넘으면 앞부분 + "…".
  id: 위치로 정한다(root, s1, s1.2, s1.2.3 …). 같은 노트면 언제나 같은 트리다(시각·난수·집합 순서를 쓰지 않는다).
  줄 분류는 explain_check.check_text와 같다(절 나누기·문장 단위·태그 묶음·면제 줄 함수를 그대로 불러 쓴다): 빈 줄·안내문(BANNER)·
  가로줄·HTML 주석 구간·$$ 수식 블록·표 머리행·구분선은 잎이 아니다. 첫 ## 앞 머리말(제목·안내문)은 넣지 않는다.
  글 없이 태그만 있는 표 행도 잎("(빈 표 행)")으로 둔다. 그래서 잎 수 = check_text의 절(1~8) 안 단위 수이고, run_tree는 둘이 다르면
  만들지 않고 거절한다(노트 내용이 트리에서 조용히 빠지지 않게).

Canvas(canvas_text, JSON Canvas 1.0 — Obsidian 기본 기능, 플러그인 불필요)
  {"nodes": [...], "edges": [...]}. 노드는 모두 text 형식이고 id는 트리 id와 같다. 배치는 트리 side대로 가운데 제목에서 좌우로
  펼친 고정 배치(글 길이로 카드 높이를 어림). 잎 카드 = 전체 글 + 빈 줄 + 원래 태그 글자([사실-p.N]의 쪽은 글자로만 둔다).
  PDF는 노트 폴더 밖(papers)이라 Canvas에서 링크로 열리지 않는다(알려진 한계, 링크를 만들지 않는다).
  색: 제목 "6", 사실 "5", 해석 "2", 배경은 색 없음(명세의 미리 정한 색 번호). 글은 모두 부르는 쪽이 넘긴 escape(paper_run.md_escape,
  번역 Markdown과 같은 규칙)를 거쳐 HTML·링크·이미지·위키링크가 되지 않는다. 내보낸 날짜를 넣지 않으므로 같은 노트면 같은 바이트다.

상한(큰 통과 노트의 CPU·메모리 사용) — 트리·Canvas 모두 run_tree·build_tree를 거치므로 똑같이 적용된다
  노트 MAX_NOTE_BYTES(256 KiB): run_tree는 노트 파일 크기를 통과 확인(해시·explain_check) 전에 보고, build_tree는 받은 글을 다시 본다.
  노드 MAX_NODES(1,500개, 제목·절·하위 제목·잎 모두): 만드는 동안 세어 넘는 순간 멈춘다. 넘으면 TooLarge(ExportError, code "too_large")
  — paper_run은 {"action": "refused", "code": "too_large"}로 알리고 아무것도 쓰지 않는다. 근거: 측정한 통과 노트 중 최대
  23,934바이트·노드 178개 → 노트 약 11배, 노드 약 8배 여유. 바꾸는 옵션은 두지 않는다(웹 요청으로 못 바꿈).
  상한값과 같으면 통과한다. 크기 사전 검사가 통과 확인보다 먼저라, 통과하지 않은 run이라도 노트 파일이 크면 too_large로 거절된다(어느 쪽이든 거절).

연관 논문 가지(Canvas에 넣는 것은 옵션이고 기본은 끔)
  paper_run mindmap-export <run> --related -: 표준 입력 JSON 목록(paper-workspace가 캐시된 OpenAlex 항목에서 탑티어 먼저·피인용 순으로
  고른 것, 최대 RELATED_MAX개) → add_related가 section "연관 논문(OpenAlex)"(id rel, side right) → heading(참고문헌·피인용·관련 논문)
  → leaf(tag "rel", tags [], pages [], text = 제목 (연도) · 학술지·학회 · 탑티어 배지 · DOI · 피인용 수)로 붙인다. 항목 칸은 형식을
  확인하고(목록 이름·제목 문자열 필수, 글자 수 자름) 틀리면 ExportError로 거절한다. 노드 상한 MAX_NODES는 붙인 뒤 전체로 다시 센다.
  글은 다른 카드와 같이 escape를 거친다(링크를 만들지 않음). 해설 노트 트리(웹 mindmap)는 바꾸지 않는다.

내보내기(export_canvas, paper_run.py mindmap-export가 부른다. 규칙은 explain_export와 같고 그 함수를 불러 쓴다 — 보호 파일이라 고치지 않음)
  대상: 노트 폴더/<citekey>-mindmap.canvas (paper-pipeline의 기존 쓰기 승인 폴더)
  통과 노트만: explain_export._check_passed_note(command explain·status passed·check passed, 최종 노트 해시 = state 기록,
     그 run의 pages.txt로 explain_check 재통과, run_id·citekey 경로 요소 검사). 노트 frontmatter의 citekey·source_run도 run과 같아야 한다.
  덮어쓰지 않음: <ck>-mindmap.canvas, -v2.canvas … -v50을 차례로 본다. 내용(sha256)이 같은 파일이 있으면 건너뛴다(skipped).
     다른 내용(사용자가 Obsidian에서 옮긴 파일·다른 run)은 그대로 두고 첫 빈 이름에 새 파일로만 쓴다(O_CREAT|O_EXCL|O_NOFOLLOW).
     심볼릭 링크·폴더·FIFO 등 일반 파일이 아닌 이름은 열지도 덮어쓰지도 않는다(reason에 "일반 파일이 아님").
     확인과 생성 사이에 같은 이름이 생기면(동시 내보내기) 그 이름을 한 번 더 판정한다. 같은 내용 비교는 차례로 보는 이름까지만 한다
     (사용자가 앞 버전을 지워 빈 이름이 생기면 거기에 새로 쓴다). 수식 $…$은 이스케이프되어 Canvas에서 글자로 보인다.
  쓰는 중 실패는 OSError(경로·"일부만 쓰였을 수 있음")로 올려 paper_run이 failed로 알린다(요청 문제인 refused와 구별). 대상 폴더는 workspace fd에서 O_DIRECTORY|O_NOFOLLOW로 내려간 dir_fd 기준.
  기록: records/exports/mindmap-export.jsonl(추가만, 기록 폴더는 노트 폴더에 쓰기 전에 먼저 연다):
     {at, via, kind: "mindmap-canvas", run_id, citekey, action(exported|skipped), path, sha256, reason}.
     파일을 쓴 뒤 기록만 실패하면 결과에 log_error로 알린다(파일은 이미 있으므로 exported를 유지).
"""
import datetime
import json
import math
import os
import re
import stat as stat_mod
from pathlib import Path

import yaml

import explain_check as ec
import explain_export as ee
import paper_os

FORMAT = "paper-mindmap/1"
MAX_NOTE_BYTES = 256 * 1024                                         # 노트 상한(docstring "상한")
MAX_NODES = 1500                                                    # 노드 상한(제목·절·하위 제목·잎)
LABEL_MAX = 48
TITLE_MAX = 80
TAG_KIND = {"fact": "fact", "해석": "interp", "배경": "bg"}
STRIP_RE = re.compile(r"\*\*|__|`")
CARD_W = {"root": 440, "section": 300, "heading": 320, "leaf": 420}
GAP_X, GAP_Y = 90, 24
COLORS = {"root": "6", "fact": "5", "interp": "2", "rel": "4"}
RELATED_MAX = 30                                                    # 연관 논문 가지 잎 상한
RELATED_LISTS = {"references": "참고문헌", "cited_by": "피인용", "related": "관련 논문"}


class TooLarge(ee.ExportError):
    """노트가 상한보다 커서 마인드맵을 만들지 않는다(paper_run이 code "too_large"로 알린다)."""
    code = "too_large"


def _too_large(what):
    return TooLarge(f"노트가 너무 커서 마인드맵을 만들지 않음: {what}")


def clean(text):
    """강조 기호(** __ `)만 빼고 공백을 하나로."""
    return re.sub(r"\s+", " ", STRIP_RE.sub("", text)).strip()


def short(text, limit=LABEL_MAX):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def split_note(note_text):
    """노트 → (frontmatter dict, 본문). frontmatter가 없거나 깨졌으면 ({}, 글 전체)."""
    m = re.match(r"---\n(.*?)\n---\n", note_text, re.S)
    if not m:
        return {}, note_text
    try:
        fm = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        fm = None
    return (fm if isinstance(fm, dict) else {}), note_text[m.end():]


def _child(parent, kind, label, text=None, **extra):
    node = {"id": f"{parent['id']}.{len(parent['children']) + 1}", "kind": kind, "label": label,
            "text": label if text is None else text, **extra}
    if kind != "leaf":
        node["children"] = []
    parent["children"].append(node)
    return node


def _units(s, body_lines, idx):
    """내용 줄 하나 → [(글, 태그 목록)]. explain_check.check_text와 같은 분류(표 머리행·구분선은 [])."""
    if s.startswith("|"):
        nxt = body_lines[idx + 1][1] if idx + 1 < len(body_lines) else ""
        prv = body_lines[idx - 1][1].strip() if idx > 0 else ""
        if ec.TABLE_SEP_RE.match(s) or (ec.TABLE_SEP_RE.match(nxt.strip()) and not prv.startswith("|")):
            return []
        groups = ec.tag_groups(s)
        if not groups:
            return []
        cells = (clean(ec.TAG_LIKE_RE.sub("", c)) for c in s.strip().strip("|").split("|"))
        return [(" · ".join(c for c in cells if c), [t for g in groups for t in g[2]])]
    units, _errors = ec.units_of_line(s)
    return [(clean(t), tags) for t, tags in units]


def build_tree(note_text):
    """해설 노트 글(frontmatter 포함) → 트리 dict(모듈 docstring). 점검을 통과한 노트를 넣는다(형식 오류 단위는 건너뛴다)."""
    size = len(note_text.encode("utf-8"))
    if size > MAX_NOTE_BYTES:
        raise _too_large(f"{size:,}바이트(상한 {MAX_NOTE_BYTES:,}바이트)")
    fm, body = split_note(note_text)
    lines = body.splitlines()
    first = next((l for l in lines if l.strip()), "")
    title = clean(first[2:]) if first.startswith("# ") else clean(str(fm.get("title") or ""))
    root = {"id": "root", "kind": "root", "label": short(title, TITLE_MAX), "text": title, "children": []}
    stats = {"sections": 0, "headings": 0, "leaves": 0, "fact": 0, "interp": 0, "bg": 0}

    def grow(key):                                                  # 노드를 하나 더할 때마다 상한을 본다(넘는 순간 멈춤)
        stats[key] += 1
        if 1 + stats["sections"] + stats["headings"] + stats["leaves"] > MAX_NODES:
            raise _too_large(f"노드가 {MAX_NODES:,}개를 넘는다")

    sections = [(t, b) for t, b in ec.split_sections(lines) if t is not None and t != ec.MEMO]
    for k, (heading, body_lines) in enumerate(sections, 1):
        sec = {"id": f"s{k}", "kind": "section", "label": clean(heading), "text": clean(heading),
               "side": "right" if k <= math.ceil(len(sections) / 2) else "left", "children": []}
        root["children"].append(sec)
        grow("sections")
        stack, in_math = [(2, sec)], False
        for idx, (_i, line) in enumerate(body_lines):
            raw = line.strip()
            s = ec.COMMENT_SPAN_RE.sub("", raw).strip()
            if in_math:
                in_math = not raw.endswith("$$")
                continue
            if raw.startswith("$$"):
                in_math = not (len(raw) > 4 and raw.endswith("$$"))
                continue
            if not s or s == ec.BANNER or ec.HR_RE.match(s):
                continue
            hm = ec.HEADING_RE.match(s)
            if hm:
                level = len(hm.group(1))
                while len(stack) > 1 and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, _child(stack[-1][1], "heading", clean(hm.group(2)))))
                grow("headings")
                continue
            for text, tags in _units(s, body_lines, idx):
                kind, info = ec.group_kind(tags)
                if kind is None:                                   # 통과 노트에는 없다(run_tree가 단위 수로 다시 확인)
                    continue
                tag, text = TAG_KIND[kind], text or "(빈 표 행)"
                _child(stack[-1][1], "leaf", short(text), text, tag=tag, tags=list(tags),
                       pages=list(info) if kind == "fact" else [])
                grow("leaves")
                stats[tag] += 1
    return {"format": FORMAT, "citekey": str(fm.get("citekey") or ""), "run_id": str(fm.get("source_run") or ""),
            "title": title, "pages": fm.get("pages") if isinstance(fm.get("pages"), int) else None,
            "pdf": str(fm.get("pdf") or ""), "created": str(fm.get("created") or ""), "model": str(fm.get("model") or ""),
            "root": root, "stats": stats}


def _load_state(run_dir):
    try:
        state = json.loads((Path(run_dir) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ee.ExportError(f"state.json을 읽지 못했다: {e}")
    if not isinstance(state, dict):
        raise ee.ExportError("state.json이 객체가 아니다")
    return state


def run_tree(run_dir, out_root):
    """통과한 explain run → (state, 트리). 통과 노트가 아니거나 노트가 run과 맞지 않으면 ExportError."""
    state = _load_state(run_dir)
    note = Path(out_root) / ee._segment(state.get("run_id"), "run_id") / f"{ee._segment(state.get('citekey'), 'citekey')}-explain.md"
    try:
        size = os.lstat(note).st_size                              # 통과 확인(해시·explain_check)보다 먼저 크기만 본다
    except OSError:
        size = 0                                                   # 없거나 못 보면 아래 통과 확인이 이유와 함께 거절한다
    if size > MAX_NOTE_BYTES:
        raise _too_large(f"{size:,}바이트(상한 {MAX_NOTE_BYTES:,}바이트)")
    try:
        _note, text, stats, _pdf = ee._check_passed_note(Path(run_dir), state, out_root)
    except UnicodeDecodeError as e:
        raise ee.ExportError(f"해설 노트가 UTF-8이 아니다: {e}")
    tree = build_tree(text)
    if (tree["citekey"], tree["run_id"]) != (state.get("citekey"), state.get("run_id")):
        raise ee.ExportError(f"노트 frontmatter(citekey·source_run)가 run과 다르다: {tree['citekey']!r}·{tree['run_id']!r}")
    want = sum(n for title, n in stats["sections"].items() if title != ec.MEMO)
    if tree["stats"]["leaves"] != want:
        raise ee.ExportError(f"트리 잎 수({tree['stats']['leaves']})가 절 안 점검 단위 수({want})와 다르다(만들지 않음)")
    return state, tree


# ── Canvas ──

def _card_h(text, width):
    """카드 높이 어림(한글·한자 1칸, 그 밖 0.55칸, 15px 글자). 결정적이다."""
    per_line = max(8, (width - 40) / 15)
    lines = sum(max(1, math.ceil(sum(1 if ord(c) > 0x2E7F else 0.55 for c in para) / per_line))
                for para in text.split("\n"))
    return 40 + 26 * lines


def add_related(tree, items):
    """트리에 연관 논문 가지를 붙인다(모듈 docstring "연관 논문 가지"). items가 비면 그대로 둔다."""
    if not isinstance(items, list) or len(items) > RELATED_MAX:
        raise ee.ExportError(f"연관 논문 항목은 {RELATED_MAX}개 이하의 목록이어야 한다")
    groups = {}
    for x in items:
        if not isinstance(x, dict) or x.get("list") not in RELATED_LISTS or not isinstance(x.get("title"), str) \
                or not x["title"].strip():
            raise ee.ExportError("연관 논문 항목 형식이 아니다(list·title 필요)")
        bits = [clean(x["title"])[:300] + (f" ({x['year']})" if isinstance(x.get("year"), int) else "")]
        for k, fmt in (("venue", "{}"), ("tier", "{}"), ("doi", "DOI {}")):
            if isinstance(x.get(k), str) and x[k].strip():
                bits.append(fmt.format(clean(x[k])[:200]))
        if isinstance(x.get("cited_by"), int) and not isinstance(x.get("cited_by"), bool):
            bits.append(f"피인용 {x['cited_by']}")
        groups.setdefault(x["list"], []).append(" · ".join(bits))
    if not groups:
        return tree
    count = [0]

    def walk(n):
        count[0] += 1
        for k in n.get("children") or []:
            walk(k)
    walk(tree["root"])
    new = 1 + len(groups) + sum(len(v) for v in groups.values())
    if count[0] + new > MAX_NODES:
        raise _too_large(f"연관 논문 가지를 붙이면 노드가 {count[0] + new:,}개(상한 {MAX_NODES:,}개)")
    sec = {"id": "rel", "kind": "section", "label": "연관 논문(OpenAlex)", "text": "연관 논문(OpenAlex)", "side": "right",
           "children": []}
    for name in RELATED_LISTS:
        if name in groups:
            h = _child(sec, "heading", RELATED_LISTS[name])
            for text in groups[name]:
                _child(h, "leaf", short(text), text, tag="rel", tags=[], pages=[])
    tree["root"]["children"].append(sec)
    return tree


def _card_text(node, tree, escape):
    kind = node["kind"]
    if node.get("tag") == "rel":
        return escape(node["text"])
    if kind == "root":
        return "\n".join([
            f"# {escape(node['text'])}",
            f"{escape(tree['citekey'])} · 해설 run {escape(tree['run_id'])}",
            f"원문 PDF: {escape(tree['pdf'])} — 노트 폴더 밖 파일이라 이 Canvas에서는 열리지 않는다. 쪽은 [사실-p.N] 글자로만 둔다.",
            f"점검(explain_check) 통과 해설 노트에서 모델 호출 없이 만든 마인드맵(paper_run mindmap-export). "
            f"해설 생성 {escape(tree['created'])} · {escape(tree['model'])}"])
    if kind == "section":
        return f"## {escape(node['text'])}"
    if kind == "heading":
        return f"### {escape(node['text'])}"
    return f"{escape(node['text'])}\n\n{escape(' '.join(node['tags']))}"


def canvas_text(tree, escape):
    """트리 → .canvas 글(JSON Canvas 1.0). escape는 Markdown 이스케이프 함수(paper_run.md_escape)."""
    nodes, edges, size = [], [], {}

    def measure(n):
        w = CARD_W[n["kind"]]
        h = _card_h(_card_text(n, tree, escape), w)
        kids = n.get("children") or []
        span = sum(measure(k) for k in kids) + GAP_Y * max(0, len(kids) - 1) if kids else 0
        size[n["id"]] = (w, h, max(h, span), span)
        return size[n["id"]][2]

    def place(n, edge_x, top, side):
        w, h, total, span = size[n["id"]]
        x = edge_x if side > 0 else edge_x - w
        add(n, x, top + (total - h) / 2, w, h)
        child_top = top + (total - span) / 2
        for k in n.get("children") or []:
            place(k, x + w + GAP_X if side > 0 else x - GAP_X, child_top, side)
            edges.append({"id": f"e-{k['id']}", "fromNode": n["id"], "fromSide": "right" if side > 0 else "left",
                          "toNode": k["id"], "toSide": "left" if side > 0 else "right", "toEnd": "none"})
            child_top += size[k["id"]][2] + GAP_Y

    def add(n, x, y, w, h):
        card = {"id": n["id"], "type": "text", "text": _card_text(n, tree, escape), "x": round(x), "y": round(y),
                "width": w, "height": h}
        color = COLORS.get(n["kind"]) or COLORS.get(n.get("tag"))
        if color:
            card["color"] = color
        nodes.append(card)

    root = tree["root"]
    rw, rh = CARD_W["root"], _card_h(_card_text(root, tree, escape), CARD_W["root"])
    add(root, -rw / 2, -rh / 2, rw, rh)
    for side, name in ((1, "right"), (-1, "left")):
        secs = [s for s in root["children"] if s.get("side") == name]
        total = sum(measure(s) for s in secs) + GAP_Y * max(0, len(secs) - 1)
        top = -total / 2
        for s in secs:
            place(s, rw / 2 + GAP_X if side > 0 else -rw / 2 - GAP_X, top, side)
            edges.append({"id": f"e-{s['id']}", "fromNode": "root", "fromSide": "right" if side > 0 else "left",
                          "toNode": s["id"], "toSide": "left" if side > 0 else "right", "toEnd": "none"})
            top += size[s["id"]][2] + GAP_Y
    return json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False, indent="\t") + "\n"


# ── 내보내기 ──

def export_canvas(run_dir, vault_dir, log_path, out_root, escape, workspace=None, via="mindmap-export", log_root=None,
                  related=None):
    """통과한 explain run → 노트 폴더 <ck>-mindmap.canvas(덮어쓰지 않음). → {"action": "exported"|"skipped", "path", …}
    related: 연관 논문 가지 항목(기본 None = 넣지 않음)."""
    state, tree = run_tree(run_dir, out_root)
    if related is not None:
        add_related(tree, related)
    content = canvas_text(tree, escape)
    workspace = Path(workspace).resolve() if workspace else Path("/")
    ws_root = workspace if workspace != Path("/") else None
    vault_dir, log_root = Path(vault_dir), (Path(log_root) if log_root else None)
    ee.no_symlinks(vault_dir, ws_root)
    if not vault_dir.is_dir():
        raise ee.ExportError(f"노트 폴더가 없다: {vault_dir}")
    probe = ee._log_dir_fd(log_path, log_root)                    # 기록 폴더가 안전한지 노트 폴더에 쓰기 전에 확인
    if probe is not None:
        os.close(probe)
    vparts = ee._rel_parts(vault_dir, ws_root)
    vfd = ee.open_dir_chain(workspace, vparts) if vparts is not None else None
    try:
        return _write_canvas(vault_dir, vfd, content, state, via, log_path, log_root)
    finally:
        if vfd is not None:
            os.close(vfd)


def _write_canvas(vault_dir, vfd, content, state, via, log_path, log_root, stem="mindmap", ext="canvas", kind="mindmap-canvas"):
    """새 파일만 쓴다(<citekey>-<stem>.<ext>, 다른 내용이 있으면 -v2 …). 튜터 한 장 노트(tutor_export.py)도 이 함수를 쓴다."""
    rid, ck = state["run_id"], state["citekey"]
    data = content.encode("utf-8")                                 # 파일을 만들기 전에 바꾼다(실패해도 빈 파일을 남기지 않게)
    digest = ee._sha(data)
    rec = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "via": via, "kind": kind,
           "run_id": rid, "citekey": ck}
    names = [f"{ck}-{stem}.{ext}"] + [f"{ck}-{stem}-v{k}.{ext}" for k in range(2, ee.MAX_VERSIONS + 1)]
    taken = []
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    for name in names:
        path = vault_dir / name
        for _retry in range(2):                                    # 확인과 생성 사이에 생긴 이름은 한 번 더 판정한다
            try:
                st = os.stat(name, dir_fd=vfd, follow_symlinks=False) if vfd is not None else os.lstat(path)
            except FileNotFoundError:
                st = None
            if st is None:
                try:
                    fd = paper_os.open_nofollow(name if vfd is not None else path, flags, 0o644, dir_fd=vfd)
                except FileExistsError:
                    continue
                try:
                    with os.fdopen(fd, "wb") as f:
                        f.write(data)
                except OSError as e:                               # 장애(refused가 아님): paper_run이 failed로 알린다
                    raise OSError(e.errno, f"{path}에 쓰다가 실패했다(일부만 쓰였을 수 있다. 지우지 않으니 확인한다): "
                                           f"{e.strerror or e}") from e
                rec.update(action="exported", path=str(path), sha256=digest,
                           reason=("새 이름(기존 파일은 그대로): " + ", ".join(taken)) if taken else "새 파일")
                return _logged(rec, log_path, log_root)
            regular = stat_mod.S_ISREG(st.st_mode)                 # 링크·폴더·FIFO는 열지 않는다(FIFO는 열면 멈춘다)
            if regular and ee._sha(ee._read_under(vfd, name, path)) == digest:
                rec.update(action="skipped", path=str(path), sha256=digest, reason=f"같은 내용의 {'Canvas가' if ext == 'canvas' else '파일이'} 이미 있다(덮어쓰지 않음)")
                return _logged(rec, log_path, log_root)
            taken.append(name if regular else f"{name}(일반 파일이 아님)")   # 다른 내용·읽지 못한 파일도 그대로 둔다
            break
    raise ee.ExportError(f"{ck}: 버전 이름 {ee.MAX_VERSIONS}개가 모두 쓰였다")


def _logged(rec, log_path, log_root):
    try:
        ee._log(log_path, rec, log_root)
    except (OSError, ee.ExportError) as e:                         # 파일 판정은 그대로 두고 기록 실패를 알린다
        rec["log_error"] = f"{type(e).__name__}: {e}"
    return rec
