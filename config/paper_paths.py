"""위치를 정하는 한 곳. paper-pipeline(scripts/common.py)과 paper-workspace(app/config.py)가 함께 읽는다.

자료 폴더는 기본이 이 설치 폴더의 library/이고, 환경변수 PAPER_STUDY_LIBRARY(절대 경로)로 바꾼다. 설정은 늘 <자료 폴더>/config에 있다.
PDF·기록·결과·웹 상태·노트 사본의 자리는 설정(settings.yaml 판 2의 위치 칸)으로 자료 폴더 밖에 둘 수 있고, 비우면 자료 폴더 안이다.
자료 폴더는 install이 만든다. 없거나 설정이 틀리면 엉뚱한 곳에 새로 만들지 않고 import할 때 멈춘다."""
import os
from pathlib import Path

import paper_os
import paper_settings

REPO = Path(__file__).resolve().parent.parent            # 설치 폴더
ENV = "PAPER_STUDY_LIBRARY"
_given = os.environ.get(ENV, "").strip()
LIBRARY = Path(_given).expanduser() if _given else REPO / "library"
if not LIBRARY.is_absolute():
    raise RuntimeError(f"paper_paths: {ENV}는 절대 경로여야 한다: {_given}")
_given_path, LIBRARY = LIBRARY, LIBRARY.resolve()
CONFIG = LIBRARY / "config"                              # 사용자 설정(자리 고정)
EXAMPLES = REPO / "config" / "examples"                  # 설정 예시


def _link_stop(link):
    e = RuntimeError(f"paper_paths: 링크(바로 가기 폴더·정션)이거나 확인할 수 없어 쓰지 않는다: {link} . 진짜 폴더·파일로 바꾼다.")
    e.code = "LINK"
    return e


def _missing_stop(names):
    return RuntimeError(f"paper_paths: 자료 폴더 {LIBRARY}에 {'·'.join(names)} 폴더가 없다. 설치 폴더에서 install.sh(Windows는 install.bat)를 먼저 실행한다"
                        f"(자료 폴더를 다른 곳에 두었으면 {ENV}에 그 절대 경로를 넣는다).")


# 설정을 읽기 전에: 자료 폴더와 설정 폴더(그 바로 아래 포함)가 링크면 다른 곳의 설정을 읽게 되므로 멈춘다
if _link := paper_os.find_link(_given_path, CONFIG):
    raise _link_stop(_link)
if not CONFIG.is_dir():
    raise _missing_stop(["config"])
if not paper_settings.repo_place_ok(LIBRARY, REPO):
    raise RuntimeError(f"paper_paths: 자료 폴더 {LIBRARY}가 설치 폴더 안의 일반 폴더다. 자료가 git에 들어가지 않게 {REPO / 'library'}나 설치 폴더 밖으로 정한다({ENV}).")
SETTINGS = paper_settings.load(CONFIG / "settings.yaml", LIBRARY, REPO)
PAPERS = SETTINGS["papers_dir"]                          # 원본 PDF(<citekey>.pdf)
RECORDS = SETTINGS["records_dir"]                        # 실행 기록·등록부·내보내기 기록
NOTES = SETTINGS["results_dir"]                          # 결과 노트(사람이 만든 <citekey>.md를 두면 검증 노트로 본다)
RESULTS = NOTES / "runs"                                 # 실행마다 하나씩(해시 고정, 손으로 고치지 않는다)
EXPORTS = SETTINGS["notes_dir"]                          # 사람이 읽고 쓰는 사본(Obsidian이면 Vault 안 폴더)
WEB = SETTINGS["web_dir"]                                # 웹 화면의 상태(업로드·작업·조교·튜터 …)
MODEL_PREFS = WEB / "settings" / "models.json"          # 설정 화면이 고른 AI 모델·강도(없으면 settings.yaml 값, paper_models)

# 쓰는 폴더·설정·기록 자리가 링크·정션이면 다른 곳에 쓰게 되므로 멈춘다(papers·results·notes 안의 파일은 사용자가 둘 수 있어 보지 않는다)
_link = paper_os.find_link(_given_path, RECORDS, WEB) or next((p for p in (PAPERS, NOTES, RESULTS, EXPORTS, REPO / ".venv", REPO / ".venv" / "Scripts", REPO / ".venv" / "bin")
                                                                if paper_os.is_link(p)), None)
if _link:
    raise _link_stop(_link)
_missing = [p.name for p in (PAPERS, RECORDS, RESULTS, EXPORTS, WEB) if not p.is_dir()]
if _missing:
    raise _missing_stop(_missing)
for _p in (LIBRARY, PAPERS, RECORDS, NOTES, EXPORTS, WEB):
    paper_os.trust(_p)


def config_file(name):
    """사용자 설정 파일(설치가 예시에서 복사한다). 없어도 예시로 바꿔 읽지 않는다(기준이 조용히 바뀌지 않게)."""
    return CONFIG / name


def summary():
    """켤 때 한 줄로 보일 '어디를 쓰는지'(서버 첫 줄·paper-run doctor)."""
    return (f"자료 폴더 {LIBRARY} · PDF {PAPERS} · 기록 {RECORDS} · 결과 {NOTES} · 웹 상태 {WEB} · 노트 사본 {EXPORTS}"
            + (f"\n  {SETTINGS['notice']}" if SETTINGS["notice"] else ""))
