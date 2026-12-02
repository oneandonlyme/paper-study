"""읽은 논문 1편의 읽기 기록을 한곳에서 읽는다. 읽기 전용이다.

collect()가 모으는 것
  ① 검증 노트: catalog가 고른 verified 실행(또는 실행 기록이 없는 검증 노트)의 칸·주장-근거표·한계. 해석과 해시 대조는 paper-pipeline이 한다
     (`paper_run.py reading`의 op notes, 모델·쓰기 없음). 기록의 sha256과 다르면 쓰지 않고, 옛 노트는 hash "none"이다.
  ② 해설 사본의 "나의 메모": 노트 폴더의 <citekey>-explain(-vN).md의 그 절만(판마다 따로).
  ③ 튜터: 지금 세션의 통과한 내 설명·6점 이상 내 답(tutor.note)과 노트 폴더의 한 장 노트 <citekey>-tutor(-vN).md에서 내가 쓴 글.
  ④ 주간 안내(선택 기능, 커리큘럼이 있을 때만): 안내 폴더(guide_dir)의 안내에서 7.1 나의 정리·7.2 질문만.
조교 대화는 읽지 않는다. 상태를 모은 새 파일이나 DB를 만들지 않는다(요청마다 다시 읽는다).
상태  ok | blank(빈칸) | template(양식 그대로) | none(파일·기록 없음) | unreadable(읽을 수 없음, 이유) | same(앞의 글과 같음) | off(그 폴더를 읽지 않음)
폴더 읽기  설정 notes_dir 폴더와 안내 폴더의 바로 아래 .md만. 링크를 따라가지 않고 열고(Windows에는 dir_fd가 없어 경로로 열고 링크인지 확인한다),
  링크·하드 링크·폴더·특수 파일·256 KiB 넘는 파일·다른 citekey는 거절한다. 파일 이름은 NFC로 비교한다. 쓰지 않는다.
내 글 번호  논문마다 M1, M2 …(②→③→④ 순서). 묶음(종류)마다 보낼 글의 해시가 있어, 화면이 확인한 글만 그대로일 때만 보낼 수 있다.

    .venv/bin/python -m app.reading      # paper-workspace에서. 읽은 출처별 건수(JSON, 자료를 옮길 때 전후 대조용)
"""
import errno
import hashlib
import html
import json
import os
import re
import stat
import subprocess
import sys
import threading
import unicodedata
from collections import Counter

from . import catalog, notes, tutor
from .config import paper_os
from .jobs import JobError, parse_output

ANALYSIS, WEEKLY = "노트 폴더", "안내 폴더"                         # 이 두 폴더만 읽는다(settings.vault_notes·weekly_notes)
MAX_FILE = 256 * 1024
MAX_ENTRIES = 5000
ANALYSIS_RE = re.compile(r"(.+)-(explain|tutor)(?:-v\d{1,4})?\.md")
WEEKLY_RE = re.compile(r"\d{4}-\d{2}-\d{2} W\d{2} (\S+)(?: v\d{1,4})?\.md")
KINDS = {"memo": "나의 메모", "explain": "튜터 내 설명", "answer": "튜터 내 답", "note": "튜터 한 장 노트", "summary": "주간 나의 정리", "question": "주간 질문"}
# 주간 안내 7.1의 빈 양식(paper-pipeline weekly_paper.section7과 같은 글, tests/test_reading.py가 맞춰 본다)
TEMPLATE_71 = ("- 이 논문이 푸는 문제(한 문장):", "- 가장 설득력 있는 근거(쪽):", "- 동의하지 않거나 의심스러운 점:", "- 내 연구에 가져올 것:")
_flat = lambda s: re.sub(r"\s+", "", s)                             # noqa: E731  빈칸이 조금 달라도 양식으로 본다
FLAT_71, HEAD_72 = tuple(_flat(t) for t in TEMPLATE_71), ["#", "질문", "다음에확인할곳"]
WEEKLY_END = r"### 7\.\d |## \d+\."                                # 7.1·7.2 절은 양식의 다음 제목에서 끝난다
NOTE_FIELDS = (("problem", "문제"), ("threat_model", "위협 모델"), ("method", "방법"), ("data", "데이터"), ("benchmark", "벤치마크"),
               ("evaluation", "평가"), ("metrics", "지표"), ("key_results", "핵심 결과"), ("attack", "공격"), ("defense", "방어"))
