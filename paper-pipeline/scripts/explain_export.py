"""점검을 통과한 해설(explain) 노트를 노트 폴더로 내보낸다. paper_run.py explain(통과 직후)과
paper_run.py export <run-id>가 부른다. CLI·스킬·웹 화면 모두 paper_run을 거치므로 동작이 같다.

대상
  노트 폴더/<citekey>-explain.md (사람이 읽고 "나의 메모"를 쓰는 사본)
통과 노트만
  state.json: command == explain, status == passed, result.check == passed. 최종 노트(results/runs/<run-id>/<citekey>-explain.md)의
  sha256이 state output_files 기록과 같고, 그 run의 pages.txt로 explain_check를 다시 돌려 통과해야 한다. 아니면 ExportError(내보내지 않음).
덮어쓰지 않음
  <citekey>-explain.md, -v2.md, -v3.md … 를 차례로 본다. frontmatter source_run이 이 run인 파일이 있으면 건너뛴다(skipped, 그 경로).
  없으면 첫 빈 이름에 새 파일로만 쓴다(open "x"). 기존 파일(사용자가 "나의 메모"를 쓴 사본 포함)은 열어 읽기만 한다.
사본 내용
  원본 노트와 같되 두 군데만 더한다. (1) frontmatter 끝에 source(원본 경로)·exported(내보낸 날)·pdf_link(PDF file:// 주소).
  (2) 안내문(BANNER) 뒤 빈 줄 다음에 원문 PDF 바로가기 콜아웃: 전체 PDF와 [사실] 태그가 가리키는 쪽마다 file://…pdf#page=N 링크.
  본문 문장·태그([사실-p.N])는 바꾸지 않는다. PDF는 노트 폴더 밖(papers)이라 Obsidian은 링크를 운영체제 기본 앱으로 연다.
  쪽(#page=N)이 지켜지는지는 그 앱에 달렸다.
경로 경계
  state의 citekey·run_id는 하나의 경로 요소여야 한다(SEGMENT_RE, "."·".." 금지, run_id = run 폴더 이름 = <시각>-<citekey>-explain).
  최종 노트·그 폴더가 심볼릭 링크면 거절. 대상은 workspace 아래에서 각 경로 요소가 심볼릭 링크가 아니어야 하고, 새 파일은
  O_CREAT|O_EXCL|O_NOFOLLOW로 만든다. 기록 파일도 O_NOFOLLOW로 덧붙인다.
  노트 폴더의 파일과 기록 파일은 신뢰하는 기준 폴더(workspace, log_root=records)의 fd에서 시작해 경로 요소를
  O_DIRECTORY|O_NOFOLLOW로 하나씩 열어 내려간 뒤 그 디렉터리 fd 기준(dir_fd)으로 만든다(없는 기록 폴더도 dir_fd 기준 mkdir).
  기록 폴더는 노트 폴더에 쓰기 전에 먼저 열어 보고, 링크·폴더 아님이면 아무것도 쓰지 않고 거절한다. 기준 폴더 밖의 경로를 받으면
  예전처럼 경로 요소 링크 검사 + O_NOFOLLOW로 처리한다(시험용).
기록
  records/exports/vault-export.jsonl에 한 줄씩 추가: {at, via, run_id, citekey, action(exported|skipped), path, sha256, reason}.

실행: paper_run.py export <run-id> (이 모듈을 직접 실행하지 않는다)
"""
import datetime
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from check_quotes import load_pages
from common import paper_os, result_path

MAX_VERSIONS = 50
SEGMENT_RE = re.compile(r"[0-9A-Za-z가-힣][0-9A-Za-z가-힣_.-]{0,199}")
RUN_ID_RE = re.compile(r"\d{8}-\d{6}-(.+)-explain")


class ExportError(Exception):
    """내보내지 않는 경우(통과 노트가 아님, 해시 불일치, 점검 불통과 등)."""


def _sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def file_url(path, page=None):
    """절대 경로 → file:// 주소(한글·공백은 퍼센트 인코딩). page가 있으면 #page=N."""
    p = Path(path).resolve()
    url = p.as_uri() if paper_os.IS_WINDOWS else "file://" + quote(str(p), safe="/")
    return f"{url}#page={page}" if page else url


def _segment(value, what):
    """하나의 경로 요소인지(슬래시·"."·".." 없음) 확인한다."""
    if not isinstance(value, str) or not SEGMENT_RE.fullmatch(value) or value in (".", "..") or ".." in value:
        raise ExportError(f"{what}가 안전한 경로 요소가 아니다: {value!r}")
    return value


def no_symlinks(path, root=None):
    """path(와 root 아래의 각 상위 요소)가 심볼릭 링크면 ExportError. root 밖이면 path 자체만 본다."""
    path = Path(path)
    chain = [path]
    if root is not None:
        try:
            rel = path.relative_to(root)
        except ValueError:
            rel = None
        if rel is not None:
            cur, chain = Path(root), []
            for part in rel.parts:
                cur = cur / part
                chain.append(cur)
    bad = [str(c) for c in chain if paper_os.is_link(c)]
    if bad:
        raise ExportError(f"심볼릭 링크 경로는 쓰지 않는다: {bad[0]}")


