"""핵심 표시(paper_run keypoints 결과) 읽기. 기록 폴더 keypoints/<run-id>.<k>.json을 읽기만 한다(쓰는 것은 paper_run).

화면에 쓰는 조건: 형식 paper-keypoints/1, run_id가 같고, note_sha256이 지금 노트 파일 바이트의 sha256과 같고, 고른 번호가
지금 노트의 문장 번호로 규칙(config/paper_keypoints.py check_answer)을 다시 통과할 때만. 어긋나면 상자·표시 없이 보이고
"핵심 표시 만들기" 단추를 둔다. 파일의 글은 화면에 쓰지 않는다(번호로 노트의 문장을 찾아 그 글을 보인다).
"""
import hashlib
import json
import math
import os
import re

from . import notes
from .config import paper_os
import paper_keypoints as kp  # noqa: E402  (app.config가 config/를 import 경로에 넣는다)

MAX_BYTES = kp.MAX_FILE_BYTES                                # 실행기의 skip 판정과 같은 기준
MAX_FILES = kp.RECENT_FILES


def _files(folder, run_id):
    pat = re.compile(re.escape(run_id) + r"\.(\d{1,3})\.json")
    try:
        with os.scandir(folder) as it:
            found = [(int(m.group(1)), e.path) for e in it if (m := pat.fullmatch(e.name)) and e.is_file(follow_symlinks=False)]
    except OSError:                                          # 폴더가 아직 없다(만든 적 없음) 등
        return []
    return sorted(found, reverse=True)[:MAX_FILES]


def _read(path):
    try:
        with os.fdopen(paper_os.open_nofollow(path, os.O_RDONLY), "rb") as f:
            data = f.read(MAX_BYTES + 1)
        doc = json.loads(data.decode("utf-8")) if len(data) <= MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _text(v, n=80):
    return v[:n] if isinstance(v, str) else None


def _made(doc):
    return {"engine": _text(doc.get("engine"), 20), "model": _text(doc.get("model")), "effort": _text(doc.get("effort"), 20),
            "cost_usd": _num(doc.get("cost_usd")), "cost_unknown": doc.get("cost_unknown") is not False,
            "created": _text(doc.get("created"), 40), "via": _text(doc.get("via"), 20)}


def _failure(doc):
    f = doc.get("failure") if isinstance(doc.get("failure"), dict) else {}
    return _made(doc) | {"code": _text(f.get("code"), 40) or "failed"}     # 상세 글(모델 오류 출력이 섞일 수 있다)은 보내지 않는다


def load(settings, run_id, note_bytes, units):
    """→ {"state": "ok"|"none"|"failed"|"broken", "picks"?, "made"?, "failure"?, "problem"?}.
    ok: 지금 노트에 맞는 가장 최근의 성공 결과(그 뒤의 실패가 있으면 failure도). failed: 맞는 성공 결과 없이 가장 최근이 실패."""
    folder = settings.keypoints_dir
    if paper_os.is_link(folder):
        return {"state": "broken", "problem": "핵심 표시 폴더가 링크라 읽지 않았습니다."}
    digest = hashlib.sha256(note_bytes).hexdigest()
    failure, bad = None, None
    for _, path in _files(folder, run_id):
        doc = _read(path)
        if doc is None or doc.get("format") != kp.FORMAT or doc.get("run_id") != run_id:
            bad = bad or "핵심 표시 파일을 읽지 못했거나 형식이 맞지 않아 쓰지 않았습니다."
            continue
        if doc.get("note_sha256") != digest:
            bad = bad or "핵심 표시가 지금 노트와 다른 내용으로 만들어져 쓰지 않았습니다."
            continue
        if doc.get("status") == "ok":
            picks = kp.stored_picks(doc, run_id, digest, units)
            if picks is None:
                bad = bad or "핵심 표시 번호가 지금 노트의 문장과 맞지 않아 쓰지 않았습니다."
                continue
            return {"state": "ok", "picks": picks, "made": _made(doc)} | ({"failure": failure} if failure else {})
        if failure is None:
            failure = _failure(doc)
    if failure:
        return {"state": "failed", "failure": failure}
    return {"state": "broken", "problem": bad} if bad else {"state": "none"}


def for_note(settings, run, note_bytes, text):
    """해설 run 1개 → (본문에 표시할 번호, 글을 받을 번호, 화면 칸 초안). 공용 기록의 통과한 해설만 만들 수 있다."""
    if run.get("source") != settings.main_source.label or run.get("status") != "passed":
        return set(), set(), {"state": "unavailable"}
    view = load(settings, run["run_id"], note_bytes, kp.note_units(text))
    picks = view.pop("picks", None)
    if not picks:
        return set(), set(), view
    want = {v for v in picks["summary"].values() if v is not None}
    return kp.marked(picks), want, view | {"slots": picks["summary"], "marks": sorted(kp.marked(picks))}


def summary(view, units, pages):
    """화면 칸 초안 + 렌더링한 문장 → 핵심 요약 칸 [{"key", "label", "html"}] (빈 칸은 빼고 순서대로)."""
    slots = view.pop("slots", None) or {}
    out = []
    for key, label, _, _ in kp.SLOTS:
        u = units.get(slots.get(key))
        if not u:
            continue
        marks = [notes.tag_html("fact", p, pages) for p in u["pages"]] if u["kind"] == "fact" else [notes.tag_html(u["kind"], None)]
        out.append({"key": key, "label": label, "n": slots[key], "html": u["html"].rstrip() + " " + "".join(marks)})
    return view | ({"summary": out} if view.get("state") == "ok" else {})