MD_UNESCAPE_RE = re.compile(r"\\([\\`*_\[\](){}!|~$#+.<>-])")
NOTES_TIMEOUT = 60
NOTES_MAX_OUTPUT = 32 * 1024 * 1024
GATE_WAIT = 30
_gate = threading.Lock()                                          # 화면을 여러 번 열어도 paper_run을 한 번에 하나만 띄운다(mindmap.py와 같음)


class Unreadable(Exception):
    """읽지 않는 이유(경로를 넣지 않는다)."""


# ── 노트 폴더(읽기만) ──

def _open_folder(folder):
    """읽는 폴더를 링크를 따라가지 않고 연다 → fd(Windows는 None). 없으면 FileNotFoundError, 링크·폴더 아님이면 OSError."""
    os.lstat(folder)                                                 # 없으면 FileNotFoundError
    if os.path.realpath(folder) != str(folder):
        raise OSError(errno.ELOOP, "중간 폴더가 링크로 바뀜")
    if paper_os.IS_WINDOWS:
        if paper_os.is_link(folder) or not os.path.isdir(folder):
            raise OSError(errno.ENOTDIR, "링크이거나 폴더가 아님")
        return None
    return os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


def _read_file(folder, fd, name):
    """폴더 바로 아래 파일 하나의 글. 링크·하드 링크·특수 파일·큰 파일·UTF-8 아님은 Unreadable."""
    try:
        f = paper_os.open_nofollow(name if fd is not None else os.path.join(folder, name),
                                   os.O_RDONLY | paper_os.O_NONBLOCK, dir_fd=fd)
    except OSError as e:
        raise Unreadable(f"열 수 없음({e.strerror})")
    with os.fdopen(f, "rb") as fh:
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise Unreadable("링크이거나 일반 파일이 아님")
        try:
            data = fh.read(MAX_FILE + 1)
        except OSError as e:
            raise Unreadable(f"읽을 수 없음({e.strerror})")
    if len(data) > MAX_FILE:
        raise Unreadable(f"파일이 {MAX_FILE // 1024} KiB를 넘음")
    try:
        return unicodedata.normalize("NFC", data.decode("utf-8")).replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        raise Unreadable("UTF-8 글이 아님")


