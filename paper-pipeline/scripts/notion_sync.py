"""주간 안내 → Notion 읽기 전용 사본(notion_sync.py, 주간 학습의 선택 기능·기본 꺼짐).

켜기: 커리큘럼(<자료 폴더>/config/curriculum.yaml)의 notion 블록 {weekly_db, papers_db(선택), path_root(선택)}과
      <자료 폴더>/config/.env의 NOTION_TOKEN이 모두 있어야 한다. 하나라도 없으면 "skipped"(아무것도 보내지 않는다).
원본은 안내 파일(Obsidian이면 Vault 안)이다. 이 스크립트는 안내의 AI 결과 절(0~6·8~10절)만 Notion '📖 주간 학습' DB의 그 주 행 본문에
덮어쓰고, 행 속성(안내·읽기 안내 경로·검증 상태)을 맞춘다. 7절(나의 정리·질문·원문 대조)은 사용자 작성란이라 Notion에 복사하지 않는다.
Notion → Obsidian 방향의 동기화는 하지 않는다(2026-11-23 사용자 결정: 최신화는 Obsidian, Notion은 결과 읽기만).

인증: <자료 폴더>/config/.env의 NOTION_TOKEN(내부 통합 토큰). 값은 읽어 요청 헤더에만 쓰고 출력·기록하지 않는다. 토큰이 없으면 "skipped".
API: Notion REST(Notion-Version 2022-06-28). 데이터베이스 질의로 주차 행을 찾고, 기존 본문 블록을 지운 뒤 새 블록을 100개씩 추가한다.
외부 전송: 안내 본문(검증 노트에서 옮긴 사실·AI 산문)이 사용자의 Notion 워크스페이스로 전송된다(notion 블록을 둔 사용자만).
DB 형식: 주간 학습 DB(속성 "주차 번호" 숫자·"안내" 선택·"검증 상태" 선택·"읽기 안내 경로" 글), 논문 관리 DB(속성 "citekey" 글·"검증 상태"·"읽기 안내").
경로 표시: 안내 경로는 notion.path_root(예: Vault 폴더) 기준 상대 경로, 없거나 그 밖이면 절대 경로.

명령
  notion_sync.py push-guide <안내.md> [--week N] [--dry-run]   안내를 그 주 행에 반영. --dry-run은 블록 수·속성만 출력
  notion_sync.py markdown <안내.md>                              커넥터(Notion-flavored Markdown)용 변환 결과를 출력(수동 반영용)

변환 범위(블록): 제목(##·###), 문단, 글머리(-), 번호(1.), 할 일(- [ ]), 표(파이프), 콜아웃(> [!info]…), 인용(>), 구분선(---).
인라인: **굵게**, `코드`. 링크는 글자 그대로 둔다. 본문 한 조각은 2000자에서 나눈다(Notion 제한).
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

from common import config_file

ENV_FILE = config_file(".env")
NOTION_VERSION = "2022-06-28"
API = "https://api.notion.com/v1"
TEXT_LIMIT = 2000
BLOCKS_PER_REQUEST = 100
CALLOUT_ICONS = {"info": "ℹ️", "warning": "⚠️", "note": "📝", "tip": "💡", "abstract": "📌"}
CALLOUT_COLORS = {"info": "blue_background", "warning": "yellow_background", "note": "gray_background", "tip": "green_background",
                  "abstract": "purple_background"}
USER_SECTION = "## 7. "


# ── 설정·입력 ──

def load_token(env_file=ENV_FILE):
    """NOTION_TOKEN만 읽는다. 없으면 None. 값은 호출자가 헤더에만 쓴다."""
    if not Path(env_file).is_file():
        return None
    for line in Path(env_file).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("NOTION_TOKEN="):
            v = line.split("=", 1)[1].strip().strip('"').strip("'")
            return v or None
    return None


def split_guide(text):
    """안내 파일 → (frontmatter dict, AI 결과 절만 남긴 본문). 7절은 통째로 뺀다."""
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    fm = yaml.safe_load(m.group(1)) if m else {}
    body = m.group(2) if m else text
    out, skipping = [], False
    for line in body.splitlines():
        if line.startswith("## "):
            skipping = line.startswith(USER_SECTION)
            if skipping:
                out.append("## 7. 이번 주 학습 활동")
                out.append("")
                out.append("이 절(나의 정리·질문·원문 대조 연습)은 사용자 작성란이라 Notion에 복사하지 않는다. Obsidian의 안내 파일에서 직접 쓴다.")
                out.append("")
                continue
        if not skipping:
            out.append(line)
    return fm or {}, "\n".join(out).strip() + "\n"


def header_note(fm, guide_path):
    rel = str(guide_path)
    return (f"읽기 전용 사본(AI 검토 결과). 원본과 7절(나의 정리)은 Obsidian `{rel}`. "
            f"변형 {fm.get('guide_variant', '?')} · 근거 노트 {fm.get('source_run') or '없음'} · 생성 {fm.get('created', '?')}")


# ── 인라인 서식 ──

def rich_text(text):
    """**굵게**·`코드`만 인식해 rich_text 배열로. 2000자 단위로 나눈다."""
    parts = []
    for tok in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text):
        if not tok:
            continue
        ann = {}
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            tok, ann = tok[2:-2], {"bold": True}
        elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
            tok, ann = tok[1:-1], {"code": True}
        for i in range(0, len(tok), TEXT_LIMIT):
            piece = {"type": "text", "text": {"content": tok[i:i + TEXT_LIMIT]}}
            if ann:
                piece["annotations"] = ann
            parts.append(piece)
    return parts or [{"type": "text", "text": {"content": ""}}]


def _block(kind, text, **extra):
    return {"object": "block", "type": kind, kind: {"rich_text": rich_text(text), **extra}}


# ── Markdown → 블록 ──

def to_blocks(md):
    blocks, lines, i = [], md.splitlines(), 0
    para = []

    def flush():
        if para:
            blocks.append(_block("paragraph", " ".join(s.strip() for s in para)))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush(); i += 1; continue
        if s.startswith("## "):
            flush(); blocks.append(_block("heading_2", s[3:].strip())); i += 1; continue
        if s.startswith("### "):
            flush(); blocks.append(_block("heading_3", s[4:].strip())); i += 1; continue
        if s.startswith("# "):
            flush(); blocks.append(_block("heading_1", s[2:].strip())); i += 1; continue
        if s == "---":
            flush(); blocks.append({"object": "block", "type": "divider", "divider": {}}); i += 1; continue
        if s.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            m = re.match(r"\[!(\w+)\]\s*(.*)", quote[0]) if quote else None
            if m:
                kind, title = m.group(1).lower(), m.group(2)
                items = [q[1:].strip() if q.startswith("-") else q for q in quote[1:] if q]
                text = (title + "\n" if title else "") + "\n".join(f"• {t}" for t in items)
                blocks.append({"object": "block", "type": "callout", "callout": {
                    "rich_text": rich_text(text.strip()), "icon": {"type": "emoji", "emoji": CALLOUT_ICONS.get(kind, "ℹ️")},
                    "color": CALLOUT_COLORS.get(kind, "gray_background")}})
            else:
                blocks.append(_block("quote", "\n".join(q for q in quote if q)))
            continue
        if s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows][:BLOCKS_PER_REQUEST]
                blocks.append({"object": "block", "type": "table", "table": {
                    "table_width": width, "has_column_header": True, "has_row_header": False,
                    "children": [{"object": "block", "type": "table_row", "table_row": {"cells": [rich_text(c) for c in r]}} for r in rows]}})
            continue
        if re.match(r"- \[[ xX]\] ", s):
            flush()
            blocks.append({"object": "block", "type": "to_do", "to_do": {"rich_text": rich_text(s[6:].strip()), "checked": s[3].lower() == "x"}})
            i += 1; continue
        if s.startswith("- "):
            flush(); blocks.append(_block("bulleted_list_item", s[2:].strip())); i += 1; continue
        m = re.match(r"(\d+)\. (.*)", s)
        if m:
            flush(); blocks.append(_block("numbered_list_item", m.group(2).strip())); i += 1; continue
        para.append(line)
        i += 1
    flush()
    return blocks


def to_notion_markdown(md):
    """커넥터(Notion-flavored Markdown)용: Obsidian 콜아웃을 <callout> 태그로 바꾼다. 나머지는 그대로."""
    out, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        s = lines[i].strip()
        m = re.match(r">\s*\[!(\w+)\]\s*(.*)", s)
        if m:
            kind, title = m.group(1).lower(), m.group(2)
            body = []
            i += 1
            while i < len(lines) and lines[i].strip().startswith(">"):
                body.append(lines[i].strip()[1:].strip())
                i += 1
            color = CALLOUT_COLORS.get(kind, "gray_background").replace("_background", "_bg")
            out.append(f'<callout icon="{CALLOUT_ICONS.get(kind, "ℹ️")}" color="{color}">')
            out.append(title or "안내")
            if any(body):
                out.append("")
                out.extend(b for b in body if b)
            out.append("</callout>")
            out.append("")
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


# ── Notion REST ──

def check_block(notion):
    """커리큘럼 notion 블록 → 그대로(검사만). weekly_db가 없거나 글자가 아니면 ValueError."""
    if not isinstance(notion, dict) or not isinstance(notion.get("weekly_db"), str) or not notion["weekly_db"].strip():
        raise ValueError("커리큘럼 notion 블록에 weekly_db(주간 학습 데이터베이스 ID)가 없다")
    for k in ("papers_db", "path_root"):
        if notion.get(k) is not None and not isinstance(notion[k], str):
            raise ValueError(f"커리큘럼 notion.{k}는 글자여야 한다")
    return notion


class Notion:
    def __init__(self, token, notion, sleep=0.35):
        self.token, self.sleep = token, sleep
        self.weekly_db, self.papers_db = notion["weekly_db"], notion.get("papers_db")

    def call(self, method, path, payload=None):
        req = urllib.request.Request(f"{API}{path}", method=method, data=json.dumps(payload).encode("utf-8") if payload is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Notion-Version": NOTION_VERSION,
                                              "Content-Type": "application/json"})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    time.sleep(self.sleep)
                    return json.loads(r.read().decode("utf-8") or "{}")
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:300]
                if e.code == 429 and attempt < 2:
                    time.sleep(float(e.headers.get("Retry-After", "2")))
                    continue
                raise RuntimeError(f"Notion API {e.code} {method} {path}: {detail}")
        raise RuntimeError(f"Notion API 재시도 초과 {method} {path}")

    def find_week_page(self, week):
        res = self.call("POST", f"/databases/{self.weekly_db}/query",
                        {"filter": {"property": "주차 번호", "number": {"equals": week}}, "page_size": 2})
        results = res.get("results") or []
        if len(results) != 1:
            raise RuntimeError(f"주간 학습 DB에서 {week}주차 행이 {len(results)}개다(정확히 1개여야 함)")
        return results[0]["id"]

    def find_paper_page(self, citekey):
        if not self.papers_db:
            return None
        res = self.call("POST", f"/databases/{self.papers_db}/query",
                        {"filter": {"property": "citekey", "rich_text": {"equals": citekey}}, "page_size": 2})
        results = res.get("results") or []
        return results[0]["id"] if len(results) == 1 else None

    def clear_children(self, page_id):
        n = 0
        while True:
            res = self.call("GET", f"/blocks/{page_id}/children?page_size=100")
            kids = res.get("results") or []
            if not kids:
                return n
            for k in kids:
                self.call("DELETE", f"/blocks/{k['id']}")
                n += 1
            if not res.get("has_more"):
                return n

    def append_children(self, page_id, blocks):
        for i in range(0, len(blocks), BLOCKS_PER_REQUEST):
            self.call("PATCH", f"/blocks/{page_id}/children", {"children": blocks[i:i + BLOCKS_PER_REQUEST]})

    def update_properties(self, page_id, props):
        self.call("PATCH", f"/pages/{page_id}", {"properties": props})


def week_properties(fm, guide_path):
    variant = fm.get("guide_variant") or "full"
    verify = {"verified": "검증 통과", "needs-fix": "수정 필요", "none": "준비 전"}.get(str(fm.get("pipeline")), "준비 전")
    return {"안내": {"select": {"name": "생성됨" if variant == "full" else variant}},
            "검증 상태": {"select": {"name": verify}},
            "읽기 안내 경로": {"rich_text": [{"type": "text", "text": {"content": f"{guide_path} (Notion 사본 {fm.get('created', '')})"[:TEXT_LIMIT]}}]}}


def shown_path(guide_path, root=None):
    """Notion에 적을 안내 경로: root(예: Vault 폴더) 기준 상대 경로, 없거나 그 밖이면 절대 경로."""
    path = Path(guide_path).resolve()
    if root:
        try:
            return path.relative_to(Path(root).expanduser().resolve()).as_posix()
        except ValueError:
            pass
    return str(path)


def push_guide(guide_path, token, notion, week=None, dry_run=False, client=None):
    notion = check_block(notion)
    text = Path(guide_path).read_text(encoding="utf-8")
    fm, body = split_guide(text)
    week = week or int(fm.get("week"))
    rel = shown_path(guide_path, notion.get("path_root"))
    blocks = [{"object": "block", "type": "callout", "callout": {"rich_text": rich_text(header_note(fm, rel)),
                                                                   "icon": {"type": "emoji", "emoji": "🔒"}, "color": "gray_background"}}]
    blocks += to_blocks(body)
    props = week_properties(fm, rel)
    result = {"week": week, "citekey": fm.get("citekey"), "blocks": len(blocks), "properties": sorted(props)}
    if dry_run:
        return {"status": "dry-run", **result}
    api = client or Notion(token, notion)
    page_id = api.find_week_page(week)
    removed = api.clear_children(page_id)
    api.append_children(page_id, blocks)
    api.update_properties(page_id, props)
    paper_id = api.find_paper_page(fm.get("citekey") or "")
    if paper_id:
        api.update_properties(paper_id, {"검증 상태": props["검증 상태"],
                                         "읽기 안내": {"rich_text": [{"type": "text", "text": {"content": rel[:TEXT_LIMIT]}}]}})
    return {"status": "updated", "page_id": page_id, "removed_blocks": removed, "paper_page": paper_id, **result}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("push-guide")
    sp.add_argument("guide")
    sp.add_argument("--week", type=int)
    sp.add_argument("--dry-run", action="store_true")
    sub.add_parser("markdown").add_argument("guide")
    args = ap.parse_args(argv)
    if args.cmd == "markdown":
        fm, body = split_guide(Path(args.guide).read_text(encoding="utf-8"))
        print(to_notion_markdown(body))
        return 0
    cur_file = config_file("curriculum.yaml")
    try:
        notion = (yaml.safe_load(cur_file.read_text(encoding="utf-8")) or {}).get("notion") if cur_file.is_file() else None
    except (OSError, yaml.YAMLError, AttributeError) as e:
        print(json.dumps({"status": "failed", "error": f"커리큘럼 {cur_file}을 읽지 못함({type(e).__name__})"}, ensure_ascii=False))
        return 2
    if not notion:
        print(json.dumps({"status": "skipped", "reason": f"커리큘럼에 notion 블록 없음(꺼짐): {cur_file}"}, ensure_ascii=False))
        return 1
    token = load_token()
    if not token and not args.dry_run:
        print(json.dumps({"status": "skipped", "reason": "NOTION_TOKEN 없음(<자료 폴더>/config/.env)"}, ensure_ascii=False))
        return 1
    try:
        res = push_guide(args.guide, token, notion, args.week, args.dry_run)
    except Exception as e:
        print(json.dumps({"status": "failed", "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
