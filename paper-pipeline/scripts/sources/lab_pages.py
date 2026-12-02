"""수집 어댑터(선택 기능, 기본 꺼짐): <기록 폴더>/_collect/*.json(연구자별 조사 결과)을 표준 후보 행으로 정리한다.

켜기: <자료 폴더>/config/sources/<이름>.yaml을 둔다(예시 config/examples/sources/example.yaml). period.from·to가 수집 기간이다.
      config/sources/에 yaml이 없으면 꺼져 있다(종료 코드 1, 아무것도 읽거나 쓰지 않는다).
어댑터 인터페이스: collect(collect_dir, period, source) → 행(dict) 목록.
행: title, authors, year, date, venue, type, doi, arxiv, url, pdf_url, source, professor, note, in_period

실행: .venv/bin/python paper-pipeline/scripts/sources/lab_pages.py [--source 이름] [--dir 폴더]
      | .venv/bin/python paper-pipeline/scripts/resolve_meta.py [--source 이름] [--online] [--dry-run]
"""
import argparse
import calendar
import datetime
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # scripts/(common)
from common import RECORDS, config_file  # noqa: E402

COLLECT_DIR = RECORDS / "_collect"
FIELDS = ["title", "authors", "year", "date", "venue", "type", "doi", "arxiv", "url", "pdf_url"]


class Off(Exception):
    """수집 설정이 없다(기능이 꺼져 있다)."""


def require_on(folder=None):
    """수집 설정 파일 목록. 하나도 없으면 Off(기능이 꺼짐). 수집 후처리 CLI(fetch_pdf·merge_pass1·sync_notes 직접 실행)도 이것으로 켜짐을 본다."""
    folder = Path(folder) if folder else config_file("sources")
    files = sorted(folder.glob("*.yaml")) if folder.is_dir() else []
    if not files:
        raise Off(f"수집 기능이 꺼져 있다: {folder}에 수집 설정(*.yaml)이 없다. 켜려면 config/examples/sources/example.yaml을 복사해 고친다")
    return files


def load_source(name=None, folder=None):
    """config/sources/<이름>.yaml → {"name", "period": (시작일, 끝일), "path"}. 이름을 주지 않으면 하나뿐인 파일.
    파일이 없으면 Off, 형식이 틀리면 SystemExit(이유). 기간을 기본값으로 바꾸지 않는다."""
    folder = Path(folder) if folder else config_file("sources")
    files = require_on(folder)
    if name:
        files = [f for f in files if f.stem == name]
        if not files:
            raise SystemExit(f"수집 설정 {folder / (name + '.yaml')}이 없다")
    elif len(files) > 1:
        raise SystemExit(f"수집 설정이 여럿이다({', '.join(f.stem for f in files)}). --source로 고른다")
    path = files[0]
    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        period = cfg["period"]
        start, end = (p.date() if isinstance(p, datetime.datetime) else p if isinstance(p, datetime.date) else datetime.date.fromisoformat(str(p))
                      for p in (period["from"], period["to"]))
    except (OSError, yaml.YAMLError, KeyError, TypeError, ValueError) as e:
        raise SystemExit(f"수집 설정 {path}: period.from·to(YYYY-MM-DD)를 읽지 못했다({type(e).__name__}: {e})") from None
    if start > end:
        raise SystemExit(f"수집 설정 {path}: period.from({start})이 to({end})보다 늦다")
    return {"name": ((cfg.get("source") or {}).get("name") if isinstance(cfg.get("source"), dict) else None) or path.stem,
            "period": (start, end), "path": path}


def in_period(date, year, period):
    """true / false / "unknown". period = (시작일, 끝일).

    date('YYYY-MM-DD'·'YYYY-MM'·'YYYY')가 없으면 year를 쓴다. 알려진 정밀도에서 가능한
    가장 이른 날과 늦은 날을 구해, 전부 기간 밖이면 false, 가장 이른 날이 시작일 이후면 true,
    시작일에 걸치면 "unknown"으로 한다(예: 시작일 2024-11-17이면 월 미상 2025 → true, 월 미상 2024 → "unknown").
    """
    start, end = period
    m = re.match(r"(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", str(date or year or ""))
    if not m:
        return "unknown"
    y, mo, d = (int(g) if g else None for g in m.groups())
    first = datetime.date(y, mo or 1, d or 1)
    last = datetime.date(y, mo or 12, d or calendar.monthrange(y, mo or 12)[1])
    if last < start or first > end:
        return False
    if first >= start:
        return True
    return "unknown"


def collect(collect_dir, period, source):
    """조사 결과 폴더가 없거나 *.json이 하나도 없으면 멈춘다(빈 후보로 등록부를 다시 만들지 않게)."""
    files = sorted(Path(collect_dir).glob("*.json")) if Path(collect_dir).is_dir() else []
    if not files:
        raise SystemExit(f"수집: 조사 결과 폴더 {collect_dir}에 *.json이 없다(--dir를 확인한다)")
    rows = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        for p in data["papers"]:
            row = {f: p.get(f) for f in FIELDS}
            row["source"] = source
            row["professor"] = data["professor"]
            row["note"] = p.get("note")
            row["in_period"] = in_period(p.get("date"), p.get("year"), period)
            rows.append(row)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", help="config/sources/<이름>.yaml의 이름(하나뿐이면 생략)")
    ap.add_argument("--dir", default=COLLECT_DIR, help="조사 결과 폴더(기본 <기록 폴더>/_collect)")
    args = ap.parse_args(argv)
    try:
        src = load_source(args.source)
    except Off as e:
        print(e, file=sys.stderr)
        return 1
    json.dump(collect(args.dir, src["period"], src["name"]), sys.stdout, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