class Vault:
    """두 폴더(노트·안내)의 파일 이름을 한 번 읽어 citekey별로 나눈다(파일 내용은 필요한 것만 그때 읽는다). 폴더마다 (off | ok | none | unreadable, 이유)."""

    def __init__(self, settings):
        self.settings, self.files = settings, {}
        self.dirs = {ANALYSIS: settings.vault_notes, WEEKLY: settings.weekly_notes}
        self.folders = dict.fromkeys(self.dirs, ("off", None))
        self.weekly_seen = None
        if settings.weekly_problem and settings.weekly_notes is None and self.dirs[ANALYSIS] is not None:
            self.folders[WEEKLY] = "unreadable", settings.weekly_problem          # 커리큘럼은 있으나 안내 폴더를 정할 수 없음
        for folder, path in self.dirs.items():
            if path is None:
                continue
            try:
                fd = _open_folder(path)
                try:
                    with os.scandir(fd if fd is not None else path) as it:
                        names = sorted(e.name for e in it if unicodedata.normalize("NFC", e.name).endswith(".md"))
                finally:
                    if fd is not None:
                        os.close(fd)
                if len(names) > MAX_ENTRIES:
                    raise OSError(0, f"파일이 {MAX_ENTRIES}개를 넘음")
                self.files[folder], self.folders[folder] = names, ("ok", None)
            except FileNotFoundError:
                self.folders[folder] = "none", f"{folder}가 없음"
            except OSError as e:
                self.folders[folder] = "unreadable", f"{folder}를 읽을 수 없음({e.strerror or type(e).__name__})"

    @property
    def names(self):
        return self.files.get(ANALYSIS, [])

    @property
    def view(self):
        """화면에 보일 상태: 두 폴더 가운데 나쁜 쪽과 이유."""
        worst = max(self.folders.values(), key=lambda f: ("off", "ok", "none", "unreadable").index(f[0]))
        return {"state": worst[0], "reason": worst[1]}

    def _text(self, folder, name):
        fd = None
        try:
            fd = _open_folder(self.dirs[folder])
            return _read_file(self.dirs[folder], fd, name)
        except OSError as e:
            raise Unreadable(f"폴더를 열 수 없음({e.strerror})")
        finally:
            if fd is not None:
                os.close(fd)

    def analysis(self, citekey, kind):
        """노트 폴더의 <citekey>-<kind>(-vN).md → [(파일 이름, 본문 또는 None, 이유, citekey)]."""
        out = []
        for name in self.names:
            nfc = unicodedata.normalize("NFC", name)
            m = ANALYSIS_RE.fullmatch(nfc)
            if not m or m.group(1) != citekey or m.group(2) != kind:
                continue
            out.append(self._checked(ANALYSIS, name, nfc, citekey))
        return out

    def weekly(self, citekey):
        """안내 폴더의 그 논문 안내 → [(파일 이름, 본문 또는 None, 이유, citekey)]. 안내는 이름과 frontmatter의 citekey가 어긋나면 쓰지 않는다."""
        if self.weekly_seen is None:
            self.weekly_seen = {}
            for name in self.files.get(WEEKLY, []):
                nfc = unicodedata.normalize("NFC", name)
                m = WEEKLY_RE.fullmatch(nfc)
                named = m.group(1) if m and catalog.valid_citekey(m.group(1)) else None
                got = self._checked(WEEKLY, name, nfc, named)
                owner = named or got[3]
                if owner:
                    self.weekly_seen.setdefault(owner, []).append(got)
        return self.weekly_seen.get(citekey, [])

    def _checked(self, folder, name, nfc, citekey):
        try:
            text = self._text(folder, name)
            fm, body, problem = notes.read_frontmatter(text)
            own = catalog.normalize_citekey((fm or {}).get("citekey"))
            if fm is None:
                raise Unreadable(problem or "frontmatter 없음")
            if citekey is not None and own != citekey:
                raise Unreadable("frontmatter의 citekey가 다름")
            return nfc, body, None, own if catalog.valid_citekey(own) else None
        except Unreadable as e:
            return nfc, None, str(e), None


# ── 필요한 절만 ──

def section(body, title, level, until=r"(?!)"):
    """"#"이 level개인 제목의 절 본문. 없으면 None. until(제목 줄의 정규식)이 나오면 끝난다 — 사용자가 절 안에 쓴 제목에서 글이 잘리지 않게
    양식이 정한 다음 제목만 끝으로 본다. 코드 울타리 안의 제목은 세지 않는다."""
    out, fence = None, False
    for line in body.split("\n"):
        if re.match(r"\s{0,3}(```|~~~)", line):
            fence = not fence
        m = None if fence else re.match(r"(#{1,6})\s+(.*?)\s*$", line)
        if m and out is None and len(m.group(1)) == level and m.group(2) == title:
            out = []
            continue
        if m and out is not None and re.match(until, line):
            break
        if out is not None:
            out.append(line)
    return None if out is None else "\n".join(out)


