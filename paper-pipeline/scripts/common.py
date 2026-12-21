"""스크립트 공용: 경로, 문자열 정규화, 노트 frontmatter 읽기."""
import re
import sys
import unicodedata
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent            # paper-pipeline
sys.path.append(str(ROOT.parent / "config"))             # 설치 폴더의 paper_paths.py(위치를 정하는 한 곳)·paper_settings.py
from paper_paths import LIBRARY, MODEL_PREFS, NOTES, PAPERS, RECORDS, REPO, RESULTS, SETTINGS, config_file  # noqa: E402,F401  다른 스크립트가 common에서 가져다 쓴다
import paper_os  # noqa: E402,F401

if REPO != ROOT.parent:                                   # 사본이 다른 설치 폴더의 paper_paths를 집으면 그쪽 자료에 쓰게 된다
    raise RuntimeError(f"common: 이 설치 폴더({ROOT.parent})가 아닌 곳의 paper_paths를 읽었다: {REPO}")
CACHE = RECORDS
REGISTRY = CACHE / "registry.json"
USER_AGENT = "paper-pipeline/0.1"                         # 개인정보를 넣지 않는다


def ascii_fold(s):
    """악센트를 떼고 소문자로 바꾼다(한글은 그대로 둔다)."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", s).lower()


def norm_title(title):
    """제목 비교용 키: 소문자, 글자·숫자만 남긴다."""
    return "".join(c for c in ascii_fold(title or "") if c.isalnum())


def surname(name):
    """저자 성. 'Hong, Gildong'·'Gildong Hong' → 'hong'. 한글 이름은 공백만 떼고 그대로."""
    name = (name or "").strip()
    if re.search(r"[가-힣]", name):
        return name.replace(" ", "")
    last = name.split(",")[0] if "," in name else (name.split() or [""])[-1]
    return re.sub(r"[^a-z]", "", ascii_fold(last))


def paper_pdf(citekey, papers=PAPERS):
    """<PDF 폴더>/<citekey>.pdf. 이름의 한글이 NFD여도(macOS에서 만든 파일을 Linux로 옮긴 경우) 찾는다. 없으면 기본 이름(부르는 쪽이 없음을 알린다)."""
    want = Path(papers) / f"{citekey}.pdf"
    if want.exists():
        return want
    nfc = unicodedata.normalize("NFC", want.name)
    try:
        return next((p for p in Path(papers).iterdir() if unicodedata.normalize("NFC", p.name) == nfc), want)
    except OSError:
        return want


def note_pdf(value, library=LIBRARY, papers=PAPERS):
    """노트 머리말 pdf → (찾은 파일 또는 None, 찾아본 자리 목록). 절대 경로는 그 자리만 본다.
    상대 경로는 자료 폴더 아래를 먼저 보고, 없을 때만 PDF 폴더 바로 아래에서 그 **파일 이름**으로 찾는다.
    노트의 `papers/<citekey>.pdf`는 노트 틀(literature-note.md)의 값이 그대로 적힌 것일 수 있어 PDF 폴더가 자료 폴더 밖이어도 이 꼴이다
    (`old-refs/Papers/<citekey>.pdf` 같은 옛 상대 경로도 같다). `..`·하위 폴더·비슷한 이름은 보지 않는다."""
    p = Path(str(value or ""))
    if p.is_absolute():
        tried = [p]
    else:
        tried = [Path(library) / p]
        if p.name.endswith(".pdf"):
            tried.append(paper_pdf(p.name[:-4], papers))
    tried = list(dict.fromkeys(tried))
    return next((t for t in tried if t.is_file()), None), tried


def read_note(path):
    """Markdown 노트 → (frontmatter dict 또는 None, 본문)."""
    text = Path(path).read_text(encoding="utf-8-sig")
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if not m:
        return None, text
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


def result_path(state, results, path):
    """실행 기록(state)에 적힌 결과 경로(out_dir 자체 또는 이름이 run_id인 폴더 바로 아래 파일: 옛 자리·옮긴 뒤 이어 하기로 적힌 새 자리)
    → 지금 결과 폴더의 <results>/<run_id>[/<파일 이름>]. results가 None(시험 기록·--runs-dir)이면 기록 out_dir의 부모가 결과 폴더다.
    돌려주는 경로는 늘 결과 폴더 아래다. run_id·이름이 안전하지 않거나(빈 값·'.'·'..'·구분자·Windows 드라이브 꼴), out_dir 이름이 run_id가
    아니거나, path가 그 run 폴더 바로 아래가 아니거나, run 폴더·파일이 링크이거나 실제 위치가 결과 폴더 밖이면 ValueError(기록 경로로
    돌아가지 않는다). 해시·크기 검사는 부르는 쪽이 한다. PDF·입력 노트는 넘기지 않는다(기록 그대로 읽는다)."""
    rid, out, p = state.get("run_id"), Path(str(state.get("out_dir") or "")), Path(str(path or ""))
    names = (rid,) if p == out else (rid, p.name)
    if not all(isinstance(n, str) and n not in ("", ".", "..") and ":" not in n and Path(n).name == n for n in names):
        raise ValueError(f"결과 위치를 해석할 수 없는 기록이다(run_id {rid!r}, 경로 {str(path)!r})")
    if out.name != rid or (p != out and p.parent.name != rid):
        raise ValueError(f"결과 경로가 기록 run 폴더({rid}) 바로 아래가 아니다: {path}")
    root = Path(results) if results is not None else out.parent
    target = root.joinpath(*names)
    if paper_os.is_link(root / rid) or paper_os.is_link(target) or not target.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"결과 run 폴더나 파일이 링크이거나 결과 폴더 밖이다: {target}")   # 해시가 맞아도 위치 검사를 대신하지 않는다
    return target