def _check_passed_note(run_dir, state, out_root):
    """통과 노트 조건을 확인하고 (노트 경로, 노트 글, pages.txt 경로, PDF 경로)를 돌려준다. 아니면 ExportError."""
    import explain_check as ec
    rid, ck = state.get("run_id"), state.get("citekey")
    _segment(ck, "citekey")
    m = RUN_ID_RE.fullmatch(rid or "") if isinstance(rid, str) else None
    if not m or m.group(1) != ck or Path(run_dir).name != rid:
        raise ExportError(f"run_id가 run 폴더·citekey와 맞지 않는다: {rid!r}")
    if state.get("command") != "explain":
        raise ExportError(f"{rid}: explain run이 아니다(command={state.get('command')})")
    if state.get("status") != "passed" or (state.get("result") or {}).get("check") != "passed":
        raise ExportError(f"{rid}: 점검을 통과한 run이 아니다(status={state.get('status')}) — 통과 노트만 내보낸다")
    note = Path(out_root) / rid / f"{ck}-explain.md"
    no_symlinks(note.parent)
    no_symlinks(note)
    if not note.is_file():
        raise ExportError(f"{rid}: 최종 노트가 없다: {note}")
    try:                                                          # 결과 폴더를 옮겨도(내용은 아래 해시로 묶인다)
        recorded = next((f for f in state.get("output_files") or [] if result_path(state, out_root, f.get("path", "")) == note), None)
    except ValueError as e:
        raise ExportError(f"{rid}: {e}") from e
    data = note.read_bytes()
    if not recorded or recorded.get("sha256") != _sha(data):
        raise ExportError(f"{rid}: 최종 노트 해시가 실행 기록과 다르다(내보내지 않음)")
    pages_txt = Path(run_dir) / "src" / ck / "pages.txt"
    if not pages_txt.is_file():
        raise ExportError(f"{rid}: 이 run의 pages.txt가 없다: {pages_txt}")
    text = data.decode("utf-8")
    res = ec.check_text(text, load_pages(pages_txt))
    if res["errors"]:
        raise ExportError(f"{rid}: 최종 노트가 explain_check를 다시 통과하지 못했다: {res['errors'][:3]}")
    pdf = Path((state.get("input") or {}).get("pdf") or "")
    return note, text, res["stats"], pdf


def vault_text(text, state, stats, note, pdf, workspace, today):
    """원본 노트 → 노트 폴더 사본 글(frontmatter 4줄 + PDF 바로가기 콜아웃 1줄만 더한다)."""
    import explain_check as ec
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        raise ExportError("노트에 frontmatter가 없다")
    note = Path(note).resolve()
    src = note.relative_to(workspace).as_posix() if workspace != Path("/") and note.is_relative_to(workspace) else str(note)
    extra = [f"source: {json.dumps(src, ensure_ascii=False)}", f'exported: "{today}"']
    body = text[m.end():]
    if pdf and pdf.is_file():
        extra.append(f"pdf_link: {json.dumps(file_url(pdf), ensure_ascii=False)}")
        pages = ", ".join(f"[p.{n}]({file_url(pdf, n)})" for n in stats.get("fact_pages") or [])
        callout = (f"> [!note] 원문 PDF(노트 폴더 밖 파일, 운영체제 기본 PDF 앱으로 열림): [{pdf.name}]({file_url(pdf)})"
                   + (f" · [사실] 쪽: {pages}" if pages else ""))
        if ec.BANNER in body:
            body = body.replace(ec.BANNER, ec.BANNER + "\n\n" + callout, 1)   # 빈 줄: 안내 콜아웃과 따로 그린다
    head = text[:m.end() - len("---\n")]
    return head + "\n".join(extra) + "\n---\n" + body


def _read_under(vfd, name, path):
    """기존 사본 읽기(링크를 따라가지 않음). 못 읽으면 b""."""
    try:
        fd = paper_os.open_nofollow(name if vfd is not None else path, os.O_RDONLY, dir_fd=vfd)
    except OSError:
        return b""
    with os.fdopen(fd, "rb") as f:
        return f.read()


def _same_run_text(data, run_id):
    import yaml
    m = re.match(rb"---\n(.*?)\n---", data, re.S)
    if not m:
        return False
    try:
        fm = yaml.safe_load(m.group(1).decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError):
        return False
    return isinstance(fm, dict) and str(fm.get("source_run") or "") == run_id


def _rel_parts(path, root):
    if root is None:
        return None
    try:
        return Path(path).relative_to(root).parts
    except ValueError:
        return None


