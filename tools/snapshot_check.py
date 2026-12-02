"""자료 자리를 바꾸거나 코드를 갈아 끼우기 전후에 같은 것을 재서 비교한다(표준 라이브러리만, 모델 호출·쓰기 없음. --out 파일만 쓴다).

    python tools/snapshot_check.py measure --repo <설치 폴더> [--pp-python P] [--pw-python P] [--today YYYY-MM-DD] [--out 전.json]
    python tools/snapshot_check.py hashes <폴더>... [--out 해시.json]          폴더 아래 파일마다 sha256(링크는 따라가지 않고 '링크'로 적는다)
    python tools/snapshot_check.py compare <전.json> <후.json>               같으면 0, 다르면 1(의도한 차이는 따로 보인다)

measure가 재는 것(뜻이 같은 이름으로 모은다. 옛 판(작업공간 폴더에서 위치를 계산하던 판)과 새 판(settings.yaml 위치 칸)을 모두 읽는다)
  places   V1 위치: PDF·기록·결과·결과 runs·노트 사본·웹 상태·등록부·실행 기록·내보내기 기록, 주간(기록·PDF·안내 폴더), 웹의 읽는 두 폴더
  context  V1b 모델 맥락 글의 sha256·글자 수: research_summary(), codebook("pass1") 두 조각, codebook("fields")
  counts   V2 화면 숫자(웹 catalog counts, 목록 수)
  reading  V3 읽은 논문 출처별 건수(웹 reading.source_counts, paper_run reading op notes를 부른다: 모델 없음)
  weekly   V5 주간 상태(weekly_paper status, --today로 날짜를 고정), 커리큘럼이 없으면 null
  config   설정 파일 자리(커리큘럼·코드북·연구 요약). 자리가 바뀌는 것은 의도한 차이로 본다
PP 쪽(paper-pipeline 코드)은 --pp-python, 웹 쪽은 --pw-python으로 돈다(옛 판은 가상환경이 둘이다). 기본은 이 Python.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

PP_CODE = r'''
import datetime, hashlib, json, sys
sys.path.insert(0, sys.argv[1])
import common
import paper_paths as pp
import paper_run as pr
import weekly_paper as wp
h = lambda s: {"sha256": hashlib.sha256(s.encode("utf-8")).hexdigest(), "chars": len(s)}
new = hasattr(pp, "RECORDS")
out = {"layout": "new" if new else "old", "places": {
    "papers": pp.PAPERS, "records": pp.RECORDS if new else pp.LIBRARY, "results": pp.NOTES, "results_runs": pp.RESULTS,
    "notes": pr.EXPORT_DIR if new else pr.VAULT_EXPORT_DIR, "registry": common.REGISTRY, "runs": pr.RUNS, "out_runs": pr.OUT_RUNS,
    "export_log": pr.EXPORT_LOG, "mindmap_log": pr.MINDMAP_EXPORT_LOG, "tutor_log": pr.TUTOR_EXPORT_LOG,
    "weekly_records": wp.P.weekly, "weekly_runs": wp.P.runs, "weekly_papers": wp.P.papers},
    "config": {"curriculum": wp.P.curriculum, "codebook": pp.config_file("codebook.md") if new else pr.CODEBOOK,
               "research": pp.config_file("research.md") if new else pr.GUIDE_PROMPT}, "context": {}, "weekly": None}
for name, call in (("research_summary", pr.research_summary), ("codebook_pass1", lambda: pr.codebook("pass1")), ("codebook_fields", lambda: pr.codebook("fields"))):
    try:
        got = call()
        out["context"].update({f"{name}[{i}]": h(x) for i, x in enumerate(got)} if isinstance(got, tuple) else {name: h(got)})
    except Exception as e:
        out["context"][name] = {"error": f"{type(e).__name__}: {str(getattr(e, 'detail', e))[:200]}"}
if wp.P.curriculum.is_file():
    cur = wp.load_curriculum()
    out["places"]["guide_dir"] = wp.P.guide_dir(cur)
    st = wp.cmd_status(cur, datetime.date.fromisoformat(sys.argv[2]) if sys.argv[2] else wp.today_date(None, cur.get("timezone") or "Asia/Seoul"))[0]
    out["weekly"] = {k: v for k, v in st.items() if k != "lock"}
print(json.dumps(out, ensure_ascii=False, default=str))
'''

PW_CODE = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from app import catalog, reading
from app.config import default_settings
s = default_settings()
old = not hasattr(s, "weekly_notes")
folders = (s.vault_notes / "분석 자료", s.vault_notes / "주간 논문") if old and s.vault_notes else (s.vault_notes, getattr(s, "weekly_notes", None))
cat = catalog.build_catalog(s)
out = {"places": {"web": s.data_dir, "web_registry": s.registry, "web_runs": s.main_source.runs_root, "web_out_runs": s.main_source.out_root,
                  "web_legacy_notes": s.legacy_notes_dir, "web_papers": s.papers_dir, "web_uploads": s.uploads_dir,
                  "read_notes": folders[0], "read_weekly": folders[1]},
       "counts": dict(cat.get("counts") or {}, papers=len(cat["papers"]))}
if sys.argv[2] == "1":
    try:
        out["reading"] = reading.source_counts(s)
    except Exception as e:
        out["reading"] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
print(json.dumps(out, ensure_ascii=False, default=str))
'''

INTENDED = ("config.",)                                   # 자리가 바뀌는 것이 의도인 칸(설정 파일이 자료 폴더 config/로 옮겨 간다)


def run(python, code, args, cwd):
    r = subprocess.run([python, "-B", "-c", code, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=900,
                       env={k: v for k, v in os.environ.items() if not k.startswith("PYTHON")})
    if r.returncode != 0:
        raise SystemExit(f"측정 실패({cwd}): {(r.stderr or r.stdout).strip()[-800:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def measure(repo, pp_python, pw_python, today="", reading=True):
    repo = Path(repo).resolve()
    pp = run(pp_python, PP_CODE, [str(repo / "paper-pipeline" / "scripts"), today], repo / "paper-pipeline")
    pw = run(pw_python, PW_CODE, [str(repo / "paper-workspace"), "1" if reading else "0"], repo / "paper-workspace")
    out = pp | {"places": pp["places"] | pw["places"], "counts": pw["counts"], "reading": pw.get("reading")}
    return out


def hashes(folders):
    """폴더가 없거나 읽을 수 없으면 멈춘다(빈 목록끼리 '같음'이 되지 않게). 키는 폴더 이름 + 상대 경로라 이름이 같은 폴더를 함께 주지 않는다."""
    out = {}
    names = [Path(d).name for d in folders]
    if len(set(names)) != len(names):
        raise SystemExit(f"이름이 같은 폴더를 함께 줄 수 없다: {names}")
    def fail(e):
        raise SystemExit(f"폴더를 읽지 못함: {e.filename} ({e.strerror})")
    for d in folders:
        d = Path(d)
        if not d.is_dir() or d.is_symlink():
            raise SystemExit(f"폴더가 없거나 링크다: {d}")
        for root, dirs, files in os.walk(d, onerror=fail):
            dirs.sort()
            for n in sorted(files) + sorted(x for x in dirs if os.path.islink(os.path.join(root, x))):
                p = Path(root) / n
                key = f"{d.name}/{p.relative_to(d).as_posix()}"
                if p.is_symlink():
                    out[key] = "링크"
                else:
                    sha = hashlib.sha256()
                    with open(p, "rb") as f:
                        for chunk in iter(lambda: f.read(1 << 20), b""):
                            sha.update(chunk)
                    out[key] = sha.hexdigest()
    return out


def flatten(d, prefix=""):
    out = {}
    for k, v in (d or {}).items():
        key = f"{prefix}{k}"
        out.update(flatten(v, key + ".") if isinstance(v, dict) else {key: v})
    return out


MISSING = "(칸 없음)"


def compare(before, after):
    """→ (다른 칸 [(칸, 전, 후)], 의도한 차이 [...]). 한쪽에만 있는 칸도 다른 칸이다."""
    a, b = flatten(before), flatten(after)
    diff = [(k, a.get(k, MISSING), b.get(k, MISSING)) for k in sorted(set(a) | set(b)) if a.get(k, MISSING) != b.get(k, MISSING) and k != "layout"]
    return [d for d in diff if not d[0].startswith(INTENDED)], [d for d in diff if d[0].startswith(INTENDED)]


def errors(res):
    """측정 오류 칸(전후가 같은 오류여도 '같음'으로 보지 않는다)."""
    return [k for k in flatten(res) if k == "error" or k.endswith(".error")]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("--repo", required=True)
    m.add_argument("--pp-python", default=sys.executable)
    m.add_argument("--pw-python", default=sys.executable)
    m.add_argument("--today", default="", help="주간 상태를 이 날짜로(전후를 같은 날짜로 잰다)")
    m.add_argument("--no-reading", action="store_true", help="읽은 논문 출처별 건수를 재지 않는다(paper_run을 부르지 않음)")
    m.add_argument("--out")
    hs = sub.add_parser("hashes")
    hs.add_argument("folders", nargs="+")
    hs.add_argument("--out")
    c = sub.add_parser("compare")
    c.add_argument("before")
    c.add_argument("after")
    args = ap.parse_args(argv)
    if args.cmd == "compare":
        load = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))          # noqa: E731
        before, after = load(args.before), load(args.after)
        diff, intended = compare(before, after)
        bad = [f"전 {k}" for k in errors(before)] + [f"후 {k}" for k in errors(after)]
        for k in bad:
            print(f"측정 오류 {k}")
        for k, x, y in intended:
            print(f"의도한 차이 {k}: {x} → {y}")
        for k, x, y in diff:
            print(f"다름 {k}: {x} → {y}")
        print(f"대조: 다른 칸 {len(diff)}개, 의도한 차이 {len(intended)}개, 측정 오류 {len(bad)}개")
        return 2 if bad else 1 if diff else 0
    res = measure(args.repo, args.pp_python, args.pw_python, args.today, not args.no_reading) if args.cmd == "measure" else hashes(args.folders)
    text = json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "x", encoding="utf-8") as f:                   # 있던 결과를 덮어쓰지 않는다
            f.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
