"""읽은 논문 → 빈틈 후보·아이디어의 요청 구성. 실행·기록·상한은 ideas.IdeasRunner를 그대로 쓴다.

- 보내는 것: 고른 논문의 검증 노트(paper_run이 run·해시로 다시 읽는다), 사용자가 확인한 내 글 묶음, (아이디어면) 고른 빈틈, use_rq면 연구 맥락.
  원문 PDF·원문 인용 글·해설·조교 대화는 보내지 않는다.
- 검증 노트: 화면이 확인 칸에서 보여 준 노트의 해시 목록(notes, 없으면 null)과 지금 노트가 다르면 거절한다(읽지 못한 노트가 조용히 빠지지 않게).
- 내 글: 화면이 보여 주고 사용자가 넣기로 한 묶음 [P 번호, 종류, 글 해시]만 넣는다. 그사이 글이 바뀌었으면(해시가 다르면) 409로 거절해 다시 확인하게
  한다. 고른 빈틈이 내 글에서 나왔으면(M 번호) 그 글도 넣기로 했고 글이 그대로일 때만 보낸다(뺀 글에서 나온 문장이 빈틈에 섞여 나가지 않게).
- 같은 입력: 작업·논문과 노트 해시·보낸 글·빈틈·개수·모델·연구 맥락·지시문이 모두 같은, 만들어진 기록이 있으면 부르지 않고 그 기록을 알린다.
  사용자가 다시 만들기를 고르면(again) 새로 부른다.
- 노트가 빈틈을 만든 때와 다르면(해시) 번호가 어긋나므로 거절하고 빈틈을 다시 만들게 한다.
"""
import hashlib
import json
import re

import paper_models

from . import reading
from .config import config_file
from .ideas import COUNTS, READING_KINDS, summary
from .jobs import JobError
from .modelprefs import ModelPrefs
from .readmarks import ReadMarks

OWN_GAP_CHARS = 300
MAX_GAPS = 10


def picked_texts(papers, send):
    """화면이 확인한 묶음 → paper_run texts. send = [[k(1부터), kind, sha], …]. 없는 묶음·바뀐 글이면 거절."""
    if not isinstance(send, list) or len(send) > len(papers) * len(reading.KINDS):
        raise JobError("보낼 내 글 목록(send) 형식이 아닙니다.")
    want = {}
    for x in send:
        if not (isinstance(x, list) and len(x) == 3 and isinstance(x[0], int) and not isinstance(x[0], bool) and 1 <= x[0] <= len(papers)
                and x[1] in reading.KINDS and isinstance(x[2], str) and (x[0], x[1]) not in want):
            raise JobError("보낼 내 글 목록(send) 형식이 아닙니다.")
        want[x[0], x[1]] = x[2]
    out = []
    for k, p in enumerate(papers, 1):
        have = {g["kind"]: g["sha"] for g in p["groups"]}
        for (n, kind), sha in want.items():
            if n == k and have.get(kind) != sha:
                raise JobError(f"P{k}의 {reading.KINDS[kind]}이(가) 확인한 뒤 바뀌었습니다. 보낼 글을 다시 확인하세요.", 409)
        out += [{"of": f"P{k}", "id": t["id"], "kind": t["kind"], "label": t["label"], "text": t["text"]} for t in p["texts"] if (k, t["kind"]) in want]
    return out


def _prompt_sha(settings, use_rq):
    h = hashlib.sha256()
    for path in (settings.pipeline_root / "config" / "prompts" / "reading.md", *((config_file("research.md"),) if use_rq else ())):
        try:
            h.update(path.read_bytes())
        except OSError:
            h.update(b"-")
    return h.hexdigest()


def _gap_record(runner, rid):
    rec = runner.store.load(rid)
    if not rec:
        raise JobError("빈틈 기록이 없습니다.", 404)
    if rec.get("kind") != "gaps" or rec.get("status") != "generated":
        raise JobError("빈틈 후보를 만든 기록이 아닙니다.", 409)
    return rec


def _gaps(rec, picks, own, texts):
    """고른 빈틈(기록의 몇 번째, 1부터)과 직접 쓴 빈틈 → paper_run gaps. 내 글에서 나온 빈틈은 그 글을 그대로 보낼 때만."""
    out = []
    found = ((rec.get("check") or {}).get("stats") or {}).get("gaps") or [] if rec else []
    if not isinstance(picks, list) or any(not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(found) for n in picks) or len(set(picks)) != len(picks):
        raise JobError("고른 빈틈 번호가 기록에 없습니다.")
    sent = {f"{t['of']}-{t['id']}": t["text"] for t in texts}
    was = {f"{t['of']}-{t['id']}": t["text"] for t in (rec or {}).get("texts") or []}
    for n in sorted(picks):
        g = found[n - 1]
        if g.get("bad_refs"):
            raise JobError(f"빈틈 {n}에 지어낸 번호가 있어 아이디어에 쓰지 않습니다. 다른 빈틈을 고르거나 직접 쓰세요.", 409)
        for r in g["refs"]:
            if "-M" in r and r not in sent:
                raise JobError(f"빈틈 {n}은(는) 뺀 내 글({r})에서 나왔습니다. 그 글을 넣거나 이 빈틈을 빼세요.", 409)
            if "-M" in r and sent[r] != was.get(r):
                raise JobError(f"빈틈 {n}이(가) 나온 내 글({r})이 그 뒤 바뀌었습니다. 빈틈을 다시 만드세요.", 409)
        out.append({"id": f"G{len(out) + 1}", "source": "ai", "title": g["title"], "text": g["text"], "refs": [r for r in g["refs"] if "-" in r], "from": [rec["id"], n]})
    if own is not None:
        text = re.sub(r"\s+", " ", own).strip() if isinstance(own, str) else ""
        if not text or len(text) > OWN_GAP_CHARS:
            raise JobError(f"직접 쓰는 빈틈은 1~{OWN_GAP_CHARS}자 한 줄입니다.")
        out.append({"id": f"G{len(out) + 1}", "source": "mine", "title": text, "text": text, "refs": [], "from": None})
    if not 1 <= len(out) <= MAX_GAPS:
        raise JobError(f"빈틈을 1~{MAX_GAPS}개 고르거나 직접 쓰세요.")
    return out


