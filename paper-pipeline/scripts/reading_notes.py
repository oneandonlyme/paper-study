"""검증 노트 1편 → 비교·빈틈 찾기에 쓰는 칸·근거 행·한계. 모델·쓰기 없음.

부르는 쪽: paper_run.py reading(op notes·gaps·ideas). paper-workspace는 이 코드를 import하지 않고 그 명령의 JSON만 쓴다.
노트 찾기  실행 노트는 <결과 폴더>/<run-id>/<citekey>.md. 기록 속 절대 경로는 쓰지 않는다(데이터를 옮겨도 같은 자리를 찾게).
  state.json이 read·verify이고 verified이며 그 논문의 것이고, 노트 바이트의 sha256이 기록(output_files "최종 노트",
  없으면 result.note_sha256)과 같을 때만 쓴다. 기록에 해시가 없는 실행 노트는 쓰지 않는다.
  실행 기록이 없는 검증 노트(<노트 폴더>/<citekey>.md)는 해시 기록이 없어 hash "none"으로 표시하고 쓴다.
읽기  링크·폴더·큰 파일(1 MiB)은 거절한다. 읽은 바이트로 해시를 재고 같은 바이트를 해석한다(사이에 바뀌지 않게).
해석  parse_note(주장-근거표 행 R·C, 한계 L, 쪽). frontmatter에 없는 값은 빈 목록이다(지어내지 않는다).
"""
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

import yaml

from common import paper_os, read_note

NOTE_MAX_BYTES = 1024 * 1024
FIELDS = ("problem", "threat_model", "method", "data", "benchmark", "evaluation", "metrics", "key_results", "attack", "defense")
FIELD_LABEL = {"problem": "문제", "threat_model": "위협 모델", "method": "방법", "data": "데이터", "benchmark": "벤치마크", "evaluation": "평가",
               "metrics": "지표", "key_results": "핵심 결과", "attack": "공격", "defense": "방어"}
PAGE_END_RE = re.compile(r"\|\s*p\.(\d+)\s*$")
FACT_RE = re.compile(r"\[사실-p\.(\d+)\]")
ROW_ID = re.compile(r"[RC]\d+")
ROW_ID_ANY = re.compile(r"(?<![A-Za-z0-9])([RC]\d+)(?![0-9])")


class NoteError(Exception):
    """노트를 쓰지 않는 이유(사용자에게 보일 글, 경로를 넣지 않는다). code: missing | link | too_large | hash_mismatch | no_hash_record |
    not_verified | other_paper | unreadable."""

    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def _section_lines(body, heading):
    """heading으로 시작하는 절 → 같은 수준 이상의 다음 제목 전까지의 글 줄(빈 줄·주석 제외)."""
    m = re.search(rf"^(#+) {re.escape(heading)}[^\n]*\n", body, re.M)
    if not m:
        return []
    end = re.search(rf"^#{{1,{len(m.group(1))}}} ", body[m.end():], re.M)
    sec = body[m.end():m.end() + (end.start() if end else len(body))]
    return [l.rstrip() for l in sec.splitlines() if l.strip() and not l.strip().startswith("<!--")]


def parse_note(path):
    """문헌노트 → {fm, rows(주장-근거표), limitations}."""
    fm, body = read_note(path)
    fm = fm or {}
    rows = {}
    for line in body.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if len(cells) >= 5 and ROW_ID.fullmatch(cells[0]) and any(cells[1:]):
            m = FACT_RE.search(cells[2])
            rows[cells[0]] = {"id": cells[0], "claim": cells[1], "tag": cells[2], "where": cells[3], "quote": cells[4],
                              "page": int(m.group(1)) if m else None, "fact": bool(m)}
    lim_lines = [l.strip()[1:].strip() for l in _section_lines(body, "한계") if l.strip().startswith("-")]
    if not lim_lines:
        lim_lines = [str(x) for x in (fm.get("limitations") or [])]
    limits = []
    for i, l in enumerate(lim_lines, 1):
        m = FACT_RE.search(l) or re.search(r"\|\s*p\.(\d+)\s*$", l)
        limits.append({"id": f"L{i}", "text": l, "page": int(m.group(1)) if m else None,
                       "fact": l.startswith("(저자)") and bool(FACT_RE.search(l)) and "[해석]" not in l and "[추정]" not in l})
    return {"fm": fm, "rows": rows, "limitations": limits}


