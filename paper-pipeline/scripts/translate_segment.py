"""번역용 문단 재구성(translate_segment). 모델을 쓰지 않는 결정적 처리다. paper_run.py translate의 segment 단계가
부르고, 결과는 실행 폴더 src/<citekey>/paragraphs.json에 둔다(해시 고정).

입력: PDF(실행 입력, 해시 기록됨). PyMuPDF의 블록·줄·글꼴 정보(get_text("dict"), 이미지 제외)와 선 그림(get_drawings)을 쓴다.
pages.txt(extract 단계, get_text())와 같은 PyMuPDF 추출이므로 글자는 같고, 블록 경계·좌표·글꼴만 더 쓴다.

문단 종류(kind)와 처리
  text        본문 문단 → 번역
  heading     절 제목(굵게·본문보다 큰 글꼴, 블록 머리의 제목 줄은 떼어 낸다) → 번역
  caption     "Figure 1:"·"Table B2:"·"Fig. 3."처럼 시작하는 캡션 → 번역(캡션도 본문처럼 번역한다)
  figure      그림·표 안의 글자 → 번역하지 않고 "[원문 p.N 참조]"(실행기가 붙인다). 표 칸의 수치·설명·예시 문자열도 여기에 든다(원문 칸에
              그대로 보인다). 영역은 두 가지(read_pages regions):
              table   가로 선(높이 2 이하·너비 60 이상)이 같은 좌우 범위로 2개 이상인 첫 선~끝 선(booktabs 표). 한 쪽에 표가 여럿이면
                      사이의 캡션("Table B2:")·번호 제목("B.1 Results …") 블록에서 끊는다. 이 안의 블록은 figure다. 다만 표 너비의
                      85% 이상을 차지하거나 6줄·600자를 넘는 산문(선으로 두른 초록 상자)이고 템플릿·예시 문자열({이름} 2개 이상, 따옴표·
                      괄호로 시작)이 아니면 본문
              drawing 가로 선을 뺀 선·이미지 사각형을 12pt 안으로 모은 것(높이 25·너비 40 이상, 쪽 절반 이하). 이 안은 긴 산문
                      (200자·줄 평균 45자·30낱말 이상)만 본문
              영역 밖이라도 본문 글꼴이 아니고 본문보다 작은 짧은 블록(도표 글자)은 figure. 번호 제목은 영역 안이어도 heading
  math        글자 비율이 낮고 수식 기호·짧은 줄이 많은 블록(추출하다 깨진 수식) → "[원문 p.N 참조]"
  references  "References"·"Bibliography"·"참고문헌" 제목 뒤부터 다음 제목 전까지(부록 제목이 오면 끝) → 번역하지 않고 원문 그대로 둔다
  furniture   머리말·꼬리말·쪽 번호·바깥 여백 글자(arXiv 표시 등): 쪽 위 7.5%·아래 8% 안, 좌우 여백 8% 안의 블록 → 원문만 둔다
  모델에 보내는 것은 TRANSLATE_KINDS(text·heading·caption)뿐이다.

읽기 순서(바로잡을 수 있는 범위만)
  쪽마다 본문 블록을 쪽 가운데선 기준 왼쪽·오른쪽·가로지름으로 나눈다. 너비가 쪽의 25% 넘는 왼쪽 블록과 오른쪽 블록이 각각 2개
  이상이면 2단으로 보고, 가로지르는 블록(제목·넓은 그림)을 경계로 띠를 나눠 띠마다 왼쪽 단 → 오른쪽 단 순서로 둔다. 1단이면
  위→아래(같은 높이는 왼쪽→오른쪽)로 둔다. 번역할 문단(text·heading·caption)의 순서가 원래 추출 순서와 다르면 page_notes에
  reordered: true로 남긴다. 표·도표 영역 안의 굵은 칸(머리행)은 제목이 아니라 figure다.
  한계: 3단 이상, 단 사이에 걸친 그림 속 글, 쪽을 넘어가는 각주·떠 있는 상자는 바로잡지 못한다. 띠 경계는 가로지르는 블록뿐이다.

문단 잇기
  블록 안의 줄은 공백으로 잇는다. 줄 끝이 "글자-"이고 다음 줄이 소문자로 시작하면 하이픈을 지우고 붙인다. 하이픈을 남기는 경우:
  URL·경로, 같은 문서의 줄 가운데에 "앞-뒤"가 그대로 나온 낱말(default-set), 앞뒤 조각이 이미 하이픈·숫자·밑줄을 가진 식별자 사슬
  (default-movie- + to-emoji). 블록 안의 문단 경계(_para_break): 앞 줄이 문장 끝(. ? ! : ;)이거나 체크 상자 기호 줄이고, 지금 줄이
  목록 표시("1. "·"• ")·라벨(Q1·RQ1·F1·Answer:·Note 등)로 시작하거나, 앞 줄보다 6pt 넘게 내어 썼거나(질문은 내어 쓰고 답은 들여
  씀), 앞 줄이 블록 너비의 75%보다 짧거나(문단 마지막 줄), 줄 사이가 줄 높이의 25%(최소 2pt)보다 넓으면 새 문단. 체크 상자 기호만
  있는 줄(□·⊠)과 같은 높이에 있는 줄(PyMuPDF가 넓은 띄어쓰기에서 한 줄을 둘로 나눈 것)은 경계로 보지 않는다.
  같은 쪽에서 본문(text)·캡션 문단이 문장 끝(. ? ! : ;)으로 끝나지 않았고 다음 본문 문단이 소문자로 시작하면 하나로 잇는다(단을
  넘어가는 문장). 같은 쪽에서 이어진 figure·math 조각은 한 문단으로 묶는다(줄바꿈으로 구분). 두 줄로 나뉜 제목(같은 쪽, 줄 간격 8
  미만)은 하나로 잇는다. 쪽을 넘어가는 경우도 같은 규칙으로 잇고 pages에 두 쪽을 적는다(page는 시작 쪽).
  리거처(ﬁ·ﬂ·ﬀ·ﬃ·ﬄ)는 풀어 쓴다(LIGATURES. 점검기는 pages.txt에도 같은 치환을 한 뒤 글자 수를 비교한다).
  한계: 문서의 다른 곳에 나오지 않는 원래 하이픈 낱말("well-\\nknown")은 줄 끝이면 붙여 쓴다. 블록 경계가 이상한 PDF는 문단
  경계 휴리스틱(짧은 마지막 줄·간격)이 문단을 더 잘게 나눌 수 있다(문장은 그대로).

문단 ID: p<쪽>-<쪽 안 순번 두 자리>(예: p3-02). 쪽을 넘어간 문단은 시작 쪽 번호를 쓴다. 쪽 안 순번은 재구성한 읽기 순서다.

실행: python scripts/translate_segment.py <PDF>   → paragraphs JSON을 표준 출력
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pymupdf

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "ft", "ﬆ": "st", "­": ""}
TRANSLATE_KINDS = ("text", "heading", "caption")
PLACEHOLDER_KINDS = ("figure", "math")             # 번역 칸 = "[원문 p.N 참조]"
ORIGINAL_KINDS = ("references", "furniture")        # 번역 칸 없음(원문만)
KINDS = TRANSLATE_KINDS + PLACEHOLDER_KINDS + ORIGINAL_KINDS
FORMAT = "paper-translation-paragraphs/1"

CAPTION_RE = re.compile(r"^(?:Figure|Fig\.?|Table|Tab\.|Algorithm|Listing|Box|Exhibit|그림|표)\s*[A-Z]?\d+[a-z]?\s*[:.|]")
REF_HEAD_RE = re.compile(r"^(?:[\dIVX]+\.?\s*)?(?:references?|bibliography|references and notes|literature cited|"
                         r"works cited|참고\s*문헌)$", re.I)
LIST_START_RE = re.compile(r"^(?:\(?\d{1,2}[.)]|[•●▪◦‣∙])\s+\S")
# 블록 안에서 새 문단을 여는 머리(질문·답변·정리 같은 라벨). 앞 줄이 문장 끝(또는 체크 상자 줄)일 때만 쓴다
LABEL_START_RE = re.compile(r"^(?:Q\d+|RQ\d+|F\d+|A\d+:|Answer|Question\s*\d*|Response|Note|Remark|Definition\s*\d*|"
                            r"Theorem\s*\d*|Lemma\s*\d*|Proof|Example\s*\d*|Step\s*\d+|Finding\s*\d*)\b[.:]?\s")
SYMBOL_LINE_RE = re.compile(r"^[□■☐☑☒⊠✓✔✗✘●○◯]+$")                    # 체크 상자 등 기호만 있는 줄
NUM_HEAD_RE = re.compile(r"^(?:[A-Z]|\d{1,2}|[IVX]{1,4})(?:\.\d{1,2})*\.?\s+[A-Z]")   # "B.1 Results", "3 The …", "A X-Risk"
HYPHEN_WORD_RE = re.compile(r"(?<![A-Za-z0-9-])[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+(?![A-Za-z0-9])")
TERMINAL_RE = re.compile(r"[.?!:;。][\"'”’)\]]*$")
MATH_CHARS = set("=<>≤≥≠≈±×÷∑∏∫∈∉⊂⊆∪∩→←↔⇒∀∃¬∧∨∞√∂∇^_{}|") | {chr(c) for c in range(0x0370, 0x0400)}
BOLD_FONT_RE = re.compile(r"bold|black|heavy|semibold|medi(?:um)?\b|-medi|demi", re.I)


def clean(text):
    for a, b in LIGATURES.items():
        text = text.replace(a, b)
    return text


def font_family(name):
    """"ABCDEF+Times-Bold" → "times"."""
    name = (name or "").split("+")[-1]
    return re.split(r"[-,]", name, maxsplit=1)[0].lower()


def _keep_hyphen(prefix, suffix, hyphen_words):
    """줄 끝 "prefix-" + 다음 줄 "suffix"에서 하이픈이 원래 낱말의 일부인가(지우지 않는다).
    같은 문서 안 다른 곳(줄 가운데)에 "prefix-suffix"가 그대로 있거나, 앞뒤 조각이 이미 하이픈·숫자·밑줄을 가진
    식별자 사슬이면(default-list- + to-table, sample-model- + 002) 원래 하이픈이다."""
    p = re.split(r"\s", prefix)[-1].lstrip("([{\"'“‘")
    q = re.split(r"[\s,;:)\]}\"'”’.]", suffix, maxsplit=1)[0]
    if not p or not q:
        return False
    if f"{p}-{q}".lower() in hyphen_words:
        return True
    return "-" in p or "-" in q or any(c.isdigit() or c == "_" for c in p + q)


def join_lines(lines, hyphen_words=frozenset()):
    """줄 목록 → 한 문단 글(하이픈 줄바꿈 정리, 공백 하나). hyphen_words: 문서 안 줄 가운데에 나온 하이픈 낱말(소문자)."""
    out = ""
    for raw in lines:
        line = re.sub(r"\s+", " ", clean(raw)).strip()
        if not line:
            continue
        if not out:
            out = line
        elif re.search(r"[A-Za-z]-$", out) and re.match(r"[a-z]", line):
            if re.search(r"https?://|www\.|/\S*-$", out) or _keep_hyphen(out[:-1], line, hyphen_words):
                out = out + line                                  # URL·식별자: 하이픈을 남기고 붙인다
            else:
                out = out[:-1] + line                             # 줄 끝 낱말 나눔: 하이픈을 지운다
        else:
            out = out + " " + line
    return out


def document_hyphen_words(pages):
    """문서의 모든 줄에서 줄 가운데(줄 끝이 아닌 곳)에 나온 하이픈 낱말 → 소문자 집합(join_lines가 쓴다)."""
    words = set()
    for p in pages:
        for b in p["blocks"]:
            for li in b["lines"]:
                t = clean(li["text"]).rstrip()
                for m in HYPHEN_WORD_RE.finditer(t):
                    if m.end() < len(t) or not t.endswith("-"):
                        words.add(m.group(0).lower())
    return frozenset(words)


def _line_info(line):
    spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
    text = "".join(s.get("text", "") for s in line.get("spans", []))
    if not spans:
        return None
    chars = sum(len(s["text"].strip()) for s in spans)
    bold = all((s.get("flags", 0) & 16) or BOLD_FONT_RE.search(s.get("font", "")) for s in spans)
    size = max(s.get("size", 0) for s in spans)
    fams = Counter()
    for s in spans:
        fams[font_family(s.get("font"))] += len(s["text"].strip())
    return {"text": text, "bbox": tuple(line.get("bbox", (0, 0, 0, 0))), "bold": bool(bold), "size": size,
            "chars": chars, "families": fams, "sizes": Counter({round(s.get("size", 0) * 2) / 2: len(s["text"].strip())
                                                               for s in spans})}


def read_pages(pdf_path):
    """PDF → [{"width", "height", "blocks": [{"bbox", "lines": [_line_info]}], "regions": [{"bbox", "kind"}]}].
    regions kind: "table"(가로 선 표, 캡션·번호 제목에서 끊음) | "drawing"(선·이미지가 모인 도표)."""
    pages = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    with pymupdf.open(pdf_path) as doc:
        for page in doc:
            d = page.get_text("dict", flags=flags)
            blocks = []
            for b in d.get("blocks", []):
                if b.get("type", 0) != 0:
                    continue
                lines = [li for li in (_line_info(l) for l in b.get("lines", [])) if li]
                if lines:
                    blocks.append({"bbox": tuple(b["bbox"]), "lines": lines})
            rects = []
            try:
                for dr in page.get_drawings():
                    r = dr.get("rect")
                    if r is not None:
                        rects.append((r.x0, r.y0, r.x1, r.y1))
                for im in page.get_image_info():
                    rects.append(tuple(im["bbox"]))
            except Exception:                                   # 그림 정보를 못 읽어도 문단 재구성은 계속한다
                rects = []
            pages.append({"width": page.rect.width, "height": page.rect.height, "blocks": blocks,
                          "regions": figure_regions(rects, page.rect.width, page.rect.height, blocks)})
    return pages


def _is_rule(r):
    return r[3] - r[1] <= 2 and r[2] - r[0] >= 60


def _cut_text(block):
    """표 영역을 끊는 글 블록인가: 캡션("Table B2:") 또는 번호 붙은 굵은 제목("B.1 Results …")."""
    first = " ".join(li["text"].strip() for li in block["lines"][:2])
    return bool(CAPTION_RE.match(first)) or (block["lines"][0]["bold"] and bool(NUM_HEAD_RE.match(first)))


def rule_tables(rects, blocks=()):
    """가로 선(높이 2 이하·너비 60 이상)이 같은 좌우 범위(10 단위)로 2개 이상이면 첫 선~끝 선을 표 영역으로(booktabs 표).
    같은 범위의 선이 여러 표에 걸치면(한 쪽에 표가 여럿) 사이의 캡션·번호 제목 블록에서 끊고, 끊긴 조각마다 그 안의 첫 선~끝 선을
    표로 둔다(선이 없는 조각은 버린다)."""
    groups = {}
    for r in rects:
        if _is_rule(r):
            groups.setdefault((round(r[0] / 10), round(r[2] / 10)), []).append(r)
    out = []
    for g in groups.values():
        if len(g) < 2:
            continue
        x0, x1 = min(r[0] for r in g), max(r[2] for r in g)
        ys = sorted(r[1] for r in g)
        cuts = sorted((b["bbox"][1], b["bbox"][3]) for b in blocks
                      if ys[0] < (b["bbox"][1] + b["bbox"][3]) / 2 < ys[-1] and b["bbox"][0] < x1 and b["bbox"][2] > x0
                      and _cut_text(b))
        lo, parts = ys[0] - 1, []
        for c0, c1 in cuts:
            parts.append((lo, c0))
            lo = c1
        parts.append((lo, ys[-1] + 1))
        for a, z in parts:
            inside = [y for y in ys if a <= y <= z]
            if inside:
                out.append((x0, min(inside), x1, max(inside)))
    return out


def figure_regions(rects, width, height, blocks=(), gap=12):
    """→ [{"bbox", "kind"}]. 도표(drawing): 가로 선을 뺀 선·이미지 사각형을 가까운 것끼리 묶은 것(높이 25 이상·너비 40 이상,
    쪽의 절반 넘게 덮는 틀은 제외). 표(table): rule_tables(한 줄짜리 표 B1처럼 높이가 낮아도 둔다, 쪽의 절반 넘으면 제외)."""
    boxes = [list(r) for r in rects if r[2] >= r[0] and r[3] >= r[1] and not _is_rule(r)]
    merged = True
    while merged:
        merged = False
        out = []
        for b in boxes:
            for o in out:
                if b[0] <= o[2] + gap and o[0] <= b[2] + gap and b[1] <= o[3] + gap and o[1] <= b[3] + gap:
                    o[0], o[1], o[2], o[3] = min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3])
                    merged = True
                    break
            else:
                out.append(b)
        boxes = out
    area = width * height
    regions = [{"bbox": tuple(b), "kind": "drawing"} for b in boxes if b[3] - b[1] >= 25 and b[2] - b[0] >= 40
               and (b[2] - b[0]) * (b[3] - b[1]) <= 0.5 * area]
    regions += [{"bbox": t, "kind": "table"} for t in rule_tables(rects, blocks)
                if t[3] - t[1] >= 8 and (t[2] - t[0]) * (t[3] - t[1]) <= 0.5 * area]
    return regions


def doc_style(pages):
    """본문 글꼴 크기(글자 수 가중 최빈값)와 주 글꼴 가족(글자의 2% 이상을 차지하는 가족)."""
    sizes, fams = Counter(), Counter()
    for p in pages:
        for b in p["blocks"]:
            for li in b["lines"]:
                sizes.update(li["sizes"])
                fams.update(li["families"])
    body = sizes.most_common(1)[0][0] if sizes else 10.0
    total = sum(fams.values()) or 1
    main = {f for f, n in fams.items() if n >= 0.02 * total} | {f for f, _ in fams.most_common(1)}
    return body, main


def is_heading_line(li, body):
    t = li["text"].strip()
    if not t or len(t) > 120:
        return False
    if t.endswith(".") and not re.fullmatch(r"[\dIVXA-Z]+(?:\.\d+)*\.", t):
        return False
    return li["bold"] or li["size"] >= body + 1.0


def _center_in(bbox, region):
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    return region[0] <= cx <= region[2] and region[1] <= cy <= region[3]


def block_kind(text, lines, bbox, page, body, main):
    """제목 줄을 뗀 블록 글 → (종류, 그림·표 영역 안인가). heading·caption은 밖에서 정한다.
    순서: 여백(furniture) → 그림·표 영역 안(긴 산문이 아니면 figure) → 깨진 수식(math) → 본문보다 작은 다른 글꼴(figure) → text."""
    w, h = page["width"], page["height"]
    x0, y0, x1, y1 = bbox
    if y1 <= 0.075 * h or y0 >= 0.92 * h or x1 <= 0.08 * w or x0 >= 0.92 * w:
        return "furniture", False
    if re.fullmatch(r"\d{1,4}", text) and (y1 <= 0.12 * h or y0 >= 0.88 * h):
        return "furniture", False
    letters = sum(c.isalpha() for c in text)
    nonspace = sum(not c.isspace() for c in text) or 1
    fam, sizes = Counter(), Counter()
    for li in lines:
        fam.update(li["families"])
        sizes.update(li["sizes"])
    size = sizes.most_common(1)[0][0] if sizes else body
    main_ratio = sum(n for f, n in fam.items() if f in main) / (sum(fam.values()) or 1)
    avg_line = sum(len(li["text"].strip()) for li in lines) / max(1, len(lines))
    words = len(text.split())
    prose = len(text) >= 80 and avg_line >= 35 and letters / nonspace >= 0.55 and words >= 8 and main_ratio >= 0.7
    hits = [r for r in page["regions"] if _center_in(bbox, r["bbox"])]
    in_region = bool(hits)
    long_prose = prose and len(text) >= 200 and avg_line >= 45 and words >= 30
    data_like = len(re.findall(r"\{\w+\}", text)) >= 2 or text[:1] in "[{\"“'‘<"   # 템플릿·예시 문자열
    big_prose = long_prose and len(text) >= 600 and len(lines) >= 6 and not data_like
    for r in hits:
        rw = (r["bbox"][2] - r["bbox"][0]) or 1
        if r["kind"] == "table" and not (long_prose and not data_like and ((x1 - x0) >= 0.85 * rw or big_prose)):
            return "figure", True                              # 가로 선 표의 칸(설명·예시 칸 포함). 표 너비를 다 쓰는 산문이나 6줄·600자
        if r["kind"] == "drawing" and not long_prose:           #  넘는 큰 산문(선으로 두른 초록 상자)만 본문. 도표 안은 긴 산문만 본문
            return "figure", True
    math_chars = sum(c in MATH_CHARS for c in text)
    short_lines = sum(len(li["text"].strip()) <= 3 for li in lines)
    if not prose and len(text) < 400 and letters / nonspace < 0.45 and (math_chars >= 1 or short_lines * 2 >= len(lines)):
        return "math", in_region
    if not prose and main_ratio < 0.5 and size <= body - 0.5 and len(text) < 300:
        return "figure", in_region                             # 본문 글꼴이 아니고 더 작은 짧은 글(도표 안 글자)
    return "text", in_region


def order_blocks(blocks, width):
    """→ (재정렬한 블록 목록, 단 수 1|2). 블록의 "i"는 원래 추출 순서다."""
    mid, tol = width / 2, 0.02 * width
    left = [b for b in blocks if b["bbox"][2] <= mid + tol]
    right = [b for b in blocks if b["bbox"][0] >= mid - tol and b not in left]
    span = [b for b in blocks if b not in left and b not in right]
    wide = 0.25 * width
    two_col = (sum(b["bbox"][2] - b["bbox"][0] >= wide for b in left) >= 2
               and sum(b["bbox"][2] - b["bbox"][0] >= wide for b in right) >= 2)
    if two_col:
        out, rest_l, rest_r = [], list(left), list(right)
        for s in sorted(span, key=lambda b: b["bbox"][1]):
            cut = s["bbox"][1]
            band_l = [b for b in rest_l if (b["bbox"][1] + b["bbox"][3]) / 2 < cut]
            band_r = [b for b in rest_r if (b["bbox"][1] + b["bbox"][3]) / 2 < cut]
            out += sorted(band_l, key=lambda b: b["bbox"][1]) + sorted(band_r, key=lambda b: b["bbox"][1]) + [s]
            rest_l = [b for b in rest_l if b not in band_l]
            rest_r = [b for b in rest_r if b not in band_r]
        out += sorted(rest_l, key=lambda b: b["bbox"][1]) + sorted(rest_r, key=lambda b: b["bbox"][1])
    else:
        out = sorted(blocks, key=lambda b: (round(b["bbox"][1]), b["bbox"][0]))
    return out, 2 if two_col else 1


def _para_break(prev, cur, x0, x1, line_h):
    """블록 안에서 cur 줄이 새 문단을 여는가. 앞 줄이 문장 끝(또는 체크 상자 기호 줄)이어야 하고, 다음 중 하나:
    목록 표시·라벨(Q1·Answer: 등)로 시작, 앞 줄보다 6pt 넘게 내어 쓴 줄(질문은 내어 쓰고 답은 들여 씀), 앞 줄이 블록 너비의
    75%보다 짧음(문단 마지막 줄), 줄 사이가 줄 높이의 25%(최소 2pt)보다 넓음. 기호만 있는 줄은 앞 문단에 붙인다."""
    pt, ct = clean(prev["text"]).strip(), clean(cur["text"]).strip()
    if SYMBOL_LINE_RE.match(ct) or cur["bbox"][1] - prev["bbox"][1] < 0.5 * line_h:
        return False                                           # 기호만 있는 줄, 같은 높이(넓은 띄어쓰기로 나뉜 한 줄)
    if not (TERMINAL_RE.search(pt) or SYMBOL_LINE_RE.match(pt)):
        return False
    if LIST_START_RE.match(ct) or LABEL_START_RE.match(ct):
        return True
    if SYMBOL_LINE_RE.match(pt):
        return False
    if cur["bbox"][0] < prev["bbox"][0] - 6:
        return True
    if prev["bbox"][2] < x0 + 0.75 * (x1 - x0):
        return True
    return cur["bbox"][1] - prev["bbox"][3] > max(2.0, 0.25 * line_h)


def split_block(block, body):
    """블록 → [(종류 후보, 줄 목록)]: 머리의 제목 줄은 heading, 나머지는 문단 경계(_para_break)에서 나눈 본문 조각."""
    lines = block["lines"]
    k = 0
    while k < len(lines) and is_heading_line(lines[k], body):
        k += 1
    if k == len(lines) and sum(len(li["text"]) for li in lines) > 300:   # 굵은 글씨로 된 긴 문단은 제목이 아니다
        k = 0
    parts = []
    if k:
        parts.append(("heading", lines[:k]))
    rest = lines[k:]
    if rest:
        x0 = min(li["bbox"][0] for li in rest)
        x1 = max(li["bbox"][2] for li in rest)
        hs = sorted(li["bbox"][3] - li["bbox"][1] for li in rest)
        line_h = hs[len(hs) // 2] or body
    cur = []
    for li in rest:
        if cur and _para_break(cur[-1], li, x0, x1, line_h):
            parts.append(("body", cur))
            cur = []
        cur.append(li)
    if cur:
        parts.append(("body", cur))
    return parts


def _bbox(lines):
    xs0, ys0, xs1, ys1 = zip(*(li["bbox"] for li in lines))
    return (min(xs0), min(ys0), max(xs1), max(ys1))


def _continues(prev, nxt):
    """앞 본문·캡션 문단이 문장 끝 없이 끝나고 다음 본문이 소문자로 시작하면 같은 문단."""
    return (prev["kind"] in ("text", "caption") and nxt["kind"] == "text" and not TERMINAL_RE.search(prev["text"])
            and re.match(r"[a-z]", nxt["text"]) is not None)


def _last_flow(items):
    """뒤에서부터 여백 글자·그림·수식 조각을 건너뛴 마지막 문단(본문 흐름을 이을 후보). 없으면 None."""
    for x in reversed(items):
        if x["kind"] in ("furniture",) + PLACEHOLDER_KINDS:
            continue
        return x
    return None


def join_refs(lines, hyphen_words=frozenset()):
    """참고문헌 줄 → 항목 표시([1]·1.·•)로 시작하는 줄 앞에서만 줄을 바꾸고 나머지는 이어 쓴다."""
    out = []
    for raw in lines:
        line = re.sub(r"\s+", " ", clean(raw)).strip()
        if not line:
            continue
        if not out or re.match(r"^(?:\[\d+\]|\d{1,3}\.\s|[•●])", line):
            out.append(line)
        else:
            out[-1] = join_lines([out[-1], line], hyphen_words)
    return "\n".join(out)


def _merge(prev, nxt, hyphen_words=frozenset()):
    joined = join_lines([prev["text"], nxt["text"]], hyphen_words)
    prev["text"] = joined
    prev["pages"] = sorted(set(prev["pages"]) | set(nxt["pages"]))


def segment(pdf_path):
    """PDF → {"format", "pages", "body_size", "main_fonts", "paragraphs": [...], "page_notes": {...}, "empty_pages": [...]}."""
    pages = read_pages(pdf_path)
    body, main = doc_style(pages)
    hw = document_hyphen_words(pages)
    paras, notes, in_refs = [], {}, False
    per_page = []
    for n, page in enumerate(pages, 1):
        for i, b in enumerate(page["blocks"]):
            b["i"] = i
        ordered, columns = order_blocks(page["blocks"], page["width"])
        items = []
        for block in ordered:
            for cand, lines in split_block(block, body):
                text = join_lines([li["text"] for li in lines], hw)
                if not text:
                    continue
                bbox = _bbox(lines)
                kind, in_region = block_kind(text, lines, bbox, page, body, main)
                if kind != "furniture":
                    if cand == "heading" and (not in_region or NUM_HEAD_RE.match(text)):   # 번호 제목은 표 영역 안이어도 제목
                        kind = "heading"
                        norm = re.sub(r"[^\w\s가-힣]", " ", text).strip()
                        norm = re.sub(r"\s+", " ", norm)
                        in_refs = REF_HEAD_RE.fullmatch(norm) is not None
                    elif CAPTION_RE.match(text):
                        kind = "caption"
                    elif cand == "heading":
                        kind = "figure"                          # 표·도표 안의 굵은 칸(머리행 등)
                    elif in_refs:
                        kind = "references"
                if kind == "references":                        # 참고문헌 항목([1] …)은 줄을 나눠 둔다
                    text = join_refs([li["text"] for li in lines], hw)
                    if items and items[-1]["kind"] == "references":   # 참고문헌은 쪽마다 한 덩어리로 둔다
                        if re.match(r"^(?:\[\d+\]|\d{1,3}\.\s|[•●])", text):
                            items[-1]["text"] += "\n" + text
                        else:                                   # 앞 블록에서 이어지는 항목: 앞 마지막 줄에 첫 줄을 잇는다
                            head, _, last = items[-1]["text"].rpartition("\n")
                            first, *rest = text.split("\n")
                            items[-1]["text"] = (head + "\n" if head else "") + join_lines([last, first], hw) + \
                                "".join("\n" + t for t in rest)
                        items[-1]["bbox"] = [min(items[-1]["bbox"][0], bbox[0]), min(items[-1]["bbox"][1], bbox[1]),
                                             max(items[-1]["bbox"][2], bbox[2]), max(items[-1]["bbox"][3], bbox[3])]
                        continue
                item = {"page": n, "pages": [n], "kind": kind, "text": text, "bbox": [round(v, 1) for v in bbox],
                        "_i": block["i"]}
                prev = _last_flow(items)
                if prev is not None and _continues(prev, item):  # 사이의 여백 글자·그림 조각은 건너뛰고 잇는다
                    _merge(prev, item, hw)
                    continue
                if items and kind in PLACEHOLDER_KINDS and items[-1]["kind"] == kind:
                    items[-1]["text"] += "\n" + text                # 이어진 그림·표·수식 조각은 한 문단으로
                    items[-1]["bbox"] = [min(items[-1]["bbox"][0], bbox[0]), min(items[-1]["bbox"][1], bbox[1]),
                                         max(items[-1]["bbox"][2], bbox[2]), max(items[-1]["bbox"][3], bbox[3])]
                    continue
                if (items and kind == "heading" and items[-1]["kind"] == "heading" and items[-1]["page"] == n
                        and 0 <= bbox[1] - items[-1]["bbox"][3] < 8 and not TERMINAL_RE.search(items[-1]["text"])):
                    items[-1]["text"] += " " + text              # 두 줄로 나뉜 제목(같은 쪽, 줄 간격 8 미만)
                    items[-1]["bbox"][3] = round(bbox[3], 1)
                    continue
                items.append(item)
        seq = [x["_i"] for x in items if x["kind"] in TRANSLATE_KINDS]
        notes[str(n)] = {"columns": columns, "reordered": seq != sorted(seq)}   # 번역할 문단의 순서가 추출 순서와 다른가
        per_page.append(items)
    # 쪽을 넘어가는 문장: 앞 쪽 마지막 본문 문단 + 다음 쪽 첫 본문 문단
    for n in range(1, len(per_page)):
        prev = _last_flow(per_page[n - 1])
        nxt_i = next((i for i, x in enumerate(per_page[n]) if x["kind"] == "text"), None)
        if prev is None or nxt_i is None:
            continue
        before = [x for x in per_page[n][:nxt_i] if x["kind"] in TRANSLATE_KINDS]
        if not before and _continues(prev, per_page[n][nxt_i]):
            _merge(prev, per_page[n].pop(nxt_i), hw)
    for n, items in enumerate(per_page, 1):
        for i, x in enumerate(items, 1):
            paras.append({"id": f"p{n}-{i:02d}", **{k: v for k, v in x.items() if k != "_i"}})
    empty = [n for n, items in enumerate(per_page, 1) if not items]
    return {"format": FORMAT, "pages": len(pages), "body_size": body, "main_fonts": sorted(main),
            "paragraphs": paras, "page_notes": notes, "empty_pages": empty}


def counts(seg):
    c = Counter(p["kind"] for p in seg["paragraphs"])
    return {k: c.get(k, 0) for k in KINDS} | {
        "translate_chars": sum(len(p["text"]) for p in seg["paragraphs"] if p["kind"] in TRANSLATE_KINDS)}


def plan_chunks(seg, max_chars=6000, max_pages=4):
    """쪽 단위 덩어리 계획: 번역할 글자 수(text·heading·caption)가 max_chars를 넘거나 쪽 수가 max_pages에 이르면 새 덩어리.
    문단은 시작 쪽의 덩어리에 든다. 한 쪽의 번역할 글자가 max_chars보다 크면 그 쪽만 문단 경계에서 여러 덩어리로 나눈다(게이트
    한 문단은 나누지 않으며 문단 하나의 상한은 paper_run이 따로 거절한다).
    → {"chunks": [{"k", "pages": [...], "paragraphs": [번역할 문단 ID], "chars", "part"?}], "max_chars", "max_pages"}"""
    by_page = {}
    for p in seg["paragraphs"]:
        if p["kind"] in TRANSLATE_KINDS:
            by_page.setdefault(p["page"], []).append(p)
    chunks, cur = [], None

    def new(n):
        c = {"k": len(chunks) + 1, "pages": [], "paragraphs": [], "chars": 0}
        chunks.append(c)
        return c
    for n in range(1, seg["pages"] + 1):
        ps = by_page.get(n, [])
        chars = sum(len(p["text"]) for p in ps)
        if chars > max_chars:                                  # 큰 쪽: 문단 경계에서 나눈다
            part, cur = 0, None
            for p in ps:
                if cur is None or (cur["chars"] and cur["chars"] + len(p["text"]) > max_chars):
                    part += 1
                    cur = new(n)
                    cur["pages"], cur["part"] = [n], part
                cur["paragraphs"].append(p["id"])
                cur["chars"] += len(p["text"])
            cur = None                                         # 다음 쪽은 새 덩어리에서
            continue
        if cur is None or (cur["chars"] and cur["chars"] + chars > max_chars) or len(cur["pages"]) >= max_pages:
            cur = new(n)
        cur["pages"].append(n)
        cur["paragraphs"] += [p["id"] for p in ps]
        cur["chars"] += chars
    return {"chunks": chunks, "max_chars": max_chars, "max_pages": max_pages}


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        print("사용법: python scripts/translate_segment.py <PDF>", file=sys.stderr)
        sys.exit(2)
    json.dump(segment(sys.argv[1]), sys.stdout, ensure_ascii=False, indent=1)
    print()