def start(runner, op, body):
    """→ 시작한 기록의 요약, 또는 같은 입력의 기록이 있으면 {"saved": 요약}. op = gaps | ideas."""
    s = runner.settings
    use_rq, count = body.get("use_rq") is not False, body.get("count", COUNTS[0])
    rec = None
    if op == "ideas":
        if not isinstance(count, int) or isinstance(count, bool) or not COUNTS[0] <= count <= COUNTS[1]:
            raise JobError(f"아이디어 수는 {COUNTS[0]}~{COUNTS[1]}개입니다.")
        if body.get("record") is not None:
            rec = _gap_record(runner, body["record"])
    cks = [p["citekey"] for p in rec["papers"]] if rec else reading.check_citekeys(s, body.get("citekeys"))
    marks = ReadMarks(s).load()
    unread = [ck for ck in cks if not (marks.get(ck) or {}).get("read")]
    if unread:
        raise JobError(f"읽음으로 표시한 논문만 쓸 수 있습니다: {', '.join(unread)}", 409)
    papers = reading.compare(s, cks)["papers"]
    if rec:
        for p, old in zip(papers, rec["papers"]):
            if ((p["note"].get("sha256") if p["note"]["status"] == "ok" else None)) != (old.get("note") or {}).get("sha256"):
                raise JobError(f"{p['label']}({p['citekey']})의 검증 노트가 빈틈을 만든 때와 다릅니다. 빈틈을 다시 만드세요.", 409)
    if body.get("notes") != [p["note"].get("sha256") if p["note"]["status"] == "ok" else None for p in papers]:
        raise JobError("검증 노트가 확인한 뒤 바뀌었거나 지금 읽을 수 없습니다. 보낼 내용을 다시 확인하세요.", 409)
    texts = picked_texts(papers, body.get("send"))
    gaps = _gaps(rec, body.get("gaps") or [], body.get("own"), texts) if op == "ideas" else []
    if not any(p["note"]["status"] == "ok" for p in papers) and not texts:
        raise JobError("쓸 수 있는 검증 노트도 보낼 내 글도 없습니다.", 409)
    notes = [{"run_id": p["note"]["run_id"], "sha256": p["note"]["sha256"]} if p["note"]["status"] == "ok" else None for p in papers]
    model, source = ModelPrefs(s).request("ideas")                      # 아이디어 줄(빈틈·아이디어 모두. 강도가 없으면 지금과 같은 요청·키)
    request = {"op": op, "papers": [{"citekey": p["citekey"], "title": re.sub(r"\s+", " ", p["title"]).strip()[:300], "note": n} for p, n in zip(papers, notes)],
               "texts": [{k: t[k] for k in ("of", "id", "label", "text")} for t in texts], "use_rq": use_rq} | model
    if op == "ideas":
        request |= {"gaps": [{k: g[k] for k in ("id", "source", "text", "refs")} for g in gaps], "count": count}
    if request.get("engine") == "agy":                                  # 보낼 내 글·빈틈만으로(노트 제외 = 하한) 넘으면 작업을 만들지 않는다
        why = paper_models.agy_too_long(sum(paper_models.agy_bytes(x["text"].strip()) for x in request["texts"] + request.get("gaps", [])))
        if why:
            raise JobError(why)
    key = hashlib.sha256(json.dumps([request, _prompt_sha(s, use_rq)], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    if body.get("again") is not True:
        same = next((r for r in runner.store.list() if r.get("key") == key and r.get("status") == "generated"), None)
        if same:
            return {"saved": summary(same)}
    return runner._launch(request, [], {
        "count": count if op == "ideas" else None, "use_rq": use_rq, "key": key, "texts": texts, "gaps": gaps, "warnings": list(source.get("warnings", [])), "model_source": source,
        "papers": [{"label": p["label"], "citekey": p["citekey"], "title": p["title"][:300],
                    "note": n and n | {"hash": p["note"]["hash"]}, "note_reason": None if n else p["note"].get("reason")} for p, n in zip(papers, notes)],
    }, kind=READING_KINDS[0] if op == "gaps" else READING_KINDS[1], cmd=("reading", reading.source_args(s)))
