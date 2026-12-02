"""모바일 화면 점검용 시험 인스턴스(개발 도구). 사용자 서버(8765)·웹 상태 폴더와 분리한다.

    ../.venv/bin/python tools/mobile_trial.py <임시 폴더> <포트> [<정적 파일 폴더>]      (paper-workspace에서)
    MOBILE_TRIAL_COPY="<조교 대화 폴더>:<아이디어 기록 폴더>…"  보일 기록을 더 넣을 때(선택, 폴더 이름으로 종류를 가린다)

- <임시 폴더>/data를 새로 만들고 읽기 전용 사본만 넣는다: 웹 상태 폴더(설정 web_dir)의 연관 논문 캐시(related/cache)·작업 목록(jobs/jobs.json),
  MOBILE_TRIAL_COPY에 준 조교 대화(conversation-<id> 폴더)·연구 아이디어 기록(그 밖의 폴더). 원본은 읽기만 한다. 이미 만든 폴더가
  있으면 그대로 다시 쓴다(지난 실행의 상태가 남는다. 처음부터 하려면 새 임시 폴더를 준다). 웹 상태 폴더 안은 거절한다.
- 수식 렌더링 확인용 시험 노트(tests/fixtures/demo, demo2026math)를 함께 보인다(--demo와 같음).
- 읽기 전용으로 막는다: 화면 점검에 필요한 연관 논문 조회(POST /api/related/paper·explore·kci) 밖의 POST(해설·번역 생성, 조교 질문,
  아이디어, Vault·Canvas 내보내기, 관심 논문 추가, 취소·삭제, citekey 제안)는 403으로 거절한다. 그 조회도
  related_lookup_requests·related_daily_requests를 0으로 바꿔 캐시에 없으면 OpenAlex·KCI를 부르지 않고 거절한다.
  관심 논문 추가는 거절에 더해 등록부·PDF 폴더를 임시 폴더로 돌린다(register_target). 서버의 guard(Host·머리글·Origin)는 그대로 먼저 돈다.
- <정적 파일 폴더>를 주면 그 화면 파일을 <임시 폴더>/static에 복사하고(vendor는 이 프로젝트 사본을 가리키는 링크) 그것으로 띄운다
  (데스크톱 변경 전후 비교용, 서버 Python은 같음). 원본 폴더는 건드리지 않는다. 127.0.0.1에만 바인딩한다.
"""
import dataclasses
import json
import os
import shutil
import sys
from pathlib import Path

from flask import jsonify, request

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))
from app import server  # noqa: E402
from app.config import DATA, default_settings  # noqa: E402

COPY = [Path(p) for p in os.environ.get("MOBILE_TRIAL_COPY", "").split(os.pathsep) if p]
CONVS = [p for p in COPY if p.name.startswith("conversation-")]
IDEAS = [p for p in COPY if not p.name.startswith("conversation-")]
READ_POSTS = ("/api/related/paper/", "/api/related/explore", "/api/related/kci")


def prepare(data):
    """시험 data 폴더를 만든다. 다 만든 뒤 이름을 바꿔, 만들다 실패한 폴더를 다음에 다시 쓰지 않게 한다."""
    if data.exists():
        return
    tmp = data.with_name(data.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)                    # 지난번에 만들다 만 임시 폴더(이 도구가 만든 것)
    tmp.mkdir(parents=True)
    if (DATA / "related" / "cache").is_dir():
        shutil.copytree(DATA / "related" / "cache", tmp / "related" / "cache")
    jobs = DATA / "jobs" / "jobs.json"
    if jobs.is_file():
        (tmp / "jobs").mkdir()
        shutil.copy2(jobs, tmp / "jobs" / "jobs.json")      # 대기·실행 중 작업은 켤 때 interrupted가 된다(다시 돌리지 않음)
    for conv in CONVS:
        if conv.is_dir():
            ck = json.loads((conv / "conversation.json").read_text("utf-8"))["citekey"]
            shutil.copytree(conv, tmp / "assistant" / "conversations" / ck / conv.name.removeprefix("conversation-"))
    for rec in IDEAS:
        if rec.is_dir():
            shutil.copytree(rec, tmp / "ideas" / rec.name.removeprefix("real-"))
    tmp.rename(data)


def read_only(create_app):
    """create_app을 감싸 조회 밖의 POST를 거절한다(서버 코드는 고치지 않는다)."""
    def wrapped(*args, **kwargs):
        app = create_app(*args, **kwargs)

        @app.before_request
        def _trial_read_only():
            if request.method == "POST" and not request.path.startswith(READ_POSTS):
                return jsonify({"error": "시험 인스턴스(화면 점검용): 생성·내보내기·추가·취소·삭제 요청은 받지 않습니다."}), 403
            return None
        return app
    return wrapped


def main():
    if len(sys.argv) not in (3, 4) or not sys.argv[2].isdigit():
        sys.exit(__doc__)
    root, port = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    data = root / "data"
    if data == DATA or DATA in data.parents or root == PROJECT or root in DATA.parents:
        sys.exit("웹 상태 폴더(설정 web_dir)를 쓰지 않는다: 임시 폴더를 주세요(예: \"$(mktemp -d)\").")
    if len(sys.argv) == 4:
        static = root / "static"
        if not static.exists():
            shutil.copytree(Path(sys.argv[3]).resolve(), static, symlinks=True, ignore=shutil.ignore_patterns("vendor"))
            (static / "vendor").symlink_to(server.STATIC / "vendor", target_is_directory=True)
        server.STATIC = static                               # create_app·page()가 부를 때 읽는다
    prepare(data)
    server.create_app = read_only(server.create_app)          # serve()가 부를 때 읽는다
    settings = dataclasses.replace(default_settings(demo=True), data_dir=data, related_lookup_requests=0,
                                   related_daily_requests=0, register_target=(root / "register" / "registry.json", root / "register" / "pdfs"))
    print(f"static={server.STATIC} data={data} (읽기 전용 시험 인스턴스)", flush=True)
    return server.serve(settings, port)


if __name__ == "__main__":
    sys.exit(main())