def _read(path):
    """링크를 따라가지 않고 일반 파일의 바이트(1 MiB까지)."""
    try:
        fd = paper_os.open_nofollow(path, os.O_RDONLY | paper_os.O_NONBLOCK)
    except FileNotFoundError:
        raise NoteError("missing", "검증 노트 파일이 없음")
    except OSError as e:
        raise NoteError("link" if paper_os.is_link(path) else "unreadable", f"검증 노트를 열 수 없음({e.strerror})")
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NoteError("link", "검증 노트가 일반 파일이 아님")
        data = f.read(NOTE_MAX_BYTES + 1)
    if len(data) > NOTE_MAX_BYTES:
        raise NoteError("too_large", f"검증 노트가 {NOTE_MAX_BYTES}바이트를 넘음")
    return data


def _recorded_sha(state):
    """기록된 최종 노트의 sha256. 없으면 None."""
    for f in state.get("output_files") or []:
        if isinstance(f, dict) and f.get("label") == "최종 노트":
            return f.get("sha256")
    result = state.get("result")
    return result.get("note_sha256") if isinstance(result, dict) else None


def note_bytes(citekey, run_id, runs_root, out_root, notes_dir):
    """→ (노트 바이트, hash "ok" | "none"). run_id가 None이면 옛 검증 노트. 쓸 수 없으면 NoteError."""
    if run_id is None:
        return _read(Path(notes_dir) / f"{citekey}.md"), "none"
    folder = Path(runs_root) / run_id
    if paper_os.is_link(folder) or paper_os.is_link(Path(out_root) / run_id):
        raise NoteError("link", "실행 폴더가 링크임")
    try:
        state = json.loads(_read(folder / "state.json").decode("utf-8"))
    except (ValueError, NoteError):
        raise NoteError("unreadable", "실행 기록을 읽을 수 없음")
    if not isinstance(state, dict) or state.get("run_id") != run_id or state.get("citekey") != citekey:
        raise NoteError("other_paper", "다른 논문의 실행 기록임")
    if state.get("command") not in ("read", "verify") or state.get("status") != "verified":
        raise NoteError("not_verified", "검증을 통과한 실행이 아님")
    want = _recorded_sha(state)
    if not isinstance(want, str) or not re.fullmatch(r"[0-9a-f]{64}", want):
        raise NoteError("no_hash_record", "실행 기록에 노트 해시가 없음")
    data = _read(Path(out_root) / run_id / f"{citekey}.md")
    if hashlib.sha256(data).hexdigest() != want:
        raise NoteError("hash_mismatch", "검증 노트가 기록된 해시와 다름(검증 뒤 바뀜)")
    return data, "ok"


def _values(v):
    """frontmatter 값 → 빈칸이 아닌 글 목록."""
    items = v if isinstance(v, list) else [v]
    return [t for t in (str(x).strip() for x in items if x is not None) if t]


def _refs(text, pages):
    """글이 가리키는 근거 행(노트에 있는 것만) → [{id, page}]."""
    return [{"id": i, "page": pages[i]} for i in dict.fromkeys(ROW_ID_ANY.findall(text)) if i in pages]