def open_dir_chain(root, parts, create=False):
    """신뢰하는 기준 폴더 root에서 parts를 따라 각 요소를 O_DIRECTORY|O_NOFOLLOW로 열어 내려간다(링크·폴더 아님이면 ExportError).
    create면 없는 폴더를 dir_fd 기준으로 만든다. → 마지막 폴더의 fd(부르는 쪽이 닫는다).
    Windows에는 dir_fd가 없어 요소마다 링크(정션 포함)·폴더인지 확인하고 None을 돌려준다(부르는 쪽이 경로로 연다)."""
    if paper_os.IS_WINDOWS:
        cur = Path(root)
        for part in parts:
            cur = cur / part
            if create and not paper_os.is_link(cur):
                cur.mkdir(exist_ok=True)
            if paper_os.is_link(cur) or not cur.is_dir():
                raise ExportError(f"폴더를 안전하게 열 수 없다(링크이거나 폴더가 아님): {part}")
        return None
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as e:
                raise ExportError(f"폴더를 안전하게 열 수 없다(심볼릭 링크이거나 폴더가 아님): {part}: {e.strerror}")
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _log_dir_fd(log_path, log_root):
    """기록 폴더 fd(기준 폴더 아래면 dir_fd 사슬, 아니면 None). 링크면 ExportError."""
    log_path = Path(log_path)
    parts = _rel_parts(log_path.parent, log_root)
    if parts is None:
        no_symlinks(log_path.parent)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        no_symlinks(log_path.parent)
        return None
    return open_dir_chain(log_root, parts, create=True)


def _log(log_path, rec, log_root=None):
    log_path = Path(log_path)
    dfd = _log_dir_fd(log_path, log_root)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    try:
        fd = paper_os.open_nofollow(log_path.name if dfd is not None else log_path, flags, 0o644, dir_fd=dfd)
    finally:
        if dfd is not None:
            os.close(dfd)
    with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def export_run(run_dir, vault_dir, log_path, out_root, workspace=None, via="export", today=None, log_root=None):
    """run 폴더 → 노트 폴더 사본. → {"action": "exported"|"skipped", "path", "sha256", "run_id", "citekey", "reason"}"""
    run_dir = Path(run_dir)
    try:
        state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ExportError(f"state.json을 읽지 못했다: {e}")
    rid, ck = state.get("run_id"), state.get("citekey")
    note, text, stats, pdf = _check_passed_note(run_dir, state, out_root)
    workspace = Path(workspace).resolve() if workspace else Path("/")   # source를 자료 폴더 기준 상대 경로로 쓴다
    today = today or datetime.date.today().isoformat()
    vault_dir = Path(vault_dir)
    log_root = Path(log_root) if log_root else None
    no_symlinks(vault_dir, workspace if workspace != Path("/") else None)
    if not vault_dir.is_dir():
        raise ExportError(f"노트 폴더가 없다: {vault_dir}")
    probe = _log_dir_fd(log_path, log_root)                       # 기록 폴더가 안전한지 노트 폴더에 쓰기 전에 확인
    if probe is not None:
        os.close(probe)
    vparts = _rel_parts(vault_dir, workspace if workspace != Path("/") else None)
    vfd = open_dir_chain(workspace, vparts) if vparts is not None else None
    try:
        return _write_versions(vault_dir, vfd, text, state, stats, note, pdf, workspace, today, rid, ck, via,
                               log_path, log_root)
    finally:
        if vfd is not None:
            os.close(vfd)


def _write_versions(vault_dir, vfd, text, state, stats, note, pdf, workspace, today, rid, ck, via, log_path, log_root):
    """첫 빈 버전 이름에 새 파일을 만든다(vfd가 있으면 그 디렉터리 fd 기준)."""
    import stat as stat_mod
    rec = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "via": via, "run_id": rid, "citekey": ck}
    names = [f"{ck}-explain.md"] + [f"{ck}-explain-v{k}.md" for k in range(2, MAX_VERSIONS + 1)]
    taken = []
    for name in names:
        path = vault_dir / name
        try:
            st = os.stat(name, dir_fd=vfd, follow_symlinks=False) if vfd is not None else os.lstat(path)
        except FileNotFoundError:
            st = None
        if st is not None and stat_mod.S_ISLNK(st.st_mode):        # 링크는 따라가지도 덮어쓰지도 않는다
            taken.append(name)
            continue
        if st is not None:
            data = _read_under(vfd, name, path)
            if _same_run_text(data, rid):
                rec.update(action="skipped", path=str(path), sha256=_sha(data),
                           reason="이 run의 사본이 이미 있다(덮어쓰지 않음)")
                _log(log_path, rec, log_root)
                return rec
            taken.append(name)
            continue
        out = vault_text(text, state, stats, note, pdf, workspace, today)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:                                                        # 새 파일만(있으면 실패 → 다음 이름), 링크 안 따라감
            fd = paper_os.open_nofollow(name if vfd is not None else path, flags, 0o644, dir_fd=vfd)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(out)
        except FileExistsError:
            taken.append(name)
            continue
        rec.update(action="exported", path=str(path), sha256=_sha(out),
                   reason=("새 이름(기존 파일은 그대로): " + ", ".join(taken)) if taken else "새 파일")
        _log(log_path, rec, log_root)
        return rec
    raise ExportError(f"{ck}: 버전 이름 {MAX_VERSIONS}개가 모두 쓰였다")
