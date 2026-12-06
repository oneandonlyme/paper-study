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


def read_note(path):
    """Markdown 노트 → (frontmatter dict 또는 None, 본문)."""
    text = Path(path).read_text(encoding="utf-8-sig")
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if not m:
        return None, text
    return yaml.safe_load(m.group(1)) or {}, m.group(2)
