"""튜터 한 장 노트 → 노트 폴더. paper_run.py tutor-export가 부른다.

대상   노트 폴더/<citekey>-tutor.md (해설 사본·마인드맵과 같은 폴더)
내용   사용자가 통과한 설명 문장과 6점 이상 답을 글자 그대로(AI 요약이 아님) 모으고, 근거 원문 인용과 쪽을 붙인다. 인용은 이 명령이
       PDF에서 다시 추출한 쪽 글과 check_quotes로 대조한다(부르는 쪽의 판정을 믿지 않는다). 맞지 않으면 "원문에서 확인 못 함"이라고 쓴다.
       글은 모두 md_escape를 거친다(Markdown·HTML 문법이 되지 않게).
덮어쓰지 않음  같은 내용이 있으면 건너뛰고(skipped), 다르면 -v2, -v3 … 첫 빈 이름에 새 파일만 만든다. 쓰기 방식(링크 거절·dir_fd·
       O_EXCL·O_NOFOLLOW·기록)은 마인드맵 Canvas 내보내기(mindmap._write_canvas)와 같은 함수다. 내용에 내보낸 시각을 넣지 않아
       같은 진행을 다시 내보내면 새 파일이 생기지 않는다. 기록 records/exports/tutor-export.jsonl.
"""
import json
import os
import re
from pathlib import Path

import explain_export as ee
import mindmap
import tutor_check as tc

SESSION_RE = re.compile(r"\d{8}-\d{6}-[0-9a-f]{6}")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\[\]-]{0,79}")
GOALS = {"understand": "이해", "present": "발표", "apply": "연구 적용"}


def check_note(note):
    """부르는 쪽 JSON → 검사한 칸만. 형식이 다르면 ExportError."""
    try:
        if not isinstance(note, dict):
            raise tc.Bad("노트가 JSON 객체가 아니다")
        out = {}
        for k, rx in (("session", SESSION_RE), ("created", DATE_RE), ("updated", DATE_RE), ("model", MODEL_RE)):
            if not isinstance(note.get(k), str) or not rx.fullmatch(note[k]):
                raise tc.Bad(f"{k} 형식이 아니다")
            out[k] = note[k]
        if note.get("goal") not in GOALS:
            raise tc.Bad("goal 형식이 아니다")
        out["goal"] = note["goal"]
        out["title"] = tc._text(note.get("title"), "제목", 1, 300)
        out["concepts"] = [{"name": tc._text(c.get("name"), "개념 이름", 1, 60), "term": tc._text(c.get("term"), "원문 표기", 1, 80),
                            "first": tc._int(c.get("first"), "쪽", 1, 10_000), "last": tc._int(c.get("last"), "쪽", c["first"], 10_000),
                            "text": tc._text(c.get("text"), "내 설명", 1, 2000), "evidence": c.get("evidence")}
                           for c in (tc._obj(x, "개념") for x in tc._list(note.get("concepts"), "통과한 개념", 1, tc.MAX_CONCEPTS))]
        out["answers"] = [{"n": tc._int(a.get("n"), "질문 번호", 1, 10), "stars": tc._int(a.get("stars"), "★", 1, 5),
                           "score": tc._int(a.get("score"), "점수", 0, 10), "question": tc._text(a.get("question"), "질문", 1, 400),
                           "text": tc._text(a.get("text"), "내 답", 1, 2000), "evidence": a.get("evidence")}
                          for a in (tc._obj(x, "답") for x in tc._list(note.get("answers"), "답", 0, 10))]
        out["open"] = [tc._text(x, "남은 것", 1, 80) for x in tc._list(note.get("open"), "남은 것", 0, 20)]
        return out
    except tc.Bad as e:
        raise ee.ExportError(f"튜터 노트 형식이 아니다: {e}")