def _strip(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()


def memo_text(body):
    """→ (상태, 글, 이유). "나의 메모"는 해설의 마지막 절이므로(explain_check 계약) 끝까지가 사용자 글이다."""
    sec = section(body, "나의 메모", 2)
    if sec is None:
        return "unreadable", "", "'나의 메모' 절이 없음"
    text = _strip(sec)
    return ("ok", text, None) if text else ("blank", "", None)


def summary_text(body):
    """7.1 나의 정리: 양식 줄만 있으면 template. 사용자가 쓴 줄과 그 앞의 양식 줄을 남긴다."""
    sec = section(body, "7.1 나의 정리", 3, WEEKLY_END)
    if sec is None:
        return "unreadable", "", "'7.1 나의 정리' 절이 없음"
    groups = [[]]
    for line in _strip(sec).split("\n"):
        line = line.rstrip()
        if any(_flat(line).startswith(t) for t in FLAT_71):
            groups.append([line])
        elif line.strip():
            groups[-1].append(line)
    kept = [g for k, g in enumerate(groups) if g and (k == 0 or len(g) > 1 or _flat(g[0]) not in FLAT_71)]
    text = "\n".join(line for g in kept for line in g).strip()
    return ("ok", text, None) if text else ("template" if len(groups) > 1 else "blank", "", None)


def question_text(body):
    """7.2 질문 표: 질문이나 확인할 곳이 적힌 행만. 빈 표 그대로면 template."""
    sec = section(body, "7.2 질문", 3, WEEKLY_END)
    if sec is None:
        return "unreadable", "", "'7.2 질문' 절이 없음"
    out, table = [], False
    for line in _strip(sec).split("\n"):
        s = line.strip()
        if not s.startswith("|"):
            out += [s] if s else []
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", s.strip("|"))]
        if [_flat(c) for c in cells] == HEAD_72 or all(re.fullmatch(r":?-+:?", c) for c in cells):
            table = True                                               # 머리행·구분행
            continue
        if any(cells[1:]):
            out.append(": ".join(x for x in (cells[0], " — 확인할 곳: ".join(c for c in cells[1:] if c)) if x))
    text = "\n".join(out).strip()
    return ("ok", text, None) if text else ("template" if table else "blank", "", None)


def tutor_note_texts(body):
    """한 장 노트(tutor_export.render)에서 사용자가 쓴 글만 → [(제목, 글)]. AI가 쓴 질문·원문 인용은 넣지 않는다."""
    plain = lambda s: html.unescape(MD_UNESCAPE_RE.sub(r"\1", s)).strip()                               # noqa: E731
    out = []
    for title, pick in (("내 설명(통과한 문장만)", lambda s: s), ("질문과 내 답(6점 이상)", lambda s: s[len("- 내 답:"):] if s.startswith("- 내 답:") else "")):
        for block in re.split(r"^### ", section(body, title, 2, "## ") or "", flags=re.M)[1:]:
            lines = block.split("\n- 근거 원문")[0].split("\n")
            text = "\n".join(t for t in (pick(x.strip()) for x in lines[1:]) if t.strip())
            if text.strip():
                out.append((plain(lines[0]), plain(text)))
    return out


# ── ① 검증 노트(paper_run reading) ──

def run_paper(settings, request, runner=subprocess.run):
    """paper_run.py reading(op notes)을 하위 프로세스로 → 출력 JSON. 한 번에 하나."""
    argv = [str(settings.pipeline_python), str(settings.paper_run), "reading", *source_args(settings)]
    if not _gate.acquire(timeout=GATE_WAIT):
        raise JobError("다른 노트 읽기가 실행 중입니다. 잠시 뒤 다시 하세요.", 503)
    try:
        p = runner(argv, input=json.dumps(request, ensure_ascii=False), capture_output=True, text=True, encoding="utf-8", timeout=NOTES_TIMEOUT, cwd=str(settings.workspace))
    except subprocess.TimeoutExpired:
        raise JobError(f"검증 노트 읽기가 {NOTES_TIMEOUT}초 안에 끝나지 않았습니다.", 504)
    except (OSError, subprocess.SubprocessError) as e:
        raise JobError(f"검증 노트 읽기를 실행하지 못했습니다: {type(e).__name__}", 500)
    finally:
        _gate.release()
    out = parse_output(p.stdout) if len(p.stdout or "") <= NOTES_MAX_OUTPUT else None
    if not out:
        print(f"주의: 검증 노트 읽기의 출력이 JSON이 아닙니다(종료 코드 {p.returncode}): {(p.stderr or '').strip()[-300:]}", file=sys.stderr, flush=True)
        raise JobError(f"검증 노트 읽기의 출력이 JSON이 아닙니다(종료 코드 {p.returncode}, 이유는 서버 출력).", 500)
    if out.get("status") != "done":
        raise JobError(f"검증 노트를 읽지 못했습니다: {str((out.get('failure') or {}).get('detail') or '이유 없음')[:300]}", 500)
    return out


def source_args(settings):
    """이 서버가 읽는 기록 폴더를 그대로 넘긴다(시험 인스턴스도 같은 자리를 읽게)."""
    s = settings.main_source
    return ["--runs-dir", str(s.runs_root), "--out-dir", str(s.out_root), "--notes-dir", str(settings.legacy_notes_dir)]


def _s(v, limit=None):
    return v[:limit] if isinstance(v, str) else ""


def _page(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v < 100_000 else None


def _refs(v):
    return [{"id": x["id"], "page": _page(x.get("page"))} for x in (v if isinstance(v, list) else [])
            if isinstance(x, dict) and re.fullmatch(r"[RC]\d{1,3}", str(x.get("id")))]


def _clean_note(n):
    """paper_run이 낸 노트 1편 → 아는 칸만(자르지 않는다. 크기는 노트 1 MiB·출력 상한으로 묶인다)."""
    fields = n.get("fields") if isinstance(n.get("fields"), dict) else {}
    out = {"run_id": n["run_id"] if isinstance(n.get("run_id"), str) and catalog.RUN_ID_RE.fullmatch(n["run_id"]) else None,
           "hash": "ok" if n.get("hash") == "ok" else "none", "pipeline": _s(n.get("pipeline"), 30), "sha256": n["sha256"] if re.fullmatch(r"[0-9a-f]{64}", str(n.get("sha256"))) else None,
           "title": _s(n.get("title"), 300), "year": _s(n.get("year"), 20), "venue": _s(n.get("venue"), 200),
           "prompt_chars": n.get("prompt_chars") if isinstance(n.get("prompt_chars"), int) else 0, "fields": {}, "rows": [], "limits": []}
    if not out["sha256"]:
        raise ValueError("노트 해시")
    for name, _ in NOTE_FIELDS:
        vals = fields.get(name) if isinstance(fields.get(name), list) else []
        out["fields"][name] = [{"text": _s(v.get("text")), "page": _page(v.get("page")), "refs": _refs(v.get("refs")),
                                "id": v["id"] if re.fullmatch(r"R\d{1,3}", str(v.get("id"))) else None} for v in vals if isinstance(v, dict) and v.get("text")]
    for r in (n.get("rows") if isinstance(n.get("rows"), list) else []):
        if isinstance(r, dict) and re.fullmatch(r"[RC]\d{1,3}", str(r.get("id"))):
            out["rows"].append({"id": r["id"], "claim": _s(r.get("claim")), "page": _page(r.get("page")), "fact": r.get("fact") is True,
                                "where": _s(r.get("where"), 200)})
    for x in (n.get("limits") if isinstance(n.get("limits"), list) else []):
        if isinstance(x, dict) and re.fullmatch(r"L\d{1,3}", str(x.get("id"))):
            out["limits"].append({"id": x["id"], "who": x["who"] if x.get("who") in ("저자", "AI") else None, "text": _s(x.get("text")), "fact": x.get("fact") is True,
                                  "page": _page(x.get("page")), "refs": _refs(x.get("refs"))})
    return out


def load_notes(settings, rows, runner=subprocess.run):
    """목록 행(catalog) → {citekey: {"status": "ok" | "none" | "unusable", …}}. 검증 노트가 없는 논문은 부르지 않는다."""
    out, ask = {}, []
    for row in rows:
        v = row.get("verified")
        if not v:
            out[row["citekey"]] = {"status": "none", "reason": "검증 노트 없음"}
        else:
            ask.append({"citekey": row["citekey"], "run_id": v.get("run_id") if v["source"] == "run" else None})
    for k in range(0, len(ask), settings.reading_max_papers):
        part = ask[k:k + settings.reading_max_papers]
        got = run_paper(settings, {"op": "notes", "papers": part}, runner).get("notes")
        for p, n in zip(part, got if isinstance(got, list) and len(got) == len(part) else [None] * len(part)):
            if not isinstance(n, dict) or n.get("citekey") != p["citekey"]:
                out[p["citekey"]] = {"status": "unusable", "reason": "읽기 결과가 없음"}
            elif n.get("status") != "ok":
                out[p["citekey"]] = {"status": "unusable", "reason": _s(n.get("reason"), 200) or "읽을 수 없음", "code": _s(n.get("code"), 40)}
            else:
                try:
                    out[p["citekey"]] = {"status": "ok"} | _clean_note(n)
                except (ValueError, KeyError, TypeError) as e:
                    out[p["citekey"]] = {"status": "unusable", "reason": f"읽기 결과 형식이 다름({e})"}
    return out


# ── ②③④ 내 글 ──

def my_records(settings, citekey, vault=None):
    """→ {"sources": [{kind, file, status, reason, chars}], "texts": [{id, kind, label, text}]}. 글이 없는 출처도 상태로 남긴다."""
    vault = vault or Vault(settings)
    sources, texts, seen = [], [], set()

    def add(kind, status, reason=None, file=None, items=()):
        n = 0
        for label, text in items:
            key = re.sub(r"\W+", "", text)
            if kind == "note" and key in seen:                              # 한 장 노트는 튜터 기록의 사본이다
                continue
            seen.add(key)
            n += len(text)
            texts.append({"id": f"M{len(texts) + 1}", "kind": kind, "label": " · ".join(x for x in (KINDS[kind], label) if x)[:120], "text": text})
        if status == "ok" and not n:
            status = "same"
        sources.append({"kind": kind, "label": KINDS[kind], "file": file, "status": status, "reason": reason, "chars": n})

    def vault_files(kind, folder, found, read):
        """파일마다 (상태, 글…)을 더한다. 파일이 하나도 없으면 none(그 폴더를 못 읽으면 off·unreadable과 이유)."""
        if not found:
            state, why = vault.folders[folder]
            add(kind, "none" if state == "ok" else state, why)
        for file, body, why, _ in found:
            if body is None:
                add(kind, "unreadable", why, file)
            else:
                status, items, reason = read(body)
                add(kind, status, reason, file, [(file if not label else f"{label} · {file}", t) for label, t in items])

    one = lambda fn: lambda body: (lambda s, t, r: (s, [(None, t)] if t else [], r))(*fn(body))            # noqa: E731
    vault_files("memo", ANALYSIS, vault.analysis(citekey, "explain"), one(memo_text))
    try:
        s = tutor.TutorStore(settings).current(citekey)[0] if catalog.valid_citekey(citekey) else None      # 형식이 다른 등록부 항목에는 튜터가 없다
        n = tutor.note(s) if s else None
        parts = {"explain": [(c["name"], c["text"]) for c in n["concepts"]], "answer": [(f"Q{a['n']} {a['score']}/10", a["text"]) for a in n["answers"]]} if n else {}
        if not all(isinstance(t, str) and t.strip() for p in parts.values() for _, t in p):
            raise ValueError("글")
        for kind in ("explain", "answer"):
            add(kind, "none" if n is None else "ok" if parts[kind] else "blank", items=parts.get(kind, ()))
    except JobError as e:
        for kind in ("explain", "answer"):
            add(kind, "unreadable", str(e)[:200])
    except (KeyError, TypeError, ValueError, AttributeError, OSError) as e:
        for kind in ("explain", "answer"):
            add(kind, "unreadable", f"튜터 기록 형식이 다름({type(e).__name__})")
    vault_files("note", ANALYSIS, vault.analysis(citekey, "tutor"), lambda b: (lambda t: ("ok" if t else "blank", t, None))(tutor_note_texts(b)))
    guides = vault.weekly(citekey)
    vault_files("summary", WEEKLY, guides, one(summary_text))
    vault_files("question", WEEKLY, guides, one(question_text))
    return {"sources": sources, "texts": texts}


def groups(texts):
    """내 글 → 묶음(종류)별 {kind, label, ids, chars, sha}. 화면이 이 묶음 단위로 보낼지 고르고, 서버는 sha가 같을 때만 보낸다."""
    out = []
    for kind, label in KINDS.items():
        ts = [t for t in texts if t["kind"] == kind]
        if ts:
            blob = "\0".join(f"{t['id']}\0{t['label']}\0{t['text']}" for t in ts)
            out.append({"kind": kind, "label": label, "ids": [t["id"] for t in ts], "chars": sum(len(t["text"]) for t in ts),
                        "sha": hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]})
    return out


# ── 모으기 ──

def collect(settings, citekey, row=None, vault=None, note=None, runner=subprocess.run):
    """논문 1편의 읽기 기록(①~④). row는 목록 행, note는 이미 읽은 검증 노트(여러 편을 한 번에 읽을 때)."""
    row = row or next((p for p in catalog.build_catalog(settings)["papers"] if p["citekey"] == citekey), None)
    if row is None:
        raise JobError(f"논문이 목록에 없습니다: {citekey}", 404)
    mine = my_records(settings, citekey, vault)
    note = note or load_notes(settings, [row], runner)[citekey]
    return {"citekey": citekey, "title": row["title"], "authors": row["authors"], "year": row["year"], "venue": row["venue"],
            "pdf": bool(row["pdf"] or row["upload"] or row["explain"]["passed_run"]), "note": note, **mine, "groups": groups(mine["texts"])}


def check_citekeys(settings, citekeys):
    """화면이 고른 citekey 목록 → 형식·중복·개수를 확인한 목록."""
    if not isinstance(citekeys, list) or not citekeys:
        raise JobError("논문을 1편 이상 고르세요.")
    if len(citekeys) > settings.reading_max_papers:
        raise JobError(f"논문은 {settings.reading_max_papers}편까지 고를 수 있습니다({len(citekeys)}편).", 413)
    out = []
    for c in citekeys:
        ck = catalog.normalize_citekey(c)
        if not catalog.valid_citekey(ck):
            raise JobError(f"citekey 형식이 아니라 비교할 수 없습니다: {ck[:60]}")
        if ck in out:
            raise JobError(f"같은 논문을 두 번 골랐습니다: {ck}")
        out.append(ck)
    return out


def compare(settings, citekeys, runner=subprocess.run):
    """비교표(모델 없음): 고른 순서대로 P1…의 읽기 기록."""
    cks = check_citekeys(settings, citekeys)
    rows = {p["citekey"]: p for p in catalog.build_catalog(settings)["papers"]}
    missing = [ck for ck in cks if ck not in rows]
    if missing:
        raise JobError(f"논문이 목록에 없습니다: {', '.join(missing)}", 404)
    vault = Vault(settings)
    found = load_notes(settings, [rows[ck] for ck in cks], runner)
    return {"papers": [{"label": f"P{k}"} | collect(settings, ck, rows[ck], vault, found[ck]) for k, ck in enumerate(cks, 1)],
            "vault": vault.view, "fields": [list(x) for x in NOTE_FIELDS], "max_papers": settings.reading_max_papers}


def with_records(settings, vault=None):
    """내 글이 하나라도 있는 논문의 citekey(읽음 표시를 제안할 논문). 목록에 있는 논문만 본다."""
    vault = vault or Vault(settings)
    named = {m.group(1) for n in vault.names for m in [ANALYSIS_RE.fullmatch(unicodedata.normalize("NFC", n))] if m}
    vault.weekly("")
    base = settings.data_dir / "tutor" / "sessions"
    try:
        tutors = {d.name for d in base.iterdir() if not paper_os.is_link(d)} if base.is_dir() and not paper_os.is_link(base) else set()
    except OSError as e:                                              # 제안만 줄어든다(비교표에는 논문마다 "읽을 수 없음"으로 보인다)
        print(f"주의: 튜터 세션 폴더를 읽지 못했습니다: {type(e).__name__}", file=sys.stderr, flush=True)
        tutors = set()
    names = {unicodedata.normalize("NFC", n) for n in named | set(vault.weekly_seen) | tutors}
    rows = {p["citekey"] for p in catalog.build_catalog(settings)["papers"]}
    return sorted(ck for ck in names & rows if my_records(settings, ck, vault)["texts"])


def source_counts(settings, runner=subprocess.run):
    """읽은 출처별 건수(데이터를 옮기기 전후 대조용). 검증 노트는 논문 수, 나머지는 출처(파일·기록) 수."""
    rows, vault = catalog.build_catalog(settings)["papers"], Vault(settings)
    found = load_notes(settings, rows, runner)
    out = {"papers": len(rows), "vault": vault.view["state"], "note": Counter(), "texts": Counter()}
    for n in found.values():
        out["note"][f"ok({n['run_id'] and '실행' or '옛 노트'}, hash {n['hash']})" if n["status"] == "ok" else n["status"]] += 1
    for row in rows:
        mine = my_records(settings, row["citekey"], vault)
        for s in mine["sources"]:
            if s["status"] not in ("none", "off"):
                out.setdefault(s["kind"], Counter())[s["status"]] += 1
        for t in mine["texts"]:
            out["texts"][t["kind"]] += 1
    return {k: dict(sorted(v.items())) if isinstance(v, Counter) else v for k, v in out.items()}


if __name__ == "__main__":
    from .config import default_settings
    json.dump(source_counts(default_settings()), sys.stdout, ensure_ascii=False, indent=2)
    print()
