"""마인드맵 탭. 트리는 paper-pipeline이 한 곳(scripts/mindmap.py)에서 만들고, 이 서버는 paper_run 하위 명령만 부른다.

  - tree: paper_run.py mindmap <run-id> → 트리 JSON(모델 없음·쓰기 없음). 화면은 글을 textContent·SVG 글자로만 넣는다.
  - export_canvas: paper_run.py mindmap-export <run-id> → 노트 폴더/<citekey>-mindmap.canvas(paper-pipeline이 쓴다.
    통과 노트만·덮어쓰지 않음·같은 내용 건너뜀). 이 서버는 노트 폴더에 쓰지 않는다.
run은 목록(catalog)에서 찾은 공용 기록(main_source)의 해설 run만 받는다(시험·demo 기록은 paper_run이 찾지 못하므로 받지 않는다).
노트 크기·노드 수 상한은 paper-pipeline mindmap.py에만 있고(옵션 없음), 이 서버는 run-id 말고는 넘기지 않으므로 요청으로 바꿀 수 없다.
상한을 넘으면 paper_run이 code "too_large"로 거절하고 화면에는 "노트가 너무 커서 마인드맵을 만들지 않음"(422)으로 보인다.
연관 논문 가지: Canvas에 넣는 것은 옵션(기본 끔). 넣을 때만 related.mindmap_items(캐시만, 바깥 요청 없음)를
paper_run mindmap-export --related -의 표준 입력으로 넘긴다. 웹 가지는 화면(mindmap.js)이 같은 항목으로 붙인다.
"""
import json
import subprocess
import threading

from . import catalog
from .jobs import JobError, parse_output

FORMAT = "paper-mindmap/1"
MAX_OUTPUT = 8 * 1024 * 1024
GATE_WAIT = 30                                # 다른 마인드맵 명령을 기다리는 상한(초). 넘으면 503
_gate = threading.Lock()                      # 화면을 여러 번 열어도 paper_run을 한 번에 하나만 띄운다


def _run(settings, run_id, cmd, timeout, runner, related=None):
    run = catalog.find_run(settings, run_id)
    if not run or run["command"] != "explain" or run["source"] != settings.main_source.label:
        raise JobError("해설 run이 없습니다.", 404)
    if run.get("status") != "passed" or not run.get("note"):
        raise JobError("점검을 통과한 해설 노트가 없어 마인드맵을 만들지 않습니다.", 409)
    argv = [str(settings.pipeline_python), str(settings.paper_run), cmd, run["run_id"]]
    extra = {"stdin": subprocess.DEVNULL}     # 서버의 표준 입력을 물려주지 않는다
    if related is not None:                   # 캐시된 연관 논문 항목을 표준 입력으로(Canvas 포함 옵션)
        argv += ["--related", "-"]
        extra = {"input": json.dumps(related, ensure_ascii=False)}
    if not _gate.acquire(timeout=GATE_WAIT):
        raise JobError("다른 마인드맵 명령이 실행 중입니다. 잠시 뒤 다시 하세요.", 503)
    try:
        p = runner(argv, capture_output=True, text=True, encoding="utf-8", timeout=timeout, cwd=str(settings.workspace), **extra)
    except subprocess.TimeoutExpired:
        hint = (" 노트 폴더에 파일이 이미 써졌을 수 있으니 다시 눌러 확인하세요(같은 내용이면 건너뜁니다)."
                if cmd == "mindmap-export" else "")
        raise JobError(f"마인드맵 명령이 {timeout}초 안에 끝나지 않았습니다.{hint}", 504)
    except (OSError, subprocess.SubprocessError) as e:
        raise JobError(f"마인드맵 명령을 실행하지 못했습니다: {type(e).__name__}", 500)
    finally:
        _gate.release()
    if len(p.stdout or "") > MAX_OUTPUT:
        raise JobError("마인드맵 출력이 너무 큽니다.", 500)
    out = parse_output(p.stdout)
    if not out:
        tail = " / ".join((p.stderr or "").strip().splitlines()[-2:])[:300]
        raise JobError(f"마인드맵 출력이 JSON이 아닙니다: {tail}", 500)
    if out.get("code") == "too_large":        # 노트 크기·노드 수 상한(paper-pipeline mindmap.py)
        raise JobError(str(out.get("error") or "노트가 너무 커서 마인드맵을 만들지 않음"), 422)
    if out.get("error"):                      # refused = 통과 노트가 아님 등(409), failed = 쓰기 장애 등(500)
        raise JobError(f"{'내보내지' if cmd == 'mindmap-export' else '마인드맵을 만들지'} 않았습니다: {out['error']}",
                       500 if out.get("action") == "failed" else 409)
    return run, out


def tree(settings, run_id, runner=subprocess.run):
    """통과한 해설 run → 트리 JSON(형식·run·citekey가 맞는 것만)."""
    run, out = _run(settings, run_id, "mindmap", 60, runner)
    root = out.get("root")
    if out.get("format") != FORMAT or not isinstance(root, dict) or not isinstance(root.get("children"), list):
        raise JobError("마인드맵 형식이 아닙니다.", 500)
    if (out.get("run_id"), out.get("citekey")) != (run["run_id"], run["citekey"]):
        raise JobError("마인드맵의 run·citekey가 요청과 다릅니다.", 500)
    return out


def export_canvas(settings, run_id, runner=subprocess.run, related=None):
    """통과한 해설 run → Obsidian Canvas(paper_run mindmap-export). → {"action": "exported"|"skipped", "path", …}
    related: 연관 논문 가지에 넣을 항목 목록(related.mindmap_items, 캐시만). None이면 넣지 않는다(기본)."""
    _run_, out = _run(settings, run_id, "mindmap-export", 120, runner, related)
    if out.get("action") not in ("exported", "skipped"):
        raise JobError(f"내보내지 않았습니다: {out.get('action')}", 409)
    return out