def render(note, ck, pdf, pages, escape):
    """→ Markdown 글. 인용은 pages로 다시 대조한다."""
    plain = escape
    escape = lambda t: plain(t).replace("%%", "&#37;&#37;")                        # noqa: E731  Obsidian 주석(%%)이 뒤 내용을 가리지 않게
    link = lambda n: f"[p.{n}]({ee.file_url(pdf, n)})"                             # noqa: E731
    q = lambda v: json.dumps(v, ensure_ascii=False)                                # noqa: E731
    bad = total = 0

    def quotes(ev):
        nonlocal bad, total
        lines = []
        for e in tc.evidence(ev, "근거", pages, 0, 3):
            total += 1
            bad += not e["ok"]
            where = link(e["page"]) if e["page"] in pages else "쪽 모름"
            lines.append(f"    - {'' if e['ok'] else '**원문에서 확인 못 함** · '}{where} “{escape(e['quote'])}”")
        return lines or ["    - 근거 인용 없음 — **원문에서 확인 못 함**"]

    body = ["## 내 설명(통과한 문장만)", ""]
    for c in note["concepts"]:
        span = f"p.{c['first']}" + (f"~{c['last']}" if c["last"] != c["first"] else "")
        body += [f"### {escape(c['name'])} ({escape(c['term'])}, {span})", "", escape(c["text"]), "", "- 근거 원문", *quotes(c["evidence"]), ""]
    if note["answers"]:
        body += ["## 질문과 내 답(6점 이상)", ""]
        for a in note["answers"]:
            body += [f"### Q{a['n']} {'★' * a['stars']} — {a['score']}/10", "", f"- 질문: {escape(a['question'])}", f"- 내 답: {escape(a['text'])}", "- 근거 원문",
                     *quotes(a["evidence"]), ""]
    if note["open"]:
        body += ["## 아직 통과하지 않은 것", "", *(f"- {escape(x)}" for x in note["open"]), ""]
    head = ["---", "type: source", "kind: paper-tutor-note", f"citekey: {q(ck)}", f"title: {q(note['title'])}", "agent: claude",
            f"model: {q(note['model'])}", f"created: {q(note['created'])}", f"updated: {q(note['updated'])}",
            f"source: {q('paper-workspace web/tutor/sessions/' + ck + '/' + note['session'])}", f"goal: {q(GOALS[note['goal']])}",
            f"quotes_checked: {total - bad}/{total}", f"pdf_link: {q(ee.file_url(pdf))}", "status: draft", "---", "",
            f"# 튜터 한 장 노트 — {escape(note['title'])}", "",
            "> [!info] 설명과 답은 사용자가 쓴 문장 그대로다(AI 요약이 아님). 통과·점수는 AI 판정이고, 근거 인용은 AI가 고른 것을 기계로 원문과 "
            "대조했다. 마지막 확인은 PDF의 그 쪽에서 직접 한다.", "", f"> [!note] 원문 PDF(노트 폴더 밖 파일): [{escape(Path(pdf).name)}]({ee.file_url(pdf)})", ""]
    return "\n".join(head + body).rstrip() + "\n"


def export_note(note, ck, pdf, pages, vault_dir, log_path, escape, workspace=None, log_root=None):
    """→ {"action": "exported"|"skipped", "path", …}. 거절은 ExportError."""
    ee._segment(ck, "citekey")
    note = check_note(note)
    try:
        content = render(note, ck, pdf, pages, escape)
    except tc.Bad as e:
        raise ee.ExportError(f"튜터 노트 형식이 아니다: {e}")
    workspace, log_root = (Path(workspace).resolve() if workspace else None), (Path(log_root) if log_root else None)
    ee.no_symlinks(vault_dir, workspace)
    if not Path(vault_dir).is_dir():
        raise ee.ExportError(f"노트 폴더가 없다: {vault_dir}")
    probe = ee._log_dir_fd(log_path, log_root)                    # 기록 폴더가 안전한지 노트 폴더에 쓰기 전에 확인
    if probe is not None:
        os.close(probe)
    vparts = ee._rel_parts(vault_dir, workspace)
    vfd = ee.open_dir_chain(workspace, vparts) if vparts is not None else None
    try:
        return mindmap._write_canvas(Path(vault_dir), vfd, content, {"run_id": note["session"], "citekey": ck}, "tutor-export", log_path,
                                     log_root, stem="tutor", ext="md", kind="tutor-note")
    finally:
        if vfd is not None:
            os.close(vfd)