def load_note(citekey, run_id, runs_root, out_root, notes_dir):
    """→ {citekey, run_id, hash, sha256, title, authors, year, venue, doi, arxiv, fields, rows, limits}. 쓸 수 없으면 NoteError."""
    data, hashed = note_bytes(citekey, run_id, runs_root, out_root, notes_dir)
    with tempfile.TemporaryDirectory(prefix="reading-") as tmp:          # 해시를 잰 그 바이트를 해석한다
        paper_os.trust(tmp)
        copy = Path(tmp) / "note.md"
        paper_os.write_bytes(copy, data)
        try:
            head = re.match(r"---\n(.*?)\n---", data.decode("utf-8"), re.S)      # 별칭(*a)은 펼치기 전에 거절한다(작은 글이 큰 값이 되지 않게)
            if head and any(isinstance(e, yaml.AliasEvent) for e in yaml.parse(head.group(1), Loader=yaml.SafeLoader)):
                raise ValueError("별칭")
            note = parse_note(copy)
        except (ValueError, yaml.YAMLError, TypeError, AttributeError, RecursionError, OverflowError) as e:
            raise NoteError("unreadable", f"검증 노트 형식을 읽을 수 없음({type(e).__name__})")
    fm = note["fm"] if isinstance(note["fm"], dict) else {}
    if fm.get("citekey") != citekey:
        raise NoteError("other_paper", "노트의 citekey가 이 논문과 다름")
    pages = {i: r["page"] for i, r in note["rows"].items()}
    rows = [{k: r[k].replace("\\|", "|") if isinstance(r[k], str) else r[k] for k in ("id", "claim", "tag", "where", "quote", "page", "fact")}
            for r in note["rows"].values()]
    fields = {}
    for name in FIELDS:
        fields[name] = []
        for n, text in enumerate(_values(fm.get(name)), 1):
            m = PAGE_END_RE.search(text)
            row = f"R{n}" if name == "key_results" and f"R{n}" in pages else None
            fields[name].append({"text": text, "page": int(m.group(1)) if m else None, "id": row,
                                 "refs": [r for r in _refs(text, pages) if r["id"] != row]})
    limits = []
    for x in note["limitations"]:
        who = re.match(r"\((저자|AI)\)", x["text"])
        limits.append({"id": x["id"], "who": who.group(1) if who else None, "text": x["text"], "fact": x["fact"], "page": x["page"],
                       "pages": [int(p) for p in dict.fromkeys(FACT_RE.findall(x["text"]))], "refs": _refs(x["text"], pages)})
    text = lambda v: str(v).strip() if isinstance(v, (str, int)) and not isinstance(v, bool) else ""    # noqa: E731
    return {"citekey": citekey, "run_id": run_id, "hash": hashed, "pipeline": text(fm.get("pipeline")), "sha256": hashlib.sha256(data).hexdigest(), "title": text(fm.get("title")) or citekey,
            "authors": [str(a) for a in fm["authors"]] if isinstance(fm.get("authors"), list) else [], "year": text(fm.get("year")),
            "venue": text(fm.get("venue")), "doi": text(fm.get("doi")), "arxiv": text(fm.get("arxiv")),
            "fields": fields, "rows": rows, "limits": limits}


def items(note):
    """노트 1편의 가리킬 수 있는 번호 → {id: {text, pages, fact, quote, result}}. 사실 = [사실-p.N] 행과 쪽이 있는 (저자) 한계.
    quote는 숫자 대조에 쓰는 원문 인용(밖으로 내지 않는다), result는 그 행의 핵심 결과와 조건."""
    keys = {v["id"]: v["text"] for v in note["fields"]["key_results"] if v["id"]}
    out = {r["id"]: {"text": r["claim"], "pages": [r["page"]] if r["fact"] else [], "fact": r["fact"], "quote": r["quote"], "result": keys.get(r["id"], "")}
           for r in note["rows"]}
    out |= {x["id"]: {"text": x["text"], "pages": x["pages"] if x["fact"] else [], "fact": x["fact"], "quote": "", "result": ""} for x in note["limits"]}
    return out


def note_block(note):
    """모델에 주는 비교 자료(원문 인용 글은 넣지 않는다)."""
    out = [f"제목: {note['title']}", "서지: " + (" · ".join(x for x in (note["year"], note["venue"]) if x) or "노트에 없음"),
           "검증: " + ("독해·독립 검증을 통과한 노트" if note["hash"] == "ok" else "실행 기록이 없는 검증 노트(해시 기록 없음)")
           + (f", 노트 상태 {note['pipeline']}" if note["pipeline"] not in ("verified", "") else ""), "", "[칸]"]
    for name in FIELDS:
        vals = [v["text"] for v in note["fields"][name]]
        out.append(f"{FIELD_LABEL[name]}: " + (" / ".join(vals) if vals else "노트에 없음"))
    out += ["", "[근거 행]"]
    out += [f"{r['id']} ({'사실 p.' + str(r['page']) if r['fact'] else '해석·추정, 사실 아님'}): {r['claim']}" for r in note["rows"]] or ["노트에 없음"]
    out += ["", "[한계]"]
    out += [f"{x['id']} ({x['who'] or '구분 없음'}, {'사실 p.' + ','.join(map(str, x['pages'])) if x['fact'] else '해석, 사실 아님'}): {x['text']}"
            for x in note["limits"]] or ["노트에 없음"]
    return "\n".join(out)
