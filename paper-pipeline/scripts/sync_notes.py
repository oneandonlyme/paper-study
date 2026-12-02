"""문헌노트 frontmatter(pipeline, status, verify)를 읽어 <기록 폴더>/registry.json의 상태를 맞춘다. 노트는 읽기만 한다.

대상: 폴더의 .md 가운데 frontmatter type이 source이고 citekey가 있는 노트.
상태 규칙(설계 03 3.1)
  노트 status가 reviewed → registry status = reviewed
  그 밖에는 노트 pipeline(noted | verified | needs-fix) → registry status = 그 값
  registry status가 compiled면 바꾸지 않는다(compiled는 등록부에만 적는 상태).
  pipeline 값이 셋 중 하나가 아니면 바꾸지 않고 warnings에 적는다.
함께 적는 필드(FIELDS): verify(노트의 verify를 그대로. resolve_meta.py를 다시 실행해도 이어받는다).
점검(warnings, 상태는 바꾼다): pipeline이 verified인데 verify.quotes가 pass가 아니거나 verify.cross_model이 pass·na가 아님.
registry에 없는 citekey의 노트는 orphans로 보고한다.

수집 선택 기능: 직접 실행은 수집 설정(<자료 폴더>/config/sources/*.yaml)이 없으면 꺼져 있다(종료 1, 읽기·쓰기 없음).
실행: .venv/bin/python paper-pipeline/scripts/sync_notes.py [노트 폴더] [--dry-run]   (기본 폴더: 결과 노트 폴더 = 설정 results_dir)
"""
import argparse
import json
import sys
from pathlib import Path

from common import NOTES, REGISTRY, paper_os, read_note

PIPELINE = ("noted", "verified", "needs-fix")
FIELDS = ["verify"]


def sync(registry, folder):
    """registry의 papers를 노트 frontmatter에 맞춘다. → 집계 dict"""
    papers = {p["citekey"]: p for p in registry["papers"]}
    out = {"notes": 0, "updated": [], "unchanged": 0, "warnings": [], "orphans": []}
    for path in sorted(Path(folder).glob("*.md")):
        fm, _ = read_note(path)
        if not fm or fm.get("type") != "source" or not fm.get("citekey"):
            continue
        out["notes"] += 1
        ck, pipeline = fm["citekey"], fm.get("pipeline")
        p = papers.get(ck)
        if p is None:
            out["orphans"].append(ck)
            continue
        verify = json.loads(json.dumps(fm.get("verify") or {}, default=str))   # 날짜 값은 문자열로
        if pipeline not in PIPELINE:
            out["warnings"].append(f"{ck}: pipeline 값 오류 {pipeline!r}(상태 바꾸지 않음)")
            continue
        if pipeline == "verified" and (verify.get("quotes") != "pass" or verify.get("cross_model") not in ("pass", "na")):
            out["warnings"].append(f"{ck}: verified인데 verify가 맞지 않음(quotes={verify.get('quotes')}, "
                                   f"cross_model={verify.get('cross_model')})")
        new = p.get("status") if p.get("status") == "compiled" else \
            "reviewed" if fm.get("status") == "reviewed" else pipeline
        if (new, verify) == (p.get("status"), p.get("verify")):
            out["unchanged"] += 1
            continue
        out["updated"].append({"citekey": ck, "from": p.get("status"), "to": new})
        p["status"], p["verify"] = new, verify
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", nargs="?", default=str(NOTES))
    ap.add_argument("--dry-run", action="store_true", help="registry.json을 저장하지 않는다")
    args = ap.parse_args()
    from sources.lab_pages import Off, require_on        # 직접 실행은 수집 선택 기능(수집 설정이 없으면 읽지도 쓰지도 않는다)
    try:
        require_on()
    except Off as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    summary = sync(registry, args.folder)
    if not args.dry_run:
        paper_os.write_text(REGISTRY, json.dumps(registry, ensure_ascii=False, indent=2))
    json.dump({"saved": None if args.dry_run else str(REGISTRY), **summary}, sys.stdout, ensure_ascii=False, indent=2)
